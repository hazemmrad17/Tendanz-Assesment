"""Data models for the insurance CG document extraction pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal


BlockStatus = Literal["ok", "low_confidence", "unreadable"]
BlockMethod = Literal["native", "ocr", "vlm"]


@dataclass
class TextBlock:
    """A contiguous piece of extracted text with page origin and reliability info."""

    text: str
    num_page: int
    confidence: float | None = None
    status: BlockStatus = "ok"
    method: BlockMethod = "native"
    # Boîte englobante du bloc, en points PDF (origine haut-gauche).
    bbox: list[float] | None = None
    # Boîtes des lignes du bloc, utilisées par le parser ; jamais écrites dans le JSON.
    line_bboxes: list[list[float]] = field(default_factory=list, repr=False)
    # Position dans l'ordre de lecture du nœud parent.
    order: int = 0
    id: str = ""


@dataclass
class TableBlock:
    """Structured representation of a table extracted from a page."""

    num_page: int
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    caption: str | None = None
    confidence: float = 1.0
    status: BlockStatus = "ok"
    bbox: list[float] | None = None
    extraction_method: str = "native_grid"
    # Part des en-têtes retrouvés à l'intérieur de la boîte du tableau (contrôle de cohérence).
    header_match: float | None = None
    # Position dans l'ordre de lecture du nœud parent.
    order: int = 0
    id: str = ""


@dataclass
class Element:
    """Sub-part of a clause (e.g., 5.1, a), b), etc.)."""

    titre: str
    num_page: int
    bbox: list[float] | None = None
    id: str = ""
    numbering: str | None = None
    parent_id: str = ""
    # Boîte agrégée par page (titre + blocs + tableaux + descendants).
    page_boxes: list[dict[str, Any]] = field(default_factory=list)
    block: list[TextBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)


@dataclass
class Clause:
    """A clause or article within a section."""

    titre: str
    num_page: int
    bbox: list[float] | None = None
    id: str = ""
    numbering: str | None = None
    parent_id: str = ""
    page_boxes: list[dict[str, Any]] = field(default_factory=list)
    block: list[TextBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)
    elements: list[Element] = field(default_factory=list)


@dataclass
class Section:
    """Top-level section of the Conditions Générales."""

    titre: str
    num_page: int
    bbox: list[float] | None = None
    id: str = ""
    numbering: str | None = None
    page_boxes: list[dict[str, Any]] = field(default_factory=list)
    block: list[TextBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)
    clauses: list[Clause] = field(default_factory=list)


@dataclass
class DocumentMetadata:
    """Document-level metadata matching and extending the annex schema."""

    num_police_mere: str | None = None
    reference: str | None = None
    schema_version: str = "1.2"
    lang: str = "fr"
    date_extraction: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    source_file: str = ""
    source_sha256: str = ""
    total_pages: int = 0
    extraction_mode: Literal["native", "scanned", "hybrid"] = "native"
    page_sizes: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ExtractedDocument:
    """Root JSON output for an extracted Conditions Générales PDF."""

    metadata: DocumentMetadata
    sections: list[Section] = field(default_factory=list)
    # En-têtes et pieds de page répétés, conservés à part (hors sections) pour ne rien perdre.
    page_furniture: list[dict[str, Any]] = field(default_factory=list)
    quality_report: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the extracted document to a JSON-compatible dictionary."""
        data = asdict(self)

        def strip_internal(node: Any) -> None:
            if isinstance(node, dict):
                node.pop("line_bboxes", None)
                for value in node.values():
                    strip_internal(value)
            elif isinstance(node, list):
                for value in node:
                    strip_internal(value)

        strip_internal(data)
        return data
