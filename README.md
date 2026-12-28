# Tendanz — Extraction Documentaire (Conditions Générales d'Assurance)

Pipeline hybride d'extraction structurée pour les Conditions Générales d'assurance (PDF natifs et scannés), avec validation de schéma JSON, évaluation automatisée et visionneuse Material 3.

## Livrables

- **Code source** : dépôt GitHub `Tendanz-Assesment` (`main`).
- **JSON extraits** : `output/CG2SR.json` et `output/CG3auto.json`.
- **Rendu écrit** : ce README (architecture, schéma et argumentation, méthode et résultats d'évaluation, limites, mesures complémentaires).

## Installation

```bash
pip install -r requirements.txt
```

Dépendances principales : PyMuPDF (PDF natif), RapidOCR + ONNX Runtime + OpenCV (scan), jsonschema, pytest. L'option VLM utilise uniquement l'API OpenRouter par HTTP (`urllib`), sans SDK supplémentaire.

## Utilisation

### 1. Extraction CLI

```bash
python main.py CG2SR.pdf CG3auto.pdf -o output
```

Options :

- `--vlm-tables` : active la relecture/extraction par modèle de vision OpenRouter (nécessite `OPENROUTER_API_KEY`).
- `--vlm-max-calls N` : limite le nombre d'appels VLM par document (défaut : `8`).

### 2. Tests et évaluation

```bash
python -m pytest -q
python eval/run_eval.py
python tools/vlm_table_eval.py --dry-run
```

### 3. Visionneuse Material 3

```bash
python frontend/server.py
```

Ouvrir `http://localhost:8765` dans le navigateur :

- Navigation par document (`CG2SR`, `CG3auto`, ou PDF importés via **Upload PDF**).
- Rendu piloté par le JSON v1.2 : coordonnées en points PDF, boîtes par page (`page_boxes`) et aucun rappel OCR côté visionneuse.
- Inspecteur hiérarchique (`Section → Clause → Element → Content`) trié par `order`, avec survol et sélection synchronisés arbre ↔ PDF.
- Calques **Blocs**, **Tableaux**, **Structure** et **En-têtes/pieds**, miniatures de pages et zoom.
- La pastille `⚠ alerte(s) — voir` ouvre la liste des avertissements et parcourt les alertes/blocs concernés (page, arbre et boîte surlignée).
- **Upload PDF**, **Rescan** et **Delete** (PDF importés uniquement) ; Upload et Rescan affichent une barre de progression (pages analysées, structuration, évaluation) puis rechargent le document.
- **✨ Fix with VLM** envoie la page courante à OpenRouter, compare les paragraphes proposés aux blocs OCR et permet d'approuver les corrections une par une avant enregistrement du JSON.

## Rendu écrit détaillé

### 1. Objectif et principes

La solution transforme une CG (native ou scannée) en JSON fidèle, structuré et traçable :

1. lire chaque page avec la méthode adaptée au format détecté ;
2. restituer la hiérarchie du document dans le bon ordre ;
3. conserver les tableaux sous forme structurée ;
4. rattacher chaque élément à sa page et à sa zone ;
5. signaler explicitement les zones douteuses au lieu de les masquer ;
6. mesurer la qualité de l'extraction avec des métriques reproductibles.

### 2. Architecture

```
PDF
 └─ src/extractor.py : HybridPDFExtractor
      ├─ page native  → PyMuPDF (texte, blocs, tableaux à grille ou sans bordure)
      └─ page scannée → RapidOCR + reconstruction de mise en page
           └─ option OpenRouter (src/vlm_tables.py + src/vlm_apply.py), pages douteuses uniquement
 └─ src/parser.py : hiérarchie Section → Clause → Element → block/tables
 └─ src/pipeline.py : build_document → quality_report → JSON
 └─ schema/document.schema.json : contrat JSON v1.2
 ├─ frontend/ : visionneuse locale et contrôle visuel
 └─ eval/ + tests/ : évaluation chiffrée et non-régression
```

| Composant | Fichier(s) | Rôle |
|---|---|---|
| Extraction | `src/extractor.py` | Détection `native`/`scanned`/`hybride` par page, lecture PyMuPDF ou OCR, tableaux natifs, en-têtes/pieds (`page_furniture`). |
| Nettoyage OCR | `src/ocr_cleanup.py`, `src/split_detect.py` | Réparation d'espaces/ordonnances, détection des mots coupés pour le rapport de qualité et le déclenchement VLM. |
| Structure | `src/parser.py` | Détection des titres, hiérarchie, normalisation des titres, `id`/`parent_id`/`order`, `page_boxes`. |
| Fiabilité | `src/evaluator.py`, `src/pipeline.py` | Score de confiance, couverture texte, intégrité des tableaux, avertissements structurés ciblés (`target_id`, page). |
| VLM | `src/vlm_tables.py`, `src/vlm_apply.py`, `src/vlm_policy.py` | Option OpenRouter uniquement, budget d'appels, validation stricte du JSON, rejet des sorties incohérentes. |
| Schéma | `schema/document.schema.json` | Validation JSON Schema Draft 2020-12, sans exposer les champs internes `line_bboxes`. |
| Visionneuse | `frontend/server.py`, `frontend/index.html` | Rendu PDF + boîtes, arbre, alertes cliquables, upload/rescan, export, diff VLM. |
| Évaluation | `eval/run_eval.py`, `eval/gold/`, `eval/token_fidelity.py` | Métriques structurelles, fidélité texte, fidélité lexicale et diagnostics. |

#### Chaîne de traitement

1. **Détection du mode** : une page avec couche texte exploitable utilise le chemin natif ; sinon elle passe par OCR.
2. **Extraction native** : PyMuPDF fournit les blocs et les tableaux ; les tableaux sans bordure sont reconstruits par regroupement de lignes/colonnes.
3. **Extraction scannée** : RapidOCR fournit lignes et confiances ; les lignes sont dédupliquées, ordonnées en colonnes, regroupées en blocs, et les marges répétées/pieds de page sont classés en mobilier de page.
4. **Reconstruction** : le parseur détecte sections, clauses et éléments, normalise les titres et agrège les boîtes par page.
5. **Évaluation** : `build_document` produit le `quality_report` (confiance, couverture, intégrité des tableaux, fiabilité des blocs, avertissements).
6. **Sérialisation** : le JSON est validé par le schéma avant diffusion.

#### Option VLM OpenRouter

- Fournisseur unique : OpenRouter (`OPENROUTER_API_KEY`, modèle par défaut `OPENROUTER_VLM_MODEL` ou `google/gemma-4-31b-it:free`).
- CLI : `--vlm-tables`, plafonné par `--vlm-max-calls` ; la politique ne déclenche un appel que sur les pages à tableau probable ou mots coupés.
- Visionneuse : bouton **Fix with VLM** sur la page courante, matching un-à-un entre blocs OCR et paragraphes VLM, diff côte à côte, approbation sélective avant sauvegarde.
- Les erreurs réseau/quota, JSON invalide et tableaux mal formés sont conservés dans `errors`/avertissements ; aucune réponse n'est appliquée sans validation.

### 3. Schéma JSON v1.2 : changements et justifications

Le schéma fourni dans le study case ne couvre que le texte. Les extensions sont les suivantes :

| Champ / changement | Justification |
|---|---|
| `metadata.schema_version`, `extraction_mode`, `source_sha256`, `total_pages`, `page_sizes` | Versionner le format, auditer la source, connaître le mode de lecture et les dimensions de page pour le rendu. |
| `tables[]` structurés (`headers`, `rows`, `caption`, `extraction_method`, `confidence`, `status`, `bbox`) à chaque niveau | Les tableaux sont une exigence explicite : ils ne doivent pas être aplatis en texte et doivent être contrôlables individuellement. |
| `id`, `parent_id`, `order`, `numbering` | Références stables pour la navigation, l'édition, le contrôle des doublons et la reconstruction de l'ordre. |
| `bbox`, `page_boxes`, `method` (`native`/`ocr`/`vlm`) | Traçabilité de chaque élément vers sa page et sa zone ; `method` distingue l'origine de la lecture ; `line_bboxes` reste interne et n'est pas sérialisé. |
| `status` (`ok`/`low_confidence`/`unreadable`) et `reliability` | Rendre explicite la fiabilité de chaque bloc plutôt que de présenter tout texte comme certain. |
| `warnings[]` structurés (`code`, `message`, `count`, `pages`, `target_id`, `page`) | Rendre les avertissements exploitables par un programme et cliquables dans la visionneuse. |
| `page_furniture[]` | Isoler en-têtes/pieds répétés et pieds de page scannés du corps du texte, avec leur boîte. |
| `quality_report` (`overall_confidence`, `text_coverage_ratio`, `table_integrity_score`, `reliability`) | Résumer la qualité mesurable du document pour le contrôle et la comparaison. |

### 4. Méthode d'évaluation

`eval/run_eval.py` compare les sorties à des fixtures versionnées dans `eval/gold/` et à la couche texte des PDF.

#### Métriques

- **Structure CG3auto** : rappel des sections, rattachement des articles aux titres (`article_parent_accuracy`), comptes sections/clauses/éléments/tableaux, pages des tableaux.
- **Structure CG2SR** : rappel des sections numérotées, présence du préambule, précision des mots-clés de titres, rappel/précision des clés de clauses (`5.1`, `6.2`, etc.).
- **Fidélité texte CG2SR** : CER (distance d'édition caractères / caractères de référence) et WER (distance d'édition mots / mots de référence) sur quatre sections échantillonnées (3 004 caractères de référence).
- **Fidélité CG3auto** : précision/rappel/F1 de tokens, ordre ignoré, entre le texte extrait et la couche texte du PDF.
- **Diagnostics ajoutés** (pour les deux documents) :
  - validité du JSON contre `schema/document.schema.json` ;
  - validité des références de page (`1 ≤ num_page ≤ total_pages`) ;
  - couverture des boîtes (`bbox`) pour blocs et tableaux ;
  - qualité des tableaux : forme valide (`headers` non vide, lignes de même largeur), taux de cellules non vides, taux d'en-têtes non vides, moyenne lignes/colonnes ;
  - résolution des cibles d'avertissement (`target_id` présent dans le document) ;
  - nombre d'éléments de `page_furniture` ;
  - synthèse `quality_report`.

#### Reproductibilité

```bash
python main.py CG2SR.pdf CG3auto.pdf -o output   # ou Rescan dans la visionneuse
python -m pytest -q                               # non-régression
python eval/run_eval.py                           # métriques + diagnostics
python tools/vlm_table_eval.py --dry-run          # pages où le VLM serait déclenché
```

### 5. Résultats mesurés

#### Synthèse

| Mesure | CG3auto (natif, 28 p.) | CG2SR (scanné, 5 p.) |
|---|---:|---:|
| Sections / clauses / éléments / tableaux | 10 / 35 / 40 / 7 | 26 / 25 / 0 / 0 |
| Blocs texte | 786 | 243 |
| Rappel des sections | 1.0 | 1.0 |
| Précision / rappel des clauses | — | 1.0 / 1.0 |
| Rattachement des articles | 28/28 = 1.0 | — |
| Fidélité texte | F1 tokens = 0.9986 | CER moyen = 0.0047 ; WER moyen = 0.0377 |
| Pages de tableaux conformes | 7/7 (pages 4, 11, 11, 14, 15, 19, 21) | 0/0 attendu |
| Tableaux de forme valide | 7/7 | 0/0 |
| Cellules non vides / en-têtes non vides | 90.26 % / 95.0 % | — |
| Couverture `bbox` | 786/786 blocs + 7/7 tableaux | 243/243 blocs |
| Références de page valides | 793/793 = 1.0 | 243/243 = 1.0 |
| Avertissements ciblés résolus | 1/1 (`BLOCK_OVERLAP`, p. 7) | 1/1 (`SPLIT_WORDS`, p. 1) |
| `page_furniture` | 28 | 1 |
| Confiance globale / couverture texte | 1.0 / 1.0 | 0.9841 / 1.0 |
| Intégrité des tableaux | 1.0 | — (pas de tableau) |
| Blocs `low_confidence` / `unreadable` | 0 / 0 | 0 / 0 |

#### Détail de la fidélité texte CG2SR

| Section | CER | WER | Caractères de référence |
|---|---:|---:|---:|
| PRÉAMBULE | 0.0068 | 0.0529 | 1319 |
| 1 - OBJET DU CONTRAT | 0.0000 | 0.0000 | 617 |
| 2 - CONDITIONS DE SOUSCRIPTION | 0.0085 | 0.0676 | 473 |
| 4 - PRISE D'EFFET ET DUREE DU CONTRAT | 0.0034 | 0.0303 | 595 |
| **Moyenne** | **0.0047** | **0.0377** | **3004** |

#### Détail des diagnostics CG3auto

- `schema_valid = true`
- `table_quality` : 7 tableaux, 7 de forme valide, 7.43 lignes et 2.86 colonnes en moyenne, 90.26 % de cellules non vides, 95 % d'en-têtes non vides.
- `warnings` : 1 avertissement `BLOCK_OVERLAP`, 5 paires sur les pages 7, 8 et 10, cible `s4.c2.b2` (p. 7) résolue.
- `quality_report` : confiance 1.0, couverture texte 1.0, intégrité tableaux 1.0, 786 blocs `ok`.

#### Détail des diagnostics CG2SR

- `schema_valid = true`
- `bbox_coverage` : 243/243 blocs ; 243/243 références de page valides sur 5 pages.
- `warnings` : 1 avertissement `SPLIT_WORDS` (26 paires, 0,40 % des mots), cible `s1.b8` (p. 1) résolue.
- `page_furniture` : 1 élément (pied de page p. 5 reclassé hors du corps).
- `quality_report` : confiance 0.9841, couverture texte 1.0, 243 blocs `ok`.

#### Tests et contrôle global

- `python -m pytest -q` : **58 passed** (schéma, invariants, géométrie, VLM, sorties JSON).
- `python eval/run_eval.py` : **Overall structural checks: PASS**.
- Les deux sorties valident `schema/document.schema.json` et les cibles d'avertissement sont résolues à 100 %.

### 6. Mesures complémentaires à apporter

Mesures déjà intégrées : validité de schéma, références de page, couverture `bbox`, qualité de forme/remplissage des tableaux, résolution des avertissements, `page_furniture`, moyenne CER/WER.

Mesures recommandées pour renforcer la démonstration :

1. **Fidélité OCR sur tout le document** : calculer CER/WER/CER sans espaces sur l'intégralité de CG2SR (et non quatre sections), avec ventilation par page et par type d'erreur (substitution, insertion, suppression). Ajouter une calibration de confiance (ECE) confrontant `confidence` OCR à l'exactitude réelle.
2. **Qualité tableulaire avancée** : F1 de détection de tableaux par page/IoU, exactitude des en-têtes, exactitude des cellules (exacte et normalisée), exactitude des cellules numériques (montants, taux, dates), et évaluation VLM réelle des tableaux scannés via `tools/vlm_table_eval.py` (sans `--dry-run`) contre les tableaux natifs de CG3auto, avec taux d'échec, coût et budget consommé.
3. **Structure et ordre** : précision/rappel/F1 des clauses et éléments (pas seulement le rappel), taux de rattachement parent-enfant, et mesure d'ordre (Kendall tau ou distance d'édition normalisée sur la séquence des titres).
4. **Robustesse sur documents inédits** : jeu de perturbations contrôlées (rotation/inclinaison 1–5°, flou, compression JPEG, basse résolution 100/150 DPI, pages blanches, PDF corrompu/chiffré, documents mixtes natif+scan, multi-colonnes) avec taux de succès, dégradation CER/F1, temps et mémoire par page.
5. **Fiabilité et VLM** : précision/rappel des avertissements contre des anomalies annotées, taux de blocs `unreadable`, taux de succès/échec/timeout OpenRouter, précision des corrections approuvées vs rejetées dans la visionneuse.
6. **Géométrie et visionneuse** : IoU des `bbox` contre des boîtes de référence, taux de boîtes dans les limites de page, écart d'alignement PDF/overlay, et tests de navigation clic → page/bloc.
7. **Exploitation** : stabilité/déterminisme des sorties (hors horodatage), taux de validation de schéma à l'upload, latence des endpoints upload/rescan/save et précision de la barre de progression.

