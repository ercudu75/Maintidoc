# Phase 7 — Déploiement local et restauration sous Kiri

**Deux profils locaux vérifiés.** Ollama tourne sur le Mac et Qdrant sous Kiri. Streamlit peut tourner sur le Mac (port 8501) ou dans Kiri (port 18501 par défaut). Les deux profils utilisent la même entrée d’application et les mêmes règles de session. Le profil par défaut utilise les traitements locaux et laisse le reranker expérimental désactivé. MLflow permet de consulter les résultats de phase 6. [Plan de phase 7](../phases/07-deployment-and-final-product.md) · [Guide de démo](demo-guide.md) · [Notebook exécuté](../notebooks/07-deploiement-kiri-et-restauration.ipynb)

## Résultat de la restauration

Le 13 décembre 2026, Qdrant 1.20.0 a été restauré sous **Kiri 0.3.2** avec un projet Compose séparé et le port HTTP local 16333. Le Qdrant utilisé au quotidien était déjà sous Kiri sur 6333. Le test a copié les deux collections du catalogue actif de MaintiDoc. [Mesures et empreintes](reports/phase-07-qdrant-recovery.json)

| Contrôle | Résultat |
| --- | --- |
| Démarrage du projet de récupération | 6,15 s |
| Restauration des snapshots | 2,63 s |
| Redémarrage jusqu’au retour de la disponibilité | 0,22 s |
| Recréation du conteneur avec le même volume | 5,81 s |
| Données vérifiées après chaque opération | **468 points**. IDs, vecteurs et métadonnées identiques |
| Recherche avec le catalogue SQLite restauré | Tableau et figure retrouvés en page 5. Le groupe hors périmètre ne reçoit aucun résultat |
| Vérification du serveur source | Empreintes des vecteurs et du catalogue inchangées |

