# Phase 3 - Orchestration contrôlée

Livrée le 19 novembre 2026. Le [notebook dédié](../notebooks/03-orchestration-controlee.ipynb) est un parcours exécutable et expliqué en français. Le [rapport des phases 1 à 3](reports/maintidoc-phases-01-02-03-approche-et-outils.pdf) explique le problème, l’approche et les choix techniques.

Ce guide décrit la livraison de la phase 3. Le [notebook des deux agents](../notebooks/04-agents-documentaire-maintenance.ipynb) présente la préparation de brouillons ajoutée ensuite au même workflow.

Le workflow actuel attribue la rédaction à l’agent documentaire et le contrôle des affirmations à l’agent vérificateur. Le vérificateur utilise la passe modèle déjà prévue et retourne un verdict `APPROVED`, `UNCERTAIN` ou `REJECTED`. Une réponse incertaine ou rejetée est bloquée avant affichage ou transmission à la maintenance. Pour chaque affirmation textuelle, le rapport doit identifier au moins une ligne exacte de la source citée. Un rapport incomplet ou une citation inventée bloque la publication. La lecture directe d’un tableau ou d’une procédure conserve ses contrôles déterministes et utilise zéro appel au modèle.

## But et périmètre

La phase 1 organise et conserve les sources. La phase 2 recherche et vérifie une réponse. La phase 3 choisit explicitement quand appeler ces services, demander une précision ou s’arrêter. Elle ajoute un workflow LangGraph, pas une équipe d’agents autonomes. Les demandes d’historique et de ticket retournent une indisponibilité typée ; aucun MCP, ticket, pilotage d’équipement ou login de production n’est implémenté.

## Graphe

```mermaid
flowchart TD
  V[Valider accès et équipement] --> I[Identifier intention]
  I --> L[Lire le tableau pour un code exact]
  L --> C
  L --> R
  L --> Q
  I --> R[Rechercher - Phase 2]
  R --> A[Examiner les preuves]
  A --> G[Générer et revoir - Phase 2]
  G --> C[Vérifier réponse et sources actuelles]
  C --> F[Terminer]
  V --> Q[Demander une précision]
  I --> Q
  A --> Q
  G --> Q
  Q --> W[Checkpoint et attente]
  W -->|réponse autorisée| V
  I --> T[Outil futur indisponible]
  T --> F
  V -->|échec typé| F
  R -->|échec typé| F
  A -->|absence de preuve| F
  G -->|échec typé| F
```

Le graphe exact est exporté par le notebook dans `data/notebook_explanations/phase-03/phase-03-workflow.mmd`. Tout nœud contrôlé peut s’arrêter sur budget, annulation ou erreur. La politique d’intention est déterministe : elle limite les opérations disponibles au lieu de laisser le modèle choisir une fonction arbitraire.

Une question texte qui demande uniquement la signification d’un code, comme « Que signifie AL-02 ? », peut passer par la lecture directe du tableau. Une ligne unique du manuel actif doit correspondre au code et au modèle confirmé. Le workflow reprend le sens, l’état documentaire et la citation depuis cette ligne, puis recontrôle le périmètre des sources. Streamlit affiche l’étape **Lecture du tableau des alarmes**. Les demandes d’explication et les sources en prose passent par la recherche et la revue habituelles. Un code absent, plusieurs lignes correspondantes ou un désaccord sur le modèle entraînent une demande de précision.

## Modules et état

| Fichier | Responsabilité |
|---|---|
| `workflow_contracts.py` | Principal local, limites, clarification, frontière des outils et état typé |
| `workflow.py` | Graphe, propriété des demandes, interruptions, compteurs et checkpoints |
| `workflow_backend.py` | Sous-processus borné et protocole JSON sans exécuteur de commandes générique |
| `workflow_worker.py` | Adaptation des services Phase 2, mesure des appels et une relance transitoire au plus |
| `workflow_ui.py` | Travail en arrière-plan, progression, reprise, annulation et affichage des preuves |
| `prompts/workflow_policy_v1.json` | Politique versionnée, contexte retenu, options d’inférence et limites normales |