### 7. Robustesse et limites

- Les PDF inédits sont traités par la CLI ou importés dans la visionneuse ; le mode est détecté automatiquement et les échecs OCR/VLM sont exposés sous forme d'avertissements ou d'erreurs.
- Le budget d'appels VLM est plafonné (`--vlm-max-calls`) et les réponses modèle sont validées avant application.
- Limites assumées : les erreurs OCR résiduelles du scan subsistent (mesurées par CER/WER) ; l'extraction de tableaux scannés n'est pas garantie par l'OCR local et dépend de l'option VLM OpenRouter, non incluse dans les métriques ci-dessus. Les mesures de fidélité CG2SR portent sur quatre sections représentatives ; l'extension à tout le document figure dans les mesures recommandées.
- Les scores de confiance et de couverture sont des indicateurs internes heuristiques : ils ne remplacent pas une vérité terrain sémantique complète.

## Structure du dépôt

- `src/` : extracteur hybride (`extractor.py`), parseur hiérarchique (`parser.py`), pipeline partagé (`pipeline.py`), modèles (`models.py`), évaluation (`evaluator.py`), politique/extraction VLM (`vlm_policy.py`, `vlm_tables.py`).
- `schema/document.schema.json` : schéma JSON formel (v1.2) avec `order`, `id`, `parent_id`, `numbering`, `page_sizes`, `page_boxes`, `warnings[]` structurés et sans fuite de `line_bboxes`.
- `eval/` : références gold et script d'évaluation (`run_eval.py`) avec métriques structurelles, fidélité texte et diagnostics.
- `tests/` : suite de tests unitaires, invariants, schéma et géométrie (`58 passed`).
- `frontend/` : serveur local et interface Material 3 (`server.py`, `index.html`).
- `docs/LIVE_RUNBOOK.md` : déroulé de démonstration sur un document inédit.
