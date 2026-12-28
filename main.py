"""CLI entry point for Tendanz Conditions Générales document extraction."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.vlm_policy import VlmBudget
from src.vlm_tables import OpenRouterTableExtractor
from src.extractor import HybridPDFExtractor
from src.pipeline import extract_document


def process_pdf(pdf_path: Path, output_dir: Path, extractor: HybridPDFExtractor) -> Path:
    """Extract, parse, evaluate, and save JSON for a single PDF."""
    doc, _pages, mode = extract_document(pdf_path, extractor)

    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"{pdf_path.stem}.json"
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(doc.to_dict(), f, ensure_ascii=False, indent=2)

    qr = doc.quality_report
    print(f"\n=== {pdf_path.name} ({mode}) ===")
    print(f"Output:          {out_path}")
    print(f"Pages:           {doc.metadata.total_pages}")
    print(f"Confidence:      {qr['overall_confidence']}")
    print(f"Coverage:        {qr['text_coverage_ratio']}")
    print(f"Structure:       {qr['structure']}")
    print(f"Table integrity: {qr['table_integrity_score']}")
    print(f"Reliability:     {qr['reliability']}")
    if qr["warnings"]:
        print(f"Warnings:        {qr['warnings']}")

    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract structured JSON from insurance Conditions Générales PDFs."
    )
    parser.add_argument(
        "pdfs",
        nargs="*",
        help="Path(s) to PDF files. If omitted, processes CG2SR.pdf and CG3auto.pdf.",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        default="output",
        help="Directory for extracted JSON files (default: output).",
    )
    parser.add_argument(
        "--vlm-max-calls",
        type=int,
        default=8,
        help="Budget maximal d'appels au modèle de vision par document (défaut : 8).",
    )
    parser.add_argument(
        "--vlm-tables",
        action="store_true",
        help="Extraire les tableaux des pages scannées avec OpenRouter (OPENROUTER_API_KEY requis).",
    )
    args = parser.parse_args()

    pdf_paths = (
        [Path(p) for p in args.pdfs]
        if args.pdfs
        else [Path("CG2SR.pdf"), Path("CG3auto.pdf")]
    )

    vlm = None
    budget = None
    if args.vlm_tables:
        try:
            vlm = OpenRouterTableExtractor()
        except RuntimeError as exc:
            print(f"[ERROR] {exc}")
            raise SystemExit(2)
        budget = VlmBudget(max_calls=args.vlm_max_calls)
    extractor = HybridPDFExtractor(vlm_tables=vlm, vlm_budget=budget)
    output_dir = Path(args.output_dir)

    for pdf_path in pdf_paths:
        if not pdf_path.exists():
            print(f"[ERROR] File not found: {pdf_path}")
            continue
        process_pdf(pdf_path, output_dir, extractor)


if __name__ == "__main__":
    main()
