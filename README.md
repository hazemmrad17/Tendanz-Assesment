# Tendanz — Extraction Documentaire (Conditions Générales d'Assurance)

Pipeline 100 % local d'extraction structurée de Conditions Générales (PDF natifs et scannés) vers un schéma JSON hiérarchique avec tableaux, scores de confiance par bloc et évaluation quantitative.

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
