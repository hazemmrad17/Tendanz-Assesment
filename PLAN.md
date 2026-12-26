# Plan — ce qu'il reste à faire pour soutenir le study case

> **Statut et propriétaires : voir `TRACKER.md`, qui fait foi.** Ce document est une vue narrative.

Ce plan ne couvre que ce qui reste. L'état actuel et les mesures sont dans `PROGRESS.md`.
Chaque étape indique qui la réalise, ce qui doit être livré, et le critère de fin.

## Phase 0 — Sécuriser le dépôt (à faire en premier)

| # | Action | Qui | Critère de fin |
|---|---|---|---|
| 0.1 | Télécharger `tendanz-rewritten-v5.bundle` et pousser l'historique réécrit : `git push --force origin main feat/material3-viewer` | Vous | `git log --all --name-only` ne montre aucun `.pdf` sur GitHub |
| 0.2 | Rendre le dépôt privé, ou vérifier qu'il n'est pas partagé | Vous | Le dépôt n'est visible que par les personnes autorisées |
| 0.3 | Vérifier que l'ancien historique n'est plus accessible via les SHA publics ; si besoin, demander à GitHub Support de purger le cache | Vous | Réponse du support ou constat qu'aucune copie publique n'existe |

## Phase 1 — Vérifier sur votre machine

| # | Action | Qui | Critère de fin |
|---|---|---|---|
| 1.1 | Dans un environnement virtuel propre : `pip install -r requirements.txt`, puis `python -m pytest -q` | Vous | 31 tests passent |
| 1.2 | Placer `CG2SR.pdf` et `CG3auto.pdf` à la racine, puis `python main.py CG2SR.pdf CG3auto.pdf -o output` | Vous | Les deux documents s'exécutent ; le CG2SR affiche l'avertissement « OCR split-word risk » |
| 1.3 | `python eval/run_eval.py` | Vous | Résultat PASS ; CER moyen 0.0047 ; F1 CG3auto 0.9986 |
| 1.4 | Envoyer les sorties (`output/`) et le résultat des commandes ci-dessus pour comparaison | Vous | Les chiffres correspondent à `PROGRESS.md` à ±0.001 près |

## Phase 2 — Mesurer le modèle de vision sur l'API Groq

Cette phase est la seule qui permet de chiffrer le gain du modèle. Elle coûte des appels : commencer par le dry run.

| # | Action | Qui | Critère de fin |
|---|---|---|---|
| 2.1 | Vérifier le nom du modèle vision dans la liste Groq actuelle ; le définir avec `export GROQ_VLM_MODEL=...` si le défaut n'existe plus | Vous | Le modèle répond à un appel de test |
| 2.2 | `python tools/vlm_table_eval.py --dry-run` (aucun appel) | Vous | Nombre de pages déclenchées noté (attendu : 6 sur 6) |
| 2.3 | `export GROQ_API_KEY=...` (jamais dans un fichier du dépôt), puis `python tools/vlm_table_eval.py --max-calls 8` | Vous | Précision des cellules et nombre de tableaux trouvés par page |
| 2.4 | `python main.py CG2SR.pdf --vlm-tables --vlm-max-calls 8 -o vlm_out` | Vous | Nombre d'appels = dry run ; l'avertissement mots découpés baisse ; PRÉAMBULE CER à comparer à 0.0068 |
| 2.5 | Me transmettre les sorties de 2.3 et 2.4 (sans la clé) | Vous | Je vérifie les chiffres et mets à jour `PROGRESS.md` |

Critère de décision : si la précision des cellules est inférieure à 0.9, ou si le CER de CG2SR n'améliore pas, présenter le modèle comme une option non validée et garder l'OCR local comme résultat principal.

## Phase 3 — Document inédit réel

| # | Action | Qui | Critère de fin |
|---|---|---|---|
| 3.1 | Télécharger un document public (candidats : AXA « Ma Santé » mars 2026 ; Mutualia Vivactiv'santé 2021), ou un document que vous possédez | Vous | Fichier PDF disponible localement, non versionné |
| 3.2 | Suivre `docs/LIVE_RUNBOOK.md` : `python main.py fichier.pdf -o live_out`, puis `python tools/review_queue.py live_out/fichier.json` | Vous | Exécution sans erreur ; sections comparées au sommaire du document |
| 3.3 | Noter les avertissements, les blocs à revoir et les écarts de structure | Vous | Tableau d'écarts établi (bonne ou mauvaise reprise) |
| 3.4 | Me transmettre le résumé et les écarts constatés | Vous | J'ajoute le résultat à `PROGRESS.md` et corrige si la faille est simple |

## Phase 4 — Améliorations qui restent utiles (optionnelles)

| # | Action | Qui | Critère de fin |
|---|---|---|---|
| 4.1 | Ajouter un second lecteur sur les mêmes sections de référence et calculer l'accord inter-annotateurs | Vous (relecteur) | Accord mesuré, ou mention explicite « lecteur unique » |
| 4.2 | Étendre les références CER/WER à d'autres sections de CG2SR | Moi (brouillon) puis vous (relecture) | Au moins 6 sections mesurées |
| 4.3 | Remplir `page_furniture` sur le chemin scanné | Moi | Champ présent pour CG2SR ; token F1 inchangé ou amélioré |
| 4.4 | Réduire les faux positifs du détecteur géométrique (ligne de signature) | Moi | Zéro appel sur une page de signature seule, sans perte de pages à tableau dans les tests |

## Phase 5 — Présentation

| # | Action | Qui | Critère de fin |
|---|---|---|---|
| 5.1 | Relire `PROGRESS.md` et ne présenter que les chiffres mesurés | Vous | Aucune affirmation hors des sections 1 et 2 de `PROGRESS.md` |
| 5.2 | Préparer les réponses aux questions probables (voir ci-dessous) | Vous | Réponses prêtes sans relire le code |

Questions probables et réponses :

- *Pourquoi pas de correction locale des mots découpés ?* Le lexique ne valide pas les jointures ; une règle plus large fusionne des mots corrects (`par les` → `parles`). Preuves dans `PROGRESS.md`, section 3.
- *Le modèle de vision améliore-t-il les résultats ?* À mesurer avec votre clé (phase 2). Ne pas l'affirmer avant.
- *Pourquoi les tableaux du scan ne sont-ils pas extraits sans le modèle ?* Le chemin scanné ne contient pas d'extraction de tableaux locale ; le modèle est l'option prévue, et son coût est limité par la politique de déclenchement.
- *Qui a relu les références ?* Une seule personne ; l'accord inter-annotateurs n'est pas mesuré (phase 4.1).
- *Combien coûte une exécution ?* Le pipeline local est gratuit ; un appel au modèle par page suspecte. CG2SR : 3 appels au plus avec le budget par défaut.
- *Le pipeline est-il robuste sur des documents inédits ?* Un seul document inédit a été simulé (scan dégradé de 8 pages). Le test réel est en phase 3.

## Décisions ouvertes

Aucune décision technique n'est en attente. Une seule dépend de vous : faut-il présenter le modèle de vision comme validé ou comme option, selon le résultat de la phase 2.
