# Phase 4 · Maintenance via MCP

MaintiDoc utilise un serveur de maintenance fictif, une base SQLite et le SDK Python officiel `mcp` 2.3.0 verrouillé dans `uv.lock`. Le client démarre le serveur local à la demande. Le transport `stdio` utilise les entrées et sorties du sous-processus comme liaison MCP. Chaque échange initialise puis ferme sa session. [SDK Python MCP](https://py.sdk.modelcontextprotocol.io/client/) · [Transport stdio](https://py.sdk.modelcontextprotocol.io/run/)

## Démarrer la démonstration

Depuis la racine du projet, synchroniser les dépendances et démarrer Qdrant. Sur une bibliothèque vierge, préparer les encodeurs, l’OCR et le manuel.

```bash
uv sync --locked
docker compose up -d --wait qdrant
PYTHONPATH=src uv run --locked maintidoc provision --phase2
PYTHONPATH=src uv run --locked maintidoc ingest
PYTHONPATH=src uv run --locked streamlit run app.py
```

Les commandes chargent explicitement le code de `src/`, y compris lorsque Python ignore le fichier `.pth` masqué de l’installation éditable sur ce Mac. Le parcours de lecture directe fonctionne avec Tesseract pour la photo du panneau. Les parcours qui rédigent ou vérifient une synthèse utilisent le service Ollama local selon la configuration des phases 2 et 3.

Dans Streamlit, sélectionner **Orchestration contrôlée** et confirmer `SAN-LAB-2000`. Demander « Consulte l’historique et les tickets ouverts. » pour essayer la lecture. Pour le scénario complet, sélectionner **Vision**, joindre [le panneau AL-02 simulé](../benchmarks/vision-fixtures/panel-al-02.png) et demander « Quel code est affiché sur cette photo et que signifie-t-il dans le manuel ? Consulte l’historique et les tickets ouverts puis prépare un ticket. » Le tableau d’alarmes page 5 renvoie à FIG-03 page 4. L’assistant affiche séparément les observations du panneau et les références de maintenance. Pour un essai texte, « Prépare un ticket pour AL-02 » utilise le tableau du manuel directement.

Le service initialise `data/maintenance-demo.sqlite3` au premier accès et conserve les tickets après redémarrage. Pour une nouvelle démonstration, démarrer Streamlit avec `MAINTIDOC_MAINTENANCE_DB=data/maintenance-demo-nouvelle.sqlite3 PYTHONPATH=src uv run --locked streamlit run app.py`. Un fichier neuf reçoit les équipements, incidents et tickets fictifs initiaux. Une reprise de brouillon doit retrouver le même fichier. Les tests et le notebook utilisent des bases temporaires séparées.

## Outils et responsabilités

| Opération | Paramètres métier | Résultat |
|---|---|---|
| `get_equipment_history` | Identifiant d’équipement, limite de 1 à 8, décalage | Incidents autorisés avec identifiant, date UTC et source |
| `get_open_tickets` | Identifiant d’équipement, limite de 1 à 8, décalage | Tickets ouverts et liés au même équipement, à examiner par le technicien |
| `get_closed_tickets` | Identifiant d’équipement, limite de 1 à 8, décalage | Tickets clôturés et, si disponibles, date, auteur et motif enregistrés |
| `triage_tickets` | Équipement et problème normalisé | Ticket exact, correspondance possible à comparer ou résultat vide |
| `create_ticket` | Brouillon canonique, référence d’approbation, clé d’idempotence | Reçu avec identifiant du ticket et statut `open` |
| `close_ticket` | Identifiant du ticket et référence de confirmation | Reçu avec statut `closed`, date et motif de clôture |

Une liste vide indique une lecture réussie. Une interdiction, un équipement inconnu et un délai dépassé donnent des états distincts. Les passages du manuel gardent leurs pages. Les résultats MCP gardent leurs identifiants, dates et source `maintenance-demo`. Streamlit affiche les descriptions du service comme du texte. L’agent maintenance reprend les références des dossiers dans le brouillon et les faits documentaires vérifiés dans les constats.

LangGraph choisit les appels selon la demande. Le processus de l’application transmet le principal de démonstration au serveur par sa configuration de lancement. Le serveur vérifie les droits sur l’équipement à chaque appel. Le groupe `san-demo` peut consulter et créer pour `SAN-LAB-2000`. Le groupe `san-read-only` a un droit de lecture sur ce même équipement et `san-other` a un périmètre séparé. L’authentification des utilisateurs et le déploiement relèvent des phases suivantes.

## Valider et créer un ticket

Le tri compare l’équipement, le code d’alarme ou le texte normalisé après `Symptôme :`, ainsi que le composant reconnu. Deux composants renseignés et différents désignent deux clés distinctes. Si seul un dossier renseigne le composant, MaintiDoc affiche le dossier comme correspondance possible. Pour un ancien ticket, MaintiDoc essaie de reconstruire la clé à partir du titre et du signalement initial. Une photo peut fournir un code via la lecture vérifiée du panneau.

- Un ticket ouvert correspondant apparaît avec son numéro pour consultation. Le parcours s’arrête avant le brouillon.
- Pour une correspondance possible, **Consulter le ticket existant** termine le signalement. **Confirmer un problème distinct** permet de préparer un brouillon qui conserve la référence du dossier comparé.
- Pour un ticket clôturé correspondant, MaintiDoc présente le dossier et son motif lorsqu’il est disponible. **Confirmer la récidive** permet de préparer un brouillon lié à l’ancien ticket. **Terminer sans ticket** termine la consultation.
- Un problème suffisamment précis sans correspondance donne lieu à un brouillon. Un symptôme déclaré peut rester une observation à vérifier par le technicien.
- Une demande incomplète attend une précision. Le refus du brouillon conserve le motif dans SQLite. L’approbation humaine reste nécessaire pour ouvrir le ticket.

Le champ **Code d’alarme corrigé** remplace le code saisi précédemment. Si une modification du brouillon change l’identité du problème, le brouillon initial est retiré. MaintiDoc affiche un doublon ouvert identifié ou demande de relancer le signalement corrigé pour refaire les vérifications.

1. MaintiDoc enregistre le brouillon avec son identifiant, sa révision, le principal, les références, les incertitudes et l’empreinte du contenu.
2. Streamlit affiche le titre et la description exacts. **Modifier** si nécessaire, **Refuser le brouillon** pour clôturer, ou **Approuver et créer le ticket fictif** pour autoriser l’écriture. Modifier augmente la révision et ramène à la validation.
3. LangGraph reprend la demande avec ses compteurs enregistrés et recontrôle le périmètre documentaire et les droits. L’approbation locale est liée à la session et à la révision exacte. Elle expire au plus tard dix minutes après sa délivrance.
4. Le serveur contrôle le périmètre de maintenance, la révision, le contenu et l’échéance. SQLite enregistre dans une seule transaction la consommation de l’approbation, le ticket et l’événement d’audit.
5. Après une perte de réponse, **Vérifier le résultat enregistré** recherche le reçu de l’opération dans la base locale. Un nouveau passage de la même opération autorisée avec la même clé retrouve le ticket existant. Une clé associée à un autre contenu est rejetée.

Le profil standard partage **120 secondes de travail automatique**, **6 appels modèle** et **3 appels MCP** sur toute la demande. L’attente du technicien est exclue. Dans un parcours de création, deux appels de lecture laissent une place pour l’écriture. Toute répétition d’un outil ou demande de page compte comme un appel supplémentaire. Le workflow affiche la première page et signale une suite éventuelle. Les essais peuvent choisir un budget de temps séparé dans Streamlit.

Le journal associe l’utilisateur, la demande, la révision et le reçu final. Les références et clés d’approbation restent dans la base et l’échange local de création. Les scénarios testés utilisent des données synthétiques. Les tickets ouverts présentés sont ceux consultés lors de la préparation. L’idempotence protège la répétition d’une même opération approuvée.

## Clôturer un ticket fictif

Pour voir les deux catégories, cliquez sur **Voir les tickets ouverts et clôturés** ou demandez « Consulte les tickets ouverts et clôturés. » La consultation effectue deux lectures MCP et affiche les résultats dans des onglets séparés. Chaque fiche présente le statut et les détails du ticket. Pour un ticket clôturé, l’auteur affiché est l’identité de démonstration enregistrée par le serveur. La consultation des seuls tickets clôturés utilise un appel MCP.

Dans **Orchestration contrôlée**, demandez « Consulte les tickets ouverts. » pour `SAN-LAB-2000`. Dans **Tickets ouverts**, sélectionnez un ticket, saisissez le motif, puis cliquez sur **Confirmer la clôture**. **Annuler la clôture** efface le formulaire sans préparer de confirmation ni appeler l’outil. La clôture est une action séparée de la consultation terminée et utilise un appel MCP sans appeler le modèle.

La confirmation saisie dans l’interface est liée à la session, au ticket, à l’équipement, à l’identifiant de l’action et au motif. Le serveur vérifie le droit d’écriture et l’expiration de la confirmation. Dans une seule transaction, il passe le ticket de `open` à `closed`, conserve son motif de clôture et enregistre l’événement `ticket_closed`. Un renvoi de la même confirmation retourne le reçu existant. Deux confirmations concurrentes ne peuvent pas produire deux événements. En cas de résultat incertain, relancez la consultation avant de réessayer.

## Vérifier

```bash
MAINTIDOC_TEST_QDRANT_URL=http://127.0.0.1:6333 PYTHONPATH=src uv run --locked python -m pytest -q
```

- [Notebook Phase 4 avec le scénario photo, l’approbation et les cas de refus](../notebooks/05-mcp-et-validation-humaine.ipynb)
- [Rapport des essais de phase 4](reports/phase-04-validation.md)
