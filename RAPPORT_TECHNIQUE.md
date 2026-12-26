# Rapport Technique — Extraction Documentaire (Conditions Générales d'Assurance)

## 1. Architecture de la solution

Le pipeline est modulaire, 100 % local (aucune API payante), exécutable via `python main.py`.

1. **Routeur hybride par page (`src/extractor.py`)**
   - Chaque page est testée via `pymupdf` : au moins 40 caractères natifs ⇒ mode **natif**, sinon rendu image à 220 DPI et OCR local **RapidOCR** (`rapidocr` 3.10.1, modèle PP-OCRv6, ONNX Runtime).
   - **Texte caché supprimé** : les traces de texte recouvertes par une image opaque ultérieure (texte fantôme sous les visuels, notamment pages 2 et 11 de `CG3auto.pdf`) sont détectées puis masquées avant extraction, sinon les paragraphes réapparaissent à tort au milieu des pages.
   - **Entêtes/pieds répétitifs** : détection par comptage de clés normalisées et séparation dans `boilerplate` ; ils ne polluent plus les sections.
   - **Ordre de lecture** : `PageContent.flow` ordonne blocs et tableaux selon les bandes horizontales, les colonnes gauche/droite et les tableaux pleine largeur servant de séparateurs.
   - **Tableaux natifs** : `page.find_tables()` de PyMuPDF (les lignes vectorielles servent de grille ; `pdfplumber` n'est plus utilisé). Les lignes fusionnées multi-lignes sont retraitées par `horizontal_strategy="text"` uniquement lorsque la grille par défaut est manifestement agrégée (peu de lignes). Chaque tableau porte `bbox` et `extraction_method`.
   - **Tableaux sans bordures** : heuristique d'alignement sur les cellules de montants (`borderless_alignment`) pour les grilles sur fond gris/illustration (page 11 de `CG3auto.pdf`), avec appariement libellé/montant, nettoyage des lignes vides et déduplication des puces.
   - **Pages scannées** : OCR puis tri spatial deux colonnes ; les lignes sont regroupées en **paragraphes distincts** (un bloc JSON par paragraphe, sans `\n` interne), les titres OCR sont isolés dans leur propre bloc et les titres collés sont réespacés (ex. `15 - AJOUT OU SORTIE DES AYANTS DROIT`, `16.3 - Revision de la cotisation`) via une segmentation par vocabulaire. Score de confiance moyen par bloc.

2. **Parseur hiérarchique (`src/parser.py`)**
   - Reconstitution de `sections[]` (`PRÉAMBULE`, `Titre I..VII`, `1 - ...`, `Glossaire`, `Sommaire`, `Fiche d'information`) → `clauses[]` (`Article X`, `Clause X`, `5.1 - ...`) → `elements[]` (`13.2. ...`, `a)`, etc.).
   - **Sommaire** : une page de sommaire est conservée comme section `Sommaire` (texte et puces de conduite inclus) sans être transformée en clauses fantômes. Son plan est réutilisé comme référence de rattachement (`Article → Titre`) pour corriger les articles mal placés par un changement de colonne (ex. Article 12 renvoyé sous Titre IV).
   - **Correction par numérotation** : les éléments `N.x` sont rattachés à l'Article N lorsqu'ils ont été mal rattachés par l'ordre de lecture (ex. `17.3` sous Article 18), sans déplacer les sous-numérotations locales légitimes (ex. `7.1` dans l'Article 4) ; tri numérique (`22.2` avant `22.10`) des clauses et éléments.
   - **Titres multi-lignes** : fusion des continuations minuscules, des lignes ouvertes par un tiret et de certains cas majuscules/guillemets (ex. `Recours Suite à un Accident*`, `Tacite reconduction`, titre complet de la Fiche).
   - **Normalisation OCR** : correction des préfixes numériques de section du type `1O-` → `10-`, tolérance des titres à deux-points et des numéros de clause collés (`18.1Contrôle...`).
   - **Métadonnées** : `reference`, `num_police_mere`, `version_doc`, `lang`, `date_extraction`, `source_file`, `total_pages`, `extraction_mode`.

3. **Évaluateur quantitatif (`src/evaluator.py`)**
   - Calcule confiance globale, base de confiance (`ocr` / `native_text_layer`), couverture texte, structure, intégrité des tableaux (ou `null` si aucun tableau), fiabilité des blocs, jetons anormalement longs et avertissements.
   - Les avertissements couvrent pages sans contenu, blocs `low_confidence`/`unreadable`, sections dupliquées/manquantes/désordonnées, numérotation de clause incohérente, risque d'espacement OCR et tableaux invalides.

