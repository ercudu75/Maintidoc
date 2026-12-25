# Phase 5 — Comptes, permissions et gouvernance

## Complément CNDP / RGPD du 2 décembre 2026

La page **Confidentialité** conserve la réception initiale et affiche le cadre applicable lorsque le responsable l’a documenté. Une demande peut être examinée, avoir des actions en cours ou être clôturée avec une réponse motivée. Pour une demande d’effacement, les résultats sont suivis séparément pour le compte, les parcours, la maintenance, le corpus et l’index, les sauvegardes et les prestataires. Une copie en attente bloque la clôture comme traitée. Après un effacement de compte, le responsable communique la suite par le canal proportionné validé pour le dossier, puisque l’ancien compte ne peut plus se connecter.

### Décider et configurer

1. Consigner le responsable, la qualification territoriale, les finalités, la légitimité et les durées dans un registre protégé. Pour la loi 09-08, conserver l’issue réelle de la formalité. Garder les justificatifs hors dépôt et renseigner uniquement leurs références dans l’application.
2. À partir de [l’exemple de configuration](../config/privacy-deployment.example.json), préparer le fichier effectif `config/privacy-deployment.json`. Utiliser `ma` pour la loi 09-08 et `eu` pour le RGPD lorsque leur application a été documentée. Sans décision complète, l’écran affiche « Cadre à qualifier ». Pour les anciens dossiers, utiliser **Cadre applicable et échéances** après revue de la décision.
3. Relire la notice organisationnelle en suivant [le modèle](../config/privacy-notice.example.md). Renseigner la référence de revue, le contact, la version et l’empreinte SHA-256 du texte UTF-8 après suppression des espaces de début et de fin. La moindre modification du texte exige une nouvelle empreinte validée.
4. Pour les transferts, renseigner `service_account`, `data_categories`, localisation, rétention, accord et décision dans `config/provider-approvals.json` d’après [l’exemple](../config/provider-approvals.example.json). Les catégories implémentées sont `technical_text` pour les appels de rédaction/vérification et `invitations` pour les deux services de messagerie. `transfer_evidence` comporte une référence distincte pour chaque cadre configuré. La décision doit couvrir le compte réellement connecté et rester valide. L’agent ne détermine pas lui-même si ces références satisfont le droit.

Pour les utilisateurs connectés, Qwen3-VL et Tesseract traitent les images localement par défaut. En mode Vision et dans le parcours contrôlé sur le corpus fictif, le choix **Gemini 3.5 Flash-Lite → Qwen3-VL local** demande la catégorie `reviewed_technical_photo` dans l’approbation Gemini, une clé configurée sur le serveur et la confirmation de l’image normalisée après aperçu. Une autre image exige sa propre confirmation. Gemini reçoit uniquement les pixels normalisés et l’instruction d’inspection. Qwen3-VL prend le relais si Gemini est bloqué, indisponible ou atteint son quota. OCR.space conserve son propre contrôle et n’envoie pas les photos des comptes connectés.

Le filtre des textes bloque certains marqueurs courants comme les adresses e-mail et clés API. Il ne reconnaît pas tous les noms, identifiants ou contenus indirectement personnels. Les outils opérateur préexistants sans base d’identité restent réservés aux données fictives et ne doivent pas être exposés comme un second portail.

| Traitement | Supports à examiner | Décision restant au responsable |
|---|---|---|
| Comptes et invitations | SQLite identité, traces de sécurité, EmailJS et Gmail | Finalité, durées des comptes et copies de messagerie, cadre des invitations réelles |
| Maintenance | SQLite tickets, brouillons, auteurs, réponses et historiques MCP | Conservation du suivi, données des tiers, motifs d’exception et accès |
| Assistant | SQLite des parcours et photos temporaires, routes Ollama, Groq, Gemini et OCR.space | Destinataires réels, nécessité de chaque champ et des photos, réglages du compte fournisseur |
| Bibliothèque | SQLite catalogue, fichiers extraits et collections Qdrant | Revoir le corpus en cas d’ajout de documents contenant des données personnelles et encadrer leur réindexation |
| Demandes et sauvegardes | SQLite identité, exports téléchargés, copies locales et journal de reprise | Durées, preuve de remise, procédure de restauration et sort des copies hors de l’application |

