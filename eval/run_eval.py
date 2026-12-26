"""Evaluate extracted JSON outputs against lightweight gold fixtures."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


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


def text_metrics(doc: dict[str, Any], gold_text: str | None) -> dict[str, Any]:
    if not gold_text:
        return {"cer": None, "wer": None}
    parts: list[str] = []

    def walk(node: dict[str, Any]) -> None:
        for block in node.get("block", []):
            parts.append(block.get("text", ""))
        for clause in node.get("clauses", []):
            walk(clause)
            for element in clause.get("elements", []):
                walk(element)

    for section in doc.get("sections", []):
        walk(section)

    def clean(value: str) -> str:
        return re.sub(r"\s+", " ", value.lower()).strip()

    hyp = clean(" ".join(parts))
    ref = clean(gold_text)
    cer = levenshtein(hyp, ref) / max(len(ref), 1)
    ref_words = ref.split()
    hyp_words = hyp.split()
    wer = levenshtein(hyp_words, ref_words) / max(len(ref_words), 1)
    return {"cer": round(cer, 4), "wer": round(wer, 4)}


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
        **text_metrics(doc, gold.get("text_sample")),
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
        **text_metrics(doc, gold.get("text_sample")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate extracted JSONs against gold fixtures.")
    parser.add_argument("--output-dir", default="output")
    parser.add_argument("--gold-dir", default="eval/gold")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    gold_dir = Path(args.gold_dir)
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
        results[stem] = metrics
        print(f"\n=== {stem} ===")
        print(json.dumps(metrics, ensure_ascii=False, indent=2))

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

    print(f"\nOverall structural checks: {'PASS' if ok else 'FAIL'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
