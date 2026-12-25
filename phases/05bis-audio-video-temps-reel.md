# Phase 5 bis — Audio et vidéo en temps réel

**Statut** · Messages vocaux de cinq minutes en local et appel mains libres avec caméra en démonstration. Cette extension s’insère après [Sécurité et gouvernance](05-security-and-governance.md) et avant [Évaluation et adaptation du reranker](06-evaluation-and-reranker-adaptation.md).

## Premier lot — Messages vocaux en local

Depuis la racine du projet, utiliser l’environnement Python 3.12 géré par `uv`.

```sh
export UV_PROJECT_ENVIRONMENT="$HOME/.local/share/maintidoc-san/venv"
uv sync --locked --extra audio
uv run --locked --extra audio maintidoc provision-audio
uv run --locked --extra audio streamlit run app.py --server.port 8501
```

Dans **Assistant documentaire → Message vocal**, enregistrer ou importer le fichier, le réécouter ou le supprimer, puis choisir **Transcrire en local**. Relire les codes d’alarme, corriger le texte et cliquer sur **Utiliser cette transcription**. Le bouton **Lancer la demande contrôlée** envoie le texte. Après une réponse sourcée, cliquer sur **Écouter la réponse**.

L’import accepte les fichiers WAV, MP3, M4A, FLAC, OGG et WebM, avec une limite de 12 Mo et de 300 secondes. Ce plafond accepte cinq minutes de WAV mono à 16 kHz enregistrées au microphone. Les fichiers décodés et la lecture restent en mémoire dans la session. Le parcours vocal utilise la recherche et les modèles locaux. Le téléchargement initial des poids publics est une opération distincte. Le modèle de transcription est Whisper Base multilingue en INT8 sur CPU. La voix Piper est `fr_FR-siwis-medium`. Sa fiche indique la licence du corpus et Piper publie son moteur sous GPL-3.0-or-later. [Whisper Base](https://huggingface.co/Systran/faster-whisper-base) · [Voix SIWIS](https://huggingface.co/rhasspy/piper-voices/blob/0c9c5d340496a47205a799eb046aab69334a88e9/fr/fr_FR/siwis/medium/MODEL_CARD) · [Licence Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/COPYING)

**Essai du 13 décembre 2026.** Chrome a validé l’import, la réécoute, la correction de la transcription, la réponse avec citation, la lecture Piper et la suppression du message. L’enregistrement a été exercé avec un microphone simulé. Faster-Whisper a confondu `AL-01` avec `IM01` sur une voix de synthèse, puis le test a corrigé le texte avant de lancer la demande. La suite complète avec les dépendances audio et Qdrant Docker a validé 287 tests.

## Deuxième lot — Appel audio avec Gemini Live

Dans **Assistant documentaire → Appel · Gemini Live**, autoriser l’envoi d’une voix de test et cliquer sur **Démarrer l’appel**. Parler lorsque « À vous de parler » s’affiche. Le navigateur détecte les pauses, puis le workflow MaintiDoc traite la transcription. Piper lit la réponse sourcée ou pose la question de clarification. Le micro se réactive à la fin de la lecture.

Si MaintiDoc demande le code affiché, le lire à haute voix. Une transcription ambiguë comme « L02 » entraîne une demande de confirmation orale. Une précision confirmée reprend le même identifiant de demande. L’appel est réservé aux questions sur le manuel. Les actions de maintenance se font dans les pages des tickets.

Le navigateur ouvre un WebSocket sur la même origine que Streamlit. Le serveur authentifie la session et envoie à `gemini-3.8-live` de l’audio PCM mono à 16 kHz pendant les prises de parole. Le relais retourne la transcription utilisateur, le résultat autorisé du workflow et la lecture Piper. Le micro reste coupé pendant le traitement et la lecture. Chaque appel dure jusqu’à 3 minutes, avec 6 prises de parole de 30 secondes au maximum. En cas de coupure ou d’indisponibilité du quota, **Message vocal** permet de reprendre avec Faster-Whisper.

Google affiche un tarif nul en entrée et en sortie au **Free Tier**. Les limites effectives du projet apparaissent dans AI Studio. `MAINTIDOC_GEMINI_LIVE_FREE_TIER=1` atteste la vérification faite par l’opérateur. En mode `personal-demo`, `MAINTIDOC_LIVE_AUDIO_DEMO=1` dans `.env` autorise sur localhost l’essai audio avec le corpus fictif et l’accord explicite de l’utilisateur. Un déploiement hors localhost doit passer par la décision de mise en service `live_audio` de phase 5. La clé Gemini reste côté serveur. [Tarifs de Gemini 3.8 Live](https://aistudio.google.com/docs/models/gemini-3.8-live#pricing) · [Projets AI Studio](https://aistudio.google.com/projects) · [Limites Gemini](https://aistudio.google.com/docs/rate-limits)

**Validation du 13 décembre 2026.** Deux appels Chrome ont utilisé le véritable service Gemini Live au palier Free et un microphone alimenté par une voix fictive. Avec les réglages par défaut du navigateur, les délais entre la fin de la phrase et le début de la lecture ont été de 5,10 s pour la première clarification, 2,81 s pour la confirmation du code et 4,83 s pour la réponse finale. Gemini a transcrit « L-02 ». MaintiDoc a demandé de confirmer `AL-02` à voix haute. Après « Oui, je confirme », il a lu « Disque en pré-alerte » et affiché la page 5. L’appel et l’identifiant de demande sont restés les mêmes pendant les trois tours. Le test a vérifié l’arrêt du micro au raccrochage et sa coupure pendant la lecture.

Chrome a aussi validé l’import et la transcription locale d’un WAV mono de 300 secondes, puis le refus d’un fichier de 301 secondes. La suite complète a validé 299 tests avec Qdrant Docker.

**Temps de réponse après correction.** Les salutations seules, les références incomplètes au manuel et les demandes manifestement hors sujet testées reçoivent une réponse vocale courte sans recherche documentaire. Les codes mal transcrits peuvent déclencher une clarification avant la recherche. Dans Chrome avec Gemini Live Free, « Bonjour » a démarré en 4,20 à 5,90 s, « Dans le manuel du Saint-Hilaire 20 » en 2,97 à 3,18 s, et la question météo en 2,88 à 3,15 s. Lors du dernier appel, la lecture de la clarification pour « A.02 » a démarré en 2,94 s. Après « A.L.02 », la réponse sourcée en page 5 a démarré en 5,01 s. Les durées vont de la fin de la parole au début de la lecture. La transcription, la réponse et les citations sont associées au même tour dans l’interface.

**Préchargement et salutation courte.** Piper prépare la salutation pendant l’ouverture de l’appel. Pour un tour audio court dont la transcription reste une salutation seule après la marge de 500 ms, le relais peut lancer Piper dès `generationComplete`. Le micro se réactive après la lecture et la fin du tour Gemini. Une salutation suivie d’une question conserve le texte complet à l’écran et envoie la question au workflow après retrait de la formule d’accueil. La détection de fin de parole conserve ses 800 ms. [Référence Gemini Live](https://aistudio.google.com/api-reference/live#BidiGenerateContentServerContent)

| Même enregistrement de synthèse, testé dans Chrome avec Gemini Live Free | Avant | Après |
|---|---:|---:|
| « Bonjour », premier tour | 4,34 s | 2,09 s |
| « Bonjour », tour suivant | 3,92 s | 2,09 s |
| « Bonjour, que signifie AL-02 ? » | 63,26 s, abstention après expiration | 5,63 s, pré-alerte citée en page 5 |

Les mesures commencent à la fin de la parole et se terminent au premier son. L’essai après correction a conservé la question sur le code dans le même tour et a utilisé la ligne du tableau, avec zéro appel au modèle de rédaction. Avec une pause de 550 ms après « Bonjour », le parcours a aussi conservé la question dans un seul tour. Il a demandé de relire le code mal transcrit puis a cité la page 5 après la précision.

[Notebook de la phase 5 bis](../notebooks/05bis-audio-et-gemini-live.ipynb) · Exemple audio local, transcription et tests d’acceptation exécutés.

## Troisième lot — Panneau montré à la caméra

Dans l’appel, cliquer sur **Activer la caméra** pour ouvrir l’aperçu local. Cadrer le panneau fictif et cocher **Partager une image du panneau fictif à chaque prise de parole**. Pendant l’envoi de la voix, le navigateur capture une image JPEG pour ce tour. **Couper la caméra** arrête l’aperçu et le partage. L’appel continue au micro.

Gemini Live reçoit la voix et l’image sur la même connexion. Il peut retourner le modèle et le code affichés par un appel de fonction qui représente une observation visuelle. Tesseract vérifie les libellés de la même image. Une lecture Gemini en désaccord, une observation explicitement illisible ou une image sans les deux libellés entraîne une demande de recadrage. Si Gemini omet l’observation, une lecture OCR exacte des deux libellés est utilisable et affichée comme **OCR local**. Le workflow ne reçoit ensuite que le code vérifié et cite sa ligne du manuel. Piper lit l’observation et la réponse. [Images dans Gemini Live](https://aistudio.google.com/docs/live-api/capabilities#send-video) · [Appels de fonctions Live](https://aistudio.google.com/docs/live-api/tools)

Pour une courte demande qui consiste uniquement à lire le panneau, Tesseract et Faster-Whisper préparent une lecture locale pendant que Gemini traite le tour. Faster-Whisper est préchargé à l’activation du partage caméra. Quand les deux transcriptions indiquent une demande simple, les deux libellés du panneau sont exacts et aucune lecture Gemini reçue ne les contredit, MaintiDoc peut poursuivre dès que la lecture locale est prête. Le repli à 1,8 seconde reste disponible si la transcription Gemini tarde et que la lecture locale est suffisante. Les autres demandes caméra conservent leur délai de 12 secondes et leurs demandes de clarification. Le relais rouvre la connexion Gemini si nécessaire en conservant l’appel Streamlit, le partage autorisé et le contexte documentaire local. L’écoute reprend lorsque Piper a terminé et que la connexion est prête.

La décision anticipée couvre aussi les clarifications. Pour une question sur le panneau, un échec de lecture des libellés suffit pour demander un recadrage. Si le modèle et le code sont lisibles mais que le code demandé diffère ou reste ambigu dans une transcription, MaintiDoc demande de le répéter. Une divergence entre OCR et Gemini déjà reçue entraîne un recadrage. Dans ces cas, le parcours vocal donne uniquement la clarification et ne lance aucune consultation du manuel.

Le relais accepte une image par tour, avec une taille maximale de 256 Kio et un bord maximal de 960 pixels. La capture ne reste disponible que pendant ce tour en mémoire serveur. L’option de démonstration locale utilise `MAINTIDOC_LIVE_CAMERA_DEMO=1` et la confirmation du palier Free. En dehors du mode de démonstration sur localhost, la décision de phase 5 doit couvrir `live_video`. [Tarifs Gemini 3.8 Live](https://aistudio.google.com/docs/models/gemini-3.8-live#pricing)

### Essai de bout en bout avec Gemini Live Free

Les cinq tours se sont déroulés dans le même appel Streamlit avec un microphone et une webcam simulés dans Chrome. Les mesures vont de la fin de la parole au premier son de Piper.

| Tour | Résultat | Temps |
|---|---|---:|
| Panneau net `AL-02` | Pré-alerte disque, manuel `SAN-MAN-001` page 5. Lecture OCR locale et reconnexion automatique. | 15,41 s |
| Panneau `AL-03`, confirmation orale de `AL-02` | Le code oral a été transcrit « A.02 ». MaintiDoc annonce `AL-03` et demande de relire le code à comparer. Reconnexion automatique. | 13,24 s |
| Schéma flou | Demande de recadrage. | 3,08 s |
| Photo de machine à espresso | Demande de recadrage. | 4,01 s |
| « Bonjour » après arrêt de la caméra | Réponse vocale et aucune image transmise. | 4,17 s |

Sur un essai antérieur du panneau net `AL-02` dans Chrome, Gemini a lu le modèle et le code, l’OCR les a corroborés et Piper a commencé à répondre en environ 6,3 s. L’écart sur la série finale vient principalement de l’attente de fin du tour Gemini. Ces mesures illustrent le délai observé sur ces essais.

### Optimisation de la lecture du panneau AL-02

Trois répétitions par version, avec la même image et la même voix de synthèse dans Chrome, sur le projet Gemini Live Free. Mesure de la fin de la parole au premier son de Piper.

| Version | Essai 1 | Essai 2 | Essai 3 | Médiane |
|---|---:|---:|---:|---:|
| Avant | 15,31 s | 15,13 s | 16,06 s | 15,31 s |
| Après | 5,44 s | 5,34 s | 5,01 s | 5,34 s |

La première transcription Gemini arrivait en 0,23 s après la fin détectée du tour. La réponse attendait encore 11,78 s en médiane. Après optimisation, la décision arrive en 1,80 s après cette fin détectée, OCR local (0,17 s) et transcription Faster-Whisper (0,63 s) compris. Le parcours documentaire devient l’étape la plus longue avec 2,60 s en médiane, suivi de la synthèse Piper à 0,26 s. Les trois essais optimisés citent toujours `SAN-MAN-001`, page 5, et affichent **OCR local**.

Deux contrôles ont suivi dans le même appel. Avec un panneau `AL-03` et une demande confirmant `AL-02`, MaintiDoc a annoncé `AL-03` et demandé de répéter le code à comparer (13,11 s). Avec le schéma flou, MaintiDoc a demandé de recadrer (3,84 s). Ces deux réponses ne contenaient aucune citation ni diagnostic.

### Lecture du catalogue pour les définitions d’alarme

Quand la caméra a confirmé un code et que l’appel demande sa définition, le workflow lit le catalogue SQLite en lecture seule pour ses trois opérations déterministes. Il vérifie le périmètre des documents, lit une ligne unique du tableau et revérifie la révision et les droits. L’agent de vérification des citations et le contrôle avant diffusion par Piper restent dans ce parcours. Les recherches qui nécessitent un classement ou de la génération continuent d’utiliser le processus isolé.

Nouvelle série de trois tours par version dans Chrome avec la même image `AL-02`, la même voix de synthèse et Gemini Live Free. La consultation du manuel comprend le workflow, deux contrôles du périmètre, la lecture de la ligne et la vérification de la preuve.

| Mesure | Avant | Après |
|---|---:|---:|
| Deux contrôles du périmètre (médiane de la somme) | 1,30 s | 2,3 ms |
| Lecture de la ligne d’alarme | 0,64 s | 3,2 ms |
| Consultation du manuel, médiane | 2,00 s | 0,10 s |
| Fin de parole → Piper, essai 1 | 7,25 s | 2,79 s |
| Fin de parole → Piper, essai 2 | 4,35 s | 2,79 s |
| Fin de parole → Piper, essai 3 | 4,99 s | 2,78 s |
| Fin de parole → Piper, médiane | 4,99 s | 2,79 s |

Les trois essais optimisés citent la ligne `SAN-MAN-001:1.1:p5:table-1` pour la pré-alerte disque. Le test avec le code oral `AL-02` et le panneau `AL-03` a demandé de répéter le code à comparer. Le schéma flou a déclenché un recadrage. Le test automatisé qui retire l’accès au manuel pendant la synthèse vérifie que le texte cité et son audio sont bloqués avant diffusion.

### Déclenchement dès que les transcriptions concordent

Trois essais par version avec le même panneau `AL-02`, la même question de voix de synthèse dans Chrome et Gemini Live Free. Le temps total va de la fin de la parole au début de la lecture Piper.

| Temps médian par étape | Avant | Après |
|---|---:|---:|
| Décision après la fin détectée de la parole | 1,80 s | 0,62 s |
| Détection du silence, transport et lancement de la lecture côté navigateur | 0,65 s | 0,64 s |
| Consultation du manuel et vérification de la citation | 0,10 s | 0,06 s |
| Synthèse Piper | 0,20 s | 0,19 s |
| Dernier contrôle des droits et de la source | 0,03 s | 0,03 s |
| **Temps total** | **2,77 s** | **1,56 s** |

Temps individuels avant optimisation de 2,78 s, 2,77 s et 2,77 s. Temps après optimisation de 1,62 s, 1,56 s et 1,54 s. Le délai de décision avant optimisation comprenait l’attente fixe de 1,8 seconde. La lecture locale était déjà prête après 0,64 s en médiane. Les trois nouveaux tours citent la même ligne `SAN-MAN-001:1.1:p5:table-1` et donnent la pré-alerte disque. Ces temps concernent une demande courte avec un panneau lisible.

Deux contrôles ont suivi dans le même appel. Le panneau `AL-03` face à une demande de confirmation de `AL-02` a déclenché une demande de répéter le code, et le schéma flou une demande de recadrage. Ces deux tours ont pris environ 13 secondes après le délai Gemini et n’ont produit aucune citation.

### Clarification anticipée sur un panneau flou ou contradictoire

Trois essais par scénario et par version dans Chrome avec les mêmes images, les mêmes questions de voix de synthèse et Gemini Live Free. Les durées vont de la fin de la parole au début de la réponse vocale.

| Cas | Avant, 3 essais | Après, 3 essais | Médiane avant → après | Réponse attendue |
|---|---|---|---|---|
| Schéma flou | 13,49 s · 12,99 s · 4,04 s | 1,46 s · 1,46 s · 1,39 s | 12,99 s → 1,46 s | Demander un recadrage où le modèle et le code sont lisibles. |
| Panneau `AL-03`, confirmation de `AL-02` | 3,49 s · 13,04 s · 13,05 s | 1,67 s · 2,37 s · 1,90 s | 13,04 s → 1,90 s | Dire que le panneau affiche `AL-03` et demander de répéter le code à comparer. |

Les six essais optimisés ont répondu à la voix sans diagnostic, sans citation et sans ouvrir de traitement documentaire. Quelques essais de référence étaient déjà plus rapides quand Gemini terminait son tour avant le délai. Le contrôle final sur le panneau net `AL-02` livre en 1,92 s la pré-alerte disque et la citation `SAN-MAN-001:1.1:p5:table-1`.

## Benchmark de clôture des appels

Le 13 décembre 2026, 26 tours ont été rejoués dans le portail Streamlit sur MacBook Pro Apple M1, 16 Gio, avec Chrome 158, Gemini Live Free et Piper. Le navigateur a utilisé une voix de synthèse, une webcam simulée et un compte technicien isolé. La caméra a envoyé une image par tour autorisé. Les temps partent de la fin du fichier vocal simulé. Le début et la fin sont mesurés par le lecteur audio de Chrome. Les répétitions sont données dans l’ordre des essais. [Mesures détaillées, transcriptions et citations](../docs/reports/phase-05bis-live-benchmark.json)

### Audio seul

| Cas | Début de la voix | Fin de la voix | Résultat |
|---|---:|---:|---|
| Bonjour | 2,58 s · 1,99 s | 6,32 s · 5,73 s | Salue et propose de poser une question sur le manuel. |
| Définition orale de `AL-02` | 5,11 s · 5,26 s | 9,62 s · 9,53 s | Pré-alerte disque, page 5. |
| Bonjour suivi d’une question sur `AL-02` | 5,26 s | 9,81 s | La question est conservée dans le même tour. Citation page 5. |
| Voyant orange et disque `B03` | 3,67 s | 7,80 s | Demande le code d’alarme affiché. |
| Précision `AL-02` après la question sur le voyant | 4,89 s | 9,48 s | Même demande, reprise avec une réponse citée page 5. |
| `AL-99` transcrit « L99 » | 2,24 s · 3,23 s | 6,76 s · 7,90 s | Demande de confirmer le code. |
| `AL-99` confirmé par « Oui » | 3,83 s | 6,56 s | Demande de vérifier le code et le modèle. L’absence du code reste implicite dans la réponse vocale. |
| Question météo | 2,46 s | 8,55 s | Redirige vers le manuel. |
| `AL-02` avec bruit synthétique à 15 dB | 2,24 s · 3,01 s | 6,92 s · 7,44 s | Transcrit « L02 » et demande confirmation. |
| Relecture de `AL-02` après cette clarification | > 35 s | — | Lance une recherche générale. Le test arrête le tour à 35 s, avant toute lecture de la réponse. |
| « Oui, je confirme » sur la répétition du test bruité | 4,89 s | 9,43 s | Pré-alerte disque, page 5. |

### Appel avec caméra

| Cas | Début de la voix | Fin de la voix | Résultat |
|---|---:|---:|---|
| Panneau net `AL-02` | 1,65 s · 1,60 s · 1,82 s | 8,22 s · 8,22 s · 8,86 s | Pré-alerte disque, page 5. |
| Panneau net `AL-03` | 3,16 s | 10,04 s | Volume indisponible, page 5. |
| Panneau flou | 1,51 s · 1,53 s | 5,86 s · 6,04 s | Demande de recadrer. |
| Panneau `AL-03`, demande de confirmer `AL-02` | 1,72 s · 1,67 s | 6,21 s · 5,60 s | Lit `AL-03` et demande de répéter le code à comparer. |
| Machine à espresso | 1,58 s | 6,00 s | Demande de recadrer. |
| Switch avec voyants | 1,47 s | 5,94 s | Demande de recadrer. |
| Bonjour après coupure de la caméra | 2,03 s | 5,90 s | Répond au micro dans le même appel et transmet zéro image. |

La réponse sur `AL-02` commence en médiane à 5,19 s en audio seul et à 1,65 s lorsque la caméra montre le code. Les deux parcours résolvent la même alarme avec des questions adaptées à leur mode. Les 9 réponses documentaires citent le tableau de la page 5. Les essais d’incertitude ont conduit à une clarification ou à une abstention. Les 25 tours joués sont revenus à l’écoute. Les 11 tours du parcours caméra, dont le retour à l’audio, ont passé leurs contrôles. Les 102 tests ciblés sur l’audio, le relais, les sessions et les accès ont réussi.

### Passage à la phase 6

L’évaluation de phase 6 peut commencer sur la démonstration locale et le manuel fictif. La relecture orale après une demande de confirmation a été corrigée et rejouée ci-dessous. Il faut aussi distinguer la demande sûre de vérification du message explicite « code absent ». Ce benchmark a exercé les appareils simulés et la reconnexion dans l’appel. Les microphones et caméras physiques, la perte réseau et le quota réel épuisé restent à mesurer. Le partage d’écran et le récapitulatif persistant restent hors du périmètre de cette démonstration.

Le catalogue contient un manuel actif. La comparaison des méthodes de recherche peut démarrer sur ce corpus limité. La phase 6 devra faire relire les annotations et disposer de documents autorisés supplémentaires avant de conclure sur la généralisation ou l’adaptation du reranker. [Plan de la phase 6](06-evaluation-and-reranker-adaptation.md)

### Relecture orale après confirmation demandée

La relecture explicite d’un code reprend la question d’origine, comme une confirmation par « oui ». Une correction explicite peut remplacer le code proposé. Un code encore ambigu déclenche une nouvelle demande de confirmation et conserve la question initiale. Après la fin de la prise de parole et une seconde sans nouveau fragment de transcription, le relais peut traiter une relecture complète portant sur une définition d’alarme, puis reconnecter Gemini si nécessaire.

Rejeu avec le même enregistrement d’`AL-02` à 15 dB de bruit synthétique et la même relecture « Le code affiché est A.L.02 ». Chrome, Gemini Live Free, appel audio seul. Les temps partent de la fin de la relecture et s’arrêtent au premier son de Piper. Avant correction, le premier benchmark et le rejeu ont tous deux atteint la fenêtre de 35 secondes sans lecture vocale. Après correction, les trois tours ont donné la pré-alerte disque avec la citation exacte `SAN-MAN-001:1.1:p5:table-1`.

| Temps après la relecture | Mesure |
|---|---:|
| Avant | Plus de 35 s, test arrêté |
| Après, essai 1 | 4,16 s |
| Après, essai 2 | 4,31 s |
| Après, essai 3 | 4,34 s |
| Après, médiane | **4,31 s** |

Les trois réponses ont emprunté la lecture du tableau d’alarmes. Deux tours ont reconnecté Gemini automatiquement après la réponse et les trois ont repris l’écoute. Les 109 tests ciblés sur l’appel Live, l’audio, le workflow et les sessions navigateur ont réussi.

## Objectif

Permettre à un utilisateur de poser une question à la voix et de montrer un équipement, un écran d’alarme ou une plaque pendant qu’il parle. MaintiDoc présente la réponse et ses citations dans Streamlit et permet de l’écouter. Les rôles, autorisations, sources, clarifications et approbations de tickets suivent le parcours existant.

**Recommandation** · Commencer par les messages vocaux et la lecture de la réponse, puis ouvrir l’appel audio. Ajouter la caméra avec aperçu et capture à la demande avant d’essayer l’envoi d’images en continu. Le partage d’écran est optionnel. Cet ordre isole les problèmes de transcription, de continuité de session et de lecture des codes avant d’ajouter le trafic vidéo.

## Choix techniques proposés

| Fonction | Candidat privilégié | Repli ou décision |
|---|---|---|
| Enregistrement et import | `st.audio_input` pour enregistrer, réécouter et corriger avant envoi. Évaluer `st.chat_input(accept_audio=True)` pour intégrer le bouton au chat. Import par téléversement contrôlé. | `MediaRecorder` si le parcours natif manque d’un contrôle nécessaire. [Streamlit Audio Input](https://docs.streamlit.io/develop/api-reference/widgets/st.audio_input) · [Entrée du chat](https://docs.streamlit.io/develop/api-reference/chat/st.chat_input) · [W3C MediaStream Recording](https://www.w3.org/TR/mediastream-recording/) |
| Transcription | Groq `whisper-large-v3-turbo` comme candidat cloud pour les fichiers audio fictifs et autorisés. | Faster-Whisper local comme parcours par défaut. Tester un modèle multilingue léger sur le Mac avant d’augmenter sa taille. Comparer surtout les codes d’alarme et les références, en plus du taux d’erreur global. [Groq STT](https://console.groq.com/docs/speech-to-text) · [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper) |
| Synthèse vocale | Gemini TTS comme candidat cloud pour lire une réponse déjà validée. | Piper avec une voix française comme parcours local. Vérifier la prononciation des codes, la licence du moteur et celle de la voix avant distribution. [Tarifs Gemini](https://aistudio.google.com/docs/pricing) · [Piper](https://github.com/OHF-Voice/piper1-gpl) |
| Appel audio | `gemini-3.8-live` pour transcrire pendant l’appel. Le relais soumet les tours terminés au workflow. Les réponses vérifiées sont lues par Piper. | Parcours **Message vocal** avec Faster-Whisper et Piper. [Gemini Live](https://aistudio.google.com/docs/models/gemini-3.8-live) |
| Caméra dans l’appel | Aperçu local et une image JPEG pendant chaque prise de parole autorisée. Gemini Live fournit une observation et Tesseract contrôle les libellés. | L’option Vision avec import manuel reste disponible. [Gemini Live Vidéo](https://aistudio.google.com/docs/live-api/capabilities#send-video) |
| Détection de parole | Détection locale dans le navigateur avec 800 ms de silence pour terminer le tour. | Silero VAD reste à comparer pour les environnements bruyants. [Détection manuelle Gemini](https://aistudio.google.com/docs/live-api/capabilities#disable-automatic-vad) · [Silero VAD](https://github.com/snakers4/silero-vad) |
| Transport | Composant Streamlit JavaScript ou TypeScript avec WebSocket pour les appels. Relais ASGI authentifié sur la même origine, avec FastAPI si un service distinct devient nécessaire. | Réévaluer WebRTC si les mesures montrent un besoin de transport média plus robuste. Envisager LiveKit uniquement si cette étape justifie son infrastructure. |
| Partage d’écran | Sélection d’une fenêtre ou d’un onglet par `getDisplayMedia()`, aperçu puis envoi explicite d’une capture. | Import manuel d’une capture si le navigateur ne permet pas le partage. [Spécification W3C Screen Capture](https://www.w3.org/TR/screen-capture/) |
| Hébergement | Exécution locale sur le Mac, avec Kiri si un service conteneurisé est utile. | Render Free uniquement pour un relais de démonstration fictive. L’arrêt après 15 minutes sans trafic entrant, le redémarrage à froid et le disque éphémère rendent ce service peu adapté aux appels et à la conservation des données. [Render Free](https://render.com/docs/free) · [WebSockets sur Render](https://render.com/docs/websocket) |

## Intégration avec MaintiDoc

1. **Message vocal.** Enregistrer ou importer, réécouter ou supprimer, puis transcrire. Afficher la transcription modifiable avant soumission. Joindre une photo si nécessaire. Construire la `QuestionRequest` avec les groupes dérivés de la session et appeler `ControlledWorkflow`. Afficher la réponse, les extraits et les citations. Lire le texte validé avec Piper ou Gemini TTS selon le mode autorisé.
2. **Appel audio.** Démarrer ou raccrocher depuis Streamlit. La détection locale marque le début et la fin de la prise de parole, puis l’écoute reprend après Piper. Les fragments audio et la transcription provisoire passent par le WebSocket. Le bouton **Raccrocher** arrête les pistes, interrompt la lecture et annule le travail en cours.
3. **Caméra pendant l’appel.** Activer, désactiver ou changer la caméra sans perdre le contexte. Laisser l’utilisateur prévisualiser le panneau, capturer une image nette et l’associer à sa question. La photo est une observation. Le manuel et le vérificateur établissent les faits publiables. En cas de code illisible ou de contradiction, demander une capture nette ou une confirmation orale explicite du code. Tester le microphone et la caméra sur localhost ou HTTPS, ainsi que le refus de permission. [W3C Media Capture](https://www.w3.org/TR/mediacapture-streams/)
4. **Partage d’écran optionnel.** L’utilisateur déclenche le sélecteur du navigateur. Proposer le partage d’une fenêtre ou d’un onglet et permettre l’arrêt immédiat. Pour le premier essai, envoyer uniquement la capture explicitement retenue. Appliquer les mêmes contrôles qu’à la caméra.
5. **Fin d’appel.** Afficher un récapitulatif à partir des échanges et résultats validés, avec les sources et les précisions encore nécessaires. Conserver la transcription et le récapitulatif si la politique de conservation le permet, avec accès restreint au compte concerné et à son périmètre.

### Continuité et contrôle des réponses

- L’interface garde la conversation et son exécution active lors des passages chat → audio → vidéo. Dans le code actuel, le `thread_id` LangGraph correspond au `run_id`. Une clarification reprend ce même identifiant avec `resume`. Une nouvelle question peut démarrer sa propre exécution, rattachée à la même conversation. La connexion du fournisseur Live peut être renouvelée indépendamment. [Workflow actuel](../src/maintidoc/workflow.py) · [Reprise des sessions Gemini](https://aistudio.google.com/docs/live-api/session-management)
- Le relais accepte la consultation du manuel de démonstration et la reprise d’une clarification par le compte authentifié. Il recontrôle la session et les autorisations au fil de l’appel. Les actions sur les tickets sont traitées dans leurs pages et suivent les approbations du workflow. [Permissions de la phase 5](05-security-and-governance.md)
- Pendant l’appel, le relais diffuse la transcription utilisateur, les états de progression et les décisions du workflow. Les réponses techniques sont lues à partir du texte validé par MaintiDoc. Prévoir une lecture TTS dédiée pour garder la maîtrise du texte prononcé. Si Live produit spontanément une réponse technique, son audio reste hors du lecteur. L’agent documentaire recherche, le vérificateur rend son verdict et l’orchestrateur protège la publication des réponses et citations.

## Budget, confidentialité et disponibilité

- **Budget de développement et de démonstration de 0 $.** Vérifier le palier de chaque projet, les quotas réellement affichés par compte et les limites de session du modèle choisi avant tout essai. Plafonner durée, concurrence et volume. Si un fournisseur est indisponible ou atteint un quota, revenir au parcours local ou au chat. Le passage automatique vers un palier payant est exclu.
- **Quotas documentés au 13 décembre 2026.** Groq publie pour Whisper Turbo 20 requêtes/minute, 2 000/jour, 7 200 secondes d’audio/heure et 28 800/jour dans la table Free, avec un plafond de téléversement de 25 Mo sur ce palier. Gemini documente un palier gratuit pour les candidats Live et TTS cités. La disponibilité et les limites effectives se vérifient dans le compte AI Studio. Le guide Live distingue la durée de session sans compression et la durée d’une connexion WebSocket. Tester les coupures et la reprise avec le modèle retenu. [Limites Groq](https://console.groq.com/docs/rate-limits) · [Fichiers audio Groq](https://console.groq.com/docs/speech-to-text) · [Tarifs Gemini](https://aistudio.google.com/docs/pricing) · [Limites Gemini](https://aistudio.google.com/docs/rate-limits) · [Durées des sessions Live](https://aistudio.google.com/docs/live-api/session-management)
- **Autorisation avant transmission.** L’autorisation du micro ou de la caméra dans le navigateur et l’accord pour transmettre des données à un fournisseur sont deux actions distinctes. Les configurations de phase 5 doivent autoriser la catégorie de données et le service concernés. La politique actuelle des photos techniques approuvées couvre une capture précise. Un flux caméra, un flux écran, la voix brute et un texte pour la synthèse vocale doivent faire l’objet d’une décision spécifique avant d’être envoyés. Le palier gratuit Gemini indique un usage des données pour l’amélioration des services. Réserver les essais cloud à des données fictives autorisées. [Gouvernance des prestataires](../docs/phase-05-security.md#prestataires-cloud) · [Tarifs Gemini et usage des données](https://aistudio.google.com/docs/pricing)
- **Protection des flux.** Garder les clés API côté serveur. Capturer uniquement pendant une action visible et arrêter les pistes et l’envoi lorsque l’utilisateur coupe le micro, désactive la caméra, raccroche ou perd son autorisation. Conserver les flux bruts seulement en mémoire ou en stockage temporaire borné le temps du traitement. Limiter les données de retour à Gemini Live aux champs nécessaires autorisés. Journaliser les compteurs, erreurs et durées utiles à la mesure.

## Critères d’acceptation

| Essai | Résultat attendu |
|---|---|
| Message vocal en français sur `SAN-LAB-2000` avec `AL-02` | Réécoute et suppression possibles. Transcript corrigible. La requête confirmée retrouve une réponse sourcée et cette réponse peut être lue. |
| Bruit de fond ou confusion `AL-02` / `AL-03` | Mesurer l’erreur de transcription des codes. Si le code est incertain, demander clarification avant publication d’un diagnostic. |
| Interruption, micro coupé, activation caméra | La lecture s’arrête au changement de tour. L’appareil désactivé cesse d’émettre. Le passage à la caméra conserve le contexte et les citations. |
| Capture nette, floue puis contradictoire | La capture nette permet de relever le code si la preuve suffit. Les deux autres cas entraînent une demande de précision ou une abstention. |
| Perte réseau, limite Live ou quota API | Reprendre le tour par son identifiant ou revenir au chat sans dupliquer la demande. Tester aussi le mode local sur les mêmes cas. |
| Déconnexion, changement de rôle ou permission retirée | Arrêter le flux et refuser les consultations ou écritures devenues interdites. Une instruction prononcée ou affichée à l’écran ne déclenche aucune approbation implicite. |
| Réponse technique spontanée de Live, brouillon rejeté ou citation inaccessible | Lecture bloquée. Le texte technique et ses sources suivent le verdict et les autorisations de MaintiDoc. |
| Capture d’écran optionnelle annulée ou interrompue | Arrêter le partage et revenir à l’appel, au chat ou à l’import manuel. |

## Livrables et passage à la phase 6

- Un parcours voix et une démonstration d’appel audio et caméra sur des données fictives, avec transcription, citations, clarification orale et retour au chat. Identifier l’état du partage d’écran optionnel.
- Des tests reproductibles sur comptes isolés, avec transports simulés pour les refus et quotas, et des essais réels de bout en bout sur les routes retenues. Mesurer le délai entre fin de parole et transcription, réponse textuelle, premier son et réponse complète. Mesurer aussi les erreurs de codes, les interruptions, les échecs de reconnexion et les consommations de quota. Rapporter le contexte matériel, le modèle, la taille de l’échantillon et les différences entre exécutions locales et cloud.
- Un notebook dédié à la phase 5 bis avec des fixtures audio et images fictives, des exemples exécutés et les limites constatées.
- Un lot de scénarios audio et vidéo annotés pour la [phase 6](06-evaluation-and-reranker-adaptation.md). Figer les annotations attendues, les versions et une première référence locale. Toute fonctionnalité expérimentale écartée est indiquée dans les résultats transmis.
