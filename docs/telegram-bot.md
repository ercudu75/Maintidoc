# MaintiDoc sur Telegram

Le bot est un adaptateur des agents existants. Il utilise les mêmes comptes SQLite, documents Qdrant, permissions, workflow LangGraph, outils MCP et modèles Ollama que MaintiDoc. La transcription Faster-Whisper et la synthèse Piper s'exécutent localement. Le transport de messages passe par Telegram. La configuration est destinée à la démonstration avec des données fictives.

## Configuration

1. Ouvrir [@BotFather](https://t.me/BotFather) dans Telegram et envoyer `/newbot`. Choisir un nom et un identifiant se terminant par `bot`.
2. Ajouter les variables suivantes au fichier `.env` existant à la racine du projet. Remplacer la valeur fictive par le jeton BotFather. Conserver le fichier privé.

   ```dotenv
   TELEGRAM_BOT_TOKEN=123456789:REMPLACER_PAR_LE_JETON_BOTFATHER
   MAINTIDOC_TELEGRAM_ENABLED=1
   ```

3. Pour le déploiement Kiri, démarrer le service Telegram et reconstruire Streamlit afin d'afficher l'option d'association. Le service Telegram monte le même volume `streamlit_data` et utilise le même service Qdrant.

   Sur le déploiement Kiri existant, reprendre les surcharges de la phase 7 pour conserver le réseau, le volume Qdrant, les invitations et Gemini Live. Construire l'image partagée une fois uniquement lorsqu'elle doit être mise à jour.

   ```sh
   docker --context kiri compose -f compose.yaml -f config/phase7-existing-qdrant.compose.yaml \
     -f config/phase7-invitations.compose.yaml -f config/phase7-gemini-live.compose.yaml \
     --profile web build streamlit
   docker --context kiri start maintidoc-san-qdrant-1
   curl --fail http://127.0.0.1:6333/readyz
   docker --context kiri compose -f compose.yaml -f config/phase7-existing-qdrant.compose.yaml \
     -f config/phase7-invitations.compose.yaml -f config/phase7-gemini-live.compose.yaml \
     --profile web --profile telegram up -d --no-deps --no-build streamlit telegram
   docker --context kiri logs -f maintidoc-san-telegram-1
   ```

   Si l’image vient d’être construite, exécuter directement la commande `up`.

   Pour une installation native uniquement, démarrer l'application et le bot dans deux terminaux, depuis la racine, avec la même valeur de `MAINTIDOC_DATA`. Le bot charge `.env` automatiquement.

   ```sh
   MAINTIDOC_TELEGRAM_ENABLED=1 PYTHONPATH=src uv run streamlit run app.py
   ```

   ```sh
   PYTHONPATH=src uv run python -m maintidoc.telegram_bot
   ```

   Ollama reste sur le Mac. Les modèles audio doivent être provisionnés dans le répertoire de données utilisé par le bot. Exécuter un seul poller par jeton. Un bot Kiri et une installation native ont généralement des volumes distincts.

4. Se connecter à MaintiDoc, ouvrir **Mon compte → Telegram**, générer un code et envoyer la commande `/start …` affichée dans la conversation privée du bot. Aucun mot de passe ne transite par Telegram. Le code expire en cinq minutes et la session en une heure. `/logout` ou le bouton de révocation dans MaintiDoc met fin à l'accès Telegram. Un changement de rôle, la désactivation ou la réinitialisation du compte révoquent les sessions existantes.

## Commandes

| Commande | Accès |
| --- | --- |
| `/help` | Tous les comptes associés |
| `/ask Que signifie AL-02 ?` | Demandeur, technicien, superviseur |
| Photo, légende ou message vocal | Demandeur, technicien, superviseur |
| `/equipement` ou `/equipment` | Choix d’un équipement autorisé (boutons) |
| `/equipement SAN-LAB-2000` | Confirmer le modèle et reprendre la question en attente |
| `/ticket AL-02 sur le panneau` | Demandeur, puis approbation ou refus par bouton |
| `/cancel` | Annulation de la demande active |
| `/tickets open` ou `/tickets closed` | Demandeur, ses tickets uniquement. Ajouter le numéro de page si nécessaire. |
| `/tickets open SAN-LAB-2000 1` | Technicien (tickets affectés), superviseur ou administrateur (périmètre autorisé) |
| `/detail SAN-LAB-2000 \| TKT-123` | Demandeur, technicien et superviseur selon permissions |
| `/technicians SAN-LAB-2000` | Superviseur habilité |
| `/assign SAN-LAB-2000 \| TKT-123 \| user:…` | Superviseur habilité, ticket ouvert |
| `/reply SAN-LAB-2000 \| TKT-123 \| Réponse` | Technicien ou superviseur habilité |
| `/close SAN-LAB-2000 \| TKT-123 \| Motif` | Technicien ou superviseur habilité, puis confirmation par bouton |
| `/web` | Accès à l'interface complète, avec connexion MaintiDoc |
| `/logout` | Tous les comptes associés |

Lorsqu’une question nécessite le modèle, choisissez un équipement avec le bouton, envoyez simplement son nom (`SAN-LAB-2000`) ou utilisez `/equipement SAN-LAB-2000`. La question en attente reprend avec le modèle confirmé.

Les appels Gemini Live et les fonctionnalités administratives de gestion des comptes et de confidentialité restent dans l'interface web. Pour les ouvrir depuis un téléphone, configurer une adresse HTTPS effectivement accessible via `MAINTIDOC_PUBLIC_BASE_URL`. La valeur localhost est réservée au Mac hébergeant l'application. Les conversations Telegram transportent les contenus via un prestataire externe, ce qui doit être pris en compte avant une exploitation avec des données réelles (notice, revue du prestataire, rétention et transferts). Les messages envoyés restent soumis à la conservation de Telegram.

## Tests

```sh
PYTHONPATH=src uv run pytest -q tests/test_telegram_bot.py tests/test_identity.py
```

Les tests locaux simulent l'API Telegram, utilisent des bases SQLite temporaires et vérifient les permissions, le code à usage unique, les citations et les décisions de ticket. Le test réseau de bout en bout nécessite un jeton créé avec BotFather.