L’état contient l’ID de demande et d’exécution, le principal fourni par l’adaptateur, la question, une référence de photo temporaire, les preuves et leur empreinte, les compteurs, les versions et la réponse. `execution=waiting_for_clarification` décrit une pause du workflow ; `response.status=needs_clarification` est le statut de sa réponse utilisateur.

Les frontières `FutureToolRequest` réservent `equipment_history`, `ticket_draft` et `human_approval`, avec `availability=unavailable_phase_3`. Aucun appel externe n’est exécuté. Une clarification accepte seulement `equipment` et `details` ; elle ne peut pas ajouter des groupes ou choisir une fonction.

## Reprise durable et isolation

Dans l’application, les checkpoints LangGraph et le contrôle des demandes résident dans `data/workflow/workflow.sqlite3`. Une connexion dédiée au checkpointer est distincte de celle des compteurs : les sauvegardes LangGraph peuvent se produire en arrière-plan. Un verrou d’initialisation local protège la création simultanée du schéma/WAL. Le profil est destiné à macOS/Linux et à la démonstration locale.

Une reprise exige le même sujet et le même code de session locale, plus l’ID explicite de demande. Le code de session est une capacité locale à conserver ; il ne constitue pas un login de production. Les groupes proviennent toujours de l’adaptateur. Une demande n’est jamais chargée comme la « dernière conversation globale ».

À la reprise, les preuves précédentes sont abandonnées, les droits et l’équipement sont revérifiés et une nouvelle recherche est effectuée. L’ID de la question et les compteurs cumulés sont conservés. Les précisions sont ajoutées au contexte borné. Un changement administratif pendant la génération invalide la réponse. Une consultation ultérieure recontrôle le périmètre avant de montrer une réponse factuelle.

Une clarification de contradiction ne modifie pas elle-même le corpus ni l’autorité d’une révision. Si le conflit reste dans les sources autorisées, le graphe redemande un contexte puis s’arrête à sa limite ; il ne choisit pas arbitrairement quelle source est vraie.

## Budgets et annulation

Le profil normal utilise **120 secondes cumulées (60 jusqu’au 24 décembre 2026) de travail automatique, six appels modèle maximum, une seule relance transitoire et trois clarifications**. L’attente humaine est exclue, mais les recherches et appels effectués avant la pause restent comptés à la reprise. Une sortie mal formée ou une citation invalide n’entraîne pas de boucle de régénération.

Le parent contrôle une échéance monotone à travers les nœuds. Les étapes lourdes `inspect`, `retrieve` et `answer` sont exécutées par un programme enfant fixe, sans shell et sans code choisi par le modèle. Le parent lit un protocole non bloquant, compte les tentatives avant leur résultat et termine le processus au délai ou à l’annulation. La fermeture de la connexion d’inférence accompagne cet arrêt ; l’arrêt local n’est pas une garantie de libération instantanée de toute mémoire du serveur Ollama. Un court délai de nettoyage du processus explique le léger dépassement de mesure autour de 60 secondes.

Une relance ne concerne que les erreurs transitoires reconnues (429, 5xx ou timeout de transport), dans les limites de temps et d’appels restantes. Un modèle absent, une sortie invalide ou une source non autorisée n’est pas réessayé automatiquement.

Le worker utilise un contexte textuel de 2 400 caractères, quatre éléments au plus et une image source au plus. Les lignes complètes des tables correspondant à un code exact sont privilégiées sans changer leurs identifiants. Ce budget, versionné, est propre à l’orchestrateur : ce n’est pas une réévaluation du benchmark de Phase 2. Le format et les contrôles Phase 2 restent appliqués. L’inférence est limitée à 900 tokens de sortie par appel, contexte 8 192, température 0.