### Traiter et conserver

- Les demandes d’accès relevant de la loi 09-08 sont signalées à traiter sans délai. Pour les rectifications concernées, l’agent affiche dix jours francs et le responsable saisit la date vérifiée avec une référence. Une demande d’effacement ou de limitation pouvant relever de l’article 8 demande une qualification explicite. Enregistrer les reports motivés et leurs suites dans l’historique. Appliquer aussi l’échéance RGPD lorsqu’elle est applicable. Consigner une éventuelle prolongation européenne après notification à la personne sans modifier la contrainte marocaine.
- **Effacer le compte et les parcours locaux** nécessite le journal protégé `MAINTIDOC_PRIVACY_RECOVERY_JOURNAL`, situé hors du dossier de données et de ses instantanés, puis une confirmation explicite. L’opération retire les identifiants, coupe les accès et nettoie les parcours inactifs. Elle garde un identifiant relationnel pseudonymisé. Un parcours encore actif attend une reprise. Les comptes administrateurs nécessitent d’abord une décision de continuité.
- L’export courant sert à fournir les données structurées accessibles. Le responsable examine le texte libre et les participations à d’autres dossiers, puis réalise et consigne les compléments nécessaires. Les suppressions de contenus partagés, copies prestataires et sauvegardes suivent les décisions par stockage. Examiner aussi les copies SQLite, les exports déjà téléchargés et les index reconstruits.
- La purge existante reste simulée par défaut. `closed_privacy_case_days` peut être activé après décision de conservation, à partir de la clôture enregistrée. Les dossiers en cours restent exclus. Le planificateur existant peut appeler la commande en mode application après configuration. **Paramètres → Dernière purge planifiée** affiche la tentative, le dernier succès et le report éventuel sur les tickets.

### Restauration isolée

Arrêter les services avant la restauration. Rétablir la base, les données et les fichiers isolés, puis utiliser le journal indépendant actuel pour rejouer les effacements du compte et des parcours ainsi que les restrictions journalisées. La commande est `uv run --locked python -m maintidoc.privacy_recovery --data-root CHEMIN_RESTAURÉ --journal CHEMIN_JOURNAL_COURANT`. Relancer si des traitements sont encore signalés actifs. Avant le retour en service, vérifier manuellement les restrictions et révocations hors journal, les approbations de maintenance, les indices, les copies externes et les suppressions des autres stockages. Le journal lui-même contient des identifiants techniques et demande une durée, une protection et une stratégie de sauvegarde distinctes.

Le [complément CNDP](../phases/05-conformite-cndp-maroc.md) contient les sources officielles et les décisions restant à valider. Les justificatifs et les copies externes doivent être revus avant un usage organisationnel.

État au 1 décembre 2026 : socle fonctionnel implémenté et testé en démonstration locale. La phase demeure **en cours** : les exigences d’effacement coordonné, de sauvegarde/restauration et plusieurs décisions organisationnelles restent à terminer. Aucun envoi réel d’invitation n’a été effectué pendant cette implémentation.

## Fonctionnement livré

L’entrée `app.py` passe par `maintidoc.access_ui`. Un utilisateur non connecté voit la connexion et la demande de réinitialisation. Le premier administrateur se crée par une commande locale interactive. Il invite ensuite des utilisateurs individuels ; chacun active son compte par un lien à usage unique et choisit son mot de passe. Après connexion, l’utilisateur accède à **Mes tickets**, **Assistant documentaire**, **Mon compte** et **Confidentialité**. Mon compte affiche le rôle attribué et le statut actif ; la confidentialité est un parcours distinct.

