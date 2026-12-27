"""Shared extraction pipeline used by the CLI and the local viewer server."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.evaluator import evaluate_document
from src.extractor import HybridPDFExtractor, PageContent, ProgressCallback
from src.geometry import iou
from src.models import ExtractedDocument
from src.parser import parse_document


def _iter_doc_leaves(doc: ExtractedDocument):
    def walk(node):
        yield from node.block
        yield from node.tables
        for child in getattr(node, "clauses", []):
            yield from walk(child)
        for child in getattr(node, "elements", []):
            yield from walk(child)

    for section in doc.sections:
        yield from walk(section)


def _overlap_target(doc: ExtractedDocument):
    by_page: dict[int, list[Any]] = {}
    for leaf in _iter_doc_leaves(doc):
        if isinstance(leaf.bbox, list) and len(leaf.bbox) == 4:
            by_page.setdefault(leaf.num_page, []).append(leaf)
    best_target = None
    best_iou = 0.0
    for leaves in by_page.values():
        for i, first in enumerate(leaves):
            for second in leaves[i + 1 :]:
                value = iou(first.bbox, second.bbox)
                if value > best_iou:
                    best_iou = value
                    best_target = first
    return best_target if best_iou > 0.1 else None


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


def build_document(
    pages: list[PageContent],
    pdf_path: str,
    mode: str,
    extractor: HybridPDFExtractor | None = None,
    progress: ProgressCallback | None = None,
) -> ExtractedDocument:
    """Parse, evaluate, and merge geometry/VLM warnings into a document."""
    total = max(len(pages), 1)
    _emit_progress(
        progress, "parse", total, total, "Structuration du document..."
    )
    doc = parse_document(pages, pdf_path, mode)
    _emit_progress(
        progress, "evaluate", total, total, "Évaluation de la qualité..."
    )
    doc.quality_report = evaluate_document(doc)
    warnings: list[dict[str, Any]] = []
    for warning in doc.quality_report.get("warnings", []):
        if isinstance(warning, dict):
            warnings.append(warning)
        else:
            warnings.append(
                {"code": "QUALITY_WARNING", "message": str(warning), "count": 1}
            )

    for page in pages:
        for error in page.extraction_errors:
            if isinstance(error, dict):
                warnings.append(error)
            else:
                warnings.append(
                    {
                        "code": "EXTRACTION_ERROR",
                        "message": str(error),
                        "count": 1,
                        "num_page": page.num_page,
                    }
                )
        for warning in page.bbox_warnings:
            if isinstance(warning, dict):
                warnings.append(warning)
            else:
                warnings.append(
                    {
                        "code": "GEOMETRY_WARNING",
                        "message": str(warning),
                        "count": 1,
                        "num_page": page.num_page,
                    }
                )

    overlap_pages = sorted(page.num_page for page in pages if page.overlap_pairs)
    overlap_total = sum(page.overlap_pairs for page in pages)
    if overlap_total:
        target = _overlap_target(doc)
        warning: dict[str, Any] = {
            "code": "BLOCK_OVERLAP",
            "count": overlap_total,
            "num_page": overlap_pages[0],
            "pages": overlap_pages,
            "message": (
                f"{overlap_total} paire(s) de blocs natifs se chevauchent "
                "(boîtes conservées, aucune suppression)."
            ),
        }
        if target is not None:
            warning["target_id"] = target.id or None
            warning["num_page"] = target.num_page
            warning["page"] = target.num_page
        warnings.append(warning)
    doc.quality_report["warnings"] = warnings

    vlm_notes = [f"page {page.num_page}: {note}" for page in pages for note in page.vlm_notes]
    budget_summary = (
        extractor.vlm_budget.summary()
        if extractor is not None and extractor.vlm_tables is not None
        else None
    )
    if vlm_notes or budget_summary is not None:
        doc.quality_report["vlm"] = {"usage": budget_summary, "notes": vlm_notes}

    return doc


def extract_document(
    pdf_path: str | Path,
    extractor: HybridPDFExtractor | None = None,
    progress: ProgressCallback | None = None,
) -> tuple[ExtractedDocument, list[PageContent], str]:
    """Extract a PDF end-to-end and return (document, pages, extraction_mode)."""
    extractor = extractor or HybridPDFExtractor()
    pages, mode = extractor.extract(str(pdf_path), progress=progress)
    doc = build_document(pages, str(pdf_path), mode, extractor, progress=progress)
    return doc, pages, mode
