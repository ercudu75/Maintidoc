# Instructions pour l’agent — Mise en œuvre du complément CNDP de la Phase 5

Date : 2 décembre 2026. Statut : **mission préparée, implémentation non commencée par ce document**.

## 1. Mission et résultat attendu

Tu interviens sur MaintiDoc_SAN, assistant de maintenance documentaire et multimodale disposant de tickets locaux, d’une interface Streamlit, d’outils MCP et de comptes individuels. Ta mission est de transformer le [complément CNDP / loi 09-08](05-conformite-cndp-maroc.md) en fonctionnalités vérifiables et en procédures exploitables.

À l’issue de la mission, les demandes de confidentialité doivent avoir un suivi fidèle aux opérations réalisées, les délais doivent tenir compte du cadre applicable, les transmissions externes doivent respecter les décisions enregistrées, et la conservation doit couvrir les copies effectivement inventoriées.

**La création de ce fichier ne lance pas cette mission.** Commencer les modifications applicatives uniquement lorsque l’utilisateur confie explicitement son implémentation. Ce document ne contient aucun code et ne demande aucun changement immédiat de configuration.

## 2. Documents à lire et ordre de référence

Lire d’abord les instructions applicables au dépôt, puis :

1. [Complément CNDP](05-conformite-cndp-maroc.md) : contexte marocain, chantiers et critères MA-01 à MA-12.
2. [Phase 5](05-security-and-governance.md) et [guide de fonctionnement actuel](../docs/phase-05-security.md) : comptes, permissions, invitations, confidentialité et limites connues.
3. [Phase 4](04-mcp-and-human-approved-tickets.md) : validation humaine, idempotence et garanties des écritures MCP. Vérifier le code actuel, car le triage et les outils ont évolué après le cadrage initial.
4. [Phase 3](03-agent-orchestration.md) : état des parcours, photos, interruptions, reprises et budgets.
5. [Phase 1](01-document-storage-and-ingestion.md) et [Phase 2](02-retrieval-and-evidence.md) : provenance des éléments, indexation et contrôle des sources.
6. [Phase 6](06-evaluation-and-reranker-adaptation.md) et [Phase 7](07-deployment-and-final-product.md) : limites du futur benchmark et exigences de restauration à préparer, sans commencer ces phases.

Les décisions explicites de l’utilisateur priment sur ces documents. Les sections anciennes décrivant le prototype ne remplacent pas l’inspection du code actuel. Signaler les divergences et conserver les garanties déjà implémentées.

Pour une interprétation juridique ou un changement de règle, vérifier les sources officielles liées au complément CNDP. Dater la vérification. Ne pas présenter les paramètres de démonstration comme une prescription légale.

## 3. Périmètre et garanties à préserver

Rester dans le complément de Phase 5. Réutiliser Python avec uv, les services existants, SQLite, Qdrant sous Docker, Streamlit et les frontières MCP actuelles. Justifier toute nouvelle dépendance ; ne pas ajouter un service ou remplacer l’architecture sans nécessité démontrée.

Préserver impérativement :

- La consultation par l’utilisateur ordinaire de ses propres tickets ; les périmètres des techniciens et responsables ; les restrictions documentaires côté serveur.
- La distinction entre administration des comptes, traitement des demandes de confidentialité et autorité de maintenance. Ne pas déduire automatiquement les deux dernières du rôle administrateur.
- Les invitations à usage unique, l’attribution contrôlée des rôles, la protection des administrateurs et la persistance de session après actualisation pendant sa durée de validité.
- Le triage des tickets, les doublons, les liens de récidive, les motifs de rejet et de clôture, les acteurs et les attributions historiques non résolues.
- L’approbation explicite du contenu exact d’un brouillon, son expiration, l’idempotence, les contrôles au moment de l’écriture et la résistance aux doubles clics/reprises.
- Les preuves documentaires et les règles d’abstention lorsque le texte ou la photo ne permet pas de conclure. Une donnée issue d’un ticket ou d’un document ne peut pas conférer de permission.

