# EXECUTION_PLAN — plan d'exécution pour l'agent

Ce document est destiné à un agent d'exécution (IA) qui travaille sur le dépôt. Il est autonome : tout ce qui est nécessaire pour agir y figure. L'état et les décisions vivent dans `TRACKER.md` et `DECISIONS.md` ; ce plan ne les remplace pas.

Les items `P0.1`, `P0.2` et `P0.3` sont **en pause et ne doivent PAS être exécutés** ; ils sont traités en dernier, sur instruction explicite (annexe en fin de document).

---

## 0. Règles impératives (à lire avant toute action)

1. **Aucun secret dans le dépôt.** `GROQ_API_KEY` vient uniquement de l'environnement. Ne jamais l'afficher, la copier dans un fichier, un commit, un log ou une réponse. Pour vérifier sa présence : `python -c "import os; print('set' if os.environ.get('GROQ_API_KEY') else 'absent')"`.
2. **Aucun PDF ni `tmp_eval/` dans un commit.** `CG2SR.pdf`, `CG3auto.pdf`, `Study_Case_Extraction_Documentaire.pdf` et `tmp_eval/` sont ignorés. Vérifier avec `git status --short` avant chaque commit.
3. **Un commit = un item**, message préfixé par l'identifiant : `[P2.3] ...`.
4. **Avant chaque commit** : `python tools/tracker_check.py` doit afficher `OK`, et la ligne de l'item dans `TRACKER.md` doit être à jour.
5. **Ne jamais réécrire l'historique** (`git push --force`, `git rebase -i`, `git filter-repo`) : interdit pour cet agent.
6. **Coût de l'API** : tout appel au modèle de vision coûte. Toujours faire le dry run d'abord. Ne jamais dépasser le budget sans accord de l'utilisateur (`--vlm-max-calls` ≤ 8 par défaut). Arrêter et demander si un run prévoit plus de 15 appels au total.
7. **Ne jamais affirmer un gain** du modèle de vision sans chiffre mesuré dans `PROGRESS.md`.
8. **Ne jamais modifier une référence CER/WER** (`eval/gold/text/*.txt`) sans l'indiquer dans le commit et sans que la nouvelle version soit relue par l'utilisateur.
9. **Limite d'exécution** : une commande shell peut être interrompue après 300 secondes. Pour un run long (CG2SR avec modèle de vision), lancer en arrière-plan avec `nohup ... > log.txt 2>&1 &` puis interroger le log. Vérifier la fin par la présence du résumé dans le log.
10. **Ce qui exige l'utilisateur** : décisions Q-01 et Q-02 de `TRACKER.md`, téléchargement manuel si le réseau bloque, et tout écart avec les critères d'arrêt (section 9).

---

## 1. Mise en route (à faire une fois)

```bash
git status --short            # doit être vide ; sinon, signaler et s'arrêter
git log --oneline | head -3   # le dernier commit doit être 7c79c2b ou plus récent
python -m venv .venv && source .venv/bin/activate   # Windows : .venv\Scripts\activate
pip install -r requirements.txt
pip install groq              # SDK Groq (non épinglé dans requirements.txt : à épingler après P2.1)
python -m pytest -q           # attendu : 31 passed
python tools/tracker_check.py # attendu : OK
```

Les PDF `CG2SR.pdf` et `CG3auto.pdf` doivent être présents à la racine. Si absents, demander à l'utilisateur de les placer ; ne pas les télécharger depuis une autre source.

**Critère de fin de la section 1** : tests 31/31, tracker OK, `git status` vide.

---

## 2. Phase P1 — Vérification locale (6 vérifications)

Objectif : confirmer que le dépôt reproduit les chiffres documentés dans `PROGRESS.md`.

| Étape | Commande | Attendu |
|---|---|---|
| P1.2 | `python main.py CG2SR.pdf CG3auto.pdf -o output_check` | Deux JSON ; CG2SR : 26 sections, 25 clauses, 0 tableau, avertissement « OCR split-word risk » |
| P1.3 | `python eval/run_eval.py` | `Overall structural checks: PASS` ; `mean_cer` CG2SR ≈ 0.0047 ; F1 CG3auto ≈ 0.9986 |
| P1.4 | Comparer `output_check/*.json` à `output/*.json` | Mêmes sections et clauses ; confiance CG2SR ≈ 0.984 |