Pour une question texte sur les contrôles ou les étapes d’une procédure, le worker recherche les blocs numérotés qui suivent immédiatement un titre déjà retenu. Si le titre et la liste tiennent dans le budget, il les transmet ensemble. Chaque bloc garde son identifiant et sa page, et le worker vérifie que les sources sont toujours actives et autorisées.

Une demande de contrôles telle que « Quels contrôles faire après une perte de chemin Fibre Channel ? » passe d’abord par une lecture directe des textes indexés. Une procédure unique du bon équipement, une numérotation continue et un repère explicite de fin sur la même page sont requis. Le workflow affiche les étapes et leurs citations sans appel à Ollama. Une correspondance absente ou ambiguë renvoie vers la recherche habituelle. Si la procédure est identifiée mais que la fin reste incertaine, le workflow demande une précision avant d’afficher ses étapes. Le [rapport de validation](reports/validation-phases-02-03.md) inclut un exemple avec une étape éloignée.

La configuration accepte un profil de laboratoire explicite jusqu’à 600 secondes ; **la sélection initiale de l’application reste le profil standard, désormais de 120 secondes**. Le rapport distingue ces profils. Il n’y a pas de prolongation automatique après un appel lent.

Dans l’interface, le sélecteur **Budget de traitement automatique** propose désormais Standard (120 secondes, sélection initiale), Local Qwen (180 secondes) et Long (300 secondes). Sur ce Mac, choisir explicitement Local Qwen pour laisser le temps à une réponse et à sa revue. Un délai plus long n’est pas une garantie de succès. Ce choix s’applique aux nouvelles demandes uniquement ; la reprise d’une clarification conserve sa limite enregistrée. Une demande terminée par `deadline_exceeded` doit être relancée avec un nouvel ID, et non reprise en prolongeant son échéance. Le téléchargement JSON contient les limites effectives.

Le notebook expose `WORKFLOW_SECONDS`. Son parcours réel utilise un profil local de 180 secondes affiché dans la cellule de configuration ; fixer cette variable à 60 permet de reproduire le profil standard. Les protections et la limite de six appels restent identiques.

## Échecs

| Situation | Traitement |
|---|---|
| Entrée invalide | Refus Pydantic avant la création d’une demande ou l’appel d’un modèle |
| Session étrangère/expirée | Refus sans retourner le checkpoint |
| Sources inaccessibles | `inaccessible_sources`, sans affirmation |
| Absence de preuve | `no_evidence`, réponse `insufficient_evidence` |
| Équipement/code inconnu ou contradiction | Clarification bornée |
| Modèle indisponible | `model_unavailable` |
| Sortie mal formée | `malformed_output` |
| Citation, identité ou revue invalide | `citation_failure` |
| Sources/droits changés | `stale_sources` |
| Délai/appels épuisés | `deadline_exceeded` / `model_call_budget` |
| Annulation | `cancelled`, aucune reprise autorisée |
| Arrêt inattendu du worker | `worker_failed`, pas de résultat partiel validé |

Après un crash pendant du travail actif, le bail d’exécution empêche un deuxième lancement simultané sur le même ID. Une fois le bail expiré, une consultation signale l’interruption ; elle ne relance pas automatiquement une génération potentiellement déjà effectuée. Créer une nouvelle demande. La reprise durable automatisée concerne les pauses de clarification.

## Confidentialité et expiration

Les traces de transitions n’enregistrent ni question brute, ni photo, ni secret, ni prompt complet. Elles contiennent les noms de nœuds, durées, compteurs, versions et codes d’échec. Les checkpoints nécessaires à la reprise contiennent cependant la question et des extraits : ils sont locaux, **non chiffrés**, avec dossier `0700` et base `0600`. La protection renforcée relève de Phase 5.

Photos et checkpoints expirent au plus tard 24 heures après création. L’accès est refusé après expiration ; la suppression a lieu au prochain appel de nettoyage ou à l’ouverture du service. Une photo est aussi supprimée à la fin d’une demande ou lors de son annulation. Aucun ordonnanceur d’effacement permanent n’a été ajouté. Les fichiers de tests/rapports explicitement exportés par l’utilisateur ne sont pas supprimés par ce TTL.