Cette mission n’autorise pas de dépôt CNDP, d’achat, de déploiement public, d’envoi réel de mail, de modification d’un compte fournisseur ou de purge des données de la démonstration. Préparer les livrables et simulations nécessaires ; une opération externe ou destructive réelle doit disposer de l’autorisation adaptée.

## 4. Démarrage obligatoire : exploration en lecture seule

Avant tout changement applicatif :

| Zone à inspecter | Points à établir |
|---|---|
| [Identité](../src/maintidoc/identity.py), [sessions navigateur](../src/maintidoc/browser_sessions.py) | Identités, rôles, révocation, tables sensibles, transactions et export. |
| [Gouvernance](../src/maintidoc/governance.py), [export lisible](../src/maintidoc/personal_export.py) | États réels, délais actuels, restrictions, incident et limites des exports. |
| [Stockage maintenance](../src/maintidoc/maintenance_store.py), [serveur MCP](../src/maintidoc/maintenance_server.py) | Propriété, messages, brouillons, approbations, récidives, clôtures et idempotence. |
| [Orchestration](../src/maintidoc/workflow.py), [interface](../src/maintidoc/workflow_ui.py) | Photos, reprises, caches, résultats conservés et propagation des droits. |
| [Invitations](../src/maintidoc/invitations.py), [politique prestataires](../src/maintidoc/provider_policy.py) | Notice, autorisations organisationnelles, exception technique de démonstration et suspension d’incident. |
| [Texte cloud](../src/maintidoc/cloud_text.py), [vision cloud](../src/maintidoc/cloud_vision.py), [OCR cloud](../src/maintidoc/cloud_ocr.py) | Appels réels, replis, données transmises et accès sans interface. |
| [Rétention](../src/maintidoc/retention.py), configuration et scripts existants | Simulation, limites de purge, verrous, sauvegardes et planification effective. |
| Tests et [notebook Phase 5](../notebooks/06-comptes-permissions-et-gouvernance.ipynb) | Garanties déjà couvertes et démonstrations reproductibles. |

Lire les configurations nécessaires sans afficher les secrets du fichier `.env`. Ne jamais les recopier dans un rapport, un notebook ou une capture de test.

Produire avant l’implémentation un diagnostic court : schémas actuels, flux de données, commandes de vérification existantes, écarts au complément CNDP, proposition de modifications et dépendances organisationnelles. Ne pas demander de revalider une décision déjà donnée ; demander uniquement les informations manquantes dont dépend réellement une action.

## 5. Méthode de travail : tests avant modifications

1. Établir la référence en exécutant les tests existants dans l’environnement uv. Distinguer succès, échec et tests non exécutés faute de service.
2. Pour chaque lot ci-dessous, écrire d’abord les tests comportementaux sur des données isolées. Les exécuter et conserver les échecs attendus.
3. Implémenter le minimum nécessaire pour satisfaire ces comportements en réutilisant les services applicatifs.
4. Exécuter les tests ciblés, puis les régressions concernées ; terminer par la suite complète et les démonstrations d’intégration.
5. Conserver les commandes, versions, résultats et limites réels. Un échec d’import ou un service absent ne constitue pas à lui seul la preuve d’un test TDD pertinent.

Employer des comptes fictifs distincts, des marqueurs synthétiques de données personnelles, une horloge contrôlée, des transports externes simulés et des espaces SQLite/fichiers/Qdrant de test. Ne pas utiliser le volume Qdrant ou la base des tickets de la démonstration.

## 6. Lot A — Inventaire, décisions et formalités

### Travail à réaliser