Les mots de passe utilisent Argon2id via `argon2-cffi`. Les liens d’invitation, de réinitialisation et les sessions sont aléatoires ; leurs empreintes sont stockées dans la base d’identité. Les sessions durent une heure, les invitations 24 heures par défaut et les réinitialisations 30 minutes. Les anciennes invitations sont invalidées lors d’un remplacement. L’activation est atomique, y compris lors de deux tentatives simultanées. La connexion est limitée à cinq tentatives échouées en quinze minutes par adresse normalisée. Les invitations sont limitées à vingt par heure par administrateur.

Le compte initial est une exception de première installation, créée par l’opérateur local. Son e-mail n’a pas été vérifié par l’envoi d’un lien ; le compte initial ne doit donc pas servir à démontrer la vérification de boîte mail des comptes invités. La connexion est maintenant restaurée après actualisation de la page ou redémarrage de Streamlit tant que la session serveur est encore valide. La durée absolue reste d’une heure : un rafraîchissement ne la prolonge pas.

La route HTTP et l’interface partagent le même service de session, même quand Streamlit recharge un module Python. Le portail attend que le navigateur renvoie le cookie avant de terminer la connexion.

### Matrice des permissions

| Rôle | Consultation | Actions |
|---|---|---|
| Demandeur | Ses tickets ouverts/clôturés et réponses publiques, dans son périmètre d’équipement ; documents autorisés | Signaler un problème, approuver son brouillon, consulter ses données et déposer une demande de droit |
| Technicien | Manuel et **Tickets affectés**, dans son périmètre | Répondre, ajouter une note interne, confirmer la clôture d’un ticket affecté avec motif |
| Superviseur | Manuel et **Suivi des tickets**, dans le périmètre affecté | Affecter un technicien habilité, répondre et clôturer après confirmation |
| Administrateur | Gestion des comptes, demandes de confidentialité et consultation des tickets dans les équipements autorisés | Inviter, remplacer/annuler, modifier rôle/périmètres, désactiver, affecter un ancien ticket à un technicien habilité, enregistrer un incident de sécurité |

Le rôle administrateur ne donne pas de droit d’écriture de maintenance. Les comptes administrateurs sont protégés : ils sont exclus des sélecteurs de désactivation et de changement de rôle, et le serveur refuse également ces actions sur eux. Les comptes ordinaires peuvent être désactivés puis réactivés. Le rôle courant du compte sélectionné est prérempli, et un changement de rôle conserve son périmètre existant sauf promotion administrateur. Les périmètres de démonstration sont `san-demo`, `san-other` et `san-read-only`. Les comptes et invitations portent des périmètres définis côté serveur. Une modification d’accès révoque toutes les sessions du compte concerné.

Les listes filtrent la propriété ou l’affectation **avant pagination**. Les détails, références de récidive, messages, brouillons et écritures réappliquent les contrôles. Un doublon appartenant à quelqu’un d’autre bloque la création sans révéler son numéro ou son contenu. Les notes internes restent invisibles au demandeur.

Le compte demandeur conserve le rôle technique `user`. La préparation, l’approbation et la création d’un ticket sont réservées à ce rôle. Le serveur vérifie cette règle aux différentes étapes, y compris les appels MCP directs et les anciens parcours repris. L’assistant refuse une demande de création d’un technicien ou d’un superviseur avant la recherche documentaire et les appels au modèle. Ces comptes conservent la consultation du manuel et les actions de traitement prévues par la matrice.

Dans **Administration → Affectation des tickets historiques**, SQLite fournit la liste des anciens tickets ouverts en attente d’affectation. L’administrateur choisit le ticket, puis un technicien actif habilité pour l’équipement, et renseigne le motif. Pour les nouveaux tickets créés, le superviseur utilise **Suivi des tickets → Tickets ouverts**. Le serveur vérifie que le ticket est toujours ouvert au moment de l’affectation. Le ticket rejoint la liste du technicien et conserve son demandeur et ses événements d’origine. La consultation des tickets clôturés reste soumise aux droits du compte.

Le menu **Consultation des tickets** donne à l’administrateur une vue en lecture seule, par équipement et statut. Pour un ticket clôturé, la vue affiche l’auteur enregistré, la date et le motif. Un ancien identifiant de démonstration ou une clôture sans détails est signalé comme tel. Les tickets restreints restent exclus.

