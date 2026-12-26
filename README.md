# Tendanz — Extraction Documentaire (Conditions Générales d'Assurance)

Pipeline 100 % local d'extraction structurée de Conditions Générales (PDF natifs et scannés) vers un schéma JSON hiérarchique avec tableaux, scores de confiance par bloc et évaluation quantitative.

## Données

Les PDF des Conditions Générales (`CG2SR.pdf`, `CG3auto.pdf`) ne sont pas versionnés : placez-les à la racine du projet avant d'exécuter `main.py` ou les tests. Les tests liés à `CG3auto.pdf` sont ignorés si le fichier est absent. Les JSON extraits (`output/`) et les références de l'évaluation (`eval/gold/`) sont versionnés.

## Installation

```bash
pip install -r requirements.txt
```

## Utilisation

Extraire les deux documents fournis (`CG2SR.pdf` et `CG3auto.pdf`) :

```bash
python main.py
```

Extraire un ou plusieurs PDF spécifiques (ex. document inédit) :

```bash
python main.py chemin/vers/document.pdf -o output
```

## Document inédit en direct

Voir `docs/LIVE_RUNBOOK.md` (commande, durée, contrôles et reprise) et `tools/review_queue.py` (liste des blocs à revoir).

## Tests & Évaluation

```bash
python -m pytest -q
python eval/run_eval.py
```

## Architecture

- `main.py` : point d'entrée CLI
- `src/extractor.py` : routeur hybride natif (`pymupdf`, tables via `find_tables`) / scanné (`rapidocr` PP-OCRv6 + rescue 2×) avec tri multi-colonnes
- `src/ocr_cleanup.py` + `src/data/fr_lexicon.tsv` : découpage des mots collés par lexique français
- `src/parser.py` : reconstruction hiérarchique (`sections`, `clauses`, `elements`, `tables`)
- `src/evaluator.py` : métriques de qualité et de fiabilité
- `RAPPORT_TECHNIQUE.md` : architecture, justification du schéma et résultats