- Inventorier chaque traitement et ses copies : comptes, invitations, tickets, messages, pièces jointes, orchestration, exports, logs, index et sauvegardes. Marquer explicitement les catégories non stockées ou hors périmètre après vérification.
- Prévoir un support versionné et protégé pour le contexte territorial, le responsable, les finalités, les justifications, les durées et la décision de mise en service. Réutiliser la configuration existante si elle convient ; ne pas créer plusieurs sources contradictoires.
- Distinguer préparation, dépôt, récépissé et autorisation lorsqu’elle est requise. Associer les justificatifs, leur date et leur périmètre sans inventer de référence.
- Séparer contrôle de complétude technique et validation humaine des décisions. Un champ renseigné ou une case cochée ne prouve pas la validité juridique.
- Limiter l’accès aux justificatifs ; ne pas les rendre consultables par les utilisateurs ordinaires ni les envoyer aux modèles.

### Résultat vérifiable

Inventaire réel, décisions encore inconnues clairement indiquées, aucun statut « conforme CNDP » déduit du mode personnel, du passage des tests ou d’un simple récépissé. Couvrir MA-01 et MA-02.

## 7. Lot B — Schéma, migration et suivi des droits

### Travail à réaliser

- Étendre le suivi des demandes avec le cadre applicable, l’objet exact, la date initiale, les échéances motivées, le gestionnaire habilité, les actions et leurs preuves.
- Définir des transitions explicites : reçue, vérification nécessaire, en cours, examinée, partiellement exécutée, terminée ou refusée avec motif. Adapter les noms au modèle existant et documenter la correspondance.
- Ne jamais utiliser « demande terminée » parce qu’une réponse administrative a simplement été saisie. Distinguer les actions requises, non applicables, réussies et en attente.
- Conserver l’historique et le sens des états anciens : `pending` ne signifie pas compte non activé ; `assessed` ne prouve pas l’effacement. Ne pas réattribuer arbitrairement les événements `local-demo`.
- Préparer une migration additive et répétable, testée sur une copie isolée de l’ancien schéma. Conserver dates, propriétaires et liens de tickets ; documenter sauvegarde et récupération.
- Bloquer les écritures d’une version incompatible plutôt que rétablir silencieusement des champs ou contrôles supprimés.

### Résultat vérifiable

Une migration rejouée ne duplique rien. Une simple réponse reste un examen. Un autre compte ne lit ni la demande ni ses pièces. Couvrir MA-09 et les régressions d’accès.

## 8. Lot C — Délais marocains et articulation avec le RGPD

### Travail à réaliser

- Remplacer l’application indifférenciée de l’objectif de 21 jours et de l’échéance d’un mois par une politique explicite selon le droit et le cadre retenus dans le document source.
- Représenter l’accès à traiter sans délai comme une obligation opérationnelle prioritaire ; ne pas lui inventer un délai légal automatique de plusieurs semaines.
- Prévoir le calcul des dix jours francs pour le champ de rectification identifié dans le complément. Faire valider les conventions de calcul avant de présenter ce résultat comme une échéance légale certaine.
- Si une règle reste non validée, afficher la dépendance et maintenir le traitement rapide ; ne pas choisir arbitrairement dix jours ouvrés, un mois ou une addition de secondes.
- Prévoir les demandes de report, accusés et décisions appropriés ; aucune extension automatique créée par l’application.
- Lorsque plusieurs cadres sont applicables, conserver leurs contraintes respectives. Distinguer délai légal et objectif interne ; ne pas effacer la date de réception pour masquer un retard.
- Réexaminer les dossiers existants avec un rapport des changements, sans réinitialiser leur historique. Conserver UTC pour les instants et une présentation lisible selon le fuseau approprié.
- Qualifier aussi les délais d’incident : conserver le mécanisme de sécurité existant sans étiqueter systématiquement son repère de 72 heures comme une obligation marocaine.

### Résultat vérifiable

Tests aux changements de mois et d’année, années bissextiles, heures proches de minuit et fuseau Africa/Casablanca. Les règles calendaires non validées restent explicitement en attente. Couvrir MA-06, MA-07 et MA-08.