---

## 2. Schéma JSON retenu et justification des extensions

Le schéma de l'annexe est conservé comme socle (`metadata`, `sections[]`, `clauses[]`, `elements[]`, `block[]`) et étendu :

| Extension | Justification |
| :--- | :--- |
| **`tables[]`** (`num_page`, `headers`, `rows`, `caption`, `confidence`, `status`, `bbox`, `extraction_method`) | Restituer de façon structurée les tableaux de garanties, franchises, vétusté et bases juridiques, tout en indiquant la provenance (`native_grid`, `native_grid_text_rows`, `borderless_alignment`) et la zone source. |
| **Fiabilité par bloc (`confidence`, `status`)** | Chaque bloc porte un score `0.0`–`1.0` et un statut : `ok` (≥ 0.75), `low_confidence` (0.45–0.75), `unreadable` (< 0.45). |
| **`metadata` étendue & `quality_report`** | Ajout de `source_file`, `total_pages`, `extraction_mode`, `confidence_basis`, `total_characters`, `suspicious_long_tokens` et des avertissements directement dans le JSON. |

---

## 3. Méthode d'évaluation et résultats

### Jeux de référence et tests
- `eval/gold/CG3auto.json` : plan attendu dérivé du sommaire (10 sections, 28 articles avec leur Titre parent), compteurs attendus et pages des tableaux.
- `eval/gold/CG2SR.json` : sections numérotées 1 à 25 + PRÉAMBULE, mots-clés de titres et 24 clés de clauses attendues.
- `eval/run_eval.py` : rappel des sections, exactitude du rattachement Article → Titre, rappel/précision des clauses, compteurs et pages des tableaux, et **fidélité textuelle CER/WER par section** contre des transcriptions de référence versionnées dans `eval/gold/text/`.
- Protocole CER/WER : référence = texte lu sur l'image haute résolution (rendu 200 DPI) de la page, saisi à la main ; hypothèse = blocs de la section JSON correspondante ; normalisation commune (casse, espaces, apostrophes et tirets typographiques, pointillés) ; accents conservés, donc toute lettre ou espace manquant compte comme erreur. CER = distance de Levenshtein sur caractères / longueur de la référence ; WER = même calcul sur les mots.
- `tests/test_invariants.py` : 9 tests d'invariants (hiérarchie, ordre, tableaux, qualité, OCR) — **9/9 réussis**.

### Résultats pipeline sur le lot fourni

| Document | Mode | Pages | Confiance | Base | Couverture | Sections / Clauses / Éléments / Tableaux | Intégrité tableaux | Blocs ok / low / unreadable | Recommandations |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`CG2SR.pdf`** | `scanned` | 5 | **0.9841** | OCR | 1.0 | 26 / 25 / 0 / 0 | `null` | 245 / 0 / 0 | aucun |
| **`CG3auto.pdf`** | `native` | 28 | **1.0000** | texte natif | 1.0 | 10 / 30 / 45 / 7 | **1.0** | 786 / 0 / 0 | aucun |

### Résultats de la fidélité textuelle (CER/WER par section)

| Document | Section | Caractères de référence | CER | WER |
| :--- | :--- | :---: | :---: | :---: |
| `CG2SR.pdf` (scanné) | PRÉAMBULE | 1 319 | **0.0068** | **0.0529** |
| `CG2SR.pdf` (scanné) | 1 - OBJET DU CONTRAT | 617 | **0.0000** | **0.0000** |

Moyenne CER : **0.0034**. L'écart du PRÉAMBULE vient d'espaces insérés à l'intérieur de mots (ex. « afférente » devient « af fér en te ») ; ce défaut est réel, mais l'évaluateur ne le signale pas encore : aucun warning « jetons collés » n'est émis sur ce document, c'est une lacune à corriger. Un échantillon de la page Sommaire de `CG3auto.pdf` a été écarté : sa référence avait été rédigée en partie à partir du texte déjà extrait, et son résultat (CER 0) n'est donc pas indépendant.