La sauvegarde locale comprend deux snapshots d’environ 360 Mio au total, plus environ 28 Mio pour le catalogue et ses fichiers. Les collections et le catalogue forment une seule unité de restauration. Le script revérifie le contenu source après la capture. Effectuer les sauvegardes de livraison en période sans ingestion. [Snapshots Qdrant](https://qdrant.tech/documentation/snapshots/) · [Volumes Kiri](https://docs.runkiri.com/docker/storage/)

## Installer et démarrer

Prérequis de la démo. Kiri sur macOS Apple Silicon, Python 3.12, uv, Tesseract et Ollama installé sur le Mac. Le contexte Kiri est explicite pour chaque commande Compose. [Installation Kiri](https://docs.runkiri.com/kiri-runtime/install/) · [Compose sous Kiri](https://docs.runkiri.com/docker/compose/) · [Synchronisation verrouillée uv](https://docs.astral.sh/uv/concepts/projects/sync/)

Depuis la racine du projet, avec Ollama disponible

```sh
docker --context kiri compose up -d --wait qdrant
uv sync --locked --no-dev --extra audio
ollama pull qwen3:4b
ollama pull qwen3-vl:2b
uv run --locked --no-dev --extra audio maintidoc provision --phase2 --vision
uv run --locked --no-dev --extra audio maintidoc provision-audio
uv run --locked --no-dev --extra audio maintidoc ingest
uv run --locked --no-dev --extra audio python -m maintidoc.identity bootstrap --email admin@example.com
scripts/start_phase7_demo.sh
```

Sur une installation déjà initialisée, le démarrage des services suffit. L’interface s’ouvre à `http://127.0.0.1:8501/`. Le guide de démo décrit une copie de travail et des comptes fictifs pour la présentation. [Variables facultatives](../.env.example)

Sur le Mac M1 mesuré, le profil dispose de 16 Gio. Les modèles Ollama représentent environ 4,4 Go déclarés par Ollama. Les quatre profils de recherche observés totalisent environ 4,5 Go dans le cache Hugging Face et les poids audio 201 Mio. Le plus gros processus Python de l’essai de démo a atteint environ 134 Mio de RSS. Cette mesure n’inclut pas les processus Ollama, Kiri ou le navigateur. [Empreintes et tailles Ollama](reports/phase-07-readiness.json)

## Vérifier et dépanner

```sh
uv lock --check
docker --context kiri compose ps
curl -fsS http://127.0.0.1:6333/readyz
uv run --locked --no-dev --extra audio python scripts/check_phase7_ready.py --web http://127.0.0.1:8501
MAINTIDOC_TEST_QDRANT_URL=http://127.0.0.1:6333 uv run --locked --extra audio python -m pytest -q
```

Le contrôle distingue Qdrant, Ollama, les modèles, le catalogue, Tesseract et Streamlit. Il renvoie un échec si un prérequis manque. Le point `/_stcore/health` vérifie le serveur web et le contrôle Chrome vérifie séparément la connexion et la consultation des sources. En cas de panne Qdrant, vérifier le contexte, le port et le volume. Pour un modèle absent, comparer les noms affichés au profil d’installation. [Point de santé Streamlit](https://docs.streamlit.io/deploy/tutorials/docker)

Pour observer le profil local, utiliser le contrôle de disponibilité, `docker --context kiri stats --no-stream` et les temps par étape dans Streamlit. L’état d’une demande est associé à son identifiant. Les rapports de déploiement contiennent des résultats et des durées sur des comptes fictifs. Les secrets restent dans les configurations locales.

## Sauvegarde, restauration et retour arrière

Créer une sauvegarde vérifiée et un projet de récupération séparé. Le port gRPC de cette instance est le port HTTP + 1.

```sh
uv run --locked --no-dev --extra audio python scripts/check_phase7_qdrant_recovery.py \
  --backup data/backups/phase07-nouvelle-copie \
  --project maintidoc-phase07-recovery-nouvelle-copie \
  --port 16433 --output tmp/phase07-recovery.json
```

Le test exige une destination vide, protégée par une adresse de boucle locale et des ports différents de ceux du Qdrant principal. Pour reprendre une sauvegarde existante, utiliser le catalogue et les fichiers de `library/` du même dossier, démarrer un Qdrant vide de version compatible et charger les snapshots avec `priority=snapshot` et leurs sommes SHA-256 indiquées dans `backup-manifest.json`. Vérifier la disponibilité, la lecture et le refus d’accès sur cette copie avant tout basculement. [API d’import Qdrant](https://api.qdrant.tech/api-reference/snapshots/recover-from-uploaded-snapshot)

**État métier.** Sauvegarder à part les comptes, tickets et checkpoints pendant que l’application est arrêtée ou inactive, avec des copies SQLite cohérentes. Le test a rouvert un brouillon après redémarrage du workflow, l’a approuvé une fois, puis a vérifié dans une copie des trois bases que le ticket était conservé et que l’ancienne décision ne rejouait aucune écriture. Pour reprendre un état métier plus ancien, rapprocher d’abord les tickets déjà traités et invalider les sessions et approbations en attente avant de rouvrir le service.

**Retour arrière.** Conserver ensemble le code, le lockfile, les prompts, les versions de modèles et les artefacts d’index de la version sélectionnée. Vérifier l’ancienne version restaurée dans une instance isolée avant de changer l’instance servie. La base métier la plus récente reste la référence pour les tickets déjà créés. Un retour complet vers une ancienne version du code reste à valider. Pour arrêter Qdrant, utiliser `docker --context kiri compose stop qdrant` sur le projet voulu. Pour une instance isolée, préciser son nom de projet et ses ports. Un arrêt ordinaire conserve le volume.

## Streamlit conteneurisé sous Kiri

Le profil Compose `web` ajoute **Streamlit et ses workers documentaires/MCP dans un conteneur**. Ils joignent Qdrant par `http://qdrant:6333` sur le réseau Compose. Ils appellent Ollama natif par `http://host.docker.internal:11434`. Le port d’Ollama est resté lié à `127.0.0.1` sur le Mac. L’interface Streamlit est publiée localement sur `127.0.0.1:18501` par défaut. [Réseau Kiri](https://docs.runkiri.com/docker/network/) · [Configuration Compose](../compose.yaml)

L’image utilise Python 3.12, la version épinglée d’uv et `uv.lock`. Elle installe PyTorch **2.15.0+cpu** et Tesseract. Les encodeurs de recherche tournent sur le CPU du conteneur. Les poids d’Ollama restent sur le Mac. Le catalogue et les bases SQLite sont écrits dans le volume nommé `streamlit_data`, sur le disque Linux de Kiri. Le cache des encodeurs est monté en lecture seule. Les clés, les bases de démonstration et les fichiers de configuration privés sont exclus du contexte de build. [Dockerfile](../Dockerfile) · [uv et les images Docker](https://docs.astral.sh/uv/guides/integration/docker/)

### Reprendre les données existantes du Mac

Le 14 décembre 2026, l’interface de test sur 18501 a cédé la place au conteneur `maintidoc-san-streamlit-1`, qui utilise le Qdrant principal. Ses **12 collections** restent dans leur volume Kiri d’origine. Les bases d’identité, de maintenance, du catalogue et de l’orchestration ont été transférées dans `maintidoc-san_streamlit_data` avec leurs fichiers associés. Les quatre comptes actifs, dont les trois comptes existants et l’administrateur, gardent leurs mots de passe, rôles et groupes. La copie conserve trois tickets clôturés, trois incidents et sept demandes de confidentialité. Les recherches texte et image retrouvent la page 5 du manuel. [Résultats de la migration](reports/phase-07-existing-data-cutover.json)

La copie SQLite du Mac est conservée dans `data/backups/`. Le serveur Streamlit du Mac sur 8501 a été arrêté au basculement pour éviter des écritures dans deux copies de l’historique. Pour relancer le conteneur sur 18501 avec les données reprises, utiliser la surcharge qui rattache le réseau et le volume Qdrant existants.

```sh
docker --context kiri compose -f compose.yaml -f config/phase7-existing-qdrant.compose.yaml \
  -f config/phase7-invitations.compose.yaml -f config/phase7-gemini-live.compose.yaml \
  --profile web up -d --no-deps --no-build --wait streamlit
```

La surcharge d’invitation lit les quatre réglages `EMAILJS_*` du `.env` du Mac. Elle monte en lecture seule la notice `config/privacy-notice.md` et les réglages `config/invitation-settings.json`. Ces fichiers identifient le contact et le compte administrateur actif de la démonstration. Si l’adresse d’accès change, mettre également à jour `base_url` dans les réglages d’invitation et recréer le conteneur Streamlit. L’adresse d’activation actuelle `http://127.0.0.1:18501/` est accessible depuis ce Mac. Pour lancer le profil de données sans les invitations, omettre la surcharge dédiée. [Configuration Compose des invitations](../config/phase7-invitations.compose.yaml)

La surcharge Gemini Live transmet `GEMINI_API_KEY` et les trois réglages `MAINTIDOC_LIVE_AUDIO_DEMO`, `MAINTIDOC_LIVE_CAMERA_DEMO` et `MAINTIDOC_GEMINI_LIVE_FREE_TIER` depuis le `.env` du Mac. Les appels de démonstration utilisent le mode `personal-demo` fourni par la configuration des invitations. Depuis `http://127.0.0.1:18501/`, ouvrir **Assistant documentaire → Appel · Gemini Live** et donner l’accord d’envoi de la voix de test. Pour joindre une image du panneau fictif au tour de parole, activer la caméra et cocher l’accord de partage. [Configuration Compose Gemini Live](../config/phase7-gemini-live.compose.yaml)

Le relais authentifié a été testé depuis le conteneur Kiri avec Gemini Live, une voix synthétique et le panneau fictif AL-02. Piper a lu la réponse aux deux tours. Le tour avec la caméra a identifié AL-02 et cité la page 5 du manuel. Les 57 tests ciblés audio et Gemini Live ont réussi.

### Démarrer une nouvelle démo vierge

L’exemple crée un projet Compose isolé, avec un Qdrant et un volume de données dédiés. Il utilise des ports différents de ceux du profil principal. Démarrer Ollama sur le Mac avant de lancer ces commandes. Le script assemble le contexte de construction sans parcourir les répertoires de données. [Script de construction](../scripts/build_phase7_image.sh)

```sh
export MAINTIDOC_QDRANT_HTTP_PORT=16433 MAINTIDOC_QDRANT_GRPC_PORT=16434 MAINTIDOC_STREAMLIT_PORT=18502
mkdir -p data/container-model-cache
ollama pull qwen3:4b
ollama pull qwen3-vl:2b
HF_HUB_CACHE="$PWD/data/container-model-cache" uv run --locked --no-dev --extra audio maintidoc provision --phase2 --vision
sh scripts/build_phase7_image.sh
docker --context kiri compose -p maintidoc-web --profile web up -d --no-build --wait streamlit
web_container=$(docker --context kiri compose -p maintidoc-web --profile web ps -q streamlit)
docker --context kiri exec "$web_container" /app/.venv/bin/python -m maintidoc.cli ingest
docker --context kiri exec -it "$web_container" /app/.venv/bin/python -m maintidoc.identity bootstrap --email admin@example.com
```

L’exemple ouvre l’interface sur `http://127.0.0.1:18502/`. Pour restaurer une copie, transférer le catalogue et les fichiers du même lot de sauvegarde vers le volume Linux, puis joindre les collections Qdrant correspondantes. Les mesures de déploiement ci-dessous proviennent de la copie isolée de phase 7 et d’une base d’identité fictive. Les poids audio provisionnés séparément sont à déposer dans le volume de la démo pour ce parcours.

Le premier essai avec SQLite monté depuis le Mac a révélé une erreur de journal au cours d’une requête. Le volume nommé, écrit depuis le système Linux invité, a corrigé ce problème. Le cache des modèles reste en lecture seule sur macOS. Un arrêt d’Ollama sur l’hôte a aussi interrompu une première génération. Le serveur natif a été relancé sur son adresse locale avant le rejeu.

### Tests exécutés

| Contrôle | Résultat |
| --- | --- |
| Image Linux ARM64 | 1,26 Go. Exécutée sans privilèges root. |
| Démarrage Compose | Services Qdrant et Streamlit sains avec un volume neuf |
| Première indexation dans le conteneur | 53,96 s. Deux collections Qdrant créées avec les modèles déjà préparés |
| Redémarrage de Streamlit | Retour HTTP en 3,98 s. Intégrité SQLite et compteurs identiques sur les quatre bases |
| Disponibilité Streamlit | `/_stcore/health` répond depuis le Mac et dans le conteneur |
| Qdrant | API 1.20.0 prête via le réseau Compose et recherche applicative sur le catalogue restauré |
| Ollama | API 0.40.21 et les deux modèles du profil visibles depuis le conteneur |
| Réponse générée | « À quoi sert la carte HBA ? ». Recherche Qdrant et 2 appels Ollama réels en 85,1 s, citation page 3 |
| Chrome | Connexion, session conservée après rechargement et déconnexion. WWPN cité page 3 en 6,97 s, parcours complet en 12,18 s |
| Régression | 115 tests ciblés réussis |

Le démarrage Compose neuf et les parcours HBA et Chrome ont été vérifiés sur des instances isolées distinctes. Le premier parcours HBA a pris 70,1 s. Le rejeu sur l’image finale a pris 85,1 s. Les deux essais utilisaient un budget de 120 s et dépassent le budget standard de 60 s. Pour rejouer la question HBA dans Streamlit, sélectionner **Local Qwen - 180 secondes**. La première relance de la suite complète pendant le déploiement a été interrompue après un échec MCP. Le même test a réussi isolément. Les essais audio et caméra dans le conteneur et le retour vers une ancienne image restent à vérifier.

[Résultats de connexion et de génération](reports/phase-07-container-smoke.json) · [Test Chrome conteneurisé](reports/phase-07-container-browser.json) · [Première indexation](reports/phase-07-container-fresh-ingest.json) · [Redémarrage et intégrité SQLite](reports/phase-07-container-restart.json) · [Image construite](reports/phase-07-container-image.json) · [Régressions ciblées](reports/phase-07-container-regressions.xml) · [Connexions et reprise MCP](reports/phase-07-container-endpoint-tests.xml)

Pour arrêter uniquement l’interface conteneurisée, utiliser `docker --context kiri compose -p maintidoc-web --profile web stop streamlit` pour l’exemple ci-dessus. Les volumes de Qdrant et de Streamlit sont conservés.

## Scénarios testés et limites du profil natif

Une copie propre du code et du manuel, sans fichier `.env` et avec un catalogue vide, a reproduit l’installation verrouillée en **1.61 s** depuis le cache uv du Mac. La première indexation réelle a pris **66.12 s** avec les modèles déjà téléchargés. [Installation fraîche](reports/phase-07-fresh-install.json)

La suite complète a passé **364 tests**, intégrations Qdrant incluses. Le contrôle de disponibilité a aussi échoué comme prévu quand l’instance Kiri isolée a été arrêtée. Le Qdrant courant a continué à répondre. [Suite pytest](reports/phase-07-tests.xml) · [Contrôle pendant l’arrêt](reports/phase-07-outage.json)


| Scénario isolé | Résultat |
| --- | --- |
| Navigateur Chrome | Connexion, session conservée après rafraîchissement, réponse WWPN avec la page 3 affichée et déconnexion |
| Figure et panneau | Figure analysée par Qwen3-VL local, panneau AL-02 cité page 5 et clarification sur photo floue |
| Historique et tickets | Trois lectures MCP autorisées, zéro ticket avant approbation et une création confirmée après redémarrage du workflow |
| Refus, rejeu et accès | Un refus et une validation répétée ne créent aucun ticket supplémentaire. Accès documentaire refusé hors groupe |
| Panne et reprise | Indisponibilité Qdrant signalée, puis retour d’une réponse citée |
| Copie des bases métier | Ticket conservé et ancienne approbation bloquée dans la copie |

L’essai initial « Prépare un ticket pour le code AL-03 sur le disque B77 » a dépassé 60 s sur le parcours de génération. Le scénario de soutenance utilise « Prépare un ticket pour le code AL-03 », qui a passé la validation. [Essai de bout en bout](reports/phase-07-demo-smoke.json) · [Navigateur](reports/phase-07-browser.json)

L’évaluation sur plusieurs équipements attend d’autres manuels annotés. La vidéo en direct avec caméra physique, les canaux publics et les comptes réels sont hors du périmètre de cet essai de déploiement.
