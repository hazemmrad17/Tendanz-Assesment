"""Evaluate extracted JSON outputs against lightweight gold fixtures."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

import jsonschema

GOLD_DIR = Path(__file__).resolve().parent / "gold"
ROOT_DIR = Path(__file__).resolve().parents[1]
TOKEN_F1_GATE = 0.98


def norm_title(text: str) -> str:
    import unicodedata
    decomposed = unicodedata.normalize("NFKD", text.lower())
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", stripped)


def roman_from_section(title: str) -> str | None:
    match = re.match(r"^Titre\s+([IVX]+)\b", title, re.IGNORECASE)
    return match.group(1).upper() if match else None


def iter_clauses(doc: dict[str, Any]):
    for section in doc.get("sections", []):
        for clause in section.get("clauses", []):
            yield section, clause


def iter_tables(doc: dict[str, Any]):
    for section in doc.get("sections", []):
        yield from section.get("tables", [])
        for clause in section.get("clauses", []):
            yield from clause.get("tables", [])
            for element in clause.get("elements", []):
                yield from element.get("tables", [])


def iter_blocks(doc: dict[str, Any]):
    for section in doc.get("sections", []):
        yield from section.get("block", [])
        for clause in section.get("clauses", []):
            yield from clause.get("block", [])
            for element in clause.get("elements", []):
                yield from element.get("block", [])


def document_diagnostics(doc: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """Mesures complémentaires de qualité, de traçabilité et de cohérence."""
    blocks = list(iter_blocks(doc))
    tables = list(iter_tables(doc))
    total_pages = int(doc.get("metadata", {}).get("total_pages", 0) or 0)
    page_valid = sum(
        1 for item in [*blocks, *tables]
        if isinstance(item.get("num_page"), int) and 1 <= item["num_page"] <= total_pages
    )
    total_items = len(blocks) + len(tables)
    bbox_blocks = sum(1 for block in blocks if isinstance(block.get("bbox"), list) and len(block["bbox"]) == 4)
    bbox_tables = sum(1 for table in tables if isinstance(table.get("bbox"), list) and len(table["bbox"]) == 4)
    cells = [cell for table in tables for row in table.get("rows", []) for cell in row]
    headers = [header for table in tables for header in table.get("headers", [])]
    warnings = list(doc.get("quality_report", {}).get("warnings", []))

    def valid_table_shape(table: dict[str, Any]) -> bool:
        header = table.get("headers") or []
        rows = table.get("rows") or []
        return bool(header) and bool(rows) and all(len(row) == len(header) for row in rows)

    def has_id(value: Any) -> bool:
        return isinstance(value, str) and bool(value)

    ids: set[str] = set()

    def collect_ids(node: dict[str, Any]) -> None:
        if has_id(node.get("id")):
            ids.add(node["id"])
        for item in [*node.get("block", []), *node.get("tables", [])]:
            if has_id(item.get("id")):
                ids.add(item["id"])
        for child in [*node.get("clauses", []), *node.get("elements", [])]:
            collect_ids(child)

    for section in doc.get("sections", []):
        collect_ids(section)
    resolved_warnings = sum(1 for warning in warnings if warning.get("target_id") in ids)
    schema_errors = list(jsonschema.Draft202012Validator(schema).iter_errors(doc))

    return {
        "schema_valid": not schema_errors,
        "page_reference_valid": {
            "items": f"{page_valid}/{total_items}",
            "rate": round(page_valid / total_items, 4) if total_items else None,
            "total_pages": total_pages,
        },
        "bbox_coverage": {
            "blocks": f"{bbox_blocks}/{len(blocks)}",
            "tables": f"{bbox_tables}/{len(tables)}",
            "rate": round((bbox_blocks + bbox_tables) / total_items, 4) if total_items else None,
        },
        "table_quality": {
            "tables": len(tables),
            "valid_shape": sum(1 for table in tables if valid_table_shape(table)),
            "cell_fill_rate": round(sum(bool(str(cell).strip()) for cell in cells) / len(cells), 4) if cells else None,
            "header_fill_rate": round(sum(bool(str(header).strip()) for header in headers) / len(headers), 4) if headers else None,
            "avg_rows": round(sum(len(table.get("rows", [])) for table in tables) / len(tables), 2) if tables else None,
            "avg_cols": round(sum(len(table.get("headers", [])) for table in tables) / len(tables), 2) if tables else None,
        },
        "warnings": {
            "total": len(warnings),
            "target_id_resolved": f"{resolved_warnings}/{len(warnings)}",
            "resolution_rate": round(resolved_warnings / len(warnings), 4) if warnings else None,
            "codes": sorted({warning.get("code", "") for warning in warnings if warning.get("code")}),
        },
        "page_furniture_items": len(doc.get("page_furniture", [])),
        "quality_report": {
            "overall_confidence": doc.get("quality_report", {}).get("overall_confidence"),
            "text_coverage_ratio": doc.get("quality_report", {}).get("text_coverage_ratio"),
            "table_integrity_score": doc.get("quality_report", {}).get("table_integrity_score"),
            "reliability": doc.get("quality_report", {}).get("reliability"),
        },
    }


def clause_key(title: str) -> str | None:
    match = re.match(r"^(\d{1,2})\.(\d{1,2})(?![0-9])", title.strip())
    if match:
        return f"{match.group(1)}.{match.group(2)}"
    return None


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def normalize_text(value: str) -> str:
    """Normalisation commune référence/hypothèse : accents conservés, ponctuation typographique
    unifiée, pointillés de sommaire et espaces ignorés. Tout autre écart compte comme erreur."""
    value = unicodedata.normalize("NFC", value)
    value = value.replace("\u2019", "'").replace("\u2018", "'")
    value = value.replace("\u2013", "-").replace("\u2014", "-")
    value = re.sub(r"\.{2,}|\u2026", " ", value)
    return re.sub(r"\s+", " ", value.lower()).strip()


def section_text(doc: dict[str, Any], title: str) -> str | None:
    target = norm_title(title)
    for section in doc.get("sections", []):
        if norm_title(section.get("titre", "")) != target:
            continue
        parts: list[str] = []

        def walk(node: dict[str, Any]) -> None:
            parts.extend(block.get("text", "") for block in node.get("block", []))
            for clause in node.get("clauses", []):
                walk(clause)
                for element in clause.get("elements", []):
                    walk(element)

        walk(section)
        return "\n".join(parts)
    return None


def text_fidelity(doc: dict[str, Any], gold: dict[str, Any], base: Path) -> dict[str, Any]:
    """CER/WER par section, contre des transcriptions de référence versionnées dans eval/gold/text/."""
    results = []
    for sample in gold.get("text_samples", []):
        hyp_raw = section_text(doc, sample["section_title"])
        ref_raw = (base / sample["reference_file"]).read_text(encoding="utf-8")
        if hyp_raw is None:
            results.append({"section": sample["section_title"], "error": "section_not_found"})
            continue
        hyp, ref = normalize_text(hyp_raw), normalize_text(ref_raw)
        cer = levenshtein(hyp, ref) / max(len(ref), 1)
        hyp_words, ref_words = hyp.split(), ref.split()
        wer = levenshtein(hyp_words, ref_words) / max(len(ref_words), 1)
        results.append({
            "section": sample["section_title"],
            "reference": sample["reference_file"],
            "cer": round(cer, 4),
            "wer": round(wer, 4),
            "reference_chars": len(ref),
        })
    scored = [r["cer"] for r in results if "cer" in r]
    scored_words = [r["wer"] for r in results if "wer" in r]
    return {
        "text_fidelity": results,
        "mean_cer": round(sum(scored) / len(scored), 4) if scored else None,
        "mean_wer": round(sum(scored_words) / len(scored_words), 4) if scored_words else None,
    }


def evaluate_cg3auto(doc: dict[str, Any], gold: dict[str, Any]) -> dict[str, Any]:
    sections = doc.get("sections", [])
    out_titles = [norm_title(s.get("titre", "")) for s in sections]
    section_hits = []
    for expected in gold["section_titles"]:
        key = norm_title(expected)
        section_hits.append(
            any(key == title or key.startswith(title) or title.startswith(key) for title in out_titles)
        )

    articles: dict[int, str | None] = {}
    for section, clause in iter_clauses(doc):
        match = re.match(r"^Article\s+(\d+)", clause.get("titre", "").strip(), re.IGNORECASE)
        if match:
            articles[int(match.group(1))] = roman_from_section(section.get("titre", ""))

    gold_parents = {int(k): v for k, v in gold["article_parent"].items()}
    correct = sum(1 for num, roman in gold_parents.items() if articles.get(num) == roman)
    parent_accuracy = round(correct / max(len(gold_parents), 1), 4)

    tables = list(iter_tables(doc))
    table_pages = sorted(t.get("num_page", 0) for t in tables)
    counts = {
        "sections": len(sections),
        "clauses": sum(len(s.get("clauses", [])) for s in sections),
        "elements": sum(
            len(c.get("elements", []))
            for _, c in iter_clauses(doc)
        ),
        "tables": len(tables),
    }
    counts_ok = all(counts[k] == v for k, v in gold["counts"].items())
    table_pages_ok = table_pages == sorted(gold["table_pages"])

    return {
        "section_recall": round(sum(section_hits) / len(section_hits), 4),
        "article_parent_accuracy": parent_accuracy,
        "article_parent_matches": f"{correct}/{len(gold_parents)}",
        "counts": counts,
        "counts_match_gold": counts_ok,
        "table_pages": table_pages,
        "table_pages_match_gold": table_pages_ok,
        **text_fidelity(doc, gold, GOLD_DIR.parent),
    }


def evaluate_cg2sr(doc: dict[str, Any], gold: dict[str, Any]) -> dict[str, Any]:
    sections = doc.get("sections", [])
    numbers: set[int] = set()
    for section in sections:
        match = re.match(r"^(\d{1,2})\s*[-–]", section.get("titre", "").strip())
        if match:
            numbers.add(int(match.group(1)))

    expected_numbers = set(gold["section_numbers"])
    missing_numbers = sorted(expected_numbers - numbers)
    section_recall = round((len(expected_numbers) - len(missing_numbers)) / len(expected_numbers), 4)

    has_preambule = any(
        norm_title(s.get("titre", "")) == "preambule" for s in sections
    )
    keyword_hits = {}
    for num_str, keyword in gold["expected_section_keywords"].items():
        num = int(num_str)
        target = norm_title(keyword)
        keyword_hits[num_str] = any(
            re.match(rf"^{num}\s*[-–]", s.get("titre", "").strip())
            and target in norm_title(s.get("titre", ""))
            for s in sections
        )

    out_keys = {
        key
        for _, clause in iter_clauses(doc)
        if (key := clause_key(clause.get("titre", "")))
    }
    expected_keys = set(gold["expected_clause_keys"])
    hits = expected_keys & out_keys
    clause_recall = round(len(hits) / len(expected_keys), 4)
    clause_precision = round(len(hits) / max(len(out_keys), 1), 4)
    missing_keys = sorted(expected_keys - out_keys)

    total_clauses = sum(len(s.get("clauses", [])) for s in sections)
    counts = {
        "sections": len(sections),
        "clauses": total_clauses,
        "elements": sum(len(c.get("elements", [])) for _, c in iter_clauses(doc)),
        "tables": len(list(iter_tables(doc))),
    }
    counts_ok = (
        counts["sections"] == gold["counts"]["sections"]
        and gold["counts"]["clauses_min"] <= counts["clauses"] <= gold["counts"]["clauses_max"]
        and counts["tables"] == gold["counts"]["tables"]
    )

    return {
        "section_recall": section_recall,
        "missing_section_numbers": missing_numbers,
        "has_preambule": has_preambule,
        "section_keyword_accuracy": round(
            sum(keyword_hits.values()) / len(keyword_hits), 4
        ),
        "clause_recall": clause_recall,
        "clause_precision": clause_precision,
        "missing_clause_keys": missing_keys,
        "counts": counts,
        "counts_match_gold": counts_ok,
        **text_fidelity(doc, gold, GOLD_DIR.parent),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate extracted JSONs against gold fixtures.")
    parser.add_argument("--output-dir", default="output")
    parser.add_argument("--gold-dir", default="eval/gold")
    parser.add_argument("--pdf-dir", default=".")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    gold_dir = Path(args.gold_dir)
    schema = json.loads((ROOT_DIR / "schema" / "document.schema.json").read_text(encoding="utf-8"))
    results: dict[str, Any] = {}
    ok = True

    for stem, evaluator in (("CG3auto", evaluate_cg3auto), ("CG2SR", evaluate_cg2sr)):
        out_path = output_dir / f"{stem}.json"
        gold_path = gold_dir / f"{stem}.json"
        if not out_path.exists() or not gold_path.exists():
            print(f"[WARN] Missing file for {stem}: {out_path} or {gold_path}")
            ok = False
            continue
        with out_path.open(encoding="utf-8") as f:
            doc = json.load(f)
        with gold_path.open(encoding="utf-8") as f:
            gold = json.load(f)
        metrics = evaluator(doc, gold)
        diagnostics = document_diagnostics(doc, schema)
        metrics["diagnostics"] = diagnostics
        results[stem] = metrics
        print(f"\n=== {stem} ===")
        print(json.dumps(metrics, ensure_ascii=False, indent=2))

        if not diagnostics["schema_valid"]:
            ok = False

        if stem == "CG3auto":
            if not (
                metrics["section_recall"] == 1.0
                and metrics["article_parent_accuracy"] == 1.0
                and metrics["counts_match_gold"]
                and metrics["table_pages_match_gold"]
            ):
                ok = False
        else:
            if not (
                metrics["section_recall"] == 1.0
                and metrics["has_preambule"]
                and metrics["clause_recall"] == 1.0
            ):
                ok = False

    # Fidélité lexicale (ordre ignoré) : référence = couche texte du PDF, si elle existe.
    pdf_dir = Path(args.pdf_dir)
    for stem in ("CG3auto", "CG2SR"):
        pdf_path = pdf_dir / f"{stem}.pdf"
        out_path = output_dir / f"{stem}.json"
        if not pdf_path.exists() or not out_path.exists():
            print(f"\n[SKIP] Token fidelity for {stem}: PDF or output absent.")
            continue
        from token_fidelity import evaluate as token_evaluate

        result = token_evaluate(pdf_path, out_path)
        overall = result["overall"]
        if overall["recall"] == 0.0 and overall["precision"] == 0.0:
            print(f"\n[SKIP] Token fidelity for {stem}: no text layer in the PDF (scanned).")
            continue
        results.setdefault(stem, {})["token_fidelity"] = overall
        print(f"\n=== {stem} token fidelity (order-insensitive) ===")
        print(json.dumps(overall, ensure_ascii=False, indent=2))
        if stem == "CG3auto" and overall["f1"] < TOKEN_F1_GATE:
            ok = False

    print(f"\nOverall structural checks: {'PASS' if ok else 'FAIL'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
