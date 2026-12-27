"""Quantitative quality evaluation for extracted Conditions Générales."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from src.models import ExtractedDocument, TableBlock, TextBlock
from src.split_detect import find_split_pairs

SPLIT_WARN_MIN_PAIRS = 10
SPLIT_WARN_MIN_RATE = 0.002


LONG_TOKEN_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{18,}")
CLAUSE_NUM_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\b")
SECTION_NUM_RE = re.compile(r"^(\d{1,2})\s*[-–]")


def _norm_title(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _valid_table(tbl: TableBlock) -> bool:
    if not tbl.headers or not tbl.rows:
        return False
    if not any(h.strip() for h in tbl.headers):
        return False
    if any(len(r) != len(tbl.headers) for r in tbl.rows):
        return False
    cells = [c for r in [tbl.headers, *tbl.rows] for c in r if c]
    if not cells:
        return False
    if max(len(c) for c in cells) > 1200:
        return False
    return True


def evaluate_document(doc: ExtractedDocument) -> dict[str, Any]:
    """Compute quantitative quality and reliability metrics for an ExtractedDocument."""
    all_blocks: list[TextBlock] = []
    all_tables: list[TableBlock] = []
    total_clauses = 0
    total_elements = 0

    section_numbers: list[int] = []
    mismatched_clause_numbers: list[str] = []
    duplicate_section_titles: list[str] = []
    duplicate_section_targets: list[Any] = []
    mismatch_targets: list[Any] = []
    out_of_order_section: Any | None = None

    seen_titles: set[str] = set()
    for sec in doc.sections:
        norm = _norm_title(sec.titre)
        if norm in seen_titles and norm not in {"sommaire", "introduction"}:
            duplicate_section_titles.append(sec.titre)
            duplicate_section_targets.append(sec)
        seen_titles.add(norm)

        sec_num_match = SECTION_NUM_RE.match(sec.titre)
        sec_num = sec_num_match.group(1) if sec_num_match else None
        if sec_num is not None:
            value = int(sec_num)
            if section_numbers and value < section_numbers[-1] and out_of_order_section is None:
                out_of_order_section = sec
            section_numbers.append(value)

        all_blocks.extend(sec.block)
        all_tables.extend(sec.tables)
        for cl in sec.clauses:
            total_clauses += 1
            all_blocks.extend(cl.block)
            all_tables.extend(cl.tables)
            cl_match = CLAUSE_NUM_RE.match(cl.titre.strip())
            if sec_num is not None and cl_match and cl_match.group(1) != sec_num:
                mismatched_clause_numbers.append(f"{cl.titre[:40]} (section {sec_num})")
                mismatch_targets.append(cl)
            for el in cl.elements:
                total_elements += 1
                all_blocks.extend(el.block)
                all_tables.extend(el.tables)

    total_chars = sum(len(b.text) for b in all_blocks)
    pages_with_content = {b.num_page for b in all_blocks if b.text.strip()} | {
        t.num_page for t in all_tables
    }
    total_pages = max(doc.metadata.total_pages, 1)
    text_coverage_ratio = round(len(pages_with_content) / total_pages, 4)

    if all_blocks:
        overall_confidence = round(
            sum(b.confidence for b in all_blocks) / len(all_blocks), 4
        )
    else:
        overall_confidence = 0.0

    confidence_basis = (
        "ocr"
        if any(b.confidence < 1.0 for b in all_blocks)
        else "native_text_layer (deterministic, confidence=1.0)"
    )

    ok_blocks = sum(1 for b in all_blocks if b.status == "ok")
    low_conf_blocks = sum(1 for b in all_blocks if b.status == "low_confidence")
    unreadable_blocks = sum(1 for b in all_blocks if b.status == "unreadable")

    valid_tables = sum(1 for tbl in all_tables if _valid_table(tbl))
    table_integrity = (
        round(valid_tables / len(all_tables), 4) if all_tables else None
    )

    all_text = "\n".join(b.text for b in all_blocks)
    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]+", all_text)
    long_tokens = LONG_TOKEN_RE.findall(all_text)
    long_token_ratio = round(len(long_tokens) / max(len(words), 1), 4)

    warnings: list[dict[str, Any]] = []

    def add_target(warning: dict[str, Any], target: Any | None) -> dict[str, Any]:
        if target is None:
            return warning
        target_id = getattr(target, "id", "") or None
        page = getattr(target, "num_page", None)
        if target_id:
            warning["target_id"] = target_id
        if page:
            warning["num_page"] = page
            warning["page"] = page
        return warning

    if text_coverage_ratio < 1.0:
        missing = sorted(set(range(1, total_pages + 1)) - pages_with_content)
        warnings.append(
            {
                "code": "PAGES_WITHOUT_CONTENT",
                "message": f"Pages without extracted content: {missing}",
                "count": len(missing),
                "pages": missing,
            }
        )
    if low_conf_blocks > 0:
        target = next((b for b in all_blocks if b.status == "low_confidence"), None)
        warnings.append(
            add_target(
                {
                    "code": "LOW_CONFIDENCE_BLOCKS",
                    "message": f"{low_conf_blocks} block(s) flagged as low_confidence (<0.75).",
                    "count": low_conf_blocks,
                },
                target,
            )
        )
    if unreadable_blocks > 0:
        target = next((b for b in all_blocks if b.status == "unreadable"), None)
        warnings.append(
            add_target(
                {
                    "code": "UNREADABLE_BLOCKS",
                    "message": f"{unreadable_blocks} block(s) flagged as unreadable (<0.45).",
                    "count": unreadable_blocks,
                },
                target,
            )
        )
    if duplicate_section_titles:
        unique_titles = sorted(set(duplicate_section_titles))
        warnings.append(
            add_target(
                {
                    "code": "DUPLICATE_SECTION_TITLES",
                    "message": f"Duplicate section titles: {unique_titles[:5]}",
                    "count": len(unique_titles),
                },
                duplicate_section_targets[0],
            )
        )
    if section_numbers:
        expected = list(range(min(section_numbers), max(section_numbers) + 1))
        missing_nums = sorted(set(expected) - set(section_numbers))
        if missing_nums:
            warnings.append(
                {
                    "code": "MISSING_SECTION_NUMBERS",
                    "message": f"Missing numbered section(s): {missing_nums}",
                    "count": len(missing_nums),
                }
            )
        if section_numbers != sorted(section_numbers):
            warnings.append(
                add_target(
                    {
                        "code": "SECTION_ORDER",
                        "message": "Numbered sections are not in ascending order.",
                        "count": 1,
                    },
                    out_of_order_section,
                )
            )
    if mismatched_clause_numbers:
        warnings.append(
            add_target(
                {
                    "code": "CLAUSE_NUMBER_MISMATCH",
                    "message": (
                        "Clause numbering does not match parent section: "
                        f"{mismatched_clause_numbers[:5]}"
                    ),
                    "count": len(mismatched_clause_numbers),
                },
                mismatch_targets[0],
            )
        )
    if long_token_ratio > 0.005 or len(long_tokens) >= 20:
        target = next((b for b in all_blocks if LONG_TOKEN_RE.search(b.text)), None)
        warnings.append(
            add_target(
                {
                    "code": "LONG_TOKENS",
                    "message": (
                        f"OCR spacing risk: {len(long_tokens)} glued/long token(s) "
                        f"({long_token_ratio * 100:.1f}% of words)."
                    ),
                    "count": len(long_tokens),
                },
                target,
            )
        )
    split_report = find_split_pairs(all_text)
    if len(split_report.pairs) >= SPLIT_WARN_MIN_PAIRS and split_report.rate >= SPLIT_WARN_MIN_RATE:
        examples = ", ".join(f"'{a} {b}'" for a, b in split_report.pairs[:5])
        target = None
        for a, b in split_report.pairs:
            pattern = re.compile(
                rf"(?<!\w){re.escape(a)}\s+{re.escape(b)}(?!\w)", re.IGNORECASE
            )
            target = next((blk for blk in all_blocks if pattern.search(blk.text)), None)
            if target is not None:
                break
        warnings.append(
            add_target(
                {
                    "code": "SPLIT_WORDS",
                    "message": (
                        f"OCR split-word risk: {len(split_report.pairs)} suspicious fragment pair(s) "
                        f"({split_report.rate * 100:.2f}% of words). Examples: {examples}."
                    ),
                    "count": len(split_report.pairs),
                },
                target,
            )
        )
    if all_tables and table_integrity is not None and table_integrity < 1.0:
        bad_tables = len(all_tables) - valid_tables
        target = next((tbl for tbl in all_tables if not _valid_table(tbl)), None)
        warnings.append(
            add_target(
                {
                    "code": "TABLE_INTEGRITY",
                    "message": f"{bad_tables} table(s) failed structural validation.",
                    "count": bad_tables,
                },
                target,
            )
        )

    return {
        "overall_confidence": overall_confidence,
        "confidence_basis": confidence_basis,
        "text_coverage_ratio": text_coverage_ratio,
        "total_characters": total_chars,
        "structure": {
            "sections": len(doc.sections),
            "clauses": total_clauses,
            "elements": total_elements,
            "tables": len(all_tables),
        },
        "table_integrity_score": table_integrity,
        "reliability": {
            "ok_blocks": ok_blocks,
            "low_confidence_blocks": low_conf_blocks,
            "unreadable_blocks": unreadable_blocks,
        },
        "suspicious_long_tokens": len(long_tokens),
        "warnings": warnings,
    }
