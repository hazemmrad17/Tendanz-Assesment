# Progression du projet — Study case extraction documentaire (Tendanz)

> **Statut et propriétaires : voir `TRACKER.md`, qui fait foi.** Ce document est une vue narrative.

Dernière mise à jour : état du commit `77b5c63`. Chaque affirmation de cette page renvoie à une mesure ou à un test reproductible.

## 1. Ce qui fonctionne et est mesuré

| Élément | Résultat | Comment le vérifier |
|---|---|---|
| Pipeline natif (`CG3auto.pdf`, 28 pages) | 10 sections, 35 clauses, 40 éléments, 7 tableaux, intégrité des tableaux 1.0 | `python main.py CG3auto.pdf` |
| Pipeline scanné (`CG2SR.pdf`, 5 pages) | 26 sections, 25 clauses, confiance 0.984, 0 tableau (le document n'en contient pas) | `python main.py CG2SR.pdf` |
| Rattachement article → titre (CG3auto) | 28 / 28 | `python eval/run_eval.py` |
| Fidélité lexicale globale (CG3auto, sans dépendance à l'ordre) | Précision 0.9989, rappel 0.9983, F1 0.9986 ; 42 mots manquants | `python eval/token_fidelity.py CG3auto.pdf output/CG3auto.json` |
| Fidélité textuelle CER/WER (CG2SR, 4 sections) | CER moyen 0.0047 ; PRÉAMBULE 0.0068, OBJET 0.0000, CONDITIONS 0.0085, PRISE D'EFFET 0.0034 | `python eval/run_eval.py` |
| En-têtes et pieds de page | Conservés dans le champ `page_furniture` (natif) | JSON de CG3auto |
| Sous-sections de la Fiche d'information | Clauses distinctes (2.1 à 3.4) | test `test_fiche_subsections_are_clauses` |
| Avertissement « mots découpés par l'OCR » | Se déclenche sur CG2SR (26 paires), silencieux sur CG3auto | `quality_report.warnings` |
| Correction des titres à chiffres romains mal lus (`Titre Il` → `Titre II`) | Corrigé, testé sur une simulation de scan | test et simulation |
| Correction de l'ordinal (`1ºr` → `1er`) | Corrigé, ramène la section 4 de CER 0.0050 à 0.0034 | `eval/run_eval.py` |
| Outil de revue (`tools/review_queue.py`) | Liste les blocs à revoir et les pages scannées sans tableau | exécution sur les sorties |
| Tests unitaires | 31 tests passent | `python -m pytest -q` |
| Dépôt cloné à neuf | Tests et évaluation OK, aucun PDF dans l'historique | clone propre vérifié |

## 2. Ce qui est construit mais pas encore mesuré sur l'API réelle

- **Extraction de tableaux sur pages scannées par modèle de vision (Groq)** : `src/vlm_tables.py`, `src/vlm_apply.py`. Testé avec un client factice (validation JSON, largeurs de lignes, erreurs signalées, budget, cache, suppression des doublons).
- **Relecture du texte des pages avec mots découpés** : même appel, garde-fous de similarité (global ≥ 85, paragraphe ≥ 70, et moins de mots découpés après remplacement).
- **Politique de coût** : `src/vlm_policy.py`. Le modèle n'est appelé que sur les pages suspectes.

Mesures sans appel réseau (simulation « dry run ») :

- CG2SR : 3 pages sur 5 déclenchent un appel (pages 1, 2 et 5), toutes pour mots découpés.
- CG3auto, pages à tableaux rendues en image : 6 pages sur 6 déclenchent un appel.

## 3. Limites connues

1. **Mots découpés sur le scan.** Aucune correction locale n'est sûre : le lexique ne valide pas les jointures (`afférente`, `cumulatives`, `Pillet` absents), et une règle plus large fusionne `par les` en `parles`. Le recours au modèle reste la seule correction, et il n'est pas encore mesuré.
2. **Détecteur géométrique des tableaux.** Il rate une page à tableau sans montant (page 14 de CG3auto) et signale une ligne de signature (page 5 de CG2SR). Le faux positif ne coûte rien sur CG2SR car la page est déjà déclenchée, mais il pourrait coûter ailleurs.
3. **Pas d'en-têtes/pieds de page sur le chemin scanné.** Le champ `page_furniture` n'est rempli que pour les PDF natifs.
4. **Fidélité lexicale impossible sur le scan.** CG2SR n'a pas de couche texte ; seule la mesure CER/WER sur quatre sections s'applique.
5. **Références établies par un seul lecteur.** Les textes de référence de CG2SR ont été lus sur des images par l'auteur de ce projet ; aucun accord inter-annotateurs n'est mesuré.
6. **Ponctuation finale perdue** sur certains paragraphes (« ». » lu « » »).
7. **Un seul document scanné testé.** Aucun document inédit réel n'a encore été exécuté.

## 4. Historique des jalons

- Pipeline natif et scanné, JSON structuré avec tableaux, page d'origine, confiance par bloc.
- Évaluation structurelle avec jeu de référence (`eval/gold/`).
- Historique réécrit pour retirer le PDF confidentiel de l'étude de cas et les PDF publics ; dépôt rendu inaccessible hors de l'équipe (à confirmer lors du push).
- Lot 1 : CER/WER par section, PDF publics non suivis, reprise en direct documentée (`docs/LIVE_RUNBOOK.md`), correction OCR des titres, outil de revue.
- Lot 2 : en-têtes séparés, politique de coût du modèle de vision, détecteur de tableaux géométrique, correction d'ordinal, quatre sections de référence, outil de mesure des tableaux scannés.
- Fiche d'information corrigée (sous-sections en clauses).
