# Journal des décisions

Format : une décision par entrée. On n'efface pas une décision ; une décision nouvelle la remplace et renvoie à son identifiant.

## D-01 — Schéma JSON étendu aux tableaux et aux en-têtes
- **Date** : 2026-12-24
- **Décision** : le schéma de l'annexe est étendu avec `tables`, `page_furniture` et des champs de qualité (confiance, statut) par bloc.
- **Raison** : le sujet demande explicitement les tableaux sous forme structurée et la fidélité du texte. Le schéma de l'annexe ne couvre que le texte.
- **Commit** : `a5fdbdc`, puis `77b5c63` pour `page_furniture`.

## D-02 — Chemin natif sans OCR, chemin scanné avec OCR
- **Date** : 2026-12-24
- **Décision** : un PDF dont la couche texte est présente est extrait directement ; sinon, OCR page par page.
- **Raison** : l'OCR dégrade un texte déjà exact. Le routage par page limite le coût et l'erreur.
- **Commit** : `a5fdbdc`.

## D-03 — Pas de correction locale des mots découpés
- **Date** : 2026-12-26
- **Décision** : aucune jointure de fragments n'est faite sans relecture par modèle.
- **Raison** : le lexique ne valide aucune des 26 paires suspectes de CG2SR (`afférente`, `cumulatives`, `Pillet` absents). Une règle plus large fusionne `par les` en `parles`, faux positif vérifié.
- **Conséquence** : le mot découpé reste une erreur mesurée, signalée par avertissement.
- **Commit** : `77b5c63`.

## D-04 — Correction d'ordinal limitée à `1ºr` → `1er`
- **Date** : 2026-12-26
- **Décision** : une seule règle, étroite, pour l'ordinal mal lu.
- **Raison** : c'est le seul cas constaté. Généraliser `º` → `e` risquerait de casser des abréviations.
- **Commit** : `77b5c63`.

## D-05 — Modèle de vision seulement sur pages suspectes, un appel par page
- **Date** : 2026-12-26
- **Décision** : le modèle est appelé si la page présente un tableau probable ou au moins 3 paires de mots découpés, avec un budget par document (défaut 8) et un cache.
- **Raison** : objectif de maîtrise des coûts. Un appel couvre tableaux et texte.
- **Commit** : `77b5c63`.

## D-06 — Garde-fous sur la sortie du modèle
- **Date** : 2026-12-26
- **Décision** : texte relu accepté seulement si similarité globale ≥ 85 avec l'OCR ; paragraphe remplacé seulement si similarité ≥ 70 et moins de mots découpés ; bloc OCR supprimé seulement si ≥ 80 % de ses mots figurent dans un tableau relu.
- **Raison** : un modèle peut réécrire ou halluciner ; ces seuils empêchent une perte ou un ajout silencieux.
- **Statut** : seuils choisis par raisonnement, **non calibrés** sur des données réelles.
- **Commit** : `77b5c63`.

## D-07 — Détecteur géométrique de tableaux : seuil à 3 colonnes
- **Date** : 2026-12-26
- **Décision** : une ligne est tabulaire si elle a au moins 3 colonnes séparées, et au moins 3 lignes partagent une colonne.
- **Raison** : à 4 colonnes, une page de tableau (page 14 de CG3auto) n'est plus détectée ; à 3, une ligne de signature de CG2SR (page 5) est un faux positif. Le faux positif ne coûte rien sur CG2SR, car la page est déjà déclenchée ; manquer un tableau coûte davantage.
- **Conséquence** : le seuil privilégie le rappel, et le faux positif est à traiter par P4.4.
- **Commit** : `77b5c63`.

## D-08 — Sous-sections numérotées hors article = clauses
- **Date** : 2026-12-26
- **Décision** : dans un titre sans article (Fiche d'information), chaque `N.x` devient une clause ; sous un article, `N.x` reste un élément.
- **Raison** : la structure demandée par le sujet ; la Fiche avait été mal rattachée (3.x sous 2.1).
- **Commit** : `0c89f51`.

## D-09 — Fidélité lexicale par mots, sans dépendance à l'ordre
- **Date** : 2026-12-26
- **Décision** : précision, rappel et F1 sur les mots (multisets), la référence étant la couche texte du PDF.
- **Raison** : la comparaison par caractères dépend de l'ordre de lecture, que le pipeline réordonne volontairement.
- **Limite** : n'existe pas pour CG2SR (scan sans couche texte) ; le score par page est indicatif.
- **Commit** : `0fe0235`.

## D-10 — Références CER/WER lues par un seul lecteur
- **Date** : 2026-12-26
- **Décision** : les textes de référence de CG2SR sont établis à la lecture des images haute résolution, sans second lecteur.
- **Raison** : contrainte de temps et d'accès ; mention obligatoire dans toute présentation.
- **Statut** : à revoir (P4.1, Q-02).
- **Commit** : `9b7083d`, puis `77b5c63` pour les sections 2 et 4.

## D-11 — Retrait des PDF confidentiel et publics de l'historique
- **Date** : 2026-12-26
- **Décision** : `Study_Case_Extraction_Documentaire.pdf`, `CG2SR.pdf` et `CG3auto.pdf` sont ignorés et retirés de tout l'historique (réécriture locale).
- **Raison** : le PDF de l'étude de cas est marqué « ne pas diffuser » ; les PDF publics n'ont pas été vérifiés comme diffusables.
- **Conséquence** : les SHA antérieurs à `a85c24a` sont obsolètes (voir TRACKER.md, section 5). Le push forcé est en attente (P0.1).
- **Commit** : `a85c24a`.

## D-12 — Boîte englobante sur chaque nœud, en points PDF
- **Date** : 2026-12-27
- **Décision** : chaque bloc, section, clause, élément et tableau porte `bbox` = [x0, y0, x1, y1] en points PDF, origine haut-gauche. La boîte d'un nœud est l'union de son titre, de ses blocs, de ses tableaux et de ses enfants.
- **Raison** : sans boîte sur les nœuds, aucune boîte ne pouvait être rattachée à une section ou une clause. Convention unique avec PyMuPDF, donc même repère pour le JSON et pour la visionneuse.
- **Contrôles** : un tableau dont les en-têtes ne sont pas retrouvés dans sa boîte produit `TABLE_BBOX_MISMATCH` (CG3auto : pages 11, deux tableaux). Les blocs qui se chevauchent sont comptés (`BLOCK_OVERLAP`) et conservés.
- **Vérification** : 40 blocs échantillonnés sur CG3auto ont leurs premiers mots à l'intérieur de leur boîte ; 245 blocs de CG2SR ont une boîte.
- **Commit** : à renseigner.

