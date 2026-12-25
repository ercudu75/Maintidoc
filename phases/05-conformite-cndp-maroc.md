# Complément de Phase 5 — CNDP et protection des données au Maroc

Date : 2 décembre 2026. Statut : **plan de travail à réaliser et décisions à valider**.

Ce document complète [la Phase 5](05-security-and-governance.md). Il explique le cadre marocain et les travaux nécessaires pour MaintiDoc. Il ne crée pas une nouvelle phase et ne constitue ni une déclaration déposée, ni une autorisation CNDP, ni une certification de conformité. Les exigences ci-dessous restent planifiées sauf mention explicite de l’existant.

## 1. De quelles lois parle-t-on ?

La **CNDP** est l’autorité marocaine de contrôle de la protection des données personnelles. Ce n’est pas une loi ni un outil à installer dans Python.

| Texte ou cadre | À quoi il sert |
|---|---|
| [Loi marocaine n° 09-08](https://www.cndp.ma/wp-content/uploads/2023/11/Loi-09-08-Fr.pdf) | Encadre les traitements de données personnelles : principes et légitimité, information et droits, formalités, sécurité et transferts. Articles utiles : 2 à 9, 12 et suivants, 23, 43–44. |
| [Décret n° 2-09-165 du 21 mai 2009](https://www.cndp.ma/wp-content/uploads/2023/06/Decret-2-09-165-FR.pdf) | Précise les modalités d’application de la loi, notamment les démarches et l’exercice des droits. |
| [Procédures et décisions de la CNDP](https://www.cndp.ma/procedures-de-notification-process/) | Permettent de déterminer le dossier et les formalités adaptés au traitement réel. Une déclaration et une demande d’autorisation sont deux démarches différentes. |
| [RGPD, notamment article 3](https://www.cnil.fr/fr/reglement-europeen-protection-donnees/chapitre1) | Cadre européen pouvant s’ajouter selon l’établissement, l’offre de services à des personnes dans l’Union ou le suivi de leur comportement. La seule nationalité européenne d’une personne ne suffit pas à conclure. |

Ce document couvre la protection des données. Il ne tranche pas les autres règles sectorielles éventuellement applicables à un futur client.

## 2. Déterminer le contexte réel avant de choisir les obligations

L’article 2 de la loi 09-08 encadre son application territoriale et exclut les activités exclusivement personnelles ou domestiques. **« Démonstration » ou « localhost » ne prouve pas cette exclusion.** [Source : loi 09-08, article 2](https://www.cndp.ma/wp-content/uploads/2023/11/Loi-09-08-Fr.pdf).

Pour MaintiDoc, consigner une décision sur chacun de ces scénarios :

| Scénario | Analyse à consigner par le porteur du projet |
|---|---|
| Démonstration personnelle locale actuelle | Décrire les personnes invitées, les données réelles et les services externes ; faire confirmer si l’usage reste exclusivement personnel. |
| Utilisation partagée dans une école ou une entreprise | Identifier l’organisme responsable, les finalités, les contrats et les formalités avant ouverture aux utilisateurs concernés. |
| Service pour une organisation européenne ou destiné à des personnes dans l’UE | Examiner séparément le rôle de MaintiDoc et l’application du RGPD ; un contrat avec un client européen doit aussi préciser les obligations de sous-traitance. |

Le choix déjà confirmé d’une démonstration personnelle autorise techniquement ce mode de fonctionnement. Il **ne vaut pas qualification juridique** de l’exclusion domestique et ne valide aucun transfert international.

## 3. Ce qui existe et ce qui manque dans le projet

Cette distinction repose sur le code et la documentation actuels ; les tests techniques ne prouvent pas à eux seuls la conformité juridique.

| Sujet | Existant | Travail restant |
|---|---|---|
| Comptes et accès | Comptes individuels, mots de passe protégés, rôles, périmètres et contrôle de propriété des tickets. | Maintenir les tests contre les accès directs et les fuites entre comptes. |
| Invitations | Liens temporaires à usage unique, empreintes en base, notice avant activation, EmailJS avec Gmail. | Qualifier le contexte légal et documenter les copies conservées par la messagerie. |
| Sessions | Sessions révocables et cookie HttpOnly ; reconnexion persistante pendant la validité serveur. | Vérifier le déploiement HTTPS avant un usage partagé. |
| Demandes de confidentialité | Dépôt, export local lisible, correction du nom, examen administratif. | Adapter les délais au cadre applicable et terminer réellement les actions demandées. |
| Délais | `Governance.request` enregistre un objectif interne de 21 jours et une échéance d’un mois. | Ne pas appliquer ces valeurs indistinctement aux demandes relevant de la loi 09-08. |
| Statut de réponse | `Governance.respond` enregistre une demande examinée (`assessed`). | Distinguer examen, exécution partielle et réalisation complète ; une réponse écrite ne prouve pas un effacement. |
| Conservation | Politique locale configurable et outils de nettoyage. | Installer et surveiller la planification ; compléter le cycle des comptes, les copies et la restauration. |
| Prestataires | Contrôles d’autorisation sur les parcours authentifiés ; mode personnel distinct pour EmailJS. | Valider effectivement contrats, destinations et garanties ; contrôler aussi les replis et outils opérateur. |

Références : [guide actuel](../docs/phase-05-security.md), [gouvernance](../src/maintidoc/governance.py), [invitations](../src/maintidoc/invitations.py), [politique prestataires](../src/maintidoc/provider_policy.py), [rétention](../src/maintidoc/retention.py).

## 4. Premier chantier : formalités CNDP et justificatifs

**But : déterminer quelle démarche correspond à MaintiDoc, sans supposer qu’une autorisation est systématiquement nécessaire.**

1. Identifier le responsable de traitement : personne ou organisme qui décide des finalités et des moyens. Préciser le rôle d’un éventuel client et celui de l’exploitant de MaintiDoc.
2. Inventorier comptes, invitations, tickets, photos, conversations, exports et journaux : objectif, personnes concernées, origine, destinataires, lieux et conservation.
3. Qualifier chaque traitement : déclaration, autorisation préalable ou exclusion/dispense justifiée. Vérifier les décisions CNDP réellement applicables au cas retenu.
4. Préparer les formulaires en vigueur et les annexes nécessaires : description du traitement, notice, mesures de sécurité, contrats et transferts éventuels.
5. Faire effectuer le dépôt par la personne habilitée, puis conserver le dossier transmis, les échanges et la réponse officielle.
6. Réexaminer cette qualification lorsque les données, prestataires, finalités ou conditions d’exploitation changent.

Source pratique : [procédures officielles de notification CNDP](https://www.cndp.ma/procedures-de-notification-process/).

Prévoir un registre documentaire avec : traitement, démarche retenue, justification, responsable, date de dépôt, référence officielle, périmètre et prochaine revue. Séparer les états **à préparer**, **déposé**, **récépissé reçu** et **autorisé lorsque requis**. Ne jamais inventer un numéro ou transformer un accusé de réception en certification.

Ces justificatifs doivent rester dans un espace administratif protégé. Le dépôt auprès de la CNDP n’est pas autorisé par la seule création de ce document.

## 5. Deuxième chantier : transferts à l’étranger

Les articles 43–44 encadrent les transferts selon la protection du pays destinataire et les conditions ou garanties applicables. L’accord d’activation du compte n’est pas une validation générale des transferts. [Source : loi 09-08, articles 43–44](https://www.cndp.ma/wp-content/uploads/2023/11/Loi-09-08-Fr.pdf).

La CNDP présente les voies de transfert et précise l’articulation avec la formalité du traitement sous-jacent. Une garantie RGPD, un DPA, des clauses contractuelles types européennes ou le Data Privacy Framework ne remplacent pas automatiquement l’analyse et la démarche marocaines. [Source : procédure CNDP de transfert](https://www.cndp.ma/notifier-une-demande-de-transfert-a-letranger/).

### Cartographie à compléter pour MaintiDoc

| Service | Données potentiellement transmises selon le parcours | Vérifications attendues |
|---|---|---|
| EmailJS | Nom, adresse destinataire, contenu d’invitation et lien d’activation. | Entité contractante, destinations, sous-traitants, contrat, historique des messages et suppression des liens conservés. |
| Gmail connecté et boîtes destinataires | Messages d’invitation, adresses et liens. | Conditions du compte réellement utilisé, copies envoyées/reçues, accès, archives et suppression. |
| Groq | Question, extraits retenus, brouillon et éléments de vérification. | Pays, rétention, usage des données, garanties et réglages propres au compte. |
| Gemini | Texte et éventuellement photo selon l’option sélectionnée. | Mêmes vérifications ; examiner les conditions précises de l’offre utilisée, y compris gratuite. |
| OCR.space | Image ou recadrage envoyé pour reconnaissance de texte. | Hébergement, traitement, conservation et possibilités de suppression. |
| Ollama et Qdrant locaux | Données traitées localement dans la configuration prévue. | Vérifier aussi sauvegardes, synchronisation cloud, journaux et accès distants ; « local » ne décrit pas toutes les copies. |

**Les pays, garanties et contrats de ces prestataires restent à renseigner avec des preuves.** Leur marque ne suffit pas à connaître toutes les destinations.

Exigences proposées pour l’agent chargé de la suite :

- Documenter chaque flux : données, destination, finalité, rétention, mécanisme juridique retenu, décision et justificatifs datés.
- Envoyer le minimum nécessaire ; exclure clés, mots de passe, jetons de session et pièces personnelles inutiles des appels OCR/LLM. Les liens d’invitation sont des secrets temporaires nécessaires à la messagerie uniquement.
- Vérifier et limiter l’historique EmailJS ainsi que les copies Gmail ; ne pas présumer qu’un réglage EmailJS supprime la boîte mail.
- Maintenir le blocage des flux non validés dans le backend, y compris lors d’un repli Groq → Gemini → Ollama, et inventorier les chemins de benchmark distincts.
- Afficher une solution locale lorsque le cloud est indisponible ou non autorisé, sans transmettre d’abord les données au service bloqué.

## 6. Troisième chantier : notice et légitimité des traitements

L’article 5 prévoit l’information des personnes, notamment sur le responsable, les finalités, les destinataires, les droits, les champs obligatoires et les références des formalités applicables. [Source : loi 09-08, article 5](https://www.cndp.ma/wp-content/uploads/2023/11/Loi-09-08-Fr.pdf).

Compléter la notice actuelle pour l’exploitation retenue :

- Responsable et contact effectifs ; origine de l’adresse d’une personne invitée.
- Finalité et justification de chaque traitement, à valider séparément pour comptes, maintenance, sécurité et messagerie.
- Données et destinataires réellement utilisés, options cloud, conservation et moyens d’exercer les droits.
- Références CNDP lorsqu’elles sont applicables et obtenues ; aucun numéro fictif.
- Version de la notice, présentation dans l’invitation et à l’activation, procédure de mise à jour.

Préparer un tableau « traitement / finalité / justification / données nécessaires / durée / décision du responsable ». Ne pas reprendre automatiquement une base légale RGPD comme justification marocaine. Un clic prouvant la possession de la boîte mail ne constitue pas un consentement universel.

## 7. Quatrième chantier : droits et délais adaptés

La CNDP rappelle l’accès gratuit sans délai, la rectification dans un délai maximum de dix jours francs et l’opposition dans ses conditions propres. Ces règles ne se confondent pas avec un délai général d’un mois. [Source : droits des personnes, CNDP](https://www.cndp.ma/vos-droits-en-matiere-de-protection-des-donnees-a-caractere-personnel/).

| Demande | Exigence à traduire dans MaintiDoc |
|---|---|
| Accès — article 7 | Traiter sans délai après vérification adaptée de l’identité ; fournir un résultat intelligible et compléter l’export si nécessaire. Ne pas attendre systématiquement J+21 ou un mois. |
| Rectification — article 8 | Couvrir les corrections nécessaires, ainsi que l’effacement ou le verrouillage des données traitées irrégulièrement dans le champ de cet article ; appliquer le délai franc de dix jours et suivre les notifications aux tiers concernés. |
| Opposition — article 9 | Examiner les motifs et exceptions ; consigner la décision et les opérations effectivement bloquées. Ne pas inventer un délai légal uniforme. |
| Autres fonctions proposées | Conserver l’export et les demandes de portabilité/limitation, tout en distinguant la fonctionnalité offerte du droit juridiquement applicable au cas. |

Le décret organise également les reports : pour l’accès non satisfait immédiatement, accusé daté et signé motivant le report et saisine immédiate de la CNDP pour fixer le délai. Pour une rectification non satisfaite dans le délai prévu, prévoir l’accusé motivé requis. Aucun report automatique accordé par l’application. [Source : décret, dispositions sur l’exercice des droits](https://www.cndp.ma/wp-content/uploads/2023/06/Decret-2-09-165-FR.pdf).

Travaux d’implémentation proposés :

1. Enregistrer le cadre applicable, le type de droit, la réception, la vérification, les échéances et leur justification. Conserver les contraintes des deux cadres lorsqu’ils s’appliquent.
2. Faire valider le calcul des **jours francs** ; ne pas assimiler dix jours francs à dix jours ouvrés ou à une simple addition de secondes.
3. Réexaminer les dossiers existants sans effacer leurs dates initiales ni leur historique.
4. Distinguer demande reçue, en cours, examinée, exécutée partiellement, terminée ou refusée avec motif. La clôture administrative doit refléter les actions vérifiées.
5. Prévoir les compléments, réponses et recours ; ne pas demander systématiquement une copie de CIN pour une personne déjà authentifiée.

## 8. Cinquième chantier : suppression réelle et conservation

Les durées locales actuelles sont des paramètres de démonstration, pas des durées légales universelles. Leur justification doit être validée pour chaque catégorie.

Le futur parcours d’effacement devra rechercher les données concernées dans : identité, tickets et messages, brouillons, historiques d’orchestration, photos, caches, exports conservés côté serveur, journaux et éventuels index dérivés. Ne pas présumer que toutes ces catégories sont actuellement stockées : vérifier chaque chemin.

Prévoir aussi :

- Traitement des copies prestataires et messagerie ; obtenir ou consigner les suites données aux demandes adressées aux tiers.
- Sauvegardes : durée, accès limité et mécanisme évitant qu’une restauration remette en service des données supprimées ou des comptes révoqués.
- Conservation exceptionnelle : justification, données limitées, personne habilitée et date de réexamen ; aucun blocage indéfini par défaut.
- Conservation des droits des autres personnes : ne pas supprimer une base entière ou les tickets d’autrui pour traiter une seule demande.
- Rapport de réalisation sans recopier les données effacées ; la pseudonymisation seule ne garantit pas l’anonymat.
- Planificateur de purge, alertes d’échec et vérification après exécution. Un script présent dans le dépôt n’est pas une purge automatique opérationnelle.

## 9. Tests d’acceptation à ajouter lors de l’implémentation

**Tests proposés, non exécutés par la création de ce document.** Utiliser des bases isolées, des comptes fictifs, une horloge contrôlée et des prestataires simulés.

| ID | Cas | Résultat attendu |
|---|---|---|
| MA-01 | Configuration « démonstration personnelle » | Aucun affichage « conforme CNDP » ou « transfert autorisé » déduit de ce seul réglage. |
| MA-02 | Formalité en état « déposé » | Aucun faux numéro, aucune transformation en autorisation acquise ; contrôle documentaire manuel du dossier réel. |
| MA-03 | Notice absente ou incomplète | Invitation/activation bloquée avec explication ; notice valide présentée et version tracée dans le cas nominal. |
| MA-04 | Prestataire non validé ou décision expirée | Aucun appel réseau ni donnée transmise ; même résultat en appel direct et lors d’un repli. |
| MA-05 | Minimisation email/OCR/LLM | Payload limité aux champs utiles ; aucun secret ou contexte personnel inutile. Examiner aussi les journaux. |
| MA-06 | Accès à ses données | Export lisible, isolé de l’autre compte, compléments identifiés ; traitement sans attente automatique d’un mois. |
| MA-07 | Rectification et échéance | Calcul des dix jours francs conforme à la règle validée, avec cas de limites calendaires ; correction effective et suivi des tiers. |
| MA-08 | Demande impossible à satisfaire immédiatement | Report motivé et procédure appropriée ; aucune prolongation silencieuse ni date initiale réécrite. |
| MA-09 | Administrateur saisit une simple réponse | Le dossier ne prétend pas qu’un effacement complet a été effectué. |
| MA-10 | Effacement concernant un utilisateur | Suppression ou conservation justifiée de ses copies ; données et accès de l’autre utilisateur préservés. |
| MA-11 | Purge et restauration | Exécution au-delà de la durée configurée ; après restauration, suppressions et révocations réappliquées avant remise en service. |
| MA-12 | Copies chez un prestataire | Preuve ou suivi de suppression conservé ; pas de statut « totalement terminé » si une copie requise reste non traitée. |

Ajouter une revue humaine des justificatifs : le test d’un champ `approved=true` ne valide pas un contrat, un transfert ou une formalité juridique.

## 10. Ordre de réalisation et décisions à prendre

1. **Porteur du projet :** confirmer le contexte d’exploitation, le responsable et les personnes concernées ; qualifier les régimes applicables.
2. **Porteur avec accompagnement approprié :** arrêter les formalités, justifications, durées, garanties prestataires et modalités de calcul des délais. Recourir à la CNDP pour les démarches relevant de son autorité.
3. **Agent de développement :** écrire les tests, adapter les délais et statuts, compléter le contrôle des flux, implémenter l’effacement coordonné et la restauration selon les décisions retenues.
4. **Responsable habilité :** effectuer les démarches externes requises et enregistrer leurs résultats réels.
5. **Validation finale :** rejouer les tests, relire la notice et vérifier les preuves avant l’usage partagé envisagé.

Livrables attendus : inventaire des traitements et flux, fiche de qualification territoriale, dossier de formalités, matrice prestataires/transferts, notice actualisée, procédure de droits et de conservation, tests et rapport des limites restantes.

La règle actuelle de suivi d’incident à 72 heures doit également être qualifiée selon le cadre applicable : ne pas présenter automatiquement un délai issu du RGPD comme une obligation générale de la loi marocaine.

Les sources officielles sont liées dans les sections correspondantes et ont été consultées le 2 décembre 2026. Réexaminer les textes, décisions et formulaires en vigueur au moment des démarches.