## Interface et reproductibilité

Lancer Docker Qdrant puis `uv run streamlit run app.py`. Choisir **Orchestration contrôlée**. L’interface actualise l’étape active et son chronomètre chaque seconde. Le tableau **Temps par étape** distingue la recherche, l’analyse d’image lorsqu’elle a lieu, la rédaction et la revue des sources. Il conserve la durée d’une étape interrompue par un délai ou une annulation. Le résultat JSON inclut ces durées dans `progress`. La **Trace technique** conserve les étapes du graphe. Une seule tâche lourde est active à la fois sur ce Mac de 16 Go. L’attente dans la file ne commence pas le budget de travail.

Une demande de confirmation d’alarme sur photo passe par `photo_check` avant la recherche vectorielle. Si le modèle ou le code affiché ne peut pas être lu, l’interface invite à joindre une photo lisible dans une nouvelle demande. Les cas mesurés et les deux écrans de simulation sont dans le [benchmark Vision](reports/phase-02-vision-early-check-benchmark.json).

Pour reprendre après redémarrage, ouvrir **Reprise après redémarrage**, saisir le code de session sauvegardé et l’ID de demande, puis fournir la clarification. Le changement de question/session retire l’ancien affichage et annule son travail. Les doublons du même ID sont refusés. Le parcours manuel de Phase 2 reste disponible.

```bash
uv sync --locked
docker compose up -d --wait qdrant
MAINTIDOC_TEST_QDRANT_URL=http://127.0.0.1:6333 uv run pytest -q
uv run python scripts/check_phase3.py
# Essai séparé, explicitement hors profil normal :
uv run python scripts/check_phase3.py --seconds 180 --output docs/reports/phase-03-real-lab.json
```

Le script utilise `data/phase2-validation`, déjà indexée sur cette machine. Sur une installation vierge, la préparer avec `uv run maintidoc --data-dir data/phase2-validation ingest` après le provisioning.

## Résultats et limites observés

- Tests déterministes : réponse directe, contexte manquant, reprise dans un processus distinct, session étrangère, droits modifiés, sources absentes/contradictoires, sortie/citation invalide, budget, annulation, expiration, outils indisponibles et changement de question dans Streamlit.
- Les tests de délai et d’annulation terminent un vrai sous-processus lent ; une sortie partielle ne peut pas bloquer la lecture et contourner le délai.
- [Essai réel normal](reports/phase-03-real-default.json) : arrêt à environ 60 secondes, sans réponse factuelle partielle.
- [Essai réel laboratoire](reports/phase-03-real-lab.json) : réponse sourcée AL-01 avec Qwen3:8b en environ 121 secondes, deux appels et citations page 5. Ce résultat ne respecte pas le budget standard et n’est pas présenté comme tel.

Après le passage du modèle par défaut à `qwen3:4b`, le même parcours texte a répondu en environ 76 secondes dans un essai avec le profil de 180 secondes. Une réponse complète en 60 secondes reste à démontrer sur ce Mac. Le contrôle de la limite fonctionne. La revue sémantique reste automatique et faillible ; il n’y a pas de revue humaine indépendante, de garantie de diagnostic ou d’évaluation générale. La photo n’a pas été réévaluée en réel dans cette phase ; elle conserve le helper borné de Phase 2.

APIs vérifiées dans les sources primaires : [LangGraph, interruptions](https://docs.langchain.com/oss/python/langgraph/interrupts), [StateGraph](https://docs.langchain.com/oss/python/langgraph/graph-api), [SqliteSaver](https://reference.langchain.com/python/langgraph.checkpoint.sqlite/SqliteSaver). Versions installées figées dans `uv.lock` : LangGraph 1.2.22, checkpoint-sqlite 3.1.3 et LangChain Core 1.8.3.
