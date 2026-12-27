# Tendanz — Extraction Documentaire (Conditions Générales d'Assurance)

Pipeline hybride d'extraction structurée pour les Conditions Générales d'assurance (PDF natifs et scannés), avec validation de schéma JSON, évaluation automatisée et visionneuse Material 3.

## Installation

```bash
pip install -r requirements.txt
```

## Utilisation

### 1. Extraction CLI

```bash
python main.py CG2SR.pdf CG3auto.pdf -o output
```

Options :
- `--vlm-tables` : active la relecture/extraction par modèle de vision (OpenRouter ou Groq, nécessite `OPENROUTER_API_KEY` ou `GROQ_API_KEY`).
- `--vlm-max-calls N` : limite le nombre d'appels VLM (défaut : `8`).

### 2. Tests et Évaluation

```bash
python -m pytest -q
python eval/run_eval.py
```

Résultats actuels :
- **Tests :** `42 passed`
- **CG3auto (natif, 28 pages) :** `section_recall = 1.0`, `article_parent_accuracy = 1.0` (`28/28`), `tables = 7/7`, `F1 = 0.9986`
- **CG2SR (scanné, 5 pages) :** `section_recall = 1.0`, `clause_recall = 1.0`, `clause_precision = 1.0`, `mean_cer = 0.0047`

### 3. Visionneuse Material 3

```bash
python frontend/server.py
```

Ouvrir `http://localhost:8765` dans le navigateur :
- Navigation par document (`CG2SR`, `CG3auto`, ou PDF importés via **Upload PDF**).
- Miniatures de pages, zoom, et inspecteur structuré (`Section → Clause → Element → Content`).
- Clic sur `⚠ alerte(s) — voir` pour sauter directement au bloc signalé.

## Structure du dépôt

- `src/` : extracteur hybride (`extractor.py`), parseur hiérarchique (`parser.py`), modèles (`models.py`), évaluation (`evaluator.py`), politique/extraction VLM (`vlm_policy.py`, `vlm_tables.py`).
- `schema/document.schema.json` : schéma JSON formel (v1.1) avec `id`, `parent_id`, `numbering`, `content[]`, `bbox` et `warnings[]` structurés.
- `eval/` : références gold et script d'évaluation (`run_eval.py`).
- `tests/` : suite de tests unitaires, invariants et géométrie (`42 passed`).
- `frontend/` : serveur local et interface Material 3 (`server.py`, `index.html`).