## 9. Lot D — Notice, invitations et flux prestataires

### Travail à réaliser

- Compléter la notice et sa validation technique selon le contexte documenté. Maintenir son affichage avant activation, sa version et sa disponibilité dans l’invitation.
- Préserver la distinction entre vérification d’adresse, lecture d’une notice, approbation d’un ticket et consentement à une finalité particulière.
- Décrire séparément EmailJS et Gmail, leurs copies et les réglages effectivement vérifiés. Ne pas appliquer les conditions d’un autre type de compte Google au compte connecté.
- Faire dépendre les décisions prestataires du service, du compte/offre, des données autorisées, des destinations, de la rétention, des justificatifs et de leur validité.
- Contrôler la politique côté serveur avant chaque transmission : texte, vision, OCR, vérification de réponse, repli et appel direct. Identifier précisément le traitement des anciens outils opérateur ; aucune absence de contexte d’identité ne doit devenir un contournement du parcours authentifié.
- Conserver séparément le mode de démonstration personnelle déjà autorisé pour la messagerie ; ne pas l’étendre aux modèles et ne pas le présenter comme une autorisation de transfert.
- Mettre les clés exigées par l’API uniquement dans les champs d’authentification du transport. Exclure secrets et données inutiles des contenus et traces. Le lien d’activation nécessaire à l’email ne doit jamais rejoindre un prompt ou un journal.
- Pour les photos et textes libres, traiter les données inutiles selon une politique explicite : recadrer, masquer, demander une autre entrée ou rester local. Ne pas prétendre qu’un détecteur automatique garantit l’absence de toute donnée personnelle.
- Distinguer cloud bloqué par politique, quota, indisponibilité et absence de résultat. Un repli local ne doit pas masquer une transmission interdite déjà effectuée.

### Résultat vérifiable

Capturer les requêtes des transports simulés et démontrer zéro appel au prestataire non autorisé. Vérifier chaque maillon du repli et la suspension d’incident, y compris pour EmailJS. Couvrir MA-03, MA-04 et MA-05.

## 10. Lot E — Accès, correction, opposition et effacement effectifs

### Travail à réaliser

- Compléter l’accès à partir de l’inventaire réel. Conserver les exports français lisibles, les dates compréhensibles et les références techniques utiles ; exclure authentifiants, secrets et données d’autrui.
- Identifier les participations à un ticket et les textes libres à examiner, sans se limiter aveuglément au seul champ propriétaire. Contrôler le téléchargement et la conservation temporaire des exports.
- Propager les corrections pertinentes et suivre les destinataires concernés. Conserver une trace proportionnée de l’action plutôt qu’une copie intégrale injustifiée de l’ancienne donnée.
- Appliquer les restrictions et oppositions retenues sur les parcours concernés : recherche, contexte modèle, outils, caches et reprises. Recontrôler les droits au moment de chaque action.
- Préparer un plan d’effacement par personne et par stockage : simulation, données éligibles, exceptions motivées, dépendances et actions externes nécessaires. Ne pas supprimer automatiquement un ticket partagé entier.
- Révoquer les accès concernés et neutraliser les approbations devenues invalides. Préserver l’idempotence avec des métadonnées minimales justifiées afin qu’une ancienne opération ne recrée pas un ticket après purge ou restauration.
- Coordonner les suppressions entre SQLite, fichiers et Qdrant lorsqu’ils sont concernés. Ne pas supposer une transaction globale : enregistrer la progression, reprendre après panne et réconcilier les actions partielles de façon idempotente.
- Conserver la distinction entre suppression logique, purge physique, pseudonymisation et anonymisation. Évaluer WAL, pages libres et copies plutôt que promettre qu’un effacement SQL détruit chaque copie.
- Prévoir un suivi des demandes aux prestataires sans envoyer de demande réelle durant les tests. Une copie encore requise et non traitée interdit d’annoncer un effacement total.
- Pour un compte administrateur protégé, traiter la continuité et l’attribution de responsabilité avant toute révocation globale ; ne pas réintroduire une auto-désactivation accidentelle ni nier une demande de droit par principe.

