"""Politique de recours au modèle de vision : appeler seulement quand l'extraction locale est douteuse.

Principe : l'OCR local tourne sur toutes les pages (gratuit). Le modèle de vision n'est appelé que si
une page présente un signal de mauvaise extraction, avec un budget d'appels par document.

Déclencheurs (tous locaux, sans appel réseau) :
- tableau probable : au moins 3 lignes contenant au moins 2 montants ou pourcentages ;
- texte suspect : au moins 3 paires de fragments découpés (mots coupés par l'OCR).
Un seul appel au modèle couvre les deux besoins (tableaux et relecture du texte).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from src.split_detect import find_split_pairs

AMOUNT_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:€|euros?\b|%)|\b\d+[.,]\d{2}\b", re.IGNORECASE)
TABLE_MIN_LINES = 3
TABLE_MIN_AMOUNTS_PER_LINE = 2
TEXT_MIN_SPLIT_PAIRS = 3


def page_looks_like_table(paragraphs: list[str]) -> bool:
    hits = 0
    for paragraph in paragraphs:
        for line in paragraph.split("\n"):
            if len(AMOUNT_RE.findall(line)) >= TABLE_MIN_AMOUNTS_PER_LINE:
                hits += 1
    return hits >= TABLE_MIN_LINES


def page_has_split_words(paragraphs: list[str]) -> bool:
    text = "\n".join(paragraphs)
    return len(find_split_pairs(text).pairs) >= TEXT_MIN_SPLIT_PAIRS


@dataclass
class VlmBudget:
    max_calls: int = 8
    calls: int = 0
    skipped_budget: int = 0
    cache: dict[str, Any] = field(default_factory=dict)
    pages_called: list[int] = field(default_factory=list)

    def allow(self) -> bool:
        if self.calls >= self.max_calls:
            self.skipped_budget += 1
            return False
        return True

    def record(self, page: int) -> None:
        self.calls += 1
        self.pages_called.append(page)

    def summary(self) -> dict[str, Any]:
        return {
            "max_calls": self.max_calls,
            "calls_made": self.calls,
            "pages_called": self.pages_called,
            "skipped_by_budget": self.skipped_budget,
        }


def png_key(png_bytes: bytes) -> str:
    return hashlib.sha256(png_bytes).hexdigest()


TABULAR_GAP_RATIO = 0.04
TABULAR_MIN_COLUMNS = 3
TABULAR_MIN_ROWS = 3
TABULAR_COLUMN_BUCKET_RATIO = 0.02


def tabular_row_count(lines: list[dict[str, Any]], page_width: float) -> int:
    """Nombre de lignes visuelles où le texte est réparti en au moins 3 colonnes séparées.

    Géométrique, sans contenu : deux colonnes de prose n'atteignent pas le seuil, un tableau oui.
    """
    if not lines or page_width <= 0:
        return 0
    ordered = sorted(lines, key=lambda l: (l["y0"] + l["y1"]) / 2)
    bands: list[list[dict[str, Any]]] = []
    for line in ordered:
        centre = (line["y0"] + line["y1"]) / 2
        height = max(line["y1"] - line["y0"], 1.0)
        if bands:
            band_centre = sum((l["y0"] + l["y1"]) / 2 for l in bands[-1]) / len(bands[-1])
            if abs(centre - band_centre) <= 0.5 * height:
                bands[-1].append(line)
                continue
        bands.append([line])
    tabular_rows: list[list[float]] = []
    for band in bands:
        if len(band) < TABULAR_MIN_COLUMNS:
            continue
        starts = sorted(band, key=lambda l: l["x0"])
        groups: list[list[dict[str, Any]]] = [[starts[0]]]
        for prev, nxt in zip(starts, starts[1:]):
            if nxt["x0"] - prev["x1"] > TABULAR_GAP_RATIO * page_width:
                groups.append([nxt])
            else:
                groups[-1].append(nxt)
        if len(groups) >= TABULAR_MIN_COLUMNS:
            skip_band = False
            for grp in groups:
                grp_text = " ".join(str(item.get("text", "")).strip() for item in grp).strip()
                if grp_text and grp_text.lower() in {"fait", "le", "à", "a", "signature"}:
                    skip_band = True
                    break
            if not skip_band:
                tabular_rows.append([grp[0]["x0"] for grp in groups])
    # Un tableau répète les mêmes colonnes sur plusieurs lignes ; une ligne de signature non.
    if len(tabular_rows) < TABULAR_MIN_ROWS:
        return 0
    bucket = page_width * TABULAR_COLUMN_BUCKET_RATIO
    counts: dict[int, int] = {}
    for row in tabular_rows:
        for key in {int(x // bucket) for x in row}:
            counts[key] = counts.get(key, 0) + 1
    if not counts or max(counts.values()) < TABULAR_MIN_ROWS:
        return 0
    return len(tabular_rows)
