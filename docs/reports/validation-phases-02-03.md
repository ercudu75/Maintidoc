# MaintiDoc SAN · Validation des phases 2 et 3

21 novembre 2026 · Manuel pédagogique SAN-MAN-001, révision 1.1

## Correction de la lecture directe

L’orchestrateur exige une procédure unique pour l’équipement confirmé, une numérotation continue et un repère explicite de fin après le dernier bloc. Pour le cas Fibre Channel, le repère est la référence de diagnostic imprimée sous la procédure. Si un autre bloc suit la liste avant le repère ou si le repère manque, l’orchestrateur demande au lecteur de préciser la référence ou de fournir la procédure complète. Les réponses directes conservent les identifiants, pages et révisions des extraits.

## Rejeu sous le budget standard de 60 secondes

| Cas | Résultat observé | Durée | Appels Ollama |
| --- | --- | ---: | ---: |
| Procédure Fibre Channel du manuel actif | Les cinq étapes et leurs trois citations page 3 sont restituées | 2,09 s | 0 |
| Procédure synthétique avec une troisième étape éloignée | Clarification `procedure_incomplete`. La réponse ne contient ni étape ni citation | 1,14 s | 0 |
| Même demande à partir d’un groupe sans accès | Refus `inaccessible_sources`. Aucun extrait communiqué | 0,60 s | 0 |

Le premier et le troisième essai passent par le workflow réel et le corpus local dans Qdrant Docker. Le deuxième utilise un PDF synthétique et un index Qdrant embarqué temporaire. Il reproduit la coupure entre les étapes 2 et 3 identifiée pendant l’audit. Ces durées sont des mesures ponctuelles.

La suite automatisée avec Qdrant Docker a donné **127 tests réussis**, dont le contrôle de la liste espacée, de la fin sans repère et du caractère ambigu d’une correspondance.

## Revue des 22 annotations

La revue technique compare le [jeu d’annotations v2](../../benchmarks/phase2-cases.json), les éléments de l’index actif et les pages du [manuel pédagogique](../Manuel_Maintenance_SAN_Projet_Integrateur.pdf). Les identifiants et pages des 20 cas référencés correspondent à l’index et les cinq figures ont été inspectées. Les deux cas sans référence ont été vérifiés dans le manuel et le périmètre du corpus.

| Cas | Page | Référence et constat |
| --- | --- | --- |
| AL01 | 5 | Tableau des alarmes, chemin Fibre Channel dégradé |
| AL02 | 5 | Tableau des alarmes, disque en pré-alerte |
| AL03 | 5 | Tableau des alarmes, volume indisponible |
| AL04 | 5 | Le tableau associe AL-04 à la capacité libre faible |
| AL00 | 5 | Tableau des alarmes, état nominal déclaré |
| MPIO | 3 | Glossaire, gestion des chemins multiples et du basculement selon la configuration |
| WWPN | 3 | Glossaire, identifiant de port Fibre Channel |
| HBA | 3 | Glossaire, carte de connexion Fibre Channel côté hôte |
| ZONING | 3 | Glossaire, visibilité des ports dans une fabric |
| MASKING | 3 | Glossaire, accès aux volumes par les initiateurs |
| CONTROLLERS | 2 | Tableau de présentation, contrôleurs A et B |
| HISTORY_DISK | 7 | Historique fictif, INC-117 associe le disque B03 à une pré-alerte |
| HISTORY_CAPACITY | 7 | Historique fictif, INC-125 associe VOL-DB à une capacité de 88 % |
| APPROVAL | 6 | Le tableau et le passage p6:text-16 exigent une approbation humaine. Le rôle précis reste indéterminé dans ce manuel |
| FC_FIGURE | 3 | FIG-02 présente deux chemins Fibre Channel distincts |
| ARCH_FIGURE | 2 | FIG-01 présente l’architecture logique du SAN |
| DISK_FIGURE | 4 | FIG-03 montre les contrôleurs, l’enceinte et les disques |
| LED_FIGURE | 5 | FIG-04 montre les trois voyants du simulateur |
| WORKFLOW_FIGURE | 6 | FIG-05 présente les étapes de traitement d’une alerte |
| AMBIGUOUS | 5 | Le tableau associe plusieurs codes à l’orange. Le passage p5:text-12 demande le code et le modèle et se lit avec les lignes adjacentes |
| ABSENT | — | AL-99 est absent du tableau et du manuel. Une précision est attendue |
| UNKNOWN | — | POMPE-X est absent du corpus autorisé. Une précision est attendue |

Pour APPROVAL, le jeu v2 retire p6:text-8 des références suffisantes. Ce passage impose d’attendre une approbation, tandis que les deux références conservées précisent qu’elle est humaine. Ce contrôle concerne la documentation du manuel.

Les métriques du [benchmark historique](phase-02-benchmark.json) correspondent à la v1. La présente revue porte sur le contenu des références et ne mesure pas 22 réponses générées. **La revue humaine indépendante reste en attente.**

## Notebooks exécutés

| Notebook | Résultat de l’exécution |
| --- | --- |
| [Phase 2 · Recherche et réponses sourcées](../../notebooks/02-recherche-et-reponses-sourcees.ipynb) | 20 cellules de code exécutées. En mode manuel, Qwen3 4B a répondu à AL-01 avec des citations page 5. La rédaction et la revue ont pris 83,93 s, après la recherche. |
| [Phase 3 · Orchestration contrôlée](../../notebooks/03-orchestration-controlee.ipynb) | 12 cellules de code exécutées. La lecture directe a répondu à AL-01 en 2,08 s et au cas Fibre Channel en 2,28 s, sans appel à Ollama. |

Le notebook de phase 2 laisse l’essai photo optionnel désactivé lors de cette exécution. Le notebook de phase 3 documente le profil standard, la lecture directe et la clarification lorsque la fin d’une procédure reste incertaine.

