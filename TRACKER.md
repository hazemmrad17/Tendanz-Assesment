# TRACKER — source de vérité unique du projet

**Règle unique : le fichier `TRACKER.md` sur la branche `main` fait foi.** Si une information
n'est pas ici ou dans un commit, elle n'existe pas pour l'équipe. `PLAN.md` et `PROGRESS.md`
sont des vues narratives ; en cas de contradiction, `TRACKER.md` prévaut.

## 0. Règles pour les trois agents

1. **Avant de commencer** : `git pull` sur `main`, puis lire la section 2 (état) et la section 4 (items).
2. **Réclamer un item** : passer son statut à `en cours` et mettre votre nom dans la colonne `Propriétaire`, dans un commit dédié.
3. **Un commit = un item ou une partie d'item**, avec l'identifiant en tête du message : `[P2.3] ...`.
4. **En finissant** : passer le statut à `fait`, renseigner la colonne `Preuve` (commit, commande, chiffre), et mettre à jour la section 2 si un chiffre change.
5. **Décisions techniques** : les ajouter à `DECISIONS.md` avant ou avec le commit qui les applique. Ne jamais réécrire une décision ; en ajouter une nouvelle qui la remplace.
6. **Interdit dans le dépôt** : clés API, PDF publics ou confidentiels (`*.pdf` est ignoré), fichiers `tmp_eval/`.
7. **Vérifier avant de pousser** : `python tools/tracker_check.py` doit afficher `OK`.
8. **Ne jamais réécrire l'historique de `main`** sans accord écrit de l'équipe (sauf le nettoyage déjà décidé, section 5).

## 1. Répartition proposée (à confirmer)

| Agent | Périmètre | Items principaux |
|---|---|---|
| **A — Pipeline** | code d'extraction, parser, VLM, politique de coût | P2.x (code), P4.3, P4.4 |
| **B — Évaluation** | métriques, références CER/WER, tests de fidélité | P1.x, P2.5 (analyse), P4.1, P4.2 |
| **C — Dépôt et présentation** | sécurité du dépôt, documents, réponses aux questions | P0.x, P3.x, P5.x |

Le propriétaire réel de chaque item est indiqué dans la section 4. Si un item change de mains, le mentionner dans la colonne `Notes`.

## 2. État courant (mis à jour à chaque commit significatif)

- **Commit de référence** : `204bfaf` (ajout de PLAN.md et PROGRESS.md, après `77b5c63`).
- **Tests** : 31 passent (`python -m pytest -q`).
- **Évaluation** : PASS ; CER moyen CG2SR 0.0047 sur 4 sections ; F1 CG3auto 0.9986.
- **Pipeline** : natif (CG3auto) et scanné (CG2SR) fonctionnels.
- **Modèle de vision** : implémenté et testé avec client factice ; **non mesuré** sur l'API réelle.
- **Dépôt** : historique réécrit en local, **non poussé** sur GitHub (item P0.1).
- **Document inédit réel** : **aucun**, à faire (item P3.1).

## 3. Décisions à prendre (en attente)

| ID | Question | Qui décide | Échéance |
|---|---|---|---|
| Q-01 | Présenter le modèle de vision comme validé ou comme option ? | Équipe, après P2.4 | Avant présentation |
| Q-02 | Un second lecteur pour les références CER/WER ? | Responsable évaluation | Avant présentation |
| Q-03 | Quels agents couvrent quels périmètres (section 1) ? | Responsable projet | Immédiat |

## 4. Items

Statuts : `à faire`, `en cours`, `bloqué`, `fait`, `attend-utilisateur`.

