# Annotation du laboratoire de vérification

Le corpus de référence est le manuel pédagogique SAN-MAN-001, révision 1.1. Les extraits ont été contrôlés textuellement contre les pages indiquées. Le petit jeu comprend 45 affirmations construites par l'agent à partir de 15 faits, avec trois verdicts par fait. Les labels sont provisoires et doivent être relus par une personne avant d'être considérés comme références humaines.

- `supported` quand toutes les informations de l'affirmation sont établies par les sources citées.
- `contradicted` quand la source contredit une information de l'affirmation.
- `uncertain` quand il manque une information nécessaire ou un élément qui permet de répondre.
- La réponse contient un contrôle par affirmation et des lignes de preuve appartenant à ses propres sources.
- Pour corriger le corpus, revoir les affirmations, les labels et les références, garder les trois exemples d'un fait dans le même split, recalculer les empreintes du manifeste et attribuer une nouvelle version.

| Split | Groupes | Pages | Exemples |
| --- | ---: | --- | ---: |
| train | 10 | 2, 4, 6 | 30 |
| validation | 2 | 3 | 6 |
| test | 3 | 7, 9 | 9 |

Les classes sont équilibrées. Le contrôle des groupes, pages et quasi-doublons s'exécute dans chaque notebook. Ce jeu mesure un essai intra-manuel. Les trois partitions partagent le même équipement et le même document. Des groupes supplémentaires et deux relectures indépendantes sont requis pour mesurer la généralisation hors équipement selon la phase 6. Les paires question-passage de la phase 6 et leurs labels de pertinence servent à une autre expérience.
