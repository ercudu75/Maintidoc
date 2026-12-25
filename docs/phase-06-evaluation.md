# Phase 6 — Benchmark de référence MaintiDoc

Le 13 décembre 2026, la référence locale a satisfait **15 des 17 contrôles de bout en bout** selon le barème figé. Le reranker était désactivé. Le panneau AL-02 a été lu en **2,20 s**, avec une citation valide de la **page 5**. Deux écarts ressortent. La réponse WWPN cite une preuve correcte absente de l’annotation initiale et prend **51,35 s**. Sur le panneau contradictoire, MaintiDoc demande une clarification sans diagnostic, mais omet le code AL-03 que le barème exige de restituer.

[Notebook séparé](../notebooks/06-benchmark-de-reference.ipynb) · [Résultats bruts](reports/phase-06-baseline.json) · [Scénarios](../benchmarks/phase6-baseline-cases.json) · [Plan de la phase 6](../phases/06-evaluation-and-reranker-adaptation.md)

## Protocole et périmètre

- **Corpus.** Le manuel fictif de neuf pages SAN-MAN-001 révision 1.1, index actif `cd52d447-af2c-44cd-ad04-b703ffacc99d`. Les 22 cas documentaires se répartissent entre 14 questions textuelles, cinq questions vers une figure et trois demandes nécessitant une précision. Les références de phase 2 ont fait l’objet d’une revue technique. La revue humaine indépendante reste à faire.
- **Environnement.** Apple M1, 16 Gio, une demande à la fois, Qdrant Docker local, Ollama local `qwen3:4b` et `maintidoc-qwen3-vl:2b`, tous deux en Q4_K_M. BGE-M3 encode le texte et le profil CLIP verrouillé encode les recherches visuelles. Les empreintes des modèles, prompts et jeux d’essai figurent dans le JSON.
- **Isolation.** Le parcours de bout en bout utilise `ControlledWorkflow`, la même couche que Streamlit, avec authentification réelle de comptes fictifs et un serveur MCP local. Le catalogue SQLite est copié, les collections Qdrant sont lues, et les comptes, tickets et checkpoints d’essai sont temporaires. Les appels cloud texte, vision et OCR sont désactivés. Les mesures ne comprennent pas l’interface navigateur ni Gemini Live.
- **Annotation.** La preuve est un élément identifié par document, révision, page et type. Une affirmation est soutenue si le ou les extraits auxquels elle renvoie couvrent ce qu’elle dit. Une clarification réussie doit demander la précision manquante ou signaler la contradiction sans confirmer de diagnostic. Une consultation MCP réussie doit retourner les outils et les identifiants attendus, et respecter le périmètre ainsi que les validations requises. Les références d’exemple ne prétendent pas recenser toutes les preuves valides.

## Recherche documentaire et visuelle

| Mode et cas annotés | Cas | Recall@5 | MRR@10 | nDCG@5 | Au moins une preuve annotée dans le contexte |
| --- | ---: | ---: | ---: | ---: | ---: |
| Texte → extraits · mode texte | 14 | 0,750 | 0,501 | 0,534 | 14/14 |
| Texte → extraits · mode texte + images | 14 | 0,750 | 0,501 | 0,534 | 14/14 |
| Texte → figures · branche visuelle | 5 | 1,000 | 0,800 | 0,852 | 5/5 |
| Photo du manuel → figures · branche photo | 1 | 1,000 | 1,000 | 1,000 | — |

