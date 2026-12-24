"""Build the compact folded French lexicon used for OCR spacing repair.

Requires the development-only dependency `wordfreq`:
    python -m pip install wordfreq
    python tools/build_lexicon.py
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

from wordfreq import top_n_list, zipf_frequency


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower().replace("œ", "oe").replace("æ", "ae")


def main() -> None:
    entries: dict[str, float] = {}
    for word in top_n_list("fr", 80000):
        folded = fold(word)
        if len(folded) < 2 or not folded.isalpha():
            continue
        score = zipf_frequency(word, "fr")
        if score < 2.5:
            continue
        entries[folded] = max(entries.get(folded, 0.0), score)

    out_path = Path(__file__).resolve().parents[1] / "src" / "data" / "fr_lexicon.tsv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{word}\t{score:.2f}" for word, score in sorted(entries.items())]
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {len(lines)} entries to {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