### Résultats de l'évaluation structurale
- **CG3auto** : rappel sections `1.0`, rattachement Article → Titre `28/28` (`1.0`), compteurs exacts (`10/30/45/7`), pages des tableaux exactes `[4, 11, 11, 14, 15, 19, 21]`.
- **CG2SR** : rappel sections numérotées `1.0`, PRÉAMBULE présent, mots-clés de titres `1.0`, rappel et précision des clauses `1.0` (`24/24`, aucun manquant). Ces contrôles normalisent désormais les accents (`PRÉAMBULE` ≡ `PREAMBULE`).
- Synthèse `eval/run_eval.py` : **PASS**.

---

## 4. Limites et pistes d'amélioration

- **OCR des pages scannées** : la qualité reste dépendante du scan ; espaces manquants, apostrophes confondues (`P'assuré`, `I'assureur`), en-têtes/pieds parfois fusionnés avec le texte et perte de certains sous-titres (ex. « Ajustement sur la cotisation »). Le score OCR seul (0.98) ne mesure pas la fidélité lexicale : seule l'évaluation CER/WER sur transcription humaine peut la mesurer, et elle reste à faire. Pistes : prétraitement binaire/redressement, découpage explicite des colonnes avant OCR, moteur OCR alternatif ou correcteur de mots métier.
- **Tableaux page 11 (sans bordures)** : l'heuristique reconstruit correctement les montants et la majorité des libellés, mais les cellules fusionnées sur plusieurs lignes (plusieurs montants sous un même bloc de libellé) restent approximatives ; certains libellés peuvent être vides sur les lignes suivantes.
- **Tableau page 14** : la grille native est structurée et validée, mais l'en-tête multi-ligne est réparti différemment selon la stratégie de détection ; un modèle de détection d'en-tête sur plusieurs lignes améliorerait la lisibilité.
- **Fiche d'information (CG3auto)** : corrigé. Les sous-sections `2.1` à `3.4` sont désormais des clauses distinctes (et non des éléments de la clause `2.1`) ; une règle de parsing traite toute sous-section numérotée hors article comme une clause. Test de non-régression ajouté.
- **CER/WER, couverture limitée** : seules deux sections de `CG2SR.pdf` (PRÉAMBULE et « 1 - OBJET DU CONTRAT », environ 1 940 caractères de référence) sont mesurées, et la référence a été établie par un seul lecteur. Le protocole de la section suivante ne couvre pas encore `CG3auto.pdf`. Un second relecteur sur les mêmes sections permettrait de mesurer l'accord inter-annotateurs.
- **Reproductibilité** : les versions de dépendances sont épinglées dans `requirements.txt` ; les fichiers `output/` correspondent à une exécution de `python main.py` avec ces versions.

## 5. Compléments : fidélité lexicale, mots découpés, tableaux des scans

