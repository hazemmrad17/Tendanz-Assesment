"""Data models for the insurance CG document extraction pipeline."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal


BlockStatus = Literal["ok", "low_confidence", "unreadable"]


@dataclass
class TextBlock:
    """A contiguous piece of extracted text with page origin and reliability info."""

    text: str
    num_page: int
    confidence: float = 1.0
    status: BlockStatus = "ok"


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


@dataclass
class Element:
    """Sub-part of a clause (e.g., 5.1, a), b), etc.)."""

    titre: str
    num_page: int
    block: list[TextBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)


@dataclass
class Clause:
    """A clause or article within a section."""

    titre: str
    num_page: int
    block: list[TextBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)
    elements: list[Element] = field(default_factory=list)


@dataclass
class Section:
    """Top-level section of the Conditions Générales."""

    titre: str
    num_page: int
    block: list[TextBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)
    clauses: list[Clause] = field(default_factory=list)


@dataclass
class DocumentMetadata:
    """Document-level metadata matching and extending the annex schema."""

    num_police_mere: str | None = None
    reference: str | None = None
    version_doc: str = "1.0"
    lang: str = "fr"
    date_extraction: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    source_file: str = ""
    total_pages: int = 0
    extraction_mode: Literal["native", "scanned", "hybrid"] = "native"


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
        return asdict(self)
