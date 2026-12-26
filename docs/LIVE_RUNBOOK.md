# Runbook : document inédit en direct

## 1. Commande

```bash
python main.py chemin/vers/nouveau.pdf -o live_out
python tools/review_queue.py live_out/nouveau.json
```

Le JSON est écrit dans `live_out/<nom du PDF>.json`. Le résumé affiché par `main.py` donne le mode (`native` ou `scanned`), la confiance globale et le nombre de sections, clauses, éléments et tableaux.

Pour les pages scannées, activer l'extraction de tableaux par modèle de vision (après avoir défini la clé) :

```bash
export GROQ_API_KEY=...          # jamais dans le dépôt
python main.py nouveau.pdf -o live_out --vlm-tables --vlm-max-calls 8
```

Le modèle n'est appelé que pour les pages où l'OCR local est douteux (tableau probable ou mots découpés). Le nombre d'appels, les pages concernées et les remplacements figurent dans `quality_report.vlm`. Les erreurs du modèle apparaissent dans les avertissements, pas dans un échec silencieux.

## 2. Durée attendue

- PDF natif : quelques secondes.
- PDF scanné : environ 18 secondes par page sur la machine de développement (8 pages en 2 min 24 s). Un document de 28 pages prend donc de l'ordre de 8 à 9 minutes. Prévoir ce délai : lancer la commande avant la présentation, ou préparer la sortie à l'avance et l'exécuter à nouveau en direct sur une seule page.

## 3. Contrôles dans l'ordre (2 à 3 minutes)

1. **Mode** : le document est-il bien classé `native` ou `scanned` comme attendu ?
2. **Sections** : comparer la liste `sections` avec le sommaire du document. Un sommaire complet donne le nombre de sections attendu ; un écart signale un titre non reconnu.
3. **Clauses** : vérifier les articles du sommaire, en particulier s'ils sont bien rattachés au bon Titre.
4. **Tableaux** : sur un document scanné, l'extracteur ne produit pas de tableau structuré. Si le document contient des tableaux, ils sont à reprendre (voir section 4).
5. **Blocs à revoir** : `review_queue.py` liste les blocs `low_confidence` ou `unreadable`. Lire la liste et ouvrir la page correspondante.
6. **Avertissements** : les avertissements du `quality_report` sont affichés en bas de la sortie.

## 4. Reprise : que faire si l'extraction n'est pas parfaite

Ordre de reprise, du moins coûteux au plus coûteux :

1. **Relancer sur la page seule** pour vérifier si le problème vient d'une page précise : `python main.py nouveau.pdf` puis lecture de la sortie par page.
2. **Corriger à la main** : si un titre est mal lu (par exemple `Titre Il` pour `Titre II`), le dire au jury : la correction de ces erreurs OCR est une règle déjà présente dans `src/parser.py`, et les cas nouveaux se traitent de la même façon.
3. **Modèle de vision (« artillerie lourde »)** : pour une page à tableau ou une page dont le texte est illisible, envoyer l'image de la page à un modèle de vision avec une consigne stricte de sortie JSON (sections, clauses, tableaux avec en-têtes et lignes, numéro de page). Valider ensuite la sortie avec les mêmes contrôles : nombre de sections, rattachement des articles, cohérence des lignes de tableau. Cette voie n'a pas été testée dans l'environnement de développement : elle requiert une clé d'API et doit être présentée comme une option, pas comme un résultat mesuré.

Le jury attend d'abord une démarche expliquée : dire ce qui a été vérifié, ce qui a échoué et pourquoi, puis ce qui serait fait ensuite.

## 5. Phrases à prononcer si on te demande un résultat non vérifié

- « Je n'ai pas encore mesuré cette partie, voici comment je le ferais. »
- « Le pipeline est fiable sur les PDF natifs ; sur un scan, le texte est correct à environ 99 % sur les sections mesurées, mais les tableaux ne sont pas extraits. »