### Résultat vérifiable

Le parcours peut être interrompu et repris sans perte de contrôle. Une suppression partielle est visible comme telle ; les données d’un autre utilisateur restent accessibles à leur propriétaire. Couvrir MA-06, MA-07, MA-09, MA-10 et MA-12.

## 11. Lot F — Purge, sauvegardes, restauration et exploitation

### Travail à réaliser

- Étendre la politique de rétention avec événements de départ, durées, exceptions et dates de réexamen. Conserver les valeurs actuelles comme valeurs de démonstration tant qu’aucune autre décision n’est validée.
- Couvrir invitations, comptes inactifs, tickets clôturés, brouillons, photos, journaux, demandes de droits et exports. La clôture d’un ticket ou la présence d’un lien de récidive ne justifie pas une conservation sans réexamen.
- Préserver une simulation par défaut, des limites de lot, des protections contre la concurrence et des résultats exploitables. Tester séparément expiration fonctionnelle d’un jeton et suppression ultérieure de sa trace.
- Préparer une planification documentée avec dernier succès, erreurs, volumes traités et relance contrôlée. L’installation d’un planificateur réel ou l’application d’une purge réelle nécessite une autorisation couvrant cette opération.
- Établir une sauvegarde cohérente des stockages concernés. Préserver un registre minimal des suppressions, restrictions et révocations qui ne puisse pas être annulé par la restauration d’un ancien instantané ; définir aussi sa propre durée et ses accès.
- Tester la restauration hors service utilisateur, réappliquer ces décisions puis vérifier l’absence de réactivation de comptes, jetons, approbations ou tickets purgés avant remise en service.
- Vérifier les reconstructions d’index et réingestions pouvant faire revenir des données retirées. Ne pas promettre la purge des sauvegardes du système d’exploitation sans les avoir inventoriées et prises en charge.

### Résultat vérifiable

Un nettoyage rejoué produit le même état attendu. Une panne partielle ou un retard du planificateur est visible. Une restauration ancienne ne rétablit ni accès révoqué ni données supprimées dans le périmètre traité. Couvrir MA-10 et MA-11.

## 12. Lot G — Interface et démonstration pédagogique

- Séparer « Mon compte », « Mes tickets », « Mes demandes de confidentialité », « Administration des utilisateurs » et le traitement des demandes par les personnes habilitées.
- Afficher les états en français, le travail restant, la réponse et les échéances réellement applicables. Aucun formulaire vide ne doit provoquer un message opaque ; expliquer le champ à compléter.
- Montrer une prévisualisation du périmètre avant une action sensible, avec confirmation du contenu et protection contre les soumissions doubles. La validation du demandeur ne remplace pas une décision juridique du responsable.
- Ne jamais annoncer « données effacées » après une simple désactivation, une réponse administrative ou une requête externe encore sans résultat.
- Mettre à jour le notebook de Phase 5 existant avec des cellules Markdown françaises expliquant but, données, étapes, résultat attendu et limites. Ne pas fusionner les notebooks des phases ni créer une huitième phase.
- Faire utiliser au notebook les mêmes services que l’application, avec comptes et stockages isolés, emails/OCR/LLM simulés. Ne pas conserver de clé, de lien actif ou de donnée réelle dans ses sorties.

La présente mission documentaire ne crée et n’exécute aucun notebook ; ces exigences s’adressent à la future implémentation autorisée.

## 13. Matrice de validation à remettre

Conserver les identifiants du document source pour permettre une revue croisée.