| ID | Item | Propriétaire | Statut | Preuve / commit | Prochaine action |
|---|---|---|---|---|---|
| P0.1 | Pousser l'historique réécrit sur GitHub | C | attend-utilisateur | — | Pousser `tendanz-rewritten-v6.bundle` avec `--force` |
| P0.2 | Rendre le dépôt privé | C | attend-utilisateur | — | Paramètres GitHub |
| P0.3 | Vérifier la purge des caches GitHub | C | à faire | — | Support GitHub si nécessaire |
| P1.1 | Tests dans un environnement virtuel propre | B | attend-utilisateur | — | `pytest -q` sur la machine de l'utilisateur |
| P1.2 | Exécuter les deux PDF localement | B | attend-utilisateur | — | Commande `main.py` |
| P1.3 | Évaluation sur machine utilisateur | B | attend-utilisateur | — | `run_eval.py` |
| P1.4 | Comparer les chiffres locaux aux chiffres documentés | B | attend-utilisateur | — | Envoyer les sorties |
| P2.1 | Confirmer le modèle vision Groq disponible | A | attend-utilisateur | — | `GROQ_VLM_MODEL` |
| P2.2 | Dry run des pages déclenchées (sans appel) | A | fait | `tools/vlm_table_eval.py --dry-run` : 6/6 ; CG2SR 3/5 | Rien |
| P2.3 | Mesure réelle de précision des cellules | A | attend-utilisateur | — | Clé API, `vlm_table_eval.py` |
| P2.4 | Mesure réelle sur CG2SR avec `--vlm-tables` | A | attend-utilisateur | — | Clé API, `main.py --vlm-tables` |
| P2.5 | Analyse des résultats de P2.3 et P2.4 | B | bloqué | — | Dépend de P2.3, P2.4 |
| P3.1 | Télécharger un document public inédit | C | attend-utilisateur | — | Candidats : AXA Ma Santé 2026 ; Mutualia 2021 |
| P3.2 | Exécuter le runbook sur ce document | C | bloqué | — | Dépend de P3.1 |
| P3.3 | Noter les écarts de structure | C | bloqué | — | Dépend de P3.2 |
| P3.4 | Intégrer le résultat dans PROGRESS.md | C | bloqué | — | Dépend de P3.3 |
| P4.1 | Second lecteur sur les références | B | attend-utilisateur | — | Décision Q-02 |
| P4.2 | Étendre les références à 6 sections | B | à faire | — | Brouillon puis relecture utilisateur |
| P4.3 | `page_furniture` sur le chemin scanné | A | à faire | — | Modifier `_extract_scanned_page` |
| P4.4 | Réduire les faux positifs du détecteur de tableaux | A | à faire | — | Cas : signature de CG2SR page 5 |
| P5.1 | Relire PROGRESS.md, ne présenter que le mesuré | C | à faire | — | Avant présentation |
| P5.2 | Préparer les réponses aux questions probables | C | à faire | `PLAN.md` section 5 | Relecture |

### Historique des items terminés

| ID | Item | Preuve / commit |
|---|---|---|
| H-01 | Pipeline natif et scanné, JSON structuré | `a5fdbdc` |
| H-02 | Correction du crash OCR, évaluation sans accents, dépendances épinglées | `a85c24a` |
| H-03 | Retrait du PDF confidentiel de l'historique | `a85c24a` (historique réécrit) |
| H-04 | CER/WER par section, PDF publics non suivis | `9b7083d` |
| H-05 | Runbook, outil de revue, correction des titres romains | `eb5d075` |
| H-06 | Avertissement mots découpés, fidélité lexicale, VLM de base | `0fe0235` |
| H-07 | Message propre si la clé est absente | `77c683f` |
| H-08 | Rapport et runbook mis à jour | `daa3b51` |
| H-09 | Fiche d'information : sous-sections en clauses | `0c89f51` |
| H-10 | En-têtes séparés, politique de coût, correction d'ordinal, 4 sections CG2SR | `77b5c63` |
| H-11 | PLAN.md et PROGRESS.md | `204bfaf` |

## 5. Correspondance des historiques (important)

Le dépôt GitHub a été réécrit localement pour retirer le PDF confidentiel. **Les anciens SHA ne sont plus valides** : `83b6cef` (poussé par l'utilisateur) correspond désormais à `a85c24a`, et les commits suivants ont des SHA nouveaux. Toute référence à un SHA antérieur à `a85c24a` est obsolète.

## 6. Notes de passation (handoff)

Quand un agent arrête son travail, il ajoute une entrée ici :

```
### YYYY-MM-DD — Agent X — item(s)
- Fait :
- Non fait / en cours :
- Pour le prochain agent :
- Commit :
```

_(aucune entrée pour l'instant)_
