"""Vérifie la cohérence de TRACKER.md avant un commit. Code de sortie 0 si OK, 1 sinon."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VALID_STATUS = {"à faire", "en cours", "bloqué", "fait", "attend-utilisateur", "en pause"}
ITEM_RE = re.compile(r"^\|\s*(P\d\.\d)\s*\|(.+)$", re.MULTILINE)


def main() -> int:
    text = (ROOT / "TRACKER.md").read_text(encoding="utf-8")
    problems: list[str] = []

    ids = [m.group(1) for m in ITEM_RE.finditer(text)]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        problems.append(f"identifiants dupliqués : {sorted(duplicates)}")

    for match in ITEM_RE.finditer(text):
        cells = [c.strip() for c in match.group(2).split("|")]
        if len(cells) < 4:
            problems.append(f"{match.group(1)} : ligne incomplète")
            continue
        status = cells[2]
        if status not in VALID_STATUS:
            problems.append(f"{match.group(1)} : statut inconnu « {status} »")

    for item_id in re.findall(r"\b(P\d\.\d)\b", text):
        if item_id not in ids:
            problems.append(f"{item_id} référencé mais absent du tableau des items")
            break

    if "- **Commit de référence**" not in text:
        problems.append("section 2 : commit de référence manquant")

    dead_pointers = [p for p in ("tools/vlm_table_eval.py", "docs/LIVE_RUNBOOK.md") if not (ROOT / p).exists()]
    if dead_pointers:
        problems.append(f"fichiers référencés absents : {dead_pointers}")

    if problems:
        print("ÉCHEC :")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"OK : {len(ids)} items, statuts valides, références cohérentes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