| Critère | Lot | Preuve attendue |
|---|---|---|
| MA-01 | A | Mode personnel sans qualification juridique automatique ni affichage de conformité. |
| MA-02 | A, B | États des formalités distincts, pièces protégées et revue manuelle des justificatifs. |
| MA-03 | D, G | Notice manquante/valide, activation contrôlée et version présentée. |
| MA-04 | D | Zéro requête au service interdit, appels directs, expiration et replis compris. |
| MA-05 | D | Captures synthétiques des contenus, champs d’authentification séparés et traces expurgées. |
| MA-06 | B, C, E | Accès intelligible et isolé, compléments suivis, absence d’attente systématique d’un mois. |
| MA-07 | C, E | Calcul validé et correction réelle, suivi des tiers et limites calendaires. |
| MA-08 | B, C | Report motivé et suivi approprié sans effacement de l’historique ni extension automatique. |
| MA-09 | B, E, G | Examen administratif distinct d’une exécution complète. |
| MA-10 | E, F | État avant/après par stockage, exceptions justifiées et préservation de l’autre compte. |
| MA-11 | F | Simulation, purge idempotente et restauration avec décisions réappliquées. |
| MA-12 | E | Suivi d’une copie prestataire en attente puis traitée, sans faux succès. |

Ajouter les régressions suivantes, sans les confondre avec de nouveaux cas de benchmark métier :

- Migration depuis l’ancien schéma, relance de migration et récupération après échec.
- Soumissions concurrentes, interruption entre deux stockages et reprise de l’effacement.
- Compte ordinaire tentant une demande, un export ou une action d’un autre compte ; gestionnaire hors périmètre.
- Révocation pendant une requête, une reprise ou une approbation : aucun accès ou ticket non autorisé.
- Invitation/reconnexion/actualisation/déconnexion ; protection des administrateurs ; maintien du refus des liens expirés ou déjà consommés.
- Ticket nouveau, doublon, récidive, rejet et clôture ; aucun doublon après reprise ou restauration.
- Sources documentaires, citations et parcours texte/photo préservés, sans appel cloud réel pour ces régressions.

Les preuves de contrat, les réglages prestataires, la qualification territoriale et la règle de calcul des délais demandent une validation humaine distincte des assertions de test.

## 14. Livrables et critères de fin

À la fin de l’implémentation autorisée, remettre :

1. Diagnostic initial et architecture finale : stockages, frontières d’accès, flux externes et décisions retenues.
2. Inventaire des traitements et copies, registre des décisions et formalités, matrice prestataires et notice actualisée. Les exemples ne contiennent que des données fictives ; les justificatifs réels restent hors dépôt et sous contrôle d’accès.
3. Code documenté avec mesure, migrations, politique de conservation, procédures de droits, purge, reprise et restauration. Aucun secret dans les changements.
4. Tests TDD puis régressions : commandes exactes exécutées avec uv, résultats, tests non exécutés et raisons. Ne pas recopier un ancien total de tests comme résultat nouveau.
5. Notebook Phase 5 actualisé et démonstration reproductible sur données fictives : accès, correction, transmission bloquée, effacement partiel puis repris, restauration et absence de fuite entre comptes.
6. Rapport final dans `docs/reports/`, avec correspondance MA-01 à MA-12, preuves expurgées, limites et décisions organisationnelles restantes. Respecter aussi le format PDF de rapport demandé pour les phases ; ne pas créer ce rapport avant l’exécution réelle.
7. Diff complet des changements, ou équivalent avant/après si le dossier n’est pas suivi par Git ; ne pas initialiser Git uniquement pour produire cette preuve.

Pour chaque critère, indiquer **validé techniquement**, **en échec**, **non exécuté**, **à valider organisationnellement** ou **non applicable avec justification**. Distinguer fonctionnement démontré et mise en service autorisée.

Une dépendance juridique ou organisationnelle non résolue doit rester visible ; elle n’empêche pas de terminer les composants indépendants avec des données fictives. Ne pas clôturer toute la Phase 5 ni annoncer une conformité CNDP/RGPD globale parce que les tests passent. Ne pas poursuivre vers les phases 6 ou 7 sans demande.
