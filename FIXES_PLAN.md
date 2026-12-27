# FIXES_PLAN — corrections à faire avant la soutenance

Base : commit `3c3fe62` (ou plus récent). Périmètre volontairement limité aux écarts constatés. Pas de nouvelle fonctionnalité.

Règles : un commit par correction, préfixé `[FIX-n]`. Avant chaque commit : `python -m pytest -q` et `python tools/tracker_check.py`. Ne jamais commiter de PDF ni de clé API.

---

## FIX-1 — Confiance nulle pour le texte natif

**Constat** : la sortie de `CG3auto` affiche `confidence: 1.0` sur les blocs natifs, alors que le schéma v1.1 prévoit `null`. Le commit `cc994a8` le décrit comme fait, mais le code l'attribue encore (`src/extractor.py`, chemin natif, ligne ~340 : `confidence=1.0`).

**Action** :
1. Dans le chemin natif, passer la confiance à `None`.
2. Vérifier que `src/parser.py` transmet la valeur sans la remplacer.
3. Régénérer `output/CG3auto.json`.

**Critère** : tous les blocs de `CG3auto.json` ont `confidence` = `null` ; `schema/document.schema.json` valide la sortie ; le test de schéma passe.

---

## FIX-2 — Méthode `ocr` pour le texte scanné

**Constat** : les blocs de `CG2SR.json` (document scanné) ont `method: "native"`. Ce champ doit indiquer la provenance réelle.

**Action** :
1. Dans le chemin scanné (`_extract_scanned_page`), marquer chaque bloc `method="ocr"`.
2. Vérifier que les blocs relus par le modèle de vision gardent `method="ocr"` et que les tableaux gardent `vlm_groq`.
3. Régénérer `output/CG2SR.json`.

**Critère** : aucun bloc de `CG2SR.json` n'a `method: "native"` ; le test de schéma passe.

---

## FIX-3 — Régénérer et revalider les sorties

**Action** :
```bash
python main.py CG3auto.pdf CG2SR.pdf -o output
python eval/run_eval.py
python -m pytest -q
```

**Critère** :
- `Overall structural checks: PASS` ;
- CER moyen CG2SR ≈ 0.0047 (tolérance 0.001) ;
- F1 CG3auto ≈ 0.9986 (tolérance 0.001) — la valeur 0.9988 citée précédemment provenait d'un JSON périmé ;
- 32 tests passent ;
- les deux sorties valident le schéma.

Si un chiffre sort de la tolérance, s'arrêter et le signaler avant de continuer.

---

## FIX-4 — Titre « 15.2 » en double dans CG2SR

**Constat** : `CG2SR.json` contient deux clauses titrées `15.2` dans la section 15 : `15.2 - Sortie d'un ayant droit` et `15.2 - Ajustement sur la cotisation`.

**Action** :
1. Ouvrir `CG2SR.pdf` à la page 3 et lire les titres réellement imprimés autour de l'article 15.
2. Si le document imprime deux fois `15.2` : garder les titres tels qu'imprimés, et le noter dans `PROGRESS.md` comme particularité du document (pas une erreur d'extraction).
3. Si le document imprime `15.2` une seule fois (le second titre est une erreur de lecture) : corriger la règle de numérotation dans `src/parser.py` et ajouter un test de non-régression.
4. Dans les deux cas, consigner la décision dans `DECISIONS.md`.

**Critère** : le titre affiché correspond à ce qui est imprimé sur la page ; la décision est écrite.

---

## FIX-5 — Erreurs OCR dans le texte de CG2SR

