"""Application de la relecture par modèle de vision à une page scannée.

Garde-fous (le modèle peut halluciner) :
- un texte relu n'est accepté que s'il ressemble à l'OCR (similarité globale >= 85) ;
- un paragraphe OCR n'est remplacé que par un paragraphe proche (>= 70) qui contient moins de mots découpés ;
- un bloc OCR n'est supprimé que si ses mots figurent presque tous dans un tableau relu (>= 80 %).
Toutes ces décisions sont comptées dans les notes de page.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from rapidfuzz import fuzz

from src.split_detect import find_split_pairs
from src.vlm_policy import VlmBudget, png_key

GLOBAL_SIMILARITY_MIN = 85
PARAGRAPH_SIMILARITY_MIN = 70
DUPLICATE_TOKEN_SHARE = 0.8
_WORD_RE = re.compile(r"[\wÀ-ÖØ-öø-ÿ']+")


def _norm(text: str) -> str:
    return " ".join(_WORD_RE.findall(text.lower().replace("’", "'")))


def _table_tokens(tables: list[Any]) -> Counter:
    counter: Counter = Counter()
    for table in tables:
        cells = list(table.headers) + [cell for row in table.rows for cell in row]
        for cell in cells:
            counter.update(_norm(str(cell)).split())
    return counter


def _remove_duplicates_of_tables(page: Any, tables: list[Any]) -> int:
    table_tokens = set(_table_tokens(tables))
    removed = 0
    kept = []
    for block in page.blocks:
        words = _norm(block.text).split()
        if words and sum(w in table_tokens for w in words) / len(words) >= DUPLICATE_TOKEN_SHARE:
            removed += 1
            continue
        kept.append(block)
    if removed:
        dropped = {id(b) for b in page.blocks} - {id(b) for b in kept}
        page.blocks = kept
        page.flow = [item for item in page.flow if id(item) not in dropped]
    return removed


def _replace_paragraphs(page: Any, paragraphs: list[str]) -> tuple[int, str]:
    ocr_text = " ".join(b.text for b in page.blocks)
    global_score = fuzz.ratio(_norm(ocr_text), _norm(" ".join(paragraphs)))
    if global_score < GLOBAL_SIMILARITY_MIN:
        return 0, f"VLM text rejected (global similarity {global_score:.0f} < {GLOBAL_SIMILARITY_MIN})"
    replaced = 0
    for block in page.blocks:
        best, best_score = None, 0.0
        for para in paragraphs:
            score = fuzz.ratio(_norm(block.text), _norm(para))
            if score > best_score:
                best, best_score = para, score
        if best is None or best_score < PARAGRAPH_SIMILARITY_MIN or best == block.text:
            continue
        old_splits = len(find_split_pairs(block.text).pairs)
        new_splits = len(find_split_pairs(best).pairs)
        if new_splits < old_splits:
            block.text = best
            replaced += 1
    return replaced, f"global similarity {global_score:.0f}"


def apply_vlm_to_page(
    page: Any,
    png_bytes: bytes,
    reader: Any,
    budget: VlmBudget,
    need_tables: bool,
    need_text: bool,
) -> None:
    """Appelle le modèle au plus une fois pour la page (résultat mis en cache) et applique les résultats."""
    key = png_key(png_bytes)
    if key in budget.cache:
        result = budget.cache[key]
    else:
        if not budget.allow():
            page.extraction_errors.append(
                f"page {page.num_page}: VLM needed but not called (budget of {budget.max_calls} reached)"
            )
            return
        result = reader.extract_page(png_bytes, page.num_page)
        budget.record(page.num_page)
        budget.cache[key] = result
    page.extraction_errors.extend(result.errors)

    if need_tables and result.tables:
        removed = _remove_duplicates_of_tables(page, result.tables)
        page.tables = list(result.tables)
        page.flow.extend(result.tables)
        page.vlm_notes.append(f"tables: {len(result.tables)} added, {removed} duplicate OCR block(s) removed")

    if need_text and result.paragraphs:
        replaced, detail = _replace_paragraphs(page, result.paragraphs)
        page.vlm_notes.append(f"text: {replaced} OCR paragraph(s) replaced ({detail})")