Pour un utilisateur ordinaire, **Mes tickets** regroupe directement ses tickets ouverts et clôturés dans son périmètre. Les cartes présentent ses réponses de maintenance et les motifs de clôture. Les boutons de navigation apparaissent uniquement si la liste dépasse la capacité d’affichage.

### Acteurs et frontières de confiance

`ticket_security` sépare demandeur, personne approuvant la création, exécutant MaintiDoc, canal MCP et technicien affecté. `ticket_actions` conserve aussi l’auteur humain et le canal de création/clôture. Le portail de clôture utilise le canal `streamlit`, le serveur d’outils utilise `mcp-stdio`.

Streamlit, les workers et le serveur MCP restent des processus locaux. Le serveur MCP reçoit le contexte d’identité par l’adaptateur de confiance, hors des arguments accessibles au modèle. Chaque opération revalide la session et les groupes en base. Les appels documentaires authentifiés exigent également un contexte utilisateur vérifié : les groupes seuls ne donnent pas accès aux sources. La consultation d’un fichier recontrôle la version active et les permissions, puis interdit les traversées de répertoire.

Les identifiants de session enregistrés dans les nouveaux brouillons et checkpoints authentifiés sont des empreintes, utilisables seulement comme liaison de propriété. Le jeton de connexion reste en mémoire côté serveur et dans un cookie navigateur HttpOnly ; il peut transiter entre les processus locaux de confiance. Il n’est pas fourni au JavaScript du composant de persistance ni enregistré dans localStorage ou dans l’URL. Les anciens checkpoints de démonstration ne deviennent pas des sessions authentifiées.

C’est une frontière serveur locale équivalente pour cette démonstration ; aucune API FastAPI ni authentification MCP HTTP publique n’a été ajoutée. L’accès au système de fichiers et au compte macOS demeure une autorité d’opérateur. Les commandes historiques de démonstration sans configuration d’identité restent des outils locaux de confiance, à ne pas publier comme endpoints.

Les limites de la phase 3 demeurent actives. Une personne connectée peut exécuter un travail automatique à la fois, avec vingt démarrages/reprises par heure. Les baux expirent et sont libérés après traitement. Le pool Streamlit garde un seul worker lourd pour la machine locale.

### Sessions navigateur persistantes

L’entrée `app.py` utilise l’API publique `st.App` de Streamlit pour monter l’interface et la route HTTP locale `POST /_maintidoc/session`. Un cookie nominatif au projet contient seulement l’identifiant aléatoire de session ; le serveur conserve son empreinte en SQLite et résout à nouveau le compte, le rôle et les permissions. Les navigateurs ou profils distincts conservent leurs sessions séparées. Les onglets d’un même navigateur partagent normalement le même compte et les cookies de ce site.

Le cookie d’authentification est **HttpOnly**, **SameSite=Strict**, `Secure` en HTTPS et limité au chemin de l’application. Le mode HTTP est limité à la machine locale pour cet échange. La connexion dure une heure à partir de l’authentification, sans prolongation implicite au rafraîchissement. La déconnexion révoque le jeton en base et supprime le cookie ; désactivation, changement de permissions et réinitialisation continuent de révoquer les sessions. Un cookie périmé ou révoqué est rejeté et supprimé à la prochaine ouverture de la page.

Streamlit ne pouvant écrire directement un cookie HttpOnly depuis son script, un composant v2 émet un POST vers cette route. Il reçoit un relais aléatoire de 30 secondes lié au navigateur par un cookie anti-CSRF, jamais le jeton d’authentification. La route vérifie l’origine, le cookie anti-CSRF, le relais et la validité de la session avant de déposer le cookie. Les relais sont limités à 100, détenus en mémoire dans le processus serveur, et un relais consommé peut seulement accuser réception de son propre cookie déjà posé. Un redémarrage pendant cet échange initial peut nécessiter de recommencer la connexion ; une session dont le cookie a déjà été posé reste restaurable après redémarrage grâce à SQLite. Un déploiement multi-processus demanderait un mécanisme de relais partagé approprié.

