"""Détection des mots découpés par l'OCR (ex. « afférente » lu « af fér en te »).

Heuristique : deux fragments courts, consécutifs, qui ne sont pas des mots-outils
et dont la concaténation n'est pas un mot connu du lexique. Le taux de paires
suspectes par mot est comparé à une référence propre pour éviter les faux positifs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from src.ocr_cleanup import _is_known, fold

_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+")

FUNCTION_WORDS = {
    "a", "à", "au", "aux", "de", "des", "du", "en", "et", "ou", "un", "une", "le", "la",
    "les", "il", "ils", "elle", "on", "ne", "pas", "se", "sa", "son", "ses", "ce", "qui",
    "que", "y", "si", "par", "sur", "pour", "dans", "est", "sont", "leur", "leurs", "ont",
    "tout", "plus", "mais", "donc", "ni", "car", "ci", "là", "d", "l", "n", "s", "t", "j",
    "c", "m", "qu", "o", "eu", "été", "lui", "moi", "toi", "nous", "vous", "eux", "chez",
}
MAX_LEFT = 3
MAX_RIGHT = 4


@dataclass
class SplitReport:
    word_count: int
    pairs: list[tuple[str, str]]

    @property
    def rate(self) -> float:
        return len(self.pairs) / max(self.word_count, 1)


def find_split_pairs(text: str) -> SplitReport:
    tokens = _WORD_RE.findall(text)
    pairs: list[tuple[str, str]] = []
    for a, b in zip(tokens, tokens[1:]):
        fa, fb = fold(a), fold(b)
        if fa in FUNCTION_WORDS or fb in FUNCTION_WORDS:
            continue
        if len(fa) > MAX_LEFT or len(fb) > MAX_RIGHT:
            continue
        if _is_known(fa + fb):
            continue
        pairs.append((a, b))
    return SplitReport(word_count=len(tokens), pairs=pairs)