**Constat** : l'extrait de l'utilisateur contient des passages illisibles, par exemple « sous esel de iit e do de ment ». Ce texte n'apparaît pas dans la sortie actuelle, ce qui indique une sortie plus ancienne ou un autre état du code. Les mots collés (`Bénéficiaire,les`) et les mots manquants (`s'ils le la résiliation`) sont présents.

**Action** :
1. Régénérer le JSON (FIX-3) et rechercher le passage « Si un événement survient en cours d'année » à la page 3.
2. Comparer le texte produit avec l'image de la page, à haute résolution, pour ce paragraphe.
3. Noter dans `PROGRESS.md` les erreurs restantes sur ce paragraphe, avec leur type (mot collé, mot manquant, lettre altérée).
4. Ne pas corriger à la main la sortie. Les corrections se font par le modèle de vision (FIX-6) ou restent signalées.

**Critère** : le paragraphe est comparé à l'image ; les erreurs trouvées sont listées dans `PROGRESS.md`.

---

## FIX-6 — Fournisseur du modèle de vision

**Constat** : le commit `00ce226` ajoute OpenRouter (modèle par défaut `google/gemma-4-31b-it:free`). La documentation, le plan d'exécution et le suivi mentionnent encore Groq. Le module contient les deux.

**Décision à prendre par l'utilisateur** : Groq ou OpenRouter. Ne pas choisir à sa place.

**Action après décision** :
1. Aligner `src/vlm_tables.py` sur le fournisseur retenu ; retirer le chemin non retenu si l'utilisateur le demande.
2. Remplacer toute mention du fournisseur dans `RAPPORT_TECHNIQUE.md`, `README.md`, `docs/LIVE_RUNBOOK.md`, `EXECUTION_PLAN.md` et `TRACKER.md`.
3. Vérifier qu'un appel de test à ce fournisseur répond, sans image et sans coût notable.

**Critère** : une seule mention du fournisseur dans tout le dépôt.

---

## FIX-7 — Chargement de `.env`

**Constat** : `.env` est ignoré par git, mais aucun code ne le lit. Une clé placée dans `.env` n'a aucun effet.

**Action** (une seule option, à choisir avec l'utilisateur) :
- soit charger `.env` avec `python-dotenv` au démarrage de `main.py` ;
- soit retirer toute mention de `.env` et demander de définir la variable dans l'environnement.

**Critère** : la méthode choisie est documentée dans le runbook, et fonctionne.

---

## FIX-8 — Protection du dossier de documents inédits

**Action** : ajouter `unseen/` et `output_check/` à `.gitignore`.

**Critère** : `git status` ne montre rien après avoir placé un PDF dans `unseen/`.

---

## FIX-9 — Suivi synchronisé

**Action** :
1. Passer `P4.3` et `P4.4` à `fait` dans `TRACKER.md`, avec leur commit comme preuve.
2. Mettre à jour la section 2 de `TRACKER.md` (commit de référence, tests, évaluation).
3. Mettre à jour les chiffres de `PROGRESS.md` et `RAPPORT_TECHNIQUE.md` après FIX-3.
4. Passer `P2.1` à l'état décidé par FIX-6.

**Critère** : `python tools/tracker_check.py` affiche `OK` ; aucun item `fait` n'est sans preuve ; les chiffres de la documentation sont ceux de FIX-3.

---

## FIX-10 — Vérification sur un clone propre

**Action** :
```bash
git clone <dépôt> verif && cd verif
cp <chemin>/CG2SR.pdf <chemin>/CG3auto.pdf .
python -m pytest -q
python eval/run_eval.py
```

**Critère** : tests verts, évaluation PASS, aucun PDF dans `git ls-files`.

---

## Ordre

FIX-1 → FIX-2 → FIX-3 → FIX-4 → FIX-5 → FIX-6 et FIX-7 (après décision de l'utilisateur) → FIX-8 → FIX-9 → FIX-10.

## Décisions attendues de l'utilisateur

1. Fournisseur du modèle de vision (FIX-6).
2. Méthode pour `.env` (FIX-7).
3. Pour FIX-4, la lecture du PDF (ou l'utilisateur confirme les titres imprimés).

Tout le reste est exécutable sans lui.