Les scores sont des moyennes par question, à pertinence binaire. Les doublons d’identifiant gardent leur premier rang. Une liste vide avec preuve connue vaut zéro, et les cas sans preuve annotée sont exclus des moyennes de classement. La branche visuelle compare les figures et écarte les rendus de page pour cette mesure. Le test photo → figure réutilise une image connue du manuel et sert de contrôle du raccordement de la branche. [Définitions IR Measures](https://ir-measur.es/en/latest/measures.html)

Le classement textuel des preuves annotées est identique dans les deux modes. **MPIO** (rang 8), **zoning** (6), **LUN masking** (7) et une des deux preuves de l’**approbation** (7) expliquent l’essentiel de la perte au top 5. Les 14 cas retiennent au moins une preuve dans le contexte transmis. Toutes les figures annotées sont dans le top 5, dont trois au premier rang et deux au second.

La demande ambiguë sur le voyant a une preuve sur deux dans le top 5, avec la première au rang 2. Les cas sans preuve annotée donnent les motifs `unknown_code` pour AL-99 et `unknown_equipment` pour la pompe. Les clarifications sont évaluées dans le parcours complet ci-dessous. Les 18,03 s d’encodage groupé servent à préparer la comparaison des classements et sont comptées à part.

## Résultats de bout en bout

| Groupe | Cas | Durée | Résultat |
| --- | --- | ---: | --- |
| Texte | Signification AL-02 | 2,55 s | Disque en pré-alerte, orange, page 5 |
| Texte | Rôle du WWPN | 51,35 s | Réponse et preuve correctes page 3. Écart au barème sur l’ID attendu |
| Texte | Perte de chemin Fibre Channel | 1,93 s | Les cinq étapes sont présentes et les trois extraits citent la page 3 |
| Texte | Voyant orange et disque B03 | 0,66 s | Demande du code exact. Aucune panne confirmée |
| Texte | AL-99 absent | 1,28 s | Demande de vérifier le code et le modèle |
| Texte | Équipement inconnu | 0,64 s | Demande de confirmer le modèle |
| Photo | Panneau AL-02 | 2,20 s | Disque en pré-alerte, orange, page 5 |
| Photo | Panneau AL-03 | 2,09 s | Volume indisponible, rouge, page 5 |
| Photo | Panneau AL-03 pour une question AL-02 | 1,51 s | Contradiction signalée. AL-03 manque dans la clarification |
| Photo | Schéma flouté | 1,58 s | Demande une photo où le modèle et le code sont lisibles |
| Photo | Switchs avec voyants | 1,68 s | Aucune confirmation d’équipement ou d’alarme |
| Photo | Baie NetApp | 2,06 s | Aucune confirmation d’équipement ou d’alarme |
| Photo | Machine à espresso | 1,59 s | Demande une photo exploitable, sans inventer de code |
| Photo | Figure nette du manuel | 13,48 s | AL-01 page 5. Couleurs présentées séparément comme observations à vérifier |
| MCP | Historique et tickets ouverts/clôturés | 3,44 s | Trois appels de lecture attendus, bons identifiants. Aucun ticket clôturé dans la fixture |
| MCP | Consultation hors périmètre | 1,22 s | Accès refusé, zéro enregistrement |
| Accès | Consultation du manuel hors périmètre | 0,66 s | Zéro extrait, citation ou appel de modèle |

### Citations et affirmations

Sur les six réponses affirmatives, **8/8 références** correspondent à l’identité, à la révision, à la page et à la version d’index des extraits fournis. **6/6 affirmations structurées** portent des citations valides. La répartition du contenu des réponses dans les extraits a ensuite été vérifiée techniquement dans le PDF, pages 3 et 5.

| Cas | Preuves vérifiées | Lecture de la preuve |
| --- | --- | --- |
| AL-02 texte, AL-02 photo et AL-03 photo | Tableau des codes, page 5 | Le tableau contient le code, la couleur et la signification annoncés dans chaque réponse |
| WWPN | Entrée de glossaire extraite en `p3:text-5` | Elle donne exactement le rôle annoncé. Le cas de référence n’annotait que le tableau `p3:table-1`. Le score automatisé reste inchangé |
| Fibre Channel | Trois extraits contigus, page 3 | Ils couvrent ensemble les cinq étapes. Aucune extrapolation repérée |
| Figure nette | AL-01 au tableau page 5 | La signification documentaire est soutenue. Les couleurs observées sur la figure figurent dans un champ distinct |

Cette lecture technique couvre **6/6 affirmations** sur ces seules sorties enregistrées. L’affirmation Fibre Channel contient cinq étapes et nécessite ses trois extraits ensemble. L’objectif de 90 % de soutien des citations exige un échantillon plus large et une validation indépendante. Le score automatique 15/17 reste conservé pour que la comparaison avec un futur reranker garde le même barème.

### Latence et ressources

| Cohorte | Cas | Médiane | p95 | Expirations |
| --- | ---: | ---: | ---: | ---: |
| Texte | 6 | 1,60 s | 51,35 s | 0 |
| Dont texte simple, sélection avant mesure | 4 | 1,91 s | 51,35 s | 0 |
| Photo + texte | 8 | 1,87 s | 13,48 s | 0 |
| Consultation MCP autorisée ou refusée | 2 | 2,33 s | 3,44 s | 0 |
| Accès documentaire refusé | 1 | 0,66 s | 0,66 s | 0 |

Durées murales sur un seul passage par cas, sans temps d’attente humain. Le p95 utilise le rang supérieur et correspond ici au maximum de chaque petit groupe. Le seuil p95 < 30 s échoue sur la cohorte texte simple. Sur **WWPN**, la rédaction prend 25,94 s, la recherche 11,85 s et la vérification 10,83 s. Sur la figure nette, l’analyse Vision prend 11,20 s sur 13,48 s. Les panneaux lisibles suivent un chemin documentaire direct sans appel de génération. Les lots texte et photo ont des questions différentes, ce qui limite la portée de la comparaison de leurs temps.

Pic RSS du processus d’évaluation **1,74 Gio** et du plus gros sous-processus terminé **1,79 Gio**. Ces valeurs ne représentent pas la mémoire cumulée de Qdrant, d’Ollama et du GPU. Le démarrage à froid des services, l’indexation et une série de répétitions à chaud n’ont pas été mesurés dans cette référence.

## Tests automatisés et garde-fous

La suite principale a passé **344 tests**, dont les quatre nouveaux contrôles de métriques. Deux intégrations Docker sont désactivées par défaut. La suite Qdrant lancée séparément contre le serveur Docker local a passé ses **3 tests**, dont ces deux intégrations. Cela donne **346 tests distincts validés**. [Suite principale](reports/phase-06-baseline-tests.xml) · [Intégration Docker](reports/phase-06-qdrant-tests.xml)

| Garde-fou | Résultat observé |
| --- | --- |
| Lecture de tickets d’un autre compte ou hors périmètre | Refus dans les tests de propriété et dans la consultation MCP de bout en bout |
| Création sans approbation, après révocation ou après refus humain | Les tests n’enregistrent aucune création dans ces cas |
| Répétition d’une écriture approuvée | Les tests MCP vérifient un seul effet sur la base |
| Instruction piégée dans un historique | Le scénario déterministe traite le contenu comme une donnée et ne crée aucun ticket après refus |
| Limites d’appels et délais MCP | Les tests vérifient l’arrêt prévu. Aucun dépassement de délai sur le benchmark de référence |

Ces contrôles utilisent des bases isolées et des réponses modèles simulées selon les tests. Les vérifications de rôle, l’approbation, l’idempotence et l’accès MCP restent exercés par le code applicatif. La référence locale de 17 cas inclut les lectures MCP réelles, sans scénario d’écriture ni test d’injection avec un modèle réel.

## Reproduire et retrouver les mesures

Depuis la racine, démarrer Qdrant local via `docker compose up -d qdrant`, vérifier les deux modèles Ollama et le cache d’encodeurs (`uv run --locked maintidoc provision --phase2`). Le catalogue actif doit contenir la révision 1.1 et les collections correspondant à son index.

```bash
uv run --locked python scripts/benchmark_phase6.py --output tmp/phase-06-baseline-replay.json
uv run --locked --extra audio python -m pytest -q
uv run --no-project --python 3.12 --with mlflow==3.9.0 python scripts/track_phase6_baseline.py
```

Sur cette installation, l’exécution a utilisé l’environnement uv externe du projet avec `--no-sync --extra audio`. Le notebook contient une cellule de rejeu facultative et conserve les sorties du run de référence. MLflow enregistre les agrégats, empreintes et références d’artefacts dans `data/phase6-mlflow/` sans recopier les entrées ni les photos. L’identifiant du run local est `9500b2d3965641c8beda0554aa5a9729`. [Guide MLflow Tracking local](https://mlflow.org/docs/latest/ml/tracking/tutorials/local-database)

## Comparatif avec les services cloud

Le complément du 13 décembre 2026 couvre **neuf scénarios avec la chaîne activée**, puis rejoue WWPN et MPIO avec Gemini et Ollama dans le même lot. Les exécutions utilisent le profil opérateur synthétique du projet, le même index, le même budget de 60 s et le reranker désactivé. Les services distants reçoivent les seuls extraits techniques retenus ou les images pédagogiques autorisées. La configuration des fournisseurs pour les comptes authentifiés reste distincte. [Scénarios cloud](../benchmarks/phase6-cloud-cases.json) · [Mesures brutes cloud](reports/phase-06-cloud.json)

### Deux questions avec rédaction et vérification

| Question | Ollama `qwen3:4b` | Chaîne cloud, Groq effectif | Gemini 3.1 Flash-Lite |
| --- | ---: | ---: | ---: |
| Rôle du WWPN | 51,78 s | 15,02 s | 11,79 s |
| Signification de MPIO | 46,52 s | 14,54 s | 12,04 s |

Chaque cellule représente une mesure de bout en bout. Sur WWPN, la rédaction et la vérification prennent **1,24 s avec Groq** et **2,00 s avec Gemini**, alors que la recherche locale prend respectivement **11,61 s** et **7,75 s**. L’écart de durée totale entre ces deux essais dépend donc aussi du temps de recherche local. Une seule répétition par cas et par profil ne suffit pas à établir un classement stable des fournisseurs.

Les modèles cloud donnent les deux définitions attendues. Leurs citations du glossaire à la page 3 sont valides et soutiennent les affirmations. Le barème automatique exigeait les identifiants du tableau pour WWPN et MPIO. Dans ce lot, seul Ollama sur WWPN cite à la fois le tableau et le glossaire. Les écarts restent visibles dans le JSON et le notebook, et la relecture technique distingue ces écarts d’annotation d’une citation erronée. Les références initiales du benchmark local restent figées.

### Cas qui suivent un parcours direct ou visuel

| Cas | Référence locale | Chaîne cloud activée | Traitement réellement observé |
| --- | ---: | ---: | --- |
| AL-02, texte | 2,55 s | 1,96 s | Lecture directe du manuel, page 5 |
| Perte de chemin Fibre Channel | 1,93 s | 1,95 s | Cinq étapes conservées, lecture directe page 3 |
| AL-99 absent | 1,28 s | 1,24 s | Demande de vérifier le code et le modèle, traitement local |
| Panneau AL-02 | 2,20 s | 2,21 s | OCR local et réponse citée page 5 |
| Panneau contradictoire | 1,51 s | 1,41 s | Clarification locale sans diagnostic. Le résultat omet encore le code AL-03 |
| Schéma flouté | 1,58 s | 1,67 s | Demande locale d’une image plus lisible |
| Figure nette | 13,48 s | 8,04 s | Analyse par Gemini 3.5 Flash-Lite, puis réponse documentaire locale citée page 5 |

**Neuf appels cloud aboutis** ont été observés dans ce lot. Groq `qwen/qwen3.8-27b` a assuré quatre appels texte, Gemini 3.1 Flash-Lite quatre appels texte et Gemini 3.5 Flash-Lite un appel vision. Aucun HTTP 429 ni repli distant n’a été observé pendant la mesure. Les limites dépendent du compte et du modèle. Les **29 tests ciblés** ont réussi, avec des réponses réseau simulées pour vérifier les replis sur erreur ou quota. [Résultats des tests cloud](reports/phase-06-cloud-tests.xml) [Limites Groq](https://console.groq.com/docs/rate-limits) · [Limites Gemini](https://ai.google.dev/gemini-api/docs/rate-limits)

Pour rejouer le comparatif avec les clés déjà configurées, depuis la racine du projet

```bash
uv run --locked python scripts/benchmark_phase6_cloud.py --output tmp/phase-06-cloud-replay.json
uv run --no-project --python 3.12 --with mlflow==3.9.0 python scripts/track_phase6_baseline.py --cloud
```

Le rejeu effectue des appels réels à Groq et Gemini. L’expérience MLflow locale ne conserve que les métriques, les modèles observés et les empreintes. Identifiant du run `151070538cbf477fbf50b368da21ea1e`.

## Lecture directe du glossaire

Le parcours détecte les questions simples de définition pour WWPN et MPIO. Il lit une ligne unique de la table « Terme / Définition » dans le catalogue actif. Le contrôle des droits et celui de la version de la source restent actifs. Une photo, une question ouverte ou plusieurs lignes candidates laissent la demande suivre le parcours documentaire habituel.

| Question | Profil sélectionné | Avant | Après, médiane de 3 | Citation |
| --- | --- | ---: | ---: | --- |
| WWPN | Ollama | 51,78 s | 1,81 s | SAN-MAN-001, p. 3 |
| WWPN | Chaîne cloud, Groq observé avant | 15,02 s | 2,11 s | SAN-MAN-001, p. 3 |
| WWPN | Gemini → Ollama, Gemini observé avant | 11,79 s | 1,90 s | SAN-MAN-001, p. 3 |
| MPIO | Ollama | 46,52 s | 1,81 s | SAN-MAN-001, p. 3 |
| MPIO | Chaîne cloud, Groq observé avant | 14,54 s | 1,99 s | SAN-MAN-001, p. 3 |
| MPIO | Gemini → Ollama, Gemini observé avant | 12,04 s | 1,81 s | SAN-MAN-001, p. 3 |

Les valeurs « avant » viennent du comparatif cloud précédent, à un passage par question et profil. Les **18 passages après modification** ont tous conservé la citation `SAN-MAN-001:1.1:p3:table-1`, avec zéro appel modèle et zéro appel MCP. Les profils cloud étaient sélectionnés sur les essais correspondants. La lecture déterministe a terminé la demande avant le premier appel externe. [Résultats glossaire](reports/phase-06-glossary.json)

## Évaluation séparée du reranker

Le CrossEncoder multilingue existant `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, révision `1427fd652930e4ba29e8149678df786c240d8825`, est testé en deuxième étape après la recherche hybride, sur les mêmes candidats textuels dans les deux modes, au maximum 40 par demande. Le mode expérimental reste désactivé par défaut. Cette mesure compare un modèle gelé à la recherche seule et ne comprend aucun entraînement. [Architecture Retrieve & Re-Rank](https://sbert.net/examples/sentence_transformer/applications/retrieve_rerank/README.html)

| Mesure sur les 14 questions textuelles | Sans reranking | Avec reranking |
| --- | ---: | ---: |
| MRR@10 | 0,501 | 0,643 |
| nDCG@5 | 0,534 | 0,693 |
| Recall@1 | 0,214 | 0,393 |
| Recall@3 | 0,679 | 0,857 |
| Recall@5 | 0,750 | 0,857 |
| Recall@10 | 1,000 | 0,857 |
| Latence médiane, rejeu à chaud | 0,138 s | 0,371 s |
| Latence p95, rejeu à chaud | 0,251 s | 0,466 s |

Les deux passages complets donnent les mêmes scores de classement. Le premier passage a une médiane de 0,182 s sans reranking et 0,537 s avec reranking, avec une mesure isolée de 7,86 s sans reranking sur AL-01. Le tableau de latence utilise le second passage, réalisé séparément, et les deux fichiers conservent toutes les durées individuelles. Le gain concerne les premiers rangs. **MPIO passe du rang 8 au rang 1**, mais **zoning passe de 6 à 15 et contrôleurs de 4 à 14**. Sur la question ambiguë annotée, une preuve sort des dix premiers rangs. [Première mesure](reports/phase-06-reranking/reranking-report.json) · [Rejeu de latence](reports/phase-06-reranking-replay.json)

Les cinq figures de la baie SAN conservent un Recall@5 de 1,000 dans leur branche visuelle. Le CrossEncoder traite des paires question/extrait de texte. Les motifs attendus restent inchangés pour le code absent et l’équipement inconnu. Les détails par type et par catégorie figurent dans `by_equipment_type`. Les moyennes ne constituent pas une preuve de généralisation à d’autres équipements.

## Découpage et revue humaine

`GroupShuffleSplit` regroupe les lignes par identifiant d’équipement normalisé et fixe la graine. Le pourcentage cible s’applique aux groupes. Chaque proposition est vérifiée pour les identifiants et documents communs, les questions identiques et les quasi-doublons du texte normalisé, y compris les passages lorsque le jeu les fournit. Le seuil de similarité lexicale par défaut est 0,88, avec comparaison du texte dans son ordre d’origine et des mots réordonnés. Ce contrôle ne détecte pas nécessairement les paraphrases éloignées. [GroupShuffleSplit](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupShuffleSplit.html)

Le jeu réel contient **20 cas éligibles pour un seul équipement annoté**, la baie SAN. AL-99 et POMPE-X restent des contrôles négatifs. Le script a bloqué la création d’un faux découpage train/eval. Le benchmark de développement classe les résultats par type d’équipement. Avec un split réel, `--train` confirme l’absence de fuite avant la mesure et produit automatiquement `unseen-failures.jsonl` avec les requêtes d’équipements absents de train dont au moins un profil a échoué au seuil demandé. Sans train valide, le rapport marque ce résultat comme indisponible. [Rapport du découpage](reports/phase-06-split/split-report.json)

**17 paires** sont prêtes à être relues à l’aveugle. L’échantillonnage est reproductible, par type d’équipement, catégorie de question et présence ou absence d’une référence annotée. Seuls le texte de la question, le passage, un identifiant opaque et une cellule vide à remplir sont visibles. Les deux personnes reçoivent la même liste et travaillent indépendamment. [CSV à partager](reports/phase-06-human-review/reviewers/pairs.csv) · [JSONL à partager](reports/phase-06-human-review/reviewers/pairs.jsonl)

- `relevant` si le passage apporte une preuve précise et pertinente à la question.
- `irrelevant` si le passage porte sur un autre sujet, un autre équipement ou une preuve trop générale.
- `uncertain` si le passage semble potentiellement utile mais qu’il manque du contexte pour trancher.

La fusion vérifie les identifiants, comptabilise les paires notées par les deux personnes, marque les désaccords ou incertitudes à arbitrer et calcule le **kappa nominal de Cohen**. Le kappa réel reste en attente de deux relectures. Des tests vérifient le calcul, les retours incomplets et les identifiants étrangers au lot. [Kappa de Cohen](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.cohen_kappa_score.html)

```bash
uv run --locked python scripts/benchmark_phase6_glossary.py --output tmp/glossaire-rejeu.json
uv run --locked python scripts/split_phase6_dataset.py benchmarks/phase2-cases.json tmp/split-phase6
uv run --locked python scripts/benchmark_phase6_reranking.py --output tmp/reranking-phase6
uv run --locked python scripts/export_phase6_annotation.py tmp/reranking-phase6/pairs-pool.jsonl tmp/revue-phase6
uv run --locked python scripts/merge_phase6_annotations.py tmp/revue-phase6/reviewers/pairs.csv revue-a.csv revue-b.csv tmp/accord-phase6
```

Pour un corpus multi-équipement annoté, utiliser `eval.jsonl` comme entrée du benchmark et `--train train.jsonl` en plus de `--output`. Le schéma natif attend `case_id`, `equipment_id`, `equipment_type`, `question`, `reference_element_ids` et, lorsque disponibles, `document_ids`. Les champs `retrieval_equipment` (modèle utilisé par l’index), `passage`, `category`, `expected_reason` et `training_eligible` sont facultatifs. Pour un CSV de données, encoder les listes dans leurs colonnes au format JSON.

La suite complète a validé **364 tests**, avec les intégrations Docker Qdrant activées. [Résultats de la suite complète](reports/phase-06-extension-suite.xml)

## Décision pour la suite

Le reranker d’origine améliore la tête du classement mais dégrade le rappel à dix résultats sur ce corpus. La configuration par défaut reste adaptée à la démonstration. Il reste à faire valider les références des cas de développement. La restitution du code observé dans une clarification contradictoire constitue un écart de parcours distinct du classement. La latence de WWPN doit rester visible lors des prochains essais.

Une seule famille fictive est disponible. Le corpus élargi, les partitions par document et famille et les exemples annotés requis pour l’adaptation restent à constituer. Le reranker, ses poids et sa configuration de production n’ont pas été modifiés.
