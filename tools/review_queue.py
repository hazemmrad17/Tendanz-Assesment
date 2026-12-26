"""Liste les éléments à revoir (ou à reprendre avec un modèle de vision) après une extraction.

Usage : python tools/review_queue.py output/<document>.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def iter_blocks(node: dict[str, Any], path: str):
    for i, block in enumerate(node.get("block", [])):
        yield f"{path} > block[{i}]", block
    for ci, clause in enumerate(node.get("clauses", [])):
        cpath = f"{path} > clause[{ci}] {clause.get('titre', '')[:40]!r}"
        yield from iter_blocks(clause, cpath)
        for ei, element in enumerate(clause.get("elements", [])):
            yield from iter_blocks(element, f"{cpath} > element[{ei}] {element.get('titre', '')[:30]!r}")


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    doc = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    meta = doc.get("metadata", {})
    report = doc.get("quality_report", {})
    print(f"Document : {meta.get('source_file')} ({meta.get('extraction_mode')}, {meta.get('total_pages')} pages)")
    print(f"Confiance globale : {report.get('overall_confidence')}")
    print(f"Structure : {report.get('structure')}")
    print()

    flagged = []
    for section in doc.get("sections", []):
        for path, block in iter_blocks(section, f"section {section.get('titre', '')[:40]!r}"):
            if block.get("status") in {"low_confidence", "unreadable"}:
                flagged.append((block.get("status"), block.get("num_page"), block.get("confidence"), path, block.get("text", "")[:120]))

    print(f"Blocs à revoir : {len(flagged)}")
    for status, page, conf, path, snippet in sorted(flagged, key=lambda x: (x[1] or 0)):
        print(f"  [{status}] page {page} conf={conf} {path}\n      {snippet!r}")

    tables_by_page: dict[int, int] = {}
    def gather(node):
        for t in node.get("tables", []):
            tables_by_page[t.get("num_page", 0)] = tables_by_page.get(t.get("num_page", 0), 0) + 1
        for c in node.get("clauses", []):
            gather(c)
            for e in c.get("elements", []):
                gather(e)
    for s in doc.get("sections", []):
        gather(s)

    if meta.get("extraction_mode") == "scanned" and not tables_by_page:
        print("\nAucun tableau extrait sur un document scanné : vérifier visuellement les pages à tableaux.")
    warnings = report.get("warnings", [])
    if warnings:
        print("\nAvertissements :")
        for w in warnings:
            print(f"  - {w}")


if __name__ == "__main__":
    main()
