"""Mesure de l'extraction de tableaux sur pages scannées, contre les tableaux natifs.

1. Rend les pages à tableaux de CG3auto en PDF image seule (simulation de scan).
2. Lance l'extraction scannée avec le modèle de vision (ou en --dry-run : compte seulement
   les pages qui déclencheraient un appel, sans appel réseau).
3. Compare les tableaux obtenus aux tableaux natifs de output/CG3auto.json.

Usage :
  python tools/vlm_table_eval.py --dry-run
  python tools/vlm_table_eval.py                # nécessite OPENROUTER_API_KEY
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.extractor import HybridPDFExtractor  # noqa: E402
from src.vlm_policy import VlmBudget  # noqa: E402

TABLE_PAGES = [4, 11, 14, 15, 19, 21]
WORK = ROOT / "tmp_eval"


class CountingReader:
    """Remplace le modèle en dry-run : ne fait aucun appel, compte seulement."""

    def __init__(self) -> None:
        self.pages: list[int] = []

    def extract_page(self, png_bytes: bytes, num_page: int):
        from src.vlm_tables import VlmResult

        self.pages.append(num_page)
        return VlmResult()


def render_image_only_pdf(src: Path, dst: Path, pages: list[int]) -> None:
    source = pymupdf.open(src)
    out = pymupdf.open()
    for number in pages:
        page = source[number - 1]
        pix = page.get_pixmap(dpi=150)
        new_page = out.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, pixmap=pix)
    out.save(dst)


def native_tables_by_page(native: dict) -> dict[int, list[dict]]:
    found: dict[int, list[dict]] = {}

    def walk(node):
        for table in node.get("tables", []):
            found.setdefault(table["num_page"], []).append(table)
        for clause in node.get("clauses", []):
            walk(clause)
            for element in clause.get("elements", []):
                walk(element)

    for section in native["sections"]:
        walk(section)
    return found


def compare(expected: list[dict], actual: list[dict]) -> dict:
    cells_total = cells_ok = 0
    headers_ok = 0
    for exp, act in zip(expected, actual):
        if [h.strip().lower() for h in exp["headers"]] == [h.strip().lower() for h in act["headers"]]:
            headers_ok += 1
        exp_cells = [c for row in exp["rows"] for c in row]
        act_cells = [c for row in act["rows"] for c in row]
        for i, cell in enumerate(exp_cells):
            cells_total += 1
            if i < len(act_cells) and act_cells[i].strip().lower() == cell.strip().lower():
                cells_ok += 1
    return {
        "expected_tables": len(expected),
        "found_tables": len(actual),
        "header_match": f"{headers_ok}/{len(expected)}",
        "cell_exact_match": round(cells_ok / cells_total, 4) if cells_total else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Compter les appels prévus sans appeler le modèle.")
    parser.add_argument("--max-calls", type=int, default=8)
    args = parser.parse_args()

    src = ROOT / "CG3auto.pdf"
    native_path = ROOT / "output" / "CG3auto.json"
    if not src.exists() or not native_path.exists():
        print("CG3auto.pdf and output/CG3auto.json are required.")
        sys.exit(1)
    WORK.mkdir(exist_ok=True)
    scanned = WORK / "CG3auto_tables_scanned.pdf"
    render_image_only_pdf(src, scanned, TABLE_PAGES)

    if args.dry_run:
        reader = CountingReader()
        budget = VlmBudget(max_calls=args.max_calls)
        pages, mode = HybridPDFExtractor(vlm_tables=reader, vlm_budget=budget).extract(str(scanned))
        print(f"mode={mode}; pages that would call the model: {reader.pages}")
        print(f"pages with at least one local trigger (table-like or split words): {len(reader.pages)} / {len(TABLE_PAGES)}")
        return

    from src.vlm_tables import OpenRouterTableExtractor

    try:
        reader = OpenRouterTableExtractor()
    except RuntimeError as exc:
        print(f"[ERROR] {exc}")
        sys.exit(2)
    budget = VlmBudget(max_calls=args.max_calls)
    pages, mode = HybridPDFExtractor(vlm_tables=reader, vlm_budget=budget).extract(str(scanned))
    from src.parser import parse_document

    doc = parse_document(pages, str(scanned), mode).to_dict()
    native = json.loads(native_path.read_text(encoding="utf-8"))
    expected_by_page = native_tables_by_page(native)
    actual_by_page: dict[int, list[dict]] = {}

    def collect(node):
        for table in node.get("tables", []):
            actual_by_page.setdefault(table["num_page"], []).append(table)
        for clause in node.get("clauses", []):
            collect(clause)
            for element in clause.get("elements", []):
                collect(element)

    for section in doc["sections"]:
        collect(section)

    report = {}
    total_exp = total_found = 0
    for page in TABLE_PAGES:
        exp = expected_by_page.get(page, [])
        act = actual_by_page.get(page, [])
        total_exp += len(exp)
        total_found += len(act)
        report[page] = compare(exp, act) if exp else {"expected_tables": 0, "found_tables": len(act)}
    print(json.dumps({"per_page": report, "budget": budget.summary()}, ensure_ascii=False, indent=2))
    print(f"Totals: expected={total_exp} found={total_found}")


if __name__ == "__main__":
    main()
