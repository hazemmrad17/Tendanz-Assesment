"""Hybrid PDF extractor supporting native text/tables and scanned OCR pages."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pymupdf as fitz  # PyMuPDF
from PIL import Image
from rapidocr import RapidOCR

from src.models import BlockStatus, TableBlock, TextBlock
from src.ocr_cleanup import fix_ordinals, repair_ocr_spacing
from src.vlm_apply import apply_vlm_to_page
from src.geometry import iou, px_to_points, union
from src.vlm_policy import VlmBudget, page_has_split_words, page_looks_like_table, tabular_row_count


MIN_NATIVE_CHARS_PER_PAGE = 40
LOW_CONFIDENCE_THRESHOLD = 0.75
UNREADABLE_THRESHOLD = 0.45
OCR_RESCUE_THRESHOLD = 0.88
OCR_RESCUE_MIN_SCORE = 0.90
OCR_RESCUE_MAX_DY = 8.0

TOP_MARGIN_RATIO = 0.07
BOTTOM_MARGIN_RATIO = 0.09
BORDERLESS_MIN_ROWS = 3

ProgressCallback = Callable[[str, int, int, str], None]


@dataclass
class PageContent:
    """Raw extracted content for a single PDF page."""

    num_page: int
    is_scanned: bool
    blocks: list[TextBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)
    boilerplate: list[TextBlock] = field(default_factory=list)
    # TextBlock and TableBlock instances in reading order.
    flow: list[TextBlock | TableBlock] = field(default_factory=list)
    extraction_errors: list[str] = field(default_factory=list)
    vlm_notes: list[str] = field(default_factory=list)
    tabular_rows: int = 0
    # Dimensions de la page en points PDF (pour le placement des boîtes côté frontend).
    width: float = 0.0
    height: float = 0.0
    # Avertissements de géométrie (ex. en-têtes absents de la boîte d'un tableau) et paires de blocs qui se chevauchent.
    bbox_warnings: list[dict[str, Any]] = field(default_factory=list)
    overlap_pairs: int = 0
    # Blocs OCR situés dans les marges, candidats à devenir en-tête/pied de page.
    furniture_candidates: list[tuple[TextBlock, str]] = field(default_factory=list)


@dataclass
class _Item:
    """Internal page item (text block or table) with geometry for ordering."""

    kind: str  # "block" | "table"
    rect: fitz.Rect
    obj: TextBlock | TableBlock
    hidden: bool = False

    @property
    def center_y(self) -> float:
        return (self.rect.y0 + self.rect.y1) / 2.0

    @property
    def center_x(self) -> float:
        return (self.rect.x0 + self.rect.x1) / 2.0


def _emit_progress(
    progress: ProgressCallback | None,
    stage: str,
    current: int,
    total: int,
    message: str,
) -> None:
    if progress is None:
        return
    try:
        progress(stage, current, total, message)
    except Exception:
        pass


def _status_from_confidence(conf: float) -> BlockStatus:
    if conf < UNREADABLE_THRESHOLD:
        return "unreadable"
    if conf < LOW_CONFIDENCE_THRESHOLD:
        return "low_confidence"
    return "ok"


def _clean_cell(value: str | None) -> str:
    return " ".join((value or "").split()).strip()


def _is_left(rect: fitz.Rect, page_width: float) -> bool:
    return rect.x1 <= page_width * 0.60 and rect.x0 < page_width * 0.50


def _is_right(rect: fitz.Rect, page_width: float) -> bool:
    return rect.x0 >= page_width * 0.40 and rect.x1 > page_width * 0.50


def _is_spanning(rect: fitz.Rect, page_width: float) -> bool:
    return not _is_left(rect, page_width) and not _is_right(rect, page_width)


# ---------------------------------------------------------------------------
# Hidden text removal (text layers left underneath opaque images in modified PDFs)
# ---------------------------------------------------------------------------


def _remove_hidden_text(doc: fitz.Document) -> None:
    """Redact text traces that are covered by an image drawn later on the page."""
    for page in doc:
        log = page.get_bboxlog()
        image_ops = [
            (idx, fitz.Rect(entry[1]))
            for idx, entry in enumerate(log)
            if "image" in entry[0]
        ]
        if not image_ops:
            continue

        hidden_rects: list[fitz.Rect] = []
        for trace in page.get_texttrace():
            if trace.get("opacity", 1.0) < 0.5:
                continue
            rect = fitz.Rect(trace["bbox"])
            area = rect.width * rect.height
            if area <= 0:
                continue
            for op_idx, img_rect in image_ops:
                if op_idx <= trace["seqno"]:
                    continue
                overlap = rect & img_rect
                if overlap.width * overlap.height > 0.5 * area:
                    hidden_rects.append(rect)
                    break

        if hidden_rects:
            for rect in hidden_rects:
                page.add_redact_annot(rect)
            page.apply_redactions(
                images=fitz.PDF_REDACT_IMAGE_NONE,
                graphics=fitz.PDF_REDACT_LINE_ART_NONE,
            )


# ---------------------------------------------------------------------------
# Boilerplate (running header / footer) detection
# ---------------------------------------------------------------------------


_FOOTER_RE = re.compile(r"^(?:Page\s+\d+\s+sur\s+\d+|R[ée]f[ée]rence\s*:)", re.IGNORECASE)


def _normalize_boilerplate(text: str) -> str:
    return re.sub(r"\d+", "#", " ".join(text.split())).lower()


def _box(rect: fitz.Rect) -> list[float]:
    return [round(rect.x0, 1), round(rect.y0, 1), round(rect.x1, 1), round(rect.y1, 1)]


def _header_tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def _table_header_match(page: fitz.Page, tb: TableBlock, rect: fitz.Rect) -> float | None:
    headers = [h for h in tb.headers if h and h.strip()]
    if not headers:
        return None
    inside_words: set[str] = set()
    for w in page.get_text("words"):
        centre = fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)
        if rect.contains(centre):
            inside_words |= _header_tokens(w[4])
    needed = set().union(*(_header_tokens(h) for h in headers))
    if not needed:
        return None
    return round(len(needed & inside_words) / len(needed), 2)


def _native_page_blocks(page: fitz.Page) -> list[tuple[fitz.Rect, str, list[list[float]]]]:
    """Blocs natifs avec leur texte et les boîtes des lignes réellement porteuses de texte.

    La boîte du bloc est l'union des boîtes de ses lignes non vides : les lignes
    d'espaces (parfois rattachées à l'autre colonne par PyMuPDF) sont ignorées.
    """
    out: list[tuple[fitz.Rect, str, list[list[float]]]] = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        line_texts: list[str] = []
        line_boxes: list[list[float]] = []
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
            if not text:
                continue
            span_boxes = [
                fitz.Rect(span["bbox"])
                for span in line.get("spans", [])
                if span.get("text", "").strip()
            ]
            if not span_boxes:
                continue
            box = fitz.Rect(span_boxes[0])
            for extra in span_boxes[1:]:
                box |= extra
            line_texts.append(text)
            line_boxes.append(_box(box))
        if not line_texts:
            continue
        tight = union(line_boxes)
        if tight is None:
            continue
        out.append((fitz.Rect(*tight), "\n".join(line_texts), line_boxes))
    return out


def _raw_page_blocks(page: fitz.Page) -> list[tuple[fitz.Rect, str]]:
    return [(rect, text) for rect, text, _ in _native_page_blocks(page)]


def _detect_boilerplate_keys(doc: fitz.Document) -> set[str]:
    counts: dict[str, int] = {}
    pages_total = max(len(doc), 1)
    for page in doc:
        height = page.rect.height
        seen: set[str] = set()
        for rect, text in _raw_page_blocks(page):
            in_margin = rect.y1 < height * TOP_MARGIN_RATIO or rect.y0 > height * (1 - BOTTOM_MARGIN_RATIO)
            if not in_margin:
                continue
            key = _normalize_boilerplate(text)
            if key in seen:
                continue
            seen.add(key)
            counts[key] = counts.get(key, 0) + 1
    threshold = max(2, int(round(0.25 * pages_total)))
    keys = {k for k, c in counts.items() if c >= threshold}
    return keys


def _is_boilerplate(rect: fitz.Rect, text: str, page_height: float, keys: set[str]) -> bool:
    in_margin = rect.y1 < page_height * TOP_MARGIN_RATIO or rect.y0 > page_height * (1 - BOTTOM_MARGIN_RATIO)
    if not in_margin:
        return False
    if _FOOTER_RE.match(" ".join(text.split())):
        return True
    return _normalize_boilerplate(text) in keys


# ---------------------------------------------------------------------------
# Table extraction helpers
# ---------------------------------------------------------------------------


def _table_seems_merged(raw_rows: list[list[str | None]]) -> bool:
    """Detect tables whose rows collapsed several text lines into one cell."""
    multiline_cells = 0
    for row in raw_rows:
        multi_in_row = sum(1 for cell in row if cell and "\n" in cell)
        if multi_in_row >= 2:
            multiline_cells += 1
    return multiline_cells > 0


def _merge_vertical_fragments(
    table: Any, raw_rows: list[list[str | None]]
) -> list[list[str | None]]:
    """Recombine row slices caused by background fills inside one merged cell."""
    rows = [list(row) for row in raw_rows]
    if len(rows) != len(table.rows):
        return rows

    table_width = max(1.0, float(table.bbox[2]) - float(table.bbox[0]))
    merged: list[list[str | None]] = []
    last_spans_columns = False
    for row, table_row in zip(rows, table.rows):
        cells = list(table_row.cells)
        cleaned = [_clean_cell(c) for c in row]
        non_empty = [j for j, value in enumerate(cleaned) if value]
        if not non_empty:
            continue

        fragment = False
        if non_empty == [0] and len(cells) > 1:
            others_missing = all(cells[j] is None for j in range(1, len(cells)))
            first = cells[0]
            width_ratio = (
                (first[2] - first[0]) / table_width if first is not None else 1.0
            )
            fragment = others_missing and width_ratio < 0.85

        if fragment and len(merged) >= 2 and last_spans_columns:
            left = _clean_cell(merged[-1][0])
            merged[-1][0] = f"{left} {cleaned[0]}".strip()
        else:
            merged.append(list(row))
            last_spans_columns = len(non_empty) > 1
    return merged


def _native_candidate_rows(
    table: Any, text_strategy: bool = False
) -> tuple[list[list[str]], list[list[str | None]]]:
    raw_rows = table.extract()
    if not text_strategy:
        raw_rows = _merge_vertical_fragments(table, raw_rows)
    return _postprocess_rows(raw_rows, text_strategy), raw_rows


def _looks_incomplete_header(cell: str) -> bool:
    cell = cell.strip()
    if not cell:
        return False
    if cell.count("(") > cell.count(")"):
        return True
    if cell.endswith((" de", " du", " des", " et", " à", " au", " aux")):
        return True
    return False


def _postprocess_rows(
    raw_rows: list[list[str | None]], text_strategy: bool
) -> list[list[str]]:
    rows = [[_clean_cell(c) for c in row] for row in raw_rows]
    rows = [r for r in rows if any(r)]
    if not rows:
        return []

    ncols = max(len(r) for r in rows)
    rows = [r + [""] * (ncols - len(r)) for r in rows]

    if text_strategy and len(rows) >= 2:
        while len(rows) >= 2 and any(
            rows[1][j] and _looks_incomplete_header(rows[0][j]) for j in range(ncols)
        ):
            rows[0] = [
                " ".join(p for p in (rows[0][j], rows[1][j]) if p).strip()
                for j in range(ncols)
            ]
            rows.pop(1)

    if len(rows) >= 2:
        merged: list[list[str]] = [rows[0]]
        for row in rows[1:]:
            non_empty = [j for j, c in enumerate(row) if c]
            if not non_empty:
                continue
            if (
                len(merged) >= 2
                and non_empty == [0]
                and (row[0][:1].islower() or row[0].startswith(("•", "-", "–")))
            ):
                merged[-1][0] = f"{merged[-1][0]} {row[0]}".strip()
            else:
                merged.append(row)
        rows = merged

    # Strip trailing columns that are empty in every row.
    while ncols > 1 and all(not r[-1] for r in rows):
        rows = [r[:-1] for r in rows]
        ncols -= 1

    return rows


def _validate_table(rows: list[list[str]]) -> bool:
    if len(rows) < 2:
        return False
    ncols = len(rows[0])
    if ncols < 2 or any(len(r) != ncols for r in rows):
        return False
    headers = rows[0]
    if not any(h.strip() for h in headers):
        return False
    all_cells = [c for r in rows for c in r if c]
    if not all_cells:
        return False
    if max(len(c) for c in all_cells) > 1200:
        return False
    if sum(len(c) for c in all_cells) / len(all_cells) > 350:
        return False
    for h in headers:
        if len(h) > 220:
            return False
        if len(h) > 120 and ". " in h:
            return False
    # A usable table must have at least one row with content beyond the header.
    if not any(any(c for c in r) for r in rows[1:]):
        return False
    return True


def _iou(a: fitz.Rect, b: fitz.Rect) -> float:
    inter = a & b
    inter_area = max(0.0, inter.width) * max(0.0, inter.height)
    union = a.get_area() + b.get_area() - inter_area
    return inter_area / union if union > 0 else 0.0


def _extract_native_tables(
    page: fitz.Page, num_page: int
) -> list[tuple[TableBlock, fitz.Rect]]:
    tables: list[tuple[TableBlock, fitz.Rect]] = []
    try:
        finder = page.find_tables()
    except Exception:
        finder = None
    candidates = list(finder.tables) if finder and finder.tables else []

    # Les remplissages de fond créent de fausses lignes horizontales : on essaie
    # aussi la stratégie stricte, puis on garde la structure la plus cohérente.
    strict_tables: list[Any] = []
    if candidates:
        try:
            strict_finder = page.find_tables(
                vertical_strategy="lines", horizontal_strategy="lines_strict"
            )
            strict_tables = (
                list(strict_finder.tables) if strict_finder and strict_finder.tables else []
            )
        except Exception:
            strict_tables = []

    # Retry with text-based row splitting when rows look collapsed.
    need_text_strategy = any(
        _table_seems_merged(t.extract()) and t.row_count < 8 for t in candidates
    )
    text_tables: list[Any] = []
    if need_text_strategy:
        try:
            finder2 = page.find_tables(
                vertical_strategy="lines", horizontal_strategy="text"
            )
            text_tables = list(finder2.tables) if finder2 and finder2.tables else []
        except Exception:
            text_tables = []

    for table in candidates:
        rect = fitz.Rect(table.bbox)
        default_rows, default_raw = _native_candidate_rows(table)
        default_valid = _validate_table(default_rows)

        strict_candidate = max(
            (t for t in strict_tables if _iou(fitz.Rect(t.bbox), rect) > 0.7),
            key=lambda t: t.row_count,
            default=None,
        )
        rows = default_rows
        chosen_table = table
        used_strict = False
        if strict_candidate is not None:
            strict_rows, _ = _native_candidate_rows(strict_candidate)
            strict_valid = _validate_table(strict_rows)
            prefer_strict = strict_valid and (
                not default_valid
                or len(strict_rows) >= max(3, int(0.8 * len(default_rows)))
            )
            if prefer_strict:
                rows = strict_rows
                chosen_table = strict_candidate
                used_strict = True

        used_text = False
        if _table_seems_merged(default_raw) and table.row_count < 8:
            replacement = max(
                (t for t in text_tables if _iou(fitz.Rect(t.bbox), rect) > 0.7),
                key=lambda t: t.row_count,
                default=None,
            )
            if replacement is not None and replacement.row_count > table.row_count:
                text_rows, _ = _native_candidate_rows(replacement, text_strategy=True)
                if _validate_table(text_rows):
                    rows = text_rows
                    chosen_table = table
                    used_text = True

        if not _validate_table(rows):
            continue
        if used_strict:
            rect = fitz.Rect(chosen_table.bbox)
        if any(_iou(rect, existing_rect) > 0.5 for _, existing_rect in tables):
            continue

        header, data_rows = rows[0], rows[1:]
        caption = None
        tb = TableBlock(
            num_page=num_page,
            headers=header,
            rows=data_rows,
            caption=caption,
            confidence=1.0,
            status="ok",
            bbox=[round(rect.x0, 1), round(rect.y0, 1), round(rect.x1, 1), round(rect.y1, 1)],
            extraction_method="native_grid_text_rows" if used_text else "native_grid",
        )
        tables.append((tb, rect))
    return tables


_AMOUNT_RE = re.compile(r"\b\d[\d\s.,]*\s*(?:euros?|€|%)\b", re.IGNORECASE)


def _extract_borderless_tables(
    page: fitz.Page,
    body_items: list[tuple[fitz.Rect, str, list[list[float]]]],
    existing_rects: list[fitz.Rect],
    num_page: int,
) -> list[tuple[TableBlock, fitz.Rect, list[int]]]:
    """Detect row-aligned label/amount tables without ruling lines (image backgrounds)."""
    width = page.rect.width
    amount_indices = [
        i
        for i, (rect, text, _) in enumerate(body_items)
        if len(text) <= 90
        and _AMOUNT_RE.search(text)
        and not any((rect & tr).get_area() > 0.2 * rect.get_area() for tr in existing_rects)
    ]
    if len(amount_indices) < BORDERLESS_MIN_ROWS:
        return []

    # Cluster amount cells by x alignment and vertical proximity.
    clusters: list[list[int]] = []
    for idx in sorted(amount_indices, key=lambda i: (body_items[i][0].x0, body_items[i][0].y0)):
        rect = body_items[idx][0]
        placed = False
        for cluster in clusters:
            c0 = body_items[cluster[0]][0]
            c_last = body_items[cluster[-1]][0]
            if (
                abs(rect.x0 - c0.x0) <= 40
                and rect.x0 >= c0.x0 - 40
                and rect.x0 <= c0.x0 + 40
                and rect.y0 >= c_last.y0
                and rect.y0 - c_last.y1 <= 120
                and (c0.x0 > width * 0.55) == (c_last.x0 > width * 0.55)
            ):
                cluster.append(idx)
                placed = True
                break
        if not placed:
            clusters.append([idx])

    results: list[tuple[TableBlock, fitz.Rect, list[int]]] = []
    for cluster in clusters:
        if len(cluster) < BORDERLESS_MIN_ROWS:
            continue
        cluster = sorted(cluster, key=lambda i: body_items[i][0].y0)
        amt_x0 = min(body_items[i][0].x0 for i in cluster)
        amt_x1 = max(body_items[i][0].x1 for i in cluster)
        y_first = body_items[cluster[0]][0].y0
        y_last = max(body_items[i][0].y1 for i in cluster)
        in_right = amt_x0 > width * 0.55
        col_x0 = width * 0.50 if in_right else 0.0
        col_x1 = width if in_right else width * 0.50

        region_indices: list[int] = []
        for i, (rect, text, _) in enumerate(body_items):
            if i in cluster:
                region_indices.append(i)
                continue
            if not (rect.x0 >= col_x0 - 5 and rect.x1 <= col_x1 + 5):
                continue
            if rect.y0 < y_first - 25 or rect.y1 > y_last + 15:
                continue
            if any((rect & tr).get_area() > 0.2 * rect.get_area() for tr in existing_rects):
                continue
            region_indices.append(i)

        region_indices = sorted(set(region_indices), key=lambda i: body_items[i][0].y0)
        amount_set = set(cluster)
        used_labels: set[int] = set()
        events: list[tuple[float, list[str]]] = []
        for ai in cluster:
            arect = body_items[ai][0]
            label_parts: list[str] = []
            for i in region_indices:
                if i in amount_set or i in used_labels:
                    continue
                r, t, _ = body_items[i]
                if r.x0 < arect.x0 - 5 and r.y0 <= arect.y1 and r.y1 >= arect.y0:
                    if re.fullmatch(r"[•·\-–\s]+", t):
                        continue
                    label_parts.append(t)
                    used_labels.add(i)
            events.append(
                (arect.y0, [" ".join(label_parts).strip(), body_items[ai][1]])
            )

        for i in region_indices:
            if i in amount_set or i in used_labels:
                continue
            r, t, _ = body_items[i]
            if re.fullmatch(r"[•·\-–\s]+", t):
                continue
            events.append((r.y0, [t, ""]))

        events.sort(key=lambda ev: ev[0])
        rows = [row for _, row in events if any(row)]

        caption = None
        for i, (r, t, _) in enumerate(body_items):
            if i in region_indices:
                continue
            if r.x0 >= col_x0 - 5 and r.x1 <= col_x1 + 5 and r.y0 < y_first and r.y0 >= y_first - 45:
                if re.search(r"\bmontant\b|\bttc\b", t, re.IGNORECASE):
                    caption = " ".join(t.split())
                    break

        cleaned = _postprocess_rows([[r[0], r[1]] for r in rows], False)
        if len(cleaned) < BORDERLESS_MIN_ROWS:
            continue
        headers = ["Libellé", "Montant"]
        data_rows = [r for r in cleaned if r != headers]
        if not data_rows:
            continue
        rect = fitz.Rect(
            min(body_items[i][0].x0 for i in region_indices),
            min(body_items[i][0].y0 for i in region_indices),
            max(body_items[i][0].x1 for i in region_indices),
            max(body_items[i][0].y1 for i in region_indices),
        )
        tb = TableBlock(
            num_page=num_page,
            headers=headers,
            rows=data_rows,
            caption=caption,
            confidence=0.85,
            status="ok",
            bbox=[round(rect.x0, 1), round(rect.y0, 1), round(rect.x1, 1), round(rect.y1, 1)],
            extraction_method="borderless_alignment",
        )
        results.append((tb, rect, region_indices))
    return results


# ---------------------------------------------------------------------------
# Reading order
# ---------------------------------------------------------------------------


def _order_items(items: list[_Item], page_width: float) -> list[_Item]:
    """Order page items in reading order, handling two-column layouts and spanning tables."""
    blocks = [it for it in items if it.kind == "block" and not it.hidden]
    if not blocks:
        return sorted(items, key=lambda it: (round(it.rect.y0 / 4), it.rect.x0))

    left_ids = {id(it) for it in blocks if _is_left(it.rect, page_width)}
    right_ids = {id(it) for it in blocks if _is_right(it.rect, page_width)}
    col_count = len(left_ids) + len(right_ids)
    two_column = (
        len(left_ids) >= 2
        and len(right_ids) >= 2
        and len(blocks) >= 4
        and col_count >= 0.7 * len(blocks)
    )

    if not two_column:
        return sorted(items, key=lambda it: (round(it.rect.y0 / 4), it.rect.x0))

    def is_separator(it: _Item) -> bool:
        if it.kind == "table":
            return _is_spanning(it.rect, page_width)
        return id(it) not in left_ids and id(it) not in right_ids

    separators = sorted([it for it in items if is_separator(it)], key=lambda it: it.rect.y0)
    used: set[int] = set()
    ordered: list[_Item] = []

    def emit_columns_before(limit_y: float) -> None:
        band = [
            it
            for it in blocks
            if id(it) not in used and it.center_y < limit_y
        ]
        left_band = sorted(
            [it for it in band if id(it) in left_ids], key=lambda it: (it.rect.y0, it.rect.x0)
        )
        right_band = sorted(
            [it for it in band if id(it) in right_ids], key=lambda it: (it.rect.y0, it.rect.x0)
        )
        for it in left_band + right_band:
            ordered.append(it)
            used.add(id(it))

    for sep in separators:
        emit_columns_before(sep.rect.y0)
        if id(sep) not in used:
            ordered.append(sep)
            used.add(id(sep))

    emit_columns_before(float("inf"))

    remaining = [
        it for it in items if id(it) not in used
    ]
    ordered.extend(sorted(remaining, key=lambda it: (round(it.rect.y0 / 4), it.rect.x0)))
    return ordered


def _sort_two_column_items(
    items: list[tuple[float, float, float, float, Any]],
    page_width: float,
) -> list[tuple[float, float, float, float, Any]]:
    """Sort OCR line boxes in reading order, handling simple 2-column layouts."""
    if not items:
        return items
    rect_items = [
        _Item(
            kind="block",
            rect=fitz.Rect(it[0], it[1], it[2], it[3]),
            obj=TextBlock(text="", num_page=0),
        )
        for it in items
    ]
    ordered = _order_items(rect_items, page_width)
    index_by_id = {id(rect_items[i]): i for i in range(len(rect_items))}
    return [items[index_by_id[id(it)]] for it in ordered if id(it) in index_by_id]


def _deoverlap_ocr_lines(
    raw_lines: list[dict[str, Any]], width: float, height: float
) -> None:
    """Ramène les lignes OCR dans la page et supprime leurs chevauchements verticaux.

    RapidOCR produit des quadrillages légèrement plus hauts que l'interligne ; sans
    ajustement, deux paragraphes voisins se chevauchent visuellement. On partage
    l'intersection au milieu entre deux lignes d'une même colonne.
    """
    for line in raw_lines:
        line["x0"] = max(0.0, min(width, line["x0"]))
        line["x1"] = max(0.0, min(width, line["x1"]))
        line["y0"] = max(0.0, min(height, line["y0"]))
        line["y1"] = max(0.0, min(height, line["y1"]))
        if line["x1"] <= line["x0"] or line["y1"] <= line["y0"]:
            line["x1"] = max(line["x0"] + 1.0, min(width, line["x1"]))
            line["y1"] = max(line["y0"] + 1.0, min(height, line["y1"]))

    ordered = sorted(raw_lines, key=lambda item: (item["y0"] + item["y1"]) / 2.0)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            if b["y0"] >= a["y1"]:
                continue
            wa = a["x1"] - a["x0"]
            wb = b["x1"] - b["x0"]
            if wa <= 0 or wb <= 0:
                continue
            overlap_x = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
            if overlap_x < 0.5 * min(wa, wb):
                continue
            if a["y0"] > b["y0"]:
                a, b = b, a
            overlap_bottom = min(a["y1"], b["y1"])
            if b["y0"] < overlap_bottom:
                mid = (b["y0"] + overlap_bottom) / 2.0
                a["y1"] = min(a["y1"], mid)
                b["y0"] = max(b["y0"], mid)


def _looks_like_ocr_heading(text: str) -> bool:
    """Detect OCR heading lines so they stay isolated from body paragraphs."""
    line = text.strip()
    if not line:
        return False
    return bool(
        re.match(r"^(PR[ÉE]AMBULE|PREAMBULE|SOMMAIRE|GLOSSAIRE)\b", line, re.IGNORECASE)
        or re.match(r"^(Titre\s+[IVXLC]+\s*[-–:]\s*.+)", line, re.IGNORECASE)
        or re.match(r"^Fiche\s+d['’]information\b", line, re.IGNORECASE)
        or re.match(r"^(Article|Clause)\s+\d+\s*[-–:.]", line, re.IGNORECASE)
        or re.match(r"^[0-9OolI]{1,2}\s*[-–]\s*[A-ZÀ-Ý]", line)
        or re.match(r"^\d{1,2}\.\d{1,2}\s*[-–:.)]?\s*[A-ZÀ-Ý]", line)
    )


def _starts_new_ocr_paragraph(prev_line: str, current_line: str) -> bool:
    """Heuristic paragraph boundary for OCR lines, so blocks stay readable."""
    prev = prev_line.strip()
    cur = current_line.strip()
    if not prev or not cur:
        return False
    if cur.startswith(("•", "·", "-", "–", "—")):
        return True
    if re.match(r'^[."“”]\s*[A-ZÀ-Ý]', cur):
        return True
    if re.match(r"^\d+[.)]\s", cur):
        return True
    if prev.endswith((".", ":", ";", "?", "!")):
        if cur[:1].isupper() or cur[:1] in "\"'«“”(" or cur[:1].isdigit():
            return True
    return False


def _ocr_result_lines(result: Any) -> list[tuple[np.ndarray, str, float]]:
    raw_txts = getattr(result, "txts", None)
    raw_boxes = getattr(result, "boxes", None)
    raw_scores = getattr(result, "scores", None)
    txts = list(raw_txts) if raw_txts is not None else []
    boxes = list(raw_boxes) if raw_boxes is not None else []
    scores = list(raw_scores) if raw_scores is not None else []
    return [
        (np.asarray(box, dtype=float), str(text), float(score))
        for box, text, score in zip(boxes, txts, scores)
    ]


def _rescue_ocr_line(
    ocr: Any, img: Image.Image, target: dict[str, Any], all_lines: list[dict[str, Any]]
) -> dict[str, Any]:
    """Re-OCR a low-confidence OCR line from upscaled local crops."""
    width, height = img.size
    center_y = (target["y0"] + target["y1"]) / 2.0

    def candidates_from_crop(
        box: tuple[int, int, int, int], scale: int
    ) -> list[tuple[float, float, str]]:
        x0, y0, x1, y1 = box
        crop = img.crop((x0, y0, x1, y1))
        if crop.width < 4 or crop.height < 4:
            return []
        if scale != 1:
            crop = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
        result = ocr(np.array(crop.convert("RGB")))
        out: list[tuple[float, float, str]] = []
        for pts, text, score in _ocr_result_lines(result):
            mapped_y = y0 + pts[:, 1] / scale
            candidate_center = (mapped_y.min() + mapped_y.max()) / 2.0
            dy = abs(candidate_center - center_y)
            if dy <= OCR_RESCUE_MAX_DY:
                out.append((score, dy, text.strip()))
        return out

    in_left = target["x0"] < width * 0.5
    col_x0 = 40 if in_left else int(width * 0.5 + 10)
    col_x1 = int(width * 0.5 - 10) if in_left else width - 40
    near = [
        ln
        for ln in all_lines
        if ln is not target
        and abs(ln["x0"] - target["x0"]) < width * 0.25
        and abs(ln["y0"] - target["y0"]) <= 70
    ]
    ctx_y0 = max(0, int(min([target["y0"], *(ln["y0"] for ln in near)]) - 6))
    ctx_y1 = min(height, int(max([target["y1"], *(ln["y1"] for ln in near)]) + 6))

    attempts = [
        (
            max(0, int(target["x0"] - 12)),
            max(0, int(target["y0"] - 4)),
            min(width, int(target["x1"] + 12)),
            min(height, int(target["y1"] + 4)),
            2,
        ),
        (col_x0, ctx_y0, col_x1, ctx_y1, 2),
        (col_x0, ctx_y0, col_x1, ctx_y1, 1),
    ]
    best: tuple[float, float, str] | None = None
    for x0_, y0_, x1_, y1_, scale in attempts:
        for cand in candidates_from_crop((x0_, y0_, x1_, y1_), scale):
            if cand[0] < OCR_RESCUE_MIN_SCORE:
                continue
            if best is None or cand[0] > best[0]:
                best = cand
        if best is not None:
            break
    if best is None or best[0] <= target["score"] + 0.02:
        return target
    return {**target, "text": best[2], "score": best[0]}


# ---------------------------------------------------------------------------
# Main extractor
# ---------------------------------------------------------------------------


class HybridPDFExtractor:
    """Extracts text blocks and tables from both native and scanned PDFs."""

    def __init__(self, ocr_dpi: int = 220, vlm_tables: Any = None, vlm_budget: Any = None) -> None:
        self.vlm_tables = vlm_tables
        self.vlm_budget = vlm_budget if vlm_budget is not None else VlmBudget()
        self.ocr_dpi = ocr_dpi
        self._ocr: RapidOCR | None = None

    @property
    def ocr(self) -> RapidOCR:
        """Lazy-load RapidOCR only when a scanned page is encountered."""
        if self._ocr is None:
            self._ocr = RapidOCR()
        return self._ocr

    def extract(
        self, pdf_path: str, progress: ProgressCallback | None = None
    ) -> tuple[list[PageContent], str]:
        """Extract all pages from a PDF and return (pages, extraction_mode)."""
        _emit_progress(progress, "prepare", 0, 0, "Ouverture du PDF...")
        doc = fitz.open(pdf_path)
        total_pages = len(doc)
        _emit_progress(
            progress, "prepare", 0, total_pages, "Préparation du document..."
        )
        _remove_hidden_text(doc)
        _emit_progress(
            progress,
            "prepare",
            0,
            total_pages,
            "Détection des en-têtes et pieds de page...",
        )
        boilerplate_keys = _detect_boilerplate_keys(doc)

        pages_out: list[PageContent] = []
        native_count = 0
        scanned_count = 0

        for idx in range(total_pages):
            num_page = idx + 1
            fitz_page = doc[idx]
            _emit_progress(
                progress,
                "extract",
                idx,
                total_pages,
                f"Analyse de la page {num_page}/{total_pages}...",
            )
            raw_text = fitz_page.get_text("text").strip()

            if len(raw_text) >= MIN_NATIVE_CHARS_PER_PAGE:
                native_count += 1
                page_content = self._extract_native_page(
                    fitz_page, num_page, boilerplate_keys
                )
            else:
                scanned_count += 1
                page_content = self._extract_scanned_page(fitz_page, num_page)

            pages_out.append(page_content)
            _emit_progress(
                progress,
                "extract",
                num_page,
                total_pages,
                f"Page {num_page}/{total_pages} analysée",
            )

        doc.close()

        if scanned_count >= 3:
            key_page_counts: dict[str, int] = {}
            for p in pages_out:
                if p.is_scanned:
                    for _block, key in p.furniture_candidates:
                        key_page_counts[key] = key_page_counts.get(key, 0) + 1
            min_pages = max(3, (scanned_count + 1) // 2)
            repeated_keys = {k for k, c in key_page_counts.items() if c >= min_pages}
            if repeated_keys:
                for p in pages_out:
                    if not p.is_scanned:
                        continue
                    matched = [
                        block
                        for block, key in p.furniture_candidates
                        if key in repeated_keys
                    ]
                    if matched:
                        matched_ids = {id(block) for block in matched}
                        p.boilerplate.extend(matched)
                        p.blocks = [b for b in p.blocks if id(b) not in matched_ids]
                        p.flow = [item for item in p.flow if id(item) not in matched_ids]

        if native_count > 0 and scanned_count > 0:
            mode = "hybrid"
        elif scanned_count > 0:
            mode = "scanned"
        else:
            mode = "native"

        return pages_out, mode

    def _extract_native_page(
        self,
        page: fitz.Page,
        num_page: int,
        boilerplate_keys: set[str],
    ) -> PageContent:
        height = page.rect.height
        width = page.rect.width

        boilerplate: list[TextBlock] = []
        body_items: list[tuple[fitz.Rect, str, list[list[float]]]] = []
        for rect, text, line_boxes in _native_page_blocks(page):
            if _is_boilerplate(rect, text, height, boilerplate_keys):
                boilerplate.append(
                    TextBlock(
                        text=text,
                        num_page=num_page,
                        confidence=None,
                        status="ok",
                        method="native",
                        bbox=_box(rect),
                        line_bboxes=line_boxes,
                    )
                )
            else:
                body_items.append((rect, text, line_boxes))

        native_tables = _extract_native_tables(page, num_page)
        table_rects = [rect for _, rect in native_tables]

        borderless = _extract_borderless_tables(
            page, body_items, table_rects, num_page
        )
        borderless_used = {idx for _, _, idxs in borderless for idx in idxs}
        for tb, rect, _ in borderless:
            native_tables.append((tb, rect))
            table_rects.append(rect)

        bbox_warnings: list[dict[str, Any]] = []
        for tb, rect in native_tables:
            # Les tableaux sans filets ont des en-têtes synthétiques ("Libellé", "Montant") :
            # le contrôle ne s'applique qu'aux en-têtes réellement présents dans la page.
            if tb.extraction_method == "borderless_alignment":
                tb.header_match = None
                continue
            tb.header_match = _table_header_match(page, tb, rect)
            if tb.header_match is not None and tb.header_match < 0.5:
                bbox_warnings.append(
                    {
                        "code": "TABLE_BBOX_MISMATCH",
                        "count": 1,
                        "num_page": num_page,
                        "page": num_page,
                        "message": (
                            f"En-têtes du tableau page {num_page} retrouvés à {tb.header_match:.0%} "
                            "dans sa boîte : la boîte est probablement mal placée."
                        ),
                    }
                )

        items: list[_Item] = []
        for tb, rect in native_tables:
            items.append(_Item(kind="table", rect=rect, obj=tb))

        for i, (rect, text, line_boxes) in enumerate(body_items):
            if i in borderless_used:
                continue
            if any((rect & tr).get_area() > 0.35 * max(rect.get_area(), 1.0) for tr in table_rects):
                continue
            block = TextBlock(
                text=text,
                num_page=num_page,
                confidence=1.0,
                status="ok",
                bbox=_box(rect),
                line_bboxes=line_boxes,
            )
            items.append(_Item(kind="block", rect=rect, obj=block))

        overlap = 0
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if iou(_box(items[i].rect), _box(items[j].rect)) > 0.1:
                    overlap += 1

        ordered = _order_items(items, width)
        flow: list[TextBlock | TableBlock] = [it.obj for it in ordered]
        blocks = [obj for obj in flow if isinstance(obj, TextBlock)]
        tables = [obj for obj in flow if isinstance(obj, TableBlock)]

        return PageContent(
            num_page=num_page,
            is_scanned=False,
            blocks=blocks,
            tables=tables,
            boilerplate=boilerplate,
            flow=flow,
            width=width,
            height=height,
            bbox_warnings=bbox_warnings,
            overlap_pairs=overlap,
        )

    def _extract_scanned_page(self, page: fitz.Page, num_page: int) -> PageContent:
        """Render a scanned page to an image and run RapidOCR."""
        zoom = self.ocr_dpi / 72.0
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        img_np = np.array(img)

        result = self.ocr(img_np)
        ocr_lines = _ocr_result_lines(result)
        if not ocr_lines:
            block = TextBlock(
                text="[UNREADABLE PAGE: OCR returned no text]",
                num_page=num_page,
                confidence=0.0,
                status="unreadable",
            )
            return PageContent(
                num_page=num_page,
                is_scanned=True,
                blocks=[block],
                flow=[block],
                width=page.rect.width,
                height=page.rect.height,
            )

        raw_lines: list[dict[str, Any]] = []
        for pts, text, score in ocr_lines:
            xs = pts[:, 0]
            ys = pts[:, 1]
            raw_lines.append(
                {
                    "x0": float(xs.min()),
                    "y0": float(ys.min()),
                    "x1": float(xs.max()),
                    "y1": float(ys.max()),
                    "text": text.strip(),
                    "score": score,
                }
            )

        for line in raw_lines:
            if line["score"] < OCR_RESCUE_THRESHOLD:
                rescued = _rescue_ocr_line(self.ocr, img, line, raw_lines)
                line["text"] = rescued["text"]
                line["score"] = rescued["score"]

        _deoverlap_ocr_lines(raw_lines, float(pix.width), float(pix.height))

        ocr_items: list[tuple[float, float, float, float, tuple[str, float]]] = []
        for line in raw_lines:
            cleaned = fix_ordinals(repair_ocr_spacing(" ".join(line["text"].split())))
            if not cleaned:
                continue
            ocr_items.append(
                (
                    line["x0"],
                    line["y0"],
                    line["x1"],
                    line["y1"],
                    (cleaned, line["score"]),
                )
            )
        if not ocr_items:
            block = TextBlock(
                text="[UNREADABLE PAGE: OCR returned no clean text]",
                num_page=num_page,
                confidence=0.0,
                status="unreadable",
            )
            return PageContent(
                num_page=num_page,
                is_scanned=True,
                blocks=[block],
                flow=[block],
                width=page.rect.width,
                height=page.rect.height,
            )

        ordered = _sort_two_column_items(ocr_items, float(pix.width))

        blocks: list[TextBlock] = []
        current_lines: list[str] = []
        current_rects: list[list[float]] = []
        current_scores: list[float] = []
        prev_y1: float | None = None
        prev_x0: float | None = None

        def flush_block() -> None:
            if not current_lines:
                return
            avg_conf = round(sum(current_scores) / len(current_scores), 3)
            block_conf = round(min(avg_conf, min(current_scores)), 3)
            blocks.append(
                TextBlock(
                    text=re.sub(r"\s+", " ", " ".join(current_lines)).strip(),
                    num_page=num_page,
                    confidence=block_conf,
                    status=_status_from_confidence(block_conf),
                    method="ocr",
                    bbox=union(px_to_points(r, zoom) for r in current_rects),
                    line_bboxes=[px_to_points(r, zoom) for r in current_rects],
                )
            )
            current_lines.clear()
            current_scores.clear()
            current_rects.clear()

        line_gap_threshold = pix.height * 0.018
        col_jump_threshold = pix.width * 0.25

        for x0, y0, x1, y1, (txt, score) in ordered:
            txt = txt.strip()
            if not txt:
                continue
            if _looks_like_ocr_heading(txt):
                flush_block()
                heading_conf = round(float(score), 3)
                blocks.append(
                    TextBlock(
                        text=txt,
                        num_page=num_page,
                        confidence=heading_conf,
                        status=_status_from_confidence(heading_conf),
                        method="ocr",
                        bbox=px_to_points([x0, y0, x1, y1], zoom),
                        line_bboxes=[px_to_points([x0, y0, x1, y1], zoom)],
                    )
                )
                prev_y1 = y1
                prev_x0 = x0
                continue
            if prev_y1 is not None:
                prev_line = current_lines[-1] if current_lines else ""
                gap_jump = (y0 - prev_y1) > line_gap_threshold or (
                    prev_x0 is not None and abs(x0 - prev_x0) > col_jump_threshold
                )
                if gap_jump or _starts_new_ocr_paragraph(prev_line, txt):
                    flush_block()
            current_lines.append(txt)
            current_scores.append(score)
            current_rects.append([x0, y0, x1, y1])
            prev_y1 = y1
            prev_x0 = x0

        flush_block()

        page_width = page.rect.width
        page_height = page.rect.height
        top_limit = page_height * TOP_MARGIN_RATIO
        bottom_limit = page_height * (1 - BOTTOM_MARGIN_RATIO)
        boilerplate: list[TextBlock] = []
        body_blocks: list[TextBlock] = []
        furniture_candidates: list[tuple[TextBlock, str]] = []
        for block in blocks:
            bbox = block.bbox
            in_bottom = bool(bbox and bbox[1] > bottom_limit)
            in_top = bool(bbox and bbox[3] < top_limit)
            if (
                bbox
                and in_bottom
                and bbox[0] < page_width * 0.25
                and bbox[2] > page_width * 0.5
            ):
                boilerplate.append(block)
                continue
            if bbox and (in_bottom or in_top):
                key = _normalize_boilerplate(block.text)
                if key:
                    furniture_candidates.append((block, key))
            body_blocks.append(block)
        blocks = body_blocks

        page_content = PageContent(
            num_page=num_page,
            is_scanned=True,
            blocks=blocks,
            tables=[],
            boilerplate=boilerplate,
            furniture_candidates=furniture_candidates,
            flow=list(blocks),
            width=page_width,
            height=page_height,
        )
        if self.vlm_tables is not None:
            # Modèle de vision seulement si l'OCR local est douteux (coût maîtrisé).
            paragraphs = [b.text for b in blocks]
            page_width = max((l["x1"] for l in raw_lines), default=0.0)
            page_content.tabular_rows = tabular_row_count(raw_lines, page_width)
            need_tables = page_looks_like_table(paragraphs) or page_content.tabular_rows >= 3
            need_text = page_has_split_words(paragraphs)
            if need_tables or need_text:
                png = page.get_pixmap(dpi=200).tobytes("png")
                apply_vlm_to_page(
                    page_content, png, self.vlm_tables, self.vlm_budget, need_tables, need_text
                )
        return page_content