La correction a été vérifiée avec deux contextes Chrome isolés : connexion Alice/Bob, rafraîchissement des deux pages, nouvel onglet, impossibilité de lire le cookie d’authentification avec `document.cookie`, déconnexion sans affecter l’autre navigateur, désactivation et expiration. Les résultats expurgés figurent dans `docs/reports/phase-05-browser-session-check.json`. Huit tests HTTP supplémentaires couvrent aussi l’origine, le CSRF, le rejeu, HTTPS, le sous-chemin et les limites de taille.

Références d’implémentation : [état Streamlit et actualisation](https://docs.streamlit.io/develop/api-reference/caching-and-state/st.session_state), [extension ASGI st.App](https://docs.streamlit.io/1.65.0/develop/api-reference/server/st.app), [composants v2](https://docs.streamlit.io/develop/api-reference/custom-components/st.components.v2.component).

## Démarrage et invitations

Depuis la racine du projet :

```sh
uv sync --locked
uv run python -m maintidoc.identity bootstrap --email admin@example.com
uv run streamlit run app.py
```

Remplacer l’adresse d’exemple par celle de l’administrateur. Le nom et le mot de passe sont demandés dans le terminal ; le mot de passe reste masqué. Aucune création de compte réel n’a été exécutée automatiquement dans le cadre des tests.

Si Python signale `No module named maintidoc`, vérifier l’installation et les attributs macOS. Python ignore les fichiers `.pth` portant l’attribut « masqué ». Depuis la racine, `chflags -R nohidden .venv` retire cet attribut du contenu de l’environnement, puis `uv sync --locked --reinstall-package maintidoc-san` réinstalle la liaison du paquet. Le nom `.venv` suffit à masquer le dossier dans Finder : ne pas appliquer l’attribut récursivement à son contenu. Le test `tests/test_installation.py` vérifie l’importation et la création d’un administrateur fictif sans `PYTHONPATH` depuis un répertoire temporaire.

La configuration Streamlit livrée écoute uniquement sur `127.0.0.1`, conserve les protections CORS/XSRF et désactive les statistiques d’usage. Pour une autre machine, il faut définir une adresse accessible et configurer HTTPS, la politique de référent et la journalisation du reverse proxy avant un déploiement partagé. Ces éléments ne sont pas configurés ici.

### Démonstration personnelle locale confirmée

Le 1 décembre 2026, l’opérateur a confirmé une démonstration personnelle locale, avec le porteur du projet comme responsable/contact. Une notice effective décrivant ce périmètre a été créée et la configuration locale `config/invitation-settings.json` lie ce contexte à son compte administrateur actif. Aucun mail n’a été envoyé pendant cette correction.

Cette autorisation de démonstration est limitée aux invitations EmailJS avec une adresse d’activation loopback (`127.0.0.1` ou `localhost`). Elle ne vaut pas revue contractuelle/DPA, n’autorise pas un déploiement partagé et n’active pas les modèles cloud. Une adresse publique non locale invalide ce contexte. Un blocage d’incident EmailJS reste prioritaire sur cette configuration.

Le formulaire d’invitation contient uniquement nom, e-mail et rôle. Le serveur choisit les groupes par défaut adaptés au rôle ; les périmètres techniques ne figurent plus dans ce formulaire. La personne reçoit le rôle choisi lorsqu’elle active son lien ; aucune approbation supplémentaire du compte n’est attendue. Le compte initial administrateur est déjà actif.

Les prérequis de messagerie sont vérifiés avant la création d’un lien. Un échec ou une incertitude d’envoi invalide uniquement le lien concerné, sans supprimer un éventuel remplacement concurrent. Le bouton est indisponible avec des raisons précises si la configuration manque. L’écran Paramètres permet de consulter ces raisons et la notice.

### Avant une utilisation pour une organisation

Pour autoriser ce contexte d’envoi, compléter la revue suivante plutôt que réutiliser l’autorisation personnelle :

1. Compléter et faire valider `config/privacy-notice.example.md`, puis enregistrer la version effective dans `config/privacy-notice.md`. Le fichier d’exemple seul n’autorise aucune activation. Mettre à jour la version de notice lors d’une modification substantielle.
2. Définir les variables figurant dans `.env.example` dans le `.env` ignoré. Les secrets existants n’ont pas été modifiés.
3. Documenter la décision du prestataire dans `config/provider-approvals.json` et régler `MAINTIDOC_INVITATIONS_APPROVED=yes` après revue du compte Gmail, du DPA, des transferts et de la notice.
4. Régler le modèle EmailJS : destinataire `{{to_email}}`, nom `Admin MaintiDoc`, lien `{{activation_url}}` et notice `{{privacy_notice_url}}`. Le champ `{{message}}` contient aussi ces informations pour compatibilité. Désactiver l’historique détaillé et revoir les copies de la boîte Gmail.
5. Inviter depuis **Administration → Utilisateurs**. Un nouvel envoi à la même adresse remplace le lien précédent. Un échec ou un délai réseau reçoit un message d’échec ou d’incertitude ; aucun compte n’est activé par le simple envoi.

Le portail présente la notice avant activation et enregistre sa version. Cette présentation ne vaut pas consentement universel. Sans notice effective, le parcours d’activation et l’envoi depuis l’administration sont bloqués. Le lien `?privacy=1` affiche la notice sans compte ; les liens `?invite=…` et `?reset=…` sont des secrets temporaires à protéger dans les journaux et l’historique.

### Prestataires cloud

Sur les parcours authentifiés, Groq, Gemini et OCR.space sont bloqués tant que leur décision de mise en service manque ou expire. EmailJS suit cette règle pour un contexte organisationnel ; la démonstration personnelle locale explicitement confirmée ci-dessus dispose d’une autorisation distincte, limitée à la messagerie. Le fichier `config/provider-approvals.example.json` contient uniquement des décisions désactivées. Chaque entrée autorisée du fichier effectif doit comporter :

`approved`, `controller`, `purpose`, `data_categories`, `processing_location`, `dpa_evidence`, `transfer_evidence`, `retention`, `approved_by`, `review_until` (date ISO).

Les clients texte et vision reviennent aux modèles locaux lorsque le prestataire est bloqué ; OCR.space ne transmet aucune photo. Une approbation doit concerner le service, le compte et les données réellement utilisés. Ce mécanisme n’est pas un détecteur universel de données personnelles : la minimisation des textes libres et des photos après autorisation d’un service reste à compléter et tester. Les anciens benchmarks synthétiques lancés par l’opérateur local restent des outils distincts du parcours authentifié.

## Confidentialité, droits et incidents

**Confidentialité** propose une version HTML lisible et un JSON en français des données structurées locales : profil, événements propres, invitations correspondantes, tickets possédés et messages publics. Il exclut les mots de passe, jetons et notes internes. Les textes libres peuvent mentionner des tiers : une relecture et un complément du responsable restent nécessaires pour satisfaire une demande d’accès complète. La portabilité n’est pas présumée juridiquement applicable à tous les traitements.

### Présentation des exports personnels — version 2

Le téléchargement JSON porte des noms de sections et de champs français. Les rôles, événements et états sont expliqués ; les dates numériques sont remplacées par des dates lisibles dans `Africa/Casablanca`, avec les variations historiques du fuseau. Les horodatages ISO 8601 et identifiants complets utiles à la traçabilité restent regroupés sous **Références techniques**. Aucun UUID n’est présenté comme une donnée chiffrée ou hachée. Les données du stockage ne sont pas modifiées par cette projection de téléchargement.

La version HTML s’ouvre dans un navigateur, affiche les sections vides explicitement (« Aucun ticket enregistré. ») et permet de déplier les références techniques. Elle contient une feuille de style locale, échappe les textes saisis et ne charge aucun script ni aucune ressource externe. Les mots de passe, sessions et champs inconnus ne sont pas recopiés dans la projection. Les notes internes et les tickets d’autrui sont exclus en amont par l’export autorisé.

Le JSON reste structuré et annonce `Version du format : 2`. Les scripts qui lisaient l’ancien fichier téléchargé avec des clés anglaises doivent tenir compte de ce changement. Le contrat interne du service de données reste inchangé. Le statut d’invitation historique `invalidated` devient « Lien inutilisable : utilisé, annulé ou remplacé » : le stockage ne permettant pas de distinguer ces causes, l’export n’en invente aucune.

Les deux copies lisibles créées à partir du fichier fourni par l’utilisateur restent dans son dossier Downloads ; le fichier d’origine est conservé. Les tests d’export emploient exclusivement des personnes et données fictives.

Les utilisateurs corrigent leur nom dans **Mon compte** et ouvrent dans **Confidentialité** une demande d’accès, rectification, effacement, limitation, opposition ou portabilité. Les libellés sont en français, les dates sont lisibles dans le fuseau Africa/Casablanca et les identifiants internes sont remplacés par une référence courte. Le statut « En attente d’examen » concerne la demande et ne conditionne pas l’accès du compte administrateur. Une demande répétée du même type reprend le dossier en attente au lieu d’en créer un doublon. Chaque demande porte sa date de réception, son objectif interne de 21 jours et une échéance d’un mois calendaire. L’administration voit les demandes, le dépassement de l’objectif interne et peut enregistrer une évaluation. Une réponse vide reçoit un message précis. Les comptes administrateurs sont protégés contre la suspension depuis ce parcours. Pour les autres comptes, la suspension associée à une évaluation révoque les sessions et bloque l’inférence ainsi que les opérations métier. Le compte reste accessible pour consulter ses droits après reconnexion.

Une évaluation est enregistrée comme `assessed`, jamais comme un effacement intégral accompli. Il reste à implémenter l’effacement coordonné de toutes les copies, les exceptions/justifications, la notification des destinataires, la clôture documentée et les éventuelles prolongations. Aucun traitement automatique de ces opérations n’est présenté comme effectué.

Le registre d’incidents est réservé à l’administrateur. Il enregistre l’instant de connaissance, une échéance de décision à 72 heures, le risque, la décision et le critère de risque élevé. L’API permet la révocation des sessions, invitations et réinitialisations d’un compte compromis. L’administration peut suspendre immédiatement tous les prestataires cloud et EmailJS ; une table de blocage prévaut sur les décisions de mise en service. La rotation des clés doit être réalisée chez les prestataires. Les notifications réelles aux autorités/personnes relèvent du responsable et ne sont pas envoyées par les tests.

## Conservation et nettoyage

`config/retention-policy.json` configure les paramètres actuellement implémentés : invitations valides 24 heures, suppression des invitations invalidées/expirées après 48 heures, audit 180 jours, brouillons expirés/rejetés 30 jours après leur expiration et tickets clôturés 180 jours après clôture.

```sh
uv run python -m maintidoc.retention
uv run python -m maintidoc.retention --apply
```

La première commande produit une simulation avec des comptages uniquement. La seconde applique le nettoyage local des identités, de la maintenance et des workflows expirés. Elle respecte les tickets sous conservation justifiée, les références de récidive et les travaux actifs. Elle supprime les copies de brouillons associées aux tickets éliminés et reste idempotente. Les motifs de conservation et leur date de revue sont stockés dans `retention_holds` ; une revue échue est signalée, sans suppression implicite du dossier.

Un modèle launchd est livré dans `config/org.maintidoc.purge.plist.example`. **Aucun job système n’a été installé.** Adapter les chemins et approuver la politique avant de planifier cette commande. Le contrôle d’inactivité des comptes, les purges de copies système, des vecteurs contenant d’éventuelles données personnelles, des sauvegardes et des boîtes mail restent à réaliser. Les périodes proposées dans le plan pour ces catégories ne sont pas des contrôles actifs.

Le corpus documentaire de démonstration reste le manuel SAN fictif. Les photos utilisateurs demeurent temporaires et ne sont pas ajoutées au corpus/vectorisées. Cela n’autorise pas l’importation de documents personnels sans une gouvernance supplémentaire.

## Registre de traitements et décisions à valider

| Traitement | Finalité / données minimales | Destinataires et conservation | Décision restante |
|---|---|---|---|
| Comptes et sessions | Accès nominatif ; identifiant stable, e-mail, nom, rôle, groupes, empreintes | Administrateurs habilités ; sessions 1 h | Responsable, base légale, comptes inactifs et durée du compte |
| Invitations | Création autorisée et vérification de boîte ; destinataire, lien limité | EmailJS et Gmail si approuvés ; 24 h + nettoyage 48 h | DPA, localisation, transferts, historique et copies de boîte |
| Tickets/messages | Traitement des signalements, validation humaine et suivi | Demandeur, technicien affecté, superviseur du périmètre ; clôture + 180 j de démonstration | Base légale, durées validées et garanties du texte libre |
| Photos | Comprendre une observation de maintenance | Modèle local ; prestataire uniquement après validation ; temporaires | Minimisation et règles de transfert de photos personnelles |
| Audit et incidents | Sécurité et preuve des opérations | Administration habilitée ; audit 180 j de démonstration | Intérêt légitime/obligation identifiée, durée du registre incidents |
| Demandes de droits | Recevoir et suivre les demandes | Gestionnaire de confidentialité de démonstration : administrateur | Applicabilité, identité/contact responsable, traitement complet et durée des dossiers |

Le porteur doit consigner l’analyse territoriale Maroc/EEE de l’article 3, le rôle de chaque entité, les bases légales et intérêts poursuivis, les prestataires et transferts, le contact des droits, l’autorité compétente, l’examen AIPD/DPO/représentant et les mécanismes de restauration. Les tests techniques ne valident pas ces décisions à sa place.

### Procédure d’incident à adapter

1. L’opérateur consigne la connaissance et contacte le décideur du responsable ; les contacts réels sont à désigner hors de l’application également.
2. Révoquer les accès concernés et suspendre les intégrations exposées. Remplacer les clés auprès des prestataires et redémarrer les processus concernés. Préserver les éléments nécessaires dans un accès restreint.
3. Évaluer la nature des données, les personnes et le risque ; documenter la décision de notification et ses motifs, y compris une décision de non-notification.
4. Suivre les délais et conditions des articles 33/34 avec le responsable. Ne pas attendre une preuve technique parfaite pour transmettre l’alerte interne. Les 72 h constituent un délai de notification conditionnel, pas une permission d’attendre pour contenir.
5. Restaurer uniquement après application des mesures d’effacement/restriction antérieures ; tester cette procédure avant mise en service partagée.

## Fichiers et preuves

- Services : `identity.py`, `auth_boundary.py`, `access_ui.py`, `invitations.py`, `governance.py`, `retention.py`, `provider_policy.py`.
- Intégration : `app.py`, `ui.py`, `storage.py`, `workflow.py`, `workflow_backend.py`, `workflow_worker.py`, `workflow_ui.py`, `maintenance_store.py`, `maintenance_client.py`.
- Tests nouveaux : `tests/test_identity.py`, `tests/test_phase5_access.py`, `tests/test_installation.py`, `tests/test_access_admin_ui.py` et `tests/test_browser_sessions.py` et `tests/test_personal_export.py` ; conservation des régressions des phases précédentes.
- Notebook français exécuté : `notebooks/06-comptes-permissions-et-gouvernance.ipynb`.
- Résultats : `docs/reports/phase-05-tests.xml`, rapport PDF et matrice JSON de cette phase.

Les tests se reproduisent avec :

```sh
MAINTIDOC_TEST_QDRANT_URL=http://127.0.0.1:6333 uv run python -m pytest -q
```

La suite utilise des comptes et bases isolés, des réponses documentaires déterministes et des transports mail simulés. Les tests MCP lancent le protocole réel en sous-processus et les tests Qdrant utilisent des collections isolées du service Docker. Les tests ne constituent pas un benchmark de qualité des LLM ni une validation juridique.