Après P1.2 : `rm -rf output_check` (ne pas commiter).

**Si un chiffre diffère de plus de 0.001** (CER, F1) : noter l'écart, ne pas modifier le code, passer à la section 3, et signaler l'écart dans `TRACKER.md` (notes de l'item P1.4). Les différences d'OCR entre machines sont normales ; une différence de structure (nombre de sections ou de clauses) est un défaut à traiter.

Mettre à jour `TRACKER.md` : P1.1 à P1.4 → `fait`, avec la preuve (sortie des commandes, résumée).

---

## 3. Phase P2 — Mesure du modèle de vision (coûte de l'argent)

### P2.1 — Confirmer le modèle Groq

1. Vérifier la présence de la clé (commande de la règle 1).
2. Lister les modèles disponibles :
   ```bash
   python -c "from groq import Groq; import os; c=Groq(api_key=os.environ['GROQ_API_KEY']); print([m.id for m in c.models.list().data])"
   ```
3. Repérer un modèle à entrée image (un identifiant contenant `vision`, `scout`, `maverick` ou `llama-4`, selon la liste réelle). Ne pas deviner : lire la liste.
4. Si `meta-llama/llama-4-scout-17b-16e-instruct` figure dans la liste, le garder. Sinon, définir `DEFAULT_MODEL` dans `src/vlm_tables.py` au modèle vision retenu, dans un commit `[P2.1]` avec la liste des modèles observés dans le message de commit.
5. Épingler `groq` dans `requirements.txt` à la version installée (`pip show groq`).

**Critère de fin** : un appel de test à un petit prompt texte répond sans erreur (sans image, coût minimal), et le modèle est noté dans `TRACKER.md`.

### P2.2 — Dry run (déjà fait ; à relancer si le code change)

```bash
python tools/vlm_table_eval.py --dry-run
```

Attendu : 6 pages sur 6 déclenchées. Si le résultat change, le noter dans `TRACKER.md`.

### P2.3 — Précision des cellules sur les tableaux scannés

```bash
python tools/vlm_table_eval.py --max-calls 8 > vlm_table_report.txt 2>&1
```

Coût attendu : 6 appels. Lire `vlm_table_report.txt` :
- `expected_tables` et `found_tables` par page ;
- `cell_exact_match` par page ;
- `budget.calls_made`.

Copier le résumé (sans la clé) dans `PROGRESS.md`, section 2, puis commit `[P2.3]`.

**Critère de décision** (à appliquer tel quel) :
- précision des cellules ≥ 0.90 sur les pages trouvées : la fonction est validée pour les tableaux scannés ;
- entre 0.70 et 0.90 : validée avec réserve, à présenter comme telle ;
- < 0.70 ou aucun tableau trouvé : **non validée**. Ne pas le présenter comme une amélioration. Signaler à l'utilisateur (Q-01).

### P2.4 — Run réel sur CG2SR avec relecture du texte

```bash
python main.py CG2SR.pdf --vlm-tables --vlm-max-calls 8 -o vlm_out > vlm_run.log 2>&1
```

Coût attendu : 3 appels (pages 1, 2 et 5). Vérifier dans le JSON :
- `quality_report.vlm.usage.calls_made` = 3 ;
- `quality_report.vlm.notes` : nombre de paragraphes remplacés par page ;
- `quality_report.warnings` : l'avertissement « split-word risk » doit diminuer ou disparaître.

Puis mesurer le CER sur les quatre sections de référence avec ces sorties :
```bash
python eval/run_eval.py --output-dir vlm_out
```

Consigner dans `PROGRESS.md` : CER avant (0.0068 / 0.0000 / 0.0085 / 0.0034) et après, par section, et le nombre d'appels. Commit `[P2.4]`. **Ne pas remplacer `output/` par `vlm_out/`** : les sorties locales restent la référence tant que l'utilisateur ne l'a pas décidé (Q-01).

**Critère de décision** :
- CER moyen amélioré sur au moins 3 sections sur 4, sans dégradation de plus de 0.001 sur une section : le relecteur est utile ;
- sinon : utile pour le document entier non prouvé ; le signaler.

### P2.5 — Analyse et recommandation

Rédiger dans `PROGRESS.md` (section 2) une synthèse de P2.3 et P2.4 : chiffres, coût réel en appels, décision selon les critères ci-dessus, limites. Ne rien présenter qui ne soit pas dans ces mesures. Commit `[P2.5]`, puis passer P2.5 à `fait` dans `TRACKER.md`.

Si P2.3 ou P2.4 n'ont pas été exécutés (clé absente ou erreur réseau) : P2.5 reste `bloqué`, et l'agent s'arrête sur cette phase.

---

## 4. Phase P3 — Document inédit réel

### P3.1 — Obtenir un document public inédit

1. Candidats (vérifier que l'URL répond avant de la télécharger) :
   - AXA, conditions « Ma Santé », mars 2026 : `https://media.axa.fr/content/dam/axa-fr/image/particuliers/sante/CG-mars-2026.pdf`
   - Mutualia, conditions Vivactiv'santé 2021 : `https://www.mutualia.fr/sites/default/files/inline-files/CG%20avec%20options%20MGO%20122021_compressed.pdf`
2. Télécharger dans `unseen/` (ce dossier doit être ajouté à `.gitignore` avant le téléchargement, et ne doit jamais être commité) :
   ```bash
   mkdir -p unseen && echo "unseen/" >> .gitignore
   curl -sSL -o unseen/axa_ma_sante.pdf "<URL>"
   ```
3. Vérifier que le fichier est un PDF : `file unseen/*.pdf` doit indiquer « PDF document ».
4. Si le réseau bloque le téléchargement : arrêter cette phase, passer P3.1 à `attend-utilisateur`, et demander à l'utilisateur de déposer le fichier dans `unseen/`.

**Critère de fin** : un PDF non vide dans `unseen/`, hors dépôt.

### P3.2 — Exécuter le runbook

```bash
python main.py unseen/axa_ma_sante.pdf -o live_out
python tools/review_queue.py live_out/axa_ma_sante.json
```

Si le document est scanné (le résumé l'indique), exécuter aussi la variante avec `--vlm-tables --vlm-max-calls 8`, en s'assurant de la règle 6 (dry run d'abord : `python main.py ... --vlm-tables` ne doit pas dépasser 8 appels).

### P3.3 — Noter les écarts

Pour le document, consigner dans `TRACKER.md` (notes de P3.3) :
- mode (natif ou scanné), nombre de pages, nombre de sections, clauses, tableaux ;
- comparaison des sections avec le sommaire du document (lire le sommaire dans le PDF) : sections manquantes, sections en trop, titres mal lus ;
- avertissements émis ;
- blocs à revoir (`review_queue.py`).

### P3.4 — Intégrer dans PROGRESS.md

Ajouter une section « Document inédit » à `PROGRESS.md` avec le tableau des écarts. Ne corriger le code que si l'écart est une règle simple et reproductible (par exemple un titre romain mal lu) ; le noter dans `DECISIONS.md` si c'est le cas. Commit `[P3.4]`.

**Critère de fin de la phase P3** : un document inédit a été exécuté sans erreur, et ses écarts sont documentés.

---

## 5. Phase P4 — Améliorations

Ordre recommandé : P4.3, P4.4, P4.2. Chacune est indépendante.

### P4.3 — En-têtes et pieds de page sur le chemin scanné

**Problème** : `page_furniture` est rempli uniquement pour le natif. Sur CG2SR, aucun en-tête ni pied de page n'est extrait.

**Méthode à implémenter** dans `src/extractor.py`, à l'intérieur de `_extract_scanned_page` (les lignes OCR bruitées `raw_lines` ont `y0`, `y1`, `text`) :
1. Calculer la position relative de chaque ligne : `y_rel = (y0 + y1) / 2 / hauteur_image`, où la hauteur d'image est celle du rendu OCR.
2. Retenir comme candidats les lignes avec `y_rel < 0.08` ou `y_rel > 0.92`.
3. Normaliser le texte pour la comparaison entre pages : minuscules, chiffres remplacés par `0`, espaces réduits.
4. Une ligne est un en-tête/pied de page si sa forme normalisée apparaît sur au moins 50 % des pages du document (et au moins 3 pages). Cette décision demande donc de connaître toutes les pages : la faire dans `extract()` après le traitement de toutes les pages, pas page par page.
5. Déplacer ces lignes de `blocks` vers `boilerplate` de la page concernée.
6. Vérifier que `parse_document` reprend `boilerplate` dans `page_furniture` (déjà en place).

**Tests à ajouter** (`tests/test_furniture_scanned.py`) : une page synthétique avec une ligne répétée en pied de page sur 3 pages est reconnue ; une ligne qui n'apparaît que sur une page ne l'est pas ; un numéro de page qui change (« Page 3 » puis « Page 4 ») est reconnu grâce à la normalisation des chiffres.

**Critère de fin** : tests verts ; `python main.py CG2SR.pdf -o output_check` donne un `page_furniture` non vide si le document porte un pied de page répété (à vérifier visuellement sur une page avant de conclure ; si aucun pied de page n'existe, le noter et conclure « rien à extraire »). La structure (sections, clauses) reste identique à `output/CG2SR.json`. Commit `[P4.3]`.

### P4.4 — Faux positif du détecteur de tableaux (ligne de signature)

**Problème** : sur CG2SR page 5, la ligne « Fait à … , le … » et la ligne « Signature » déclenchent le détecteur géométrique (4 lignes tabulaires). Priorité basse : la page est déjà déclenchée pour mots découpés, donc le coût est nul sur CG2SR.

**Méthode** : dans `src/vlm_policy.py`, fonction `tabular_row_count`, ajouter une condition qui écarte les lignes où un groupe est une étiquette très courte (moins de 3 caractères, ou un mot unique parmi `Fait`, `le`, `à`, `Signature`), sans affecter les colonnes de montants.

**Critère de fin** (les deux à la fois) :
- le test `test_two_signature_like_rows_are_not_a_table` passe, et un nouveau test couvrant le cas « Fait à / le » sur 4 lignes passe ;
- `python tools/vlm_table_eval.py --dry-run` : toujours au moins 5 pages sur 6 déclenchées.

Commit `[P4.4]`.

### P4.2 — Étendre les références CER/WER à 6 sections

**Procédure** (une section à la fois) :
1. Choisir deux sections supplémentaires de CG2SR (suggestion : « 3 - MODALITÉS DE SOUSCRIPTION » et « 5 - RÉSILIATION DU CONTRAT », à condition qu'elles soient lisibles).
2. Rendre la page en haute résolution (200 DPI) et recopier le texte **exactement** tel qu'imprimé, sans corriger les fautes du document. Le fichier va dans `eval/gold/text/CG2SR_<nom>.txt`.
3. Ajouter l'entrée correspondante dans `eval/gold/CG2SR.json`, champ `text_samples`, avec le titre exact tel qu'il apparaît dans `output/CG2SR.json`.
4. Lancer `python eval/run_eval.py` et vérifier que la section est trouvée (`section_not_found` signale une erreur de titre).
5. Ajouter une ligne `annotator` (valeur : `agent`) au fichier de référence en commentaire, pour que l'origine reste traçable.

**Critère de fin** : 6 sections mesurées, moyenne CER reportée dans `PROGRESS.md`, et les nouveaux fichiers marqués `agent` ; l'utilisateur doit relire avant toute présentation (P4.1 / Q-02). Commit `[P4.2]`.

**Avertissement à reporter** : ces références sont lues par un agent sans second contrôle. Elles ne sont pas indépendantes ; le dire explicitement dans `PROGRESS.md`.

---

## 6. Phase P5 — Documentation de présentation

### P5.1 — Relire PROGRESS.md
- Supprimer toute affirmation non mesurée. Chaque chiffre doit renvoyer à une commande ou à un commit.
- Vérifier que les sections « non mesuré » restent visibles.

### P5.2 — Préparer les réponses
Compléter `PLAN.md` section 5 (questions probables) avec les réponses fondées sur les chiffres mesurés en P2, P3 et P4. Ne pas ajouter de réponse qui suppose un résultat non mesuré.

Commit `[P5.1]` puis `[P5.2]`.

---

## 7. Mise à jour du suivi (obligatoire à chaque item)

Pour chaque item terminé :
1. Passer son statut dans `TRACKER.md` à `fait` et renseigner la colonne `Preuve` (commit + chiffre ou commande).
2. Mettre à jour la section 2 de `TRACKER.md` (commit de référence, tests, évaluation) si un chiffre change.
3. Ajouter une entrée dans `DECISIONS.md` pour toute décision technique nouvelle (par exemple le choix du modèle vision en P2.1).
4. Lancer `python tools/tracker_check.py`.

---

## 8. Ordre d'exécution

1. Section 1 (mise en route).
2. P1.2 → P1.4.
3. P2.1 → P2.2 → P2.3 → P2.4 → P2.5 (s'arrêter après P2.3 si le budget est dépassé).
4. P4.3 → P4.4 (indépendantes du modèle, peuvent se faire avant P2).
5. P3.1 → P3.4.
6. P4.2 (après relecture des sections choisies par l'utilisateur si possible).
7. P5.1 → P5.2.
8. **En dernier, et seulement sur instruction écrite de l'utilisateur** : P0.1 → P0.3 (annexe).

---

## 9. Critères d'arrêt et questions à poser à l'utilisateur

L'agent s'arrête et demande une décision dans ces cas :

- **Budget** : un run prévoit plus de 15 appels au total, ou un appel échoue de façon répétée (plus de 3 erreurs consécutives).
- **Clé absente ou refusée** : arrêter les phases P2 et signaler ; ne pas contourner.
- **Chiffres de référence changés** : si P1.3 donne un CER ou un F1 hors de la tolérance (0.001), signaler avant de modifier le code.
- **Document inaccessible** : si le téléchargement de P3.1 échoue, demander à l'utilisateur.
- **Décision de présentation** : décider si le modèle de vision est présenté comme validé ou option (Q-01) est réservé à l'utilisateur. L'agent fournit les chiffres, pas la décision.
- **Doute sur une référence** : tout écart entre une référence CER/WER et le PDF est signalé à l'utilisateur, jamais corrigé seul.

Questions types à poser (une à la fois) :
- « Le modèle `<nom>` n'apparaît pas dans la liste Groq. Quel modèle vision utiliser ? »
- « Le run P2.4 prévoit N appels. Confirmer ? »
- « Le téléchargement de `<URL>` a échoué (`<erreur>`). Déposer le fichier dans `unseen/` ? »

---

## Annexe — P0.1 à P0.3 (en pause, dernière étape, sur instruction écrite seulement)

Ne pas exécuter sans instruction explicite de l'utilisateur. Ces étapes réécrivent l'historique distant et ne sont pas réversibles pour les personnes qui ont déjà cloné le dépôt.

- **P0.1** : pousser le bundle réécrit (`tendanz-rewritten-v7.bundle` ou plus récent) :
  ```bash
  git clone tendanz-rewritten-v7.bundle rewritten && cd rewritten
  git remote add origin https://github.com/hazemmrad17/Tendanz-Assesment.git
  git push --force origin main feat/material3-viewer
  ```
- **P0.2** : rendre le dépôt privé (action dans les paramètres GitHub, réservée à l'utilisateur).
- **P0.3** : vérifier qu'aucun `.pdf` n'apparaît dans l'historique distant (`git log --all --name-only | grep -i "\.pdf"` doit ne rien renvoyer), et qu'aucune copie publique de l'ancien historique n'est accessible ; si nécessaire, demander au support GitHub de purger le cache.

Après P0.1 : mettre à jour `TRACKER.md` (section 5, correspondance des SHA) avec les nouveaux SHA.