- **Fidélité lexicale globale (sans dépendance à l'ordre)** : `eval/token_fidelity.py` compare les mots extraits à la couche texte du PDF, en excluant les pieds de page répétés que le pipeline place hors du JSON. Résultat sur `CG3auto.pdf` (natif) : précision 0.9989, rappel 0.9983, F1 0.9986 (42 mots manquants sur environ 4 000). Le seuil de non-régression est F1 ≥ 0.98. Un score par page est fourni à titre indicatif seulement : un bloc qui chevauche deux pages est compté sur la page de départ.
- **Limite de la référence** : la couche texte n'existe pas sur `CG2SR.pdf` (scanné) ; la fidélité lexicale n'y est donc pas mesurée, seulement la fidélité CER/WER sur deux sections.
- **Avertissement « mots découpés par l'OCR »** : `src/split_detect.py` repère les paires de fragments courts consécutifs dont la concaténation n'est pas un mot du lexique (ex. « af fér », « Pi ll », « im ma »). Seuil : au moins 10 paires et au moins 0.2 % des mots. Calibrage : 0 paire sur les textes de référence propres, 4 paires (un faux positif) sur le texte natif de `CG3auto`, 26 paires sur `CG2SR`. L'avertissement se déclenche sur `CG2SR` uniquement.
- **Tableaux des pages scannées** : option `--vlm-tables` (`src/vlm_tables.py`) qui envoie l'image de chaque page à un modèle de vision Groq et attend un JSON strict. Chaque tableau est validé (en-têtes, largeur des lignes) ; une réponse invalide ou un échec d'appel est consigné dans les avertissements. Sans `GROQ_API_KEY`, l'option échoue avec un message clair. **Cette voie est implémentée et testée avec un client factice, mais pas encore sur l'API réelle.** Le modèle par défaut est configurable (`GROQ_VLM_MODEL`) et doit être vérifié dans la documentation Groq avant utilisation.

## 6. Lot 2 : en-têtes/pieds séparés, mots découpés, politique de coût du modèle de vision

### Sortie JSON
- **`page_furniture`** : en-têtes et pieds de page répétés, conservés à part (texte, page, rôle). Ils ne sont plus perdus. Sur `CG3auto.pdf`, la fidélité lexicale globale reste F1 = 0.9986 en les comptant des deux côtés.
- **Fiche d'information** : les sous-sections `2.1` à `3.4` sont des clauses distinctes (test de non-régression).

### Mots découpés par l'OCR : pourquoi pas de correction locale
Une correction par lexique a été testée et rejetée. Sur les 26 paires suspectes de `CG2SR`, aucune concaténation n'est un mot du lexique (`afférente`, `cumulatives`, `Pillet` ne figurent pas). Une règle plus large fusionne à tort des mots corrects : `par les` deviendrait `parles`. Le lexique ne peut donc pas valider les jointures. La correction retenue est la relecture par le modèle de vision, décrite ci-dessous, avec garde-fous.

Une règle étroite et sûre est en revanche appliquée : `1ºr` devient `1er` (seul ordinal mal lu constaté).

### Politique de coût : le modèle n'est appelé que si l'OCR local est douteux
- Déclencheurs locaux, sans appel réseau :
  - **tableau probable** : au moins 3 lignes à au moins 2 montants, *ou* au moins 3 lignes visuelles où le texte est réparti en au moins 3 colonnes qui se répètent ;
  - **texte suspect** : au moins 3 paires de mots découpés.
- Un seul appel par page couvre les deux besoins (tableaux et texte relu).
- Budget par document (`--vlm-max-calls`, défaut 8) ; un résultat identique n'est jamais renvoyé deux fois (cache par empreinte d'image).
- Coût observé en simulation (sans appel réel) : `CG2SR` déclenche 3 pages sur 5 (1, 2, 5), toutes pour mots découpés ; les 6 pages à tableaux de `CG3auto` déclenchent 6 appels sur 6.
- Le détecteur géométrique a été réglé sur deux cas : une ligne de signature « Fait à … , le … » sur `CG2SR` est un faux positif, mais il ne coûte rien ici car la page est déjà déclenchée pour mots découpés. Le seuil à 3 colonnes est gardé : manquer un tableau coûte davantage qu'un appel de trop.

### Garde-fous sur la relecture par le modèle
- Le texte relu n'est accepté que s'il ressemble à l'OCR (similarité globale ≥ 85) : un modèle qui réécrit le document est rejeté.
- Un paragraphe OCR n'est remplacé que par un paragraphe proche (≥ 70) qui contient moins de mots découpés.
- Un bloc OCR n'est supprimé que si ≥ 80 % de ses mots figurent dans un tableau relu : aucun texte n'est perdu en double.
- Chaque décision est consignée dans `quality_report.vlm`.

**État : implémenté et testé avec un client factice (31 tests). Non mesuré sur l'API réelle : la mesure exige la clé Groq.**

### Fidélité textuelle (CER/WER) sur quatre sections de CG2SR
| Section | Référence (car.) | CER | WER |
| :--- | :---: | :---: | :---: |
| PRÉAMBULE | 1 319 | 0.0068 | 0.0529 |
| 1 - OBJET DU CONTRAT | 617 | 0.0000 | 0.0000 |
| 2 - CONDITIONS DE SOUSCRIPTION | ≈ 370 | 0.0085 | 0.0676 |
| 4 - PRISE D'EFFET ET DUREE DU CONTRAT | ≈ 480 | 0.0034 | 0.0404 |

Moyenne CER : **0.0047**. Les erreurs restantes sont de deux types : les mots découpés (`cumul at iv es` pour `cumulatives`), que la relecture par modèle doit corriger, et une ponctuation finale perdue (« ». »). Les références ont été établies par un seul lecteur : aucun accord inter-annotateurs n'est mesuré.

### Table des tableaux sur pages scannées (à mesurer)
`tools/vlm_table_eval.py` rend les six pages à tableaux de `CG3auto` en PDF image seule, lance l'extraction scannée, et compare les cellules aux tableaux natifs. `--dry-run` compte les appels prévus sans appel réseau. Le mode réel exige `GROQ_API_KEY`.
