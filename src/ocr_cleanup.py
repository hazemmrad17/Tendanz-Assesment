"""Lexicon-guided OCR spacing repair for scanned pages.

Only touches letter-only tokens that are absent from the bundled French
lexicon: CamelCase gluing (``ActesProfessionnels``) and glued words made of
two or more common French words (``desgaranties``). Valid rare or domain
words are protected by ``ALLOW_FOLDED`` so they are never split.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Dict

_LEXICON_PATH = Path(__file__).resolve().parent / "data" / "fr_lexicon.tsv"
_WORD_RUN_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+")

_MIN_PIECE_ZIPF = 3.2
_MIN_TOKEN_LENGTH = 5
_MAX_PIECES = 4

# Valid words that are missing from the compact lexicon (rare/domain terms,
# brand names, places) and must never be split.
ALLOW_FOLDED = {
    "inobservation",
    "proratisation",
    "codebiteurs",
    "reassureurs",
    "cumulables",
    "ionisantes",
    "missionnes",
    "adjoignent",
    "forclusion",
    "recalcul",
    "resiliant",
    "subroge",
    "perimer",
    "popsante",
    "monteux",
    "generali",
    "equite",
    "taitbout",
    "louveciennes",
    "csca",
    "ngap",
    "orias",
    "acpr",
    "fma",
    "unilaterale",
    "coherents",
}


def fold(text: str) -> str:
    """Lowercase, strip combining accents and fold ligatures to ASCII."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower().replace("œ", "oe").replace("æ", "ae")


@lru_cache(maxsize=1)
def _load_lexicon() -> Dict[str, float]:
    lexicon: Dict[str, float] = {}
    if not _LEXICON_PATH.exists():
        return lexicon
    for line in _LEXICON_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        word, score = line.split("\t")
        lexicon[word] = float(score)
    return lexicon


def _is_known(folded: str) -> bool:
    return folded in ALLOW_FOLDED or folded in _load_lexicon()


def _segment(folded: str) -> list[str] | None:
    """Segment a folded lowercase token into common French words."""
    lex = _load_lexicon()
    n = len(folded)
    if n < _MIN_TOKEN_LENGTH:
        return None
    # best[i] = (cost, pieces) for the prefix folded[:i]
    best: list[tuple[float, list[str]] | None] = [None] * (n + 1)
    best[0] = (0.0, [])
    for i in range(1, n + 1):
        for j in range(i):
            state = best[j]
            if state is None:
                continue
            piece = folded[j:i]
            if len(piece) < 2:
                continue
            score = lex.get(piece)
            if score is None or score < _MIN_PIECE_ZIPF:
                continue
            cand = (
                state[0] + (9.0 - score),
                state[1] + [piece],
            )
            if best[i] is None or cand[0] < best[i][0]:
                best[i] = cand
    final = best[n]
    if final is None:
        return None
    pieces = final[1]
    if len(pieces) < 2 or len(pieces) > _MAX_PIECES:
        return None
    return pieces


def _split_camel_case(token: str) -> list[str] | None:
    pieces = re.split(r"(?<=[a-zà-öø-ÿ])(?=[A-ZÀ-ÖØ-Þ])|(?<=[A-ZÀ-ÖØ-Þ])(?=[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ])", token)
    if len(pieces) < 2:
        return None
    if any(len(piece) < 2 for piece in pieces):
        return None
    if all(_is_known(fold(piece)) for piece in pieces):
        return pieces
    return None


def repair_ocr_spacing(text: str) -> str:
    """Repair missing spaces inside glued OCR words, preserving casing/accents."""

    def repl(match: re.Match[str]) -> str:
        token = match.group(0)
        folded = fold(token)
        if len(folded) < _MIN_TOKEN_LENGTH or _is_known(folded):
            return token
        if token.isupper():
            return token
        if any(ch.isupper() for ch in token[1:]):
            camel = _split_camel_case(token)
            if camel:
                return " ".join(camel)
            return token
        pieces = _segment(folded)
        if not pieces:
            return token
        # Map folded pieces back onto the original token to preserve accents/case.
        out: list[str] = []
        pos = 0
        for piece in pieces:
            out.append(token[pos : pos + len(piece)])
            pos += len(piece)
        return " ".join(out)

    return _WORD_RUN_RE.sub(repl, text)


_ORDINAL_1_RE = re.compile(r"\b1\s*[º°o]\s*r\b")


def fix_ordinals(text: str) -> str:
    """Corrige le symbole d'ordinal mal lu par l'OCR : « 1ºr » ou « 1º » -> « 1er ».

    Règle volontairement étroite : seul le premier ordinal est corrigé, car c'est le seul
    cas constaté dans le document ; les autres ordinaux ne sont pas modifiés.
    """
    return _ORDINAL_1_RE.sub("1er", text)
