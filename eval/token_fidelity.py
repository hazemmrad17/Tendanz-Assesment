"""Fidélité lexicale par page, sans dépendance à l'ordre de lecture.

Référence : couche texte native du PDF (PyMuPDF, mots).
Hypothèse : mots des blocs et des cellules de tableaux du JSON, rattachés à leur page.
Métriques : précision, rappel et F1 sur les multisets de mots normalisés. Un mot manquant
baisse le rappel, un mot ajouté baisse la précision ; l'ordre n'entre pas en compte.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

import pymupdf

_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
# Pieds de page répétés (numérotation et référence) : retirés par le pipeline, donc exclus de la référence.
_RUNNING_FOOTER_RE = re.compile(
    r"Page\s+\d+\s+sur\s+\d+|R[ée]f[ée]rence\s*:\s*\S+\s*[-–]\s*\w+\s+\d{4}", re.IGNORECASE
)


def normalize_tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text).lower()
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u2013", "-").replace("\u2014", "-")
    text = _PUNCT_RE.sub(" ", text.replace("_", " "))
    return text.split()


def _iter_nodes(node: dict[str, Any]):
    yield node
    for clause in node.get("clauses", []):
        yield from _iter_nodes(clause)
        for element in clause.get("elements", []):
            yield from _iter_nodes(element)


def hypothesis_tokens_by_page(doc: dict[str, Any]) -> dict[int, Counter]:
    by_page: dict[int, Counter] = {}
    for section in doc.get("sections", []):
        for node in _iter_nodes(section):
            if node.get("titre"):
                page = node.get("num_page") or (node.get("block", [{}])[0].get("num_page", 0) if node.get("block") else 0)
                by_page.setdefault(page, Counter()).update(normalize_tokens(node["titre"]))
            for block in node.get("block", []):
                page = block.get("num_page", 0)
                by_page.setdefault(page, Counter()).update(normalize_tokens(block.get("text", "")))
            for table in node.get("tables", []):
                page = table.get("num_page", 0)
                cells = list(table.get("headers", [])) + [c for row in table.get("rows", []) for c in row]
                for cell in cells:
                    by_page.setdefault(page, Counter()).update(normalize_tokens(str(cell)))
    for item in doc.get("page_furniture", []):
        page = item.get("num_page", 0)
        by_page.setdefault(page, Counter()).update(normalize_tokens(item.get("text", "")))
    return by_page


def reference_tokens_by_page(pdf_path: Path) -> dict[int, Counter]:
    out: dict[int, Counter] = {}
    with pymupdf.open(pdf_path) as pdf:
        for index, page in enumerate(pdf, start=1):
            text = page.get_text("text")
            out[index] = Counter(normalize_tokens(text))
    return out


def prf(ref: Counter, hyp: Counter) -> dict[str, float]:
    matched = sum((ref & hyp).values())
    recall = matched / max(sum(ref.values()), 1)
    precision = matched / max(sum(hyp.values()), 1)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}


def evaluate(pdf_path: Path, json_path: Path) -> dict[str, Any]:
    doc = json.loads(json_path.read_text(encoding="utf-8"))
    ref_by_page = reference_tokens_by_page(pdf_path)
    hyp_by_page = hypothesis_tokens_by_page(doc)
    pages = {}
    total_ref, total_hyp = Counter(), Counter()
    for page in sorted(ref_by_page):
        ref = ref_by_page[page]
        hyp = hyp_by_page.get(page, Counter())
        total_ref.update(ref)
        total_hyp.update(hyp)
        pages[page] = prf(ref, hyp)
    return {
        "document": pdf_path.name,
        "overall": prf(total_ref, total_hyp),
        "pages_note": "Par page, un bloc qui chevauche deux pages est compté sur la page de départ : "
        "le score par page est indicatif, le score global fait foi.",
        "pages": pages,
    }


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python eval/token_fidelity.py <document.pdf> <output.json>")
        sys.exit(1)
    result = evaluate(Path(sys.argv[1]), Path(sys.argv[2]))
    print(json.dumps({k: v for k, v in result.items() if k != "pages"}, ensure_ascii=False, indent=2))
    worst = sorted(result["pages"].items(), key=lambda kv: kv[1]["recall"])[:5]
    print("Pages les moins couvertes (rappel) :")
    for page, scores in worst:
        print(f"  page {page}: {scores}")
