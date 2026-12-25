"""Build the French Phase 5 report from recorded pytest and notebook evidence."""
from pathlib import Path
from xml.etree import ElementTree as ET
import json
from xml.sax.saxutils import escape

import nbformat
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT/'docs/reports'
FONT = Path('/System/Library/Fonts/Supplemental')
pdfmetrics.registerFont(TTFont('Phase5',str(FONT/'Arial.ttf')))
pdfmetrics.registerFont(TTFont('Phase5Bold',str(FONT/'Arial Bold.ttf')))
styles = getSampleStyleSheet()
for name,size,leading in [('Body5',10,14),('Small5',8.1,11),('Title5',29,34),('Head5',16,21)]:
    styles.add(ParagraphStyle(name,fontName='Phase5Bold' if name in {'Title5','Head5'} else 'Phase5',fontSize=size,leading=leading,spaceAfter=9,textColor=colors.HexColor('#16334b')))

root = ET.parse(REPORTS/'phase-05-tests.xml').getroot()
suite = next(root.iter('testsuite'))
summary = {k:int(suite.get(k,'0')) for k in ('tests','failures','errors','skipped')}
summary['passed'] = summary['tests']-summary['failures']-summary['errors']-summary['skipped']
summary['seconds'] = float(suite.get('time','0'))
notebook = nbformat.read(ROOT/'notebooks/06-comptes-permissions-et-gouvernance.ipynb',as_version=4)
code_cells = [c for c in notebook.cells if c.cell_type=='code']
assert all(c.execution_count is not None and not any(o.output_type=='error' for o in c.outputs) for c in code_cells)

labels = {
 'test_activation_is_atomic_and_never_stores_raw_secrets':('Activation simultanée','Un compte créé ; mots de passe et jetons bruts absents de la base identité.'),
 'test_invitation_replacement_expiry_purge_and_login_throttle':('Expiration et limite de connexion','Ancien lien inutilisable ; purge après délai ; connexion limitée.'),
 'test_revoked_session_and_forged_principal_cannot_access_mcp':('Session révoquée / groupes forgés','L’accès et l’élévation de privilèges sont refusés.'),
 'test_ticket_lists_hide_other_users_and_legacy_records':('Listage des tickets','Les autres propriétaires et dossiers historiques non attribués sont masqués.'),
 'test_email_transport_keeps_secrets_out_of_template':('EmailJS simulé','Destinataire exact et clé privée hors variables du modèle.'),
 'test_role_assignment_user_visible_messages_and_closure':('Rôles, notes et clôture','Technicien affecté ; notes internes masquées ; clôture autorisée avec motif.'),
 'test_real_mcp_ownership_revocation_and_cross_user_triage':('MCP réel et doublon privé','Filtrage de propriété, absence de fuite et refus après révocation.'),
 'test_legacy_migration_preserves_historical_payload':('Attribution historique','Attribution explicite, contenu historique inchangé et événement d’audit.'),
 'test_scoped_sources_reject_forgery_and_revocation':('Documents, fichiers et cache','Périmètre forgé, fichier non autorisé et accès révoqué refusés.'),
 'test_password_reset_cancellation_and_session_expiry':('Cycle du compte','Annulation et réinitialisation à usage unique ; anciennes sessions refusées.'),
 'test_workflow_session_token_is_not_persisted_and_is_owned':('Checkpoints protégés','Empreinte de session persistée ; accès d’un autre compte refusé.'),
 'test_privacy_cases_exports_rectification_and_restriction':('Droits locaux','Demandes isolées, export propre, correction et suspension du traitement.'),
 'test_incident_revokes_and_tracks_72_hours':('Incident et révocation','Échéance de décision 72 h enregistrée ; session compromise invalidée.'),
 'test_work_limits_are_per_account_and_released':('Limites de ressources','Un travail simultané et vingt démarrages/reprises par heure et compte.'),
 'test_authenticated_cloud_requires_documented_provider_release':('Prestataire non approuvé','Aucune route personnelle activée avec une décision absente ou incomplète.'),
 'test_retention_dryrun_hold_and_repeat':('Nettoyage local','Simulation, conservation justifiée, travaux actifs et répétition sûre.'),
 'test_streamlit_login_own_tickets_logout_and_missing_notice':('Streamlit utilisateur','Connexion, ticket propre, déconnexion et activation bloquée sans notice.'),
 'test_authenticated_workflow_opens_after_exact_approval_without_internal_history':('Création authentifiée complète','Brouillon puis approbation exacte et écriture MCP, sans historique interne.'),
 'test_revocation_while_waiting_for_approval_blocks_write':('Révocation en attente humaine','Aucun ticket créé après désactivation du compte.'),
 'test_rights_target_and_emergency_provider_shutdown':('Échéance et arrêt d’urgence','Dépassement de 21 jours signalé et prestataires suspendus.'),
 'test_streamlit_admin_portal_is_restricted_to_admin':('Administration Streamlit','Portail présent pour administrateur, absent pour utilisateur ordinaire.'),
}
labels.update({
 'test_installed_admin_bootstrap_without_pythonpath':('Installation et administrateur','Commande installée exécutée sans PYTHONPATH ; compte fictif créé dans une base isolée.'),
 'test_account_page_explains_active_role_without_privacy_request_form':('Compte actif et rôle lisible','Le profil affiche le rôle déjà attribué, sans formulaire de droits personnels.'),
 'test_admin_cannot_select_itself_and_role_prefills_technician':('Sélection du rôle existant','Administrateurs absents des cibles ; rôle actuel prérempli ; aucun champ de périmètre.'),
 'test_only_admin_account_has_no_disable_control':('Administrateur seul','Aucun bouton de désactivation ni sélecteur de compte lorsqu’aucun utilisateur n’existe.'),
 'test_admin_protection_and_role_change_preserve_equipment_groups':('Protection serveur des administrateurs','Désactivation/déclassement refusés ; périmètre conservé et réactivation possible pour les autres comptes.'),
 'test_ready_demo_invitation_uses_correct_recipient_and_activates_chosen_role':('Invitation depuis le portail','EmailJS simulé reçoit le destinataire exact ; activation avec le rôle choisi, sans approbation supplémentaire.'),
 'test_blocked_invitation_creates_no_token_and_failed_mail_revokes_link':('Envoi bloqué ou échoué','Configuration manquante : aucun jeton ; échec réseau : lien invalidé et nouvelle tentative possible.'),
 'test_demo_mode_cannot_bypass_emergency_shutdown_or_shared_url':('Limites de la messagerie personnelle','URL publique et arrêt d’urgence bloquent le mode local ; aucun déblocage implicite des modèles cloud.'),
 'test_privacy_requests_are_separate_readable_and_not_account_approvals':('Demandes personnelles distinctes','Libellés français, dates lisibles, doublon évité et réponse vide explicitée ; rôle du compte inchangé.'),
})
labels.update({
 'test_cookie_survives_reload_and_service_restart_without_password':('Cookie et redémarrage','Cookie HttpOnly conservé au refresh et valide après recréation du service ; seul son hash est en base.'),
 'test_two_browsers_keep_distinct_users_and_cannot_exchange_handoffs':('Deux navigateurs isolés','Alice et Bob gardent leur session ; leurs relais de connexion ne sont pas interchangeables.'),
 'test_same_browser_retry_is_idempotent_but_not_a_second_credential_issue':('Rejeu du relais navigateur','Une répétition accuse réception du cookie déjà posé sans délivrer une seconde connexion.'),
 'test_cross_origin_missing_csrf_and_get_requests_cannot_set_authentication':('Origine et anti-CSRF','Requêtes hors origine, sans anti-CSRF ou en GET incapables de poser le cookie de connexion.'),
 'test_logout_removes_browser_cookie_and_revokes_server_session':('Déconnexion persistante','Cookie supprimé et session SQL révoquée ; le compte du second navigateur reste accessible.'),
 'test_disabling_and_expiry_remove_cookie_on_reload':('Cookie révoqué ou expiré','Une actualisation supprime le cookie refusé par le serveur ; la connexion ne se restaure pas.'),
 'test_handoff_expires_and_shared_http_cannot_issue_cookie':('Durée du relais et transport','Relais refusé après 30 secondes ; échange HTTP non local rejeté.'),
 'test_https_uses_secure_cookie_and_subpath_and_payload_limits':('HTTPS et chemins','Cookie Secure en HTTPS, chemin borné à l’application et requête trop grande rejetée.'),
})
labels.update({
 'test_french_export_has_readable_dates_labels_and_full_identifiers':('Export lisible en français','Libellés et dates compréhensibles ; UUID complets et horodatages ISO conservés en références.'),
 'test_export_respects_casablanca_seasonal_offset_and_missing_dates':('Dates du fuseau Casablanca','Conversion historique vérifiée en février, juillet et décembre ; date manquante explicitée.'),
 'test_unknown_codes_are_explained_and_retained_only_as_technical_references':('Codes futurs et dates invalides','Événement inconnu expliqué et code conservé en référence ; aucune date numérique brute affichée.'),
 'test_readable_downloads_exclude_unexpected_secrets_and_escape_html':('HTML et données sensibles','Champs inconnus de secrets exclus ; textes échappés et aucun script ou traceur embarqué.'),
 'test_export_downloads_contain_only_owner_tickets_and_public_messages':('Export des tickets personnels','Tickets des autres comptes et notes internes absents ; messages publics et dates lisibles.'),
 'test_streamlit_offers_readable_and_french_json_downloads':('Deux téléchargements Streamlit','Version HTML à lire directement et JSON français disponibles dans Confidentialité.'),
})
cases = []
for case in root.iter('testcase'):
    if case.get('name') in labels:
        label,expected = labels[case.get('name')]
        cases.append({'test':case.get('name'),'case':label,'expected':expected,'passed':len(case)==0,'seconds':float(case.get('time',0))})
assert len(cases)==len(labels)==44

privacy = [
 ('GDPR-01','Partiel','Responsable/contact de démonstration confirmés ; cadre organisationnel à valider.'),
 ('GDPR-02','Partiel','Blocage sans notice et contrôle de version testés ; notice personnelle publiée, extension organisationnelle à valider.'),
 ('GDPR-03','Partiel','Notice personnelle effective ; première livraison réelle et contexte organisationnel à revoir.'),
 ('GDPR-04','Vérifié localement','Usage unique, remplacement, expiration et suppression différée testés.'),
 ('GDPR-05','Partiel','Nettoyage local testé ; inactivité, sauvegardes et planification ouverts.'),
 ('GDPR-06','Partiel','Export structuré et isolation ; revue des textes libres encore nécessaire.'),
 ('GDPR-07','Partiel','Correction du nom et restriction testées ; correction propagée complète ouverte.'),
 ('GDPR-08','À implémenter','Effacement coordonné de toutes les copies et exceptions.'),
 ('GDPR-09','À implémenter','Restauration avec réapplication des effacements et restrictions.'),
 ('GDPR-10','Partiel','Requête mail simulée contrôlée ; historique EmailJS/Gmail à vérifier.'),
 ('GDPR-11','Partiel','Routes authentifiées non approuvées bloquées ; minimisation après approbation ouverte.'),
 ('GDPR-12','Partiel','Blocage sans décision ; contrats, localisation et garanties à valider.'),
 ('GDPR-13','Partiel','Objectif 21 j et mois calendaire ; prolongations et alertes planifiées ouvertes.'),
 ('GDPR-14','Partiel','Registre, révocation, échéance et arrêt cloud ; rotation et notifications à organiser.'),
 ('GDPR-15','Partiel','Purge transactionnelle et idempotente ; couverture globale interrompue ouverte.'),
 ('GDPR-16','À valider','Transport local limité ; chiffrement, sauvegarde et restauration partagée à vérifier.'),
]
validation = {'date':'2026-12-01','status':'in_progress','pytest':summary,'phase5_test_cases':cases,
              'notebook':{'executed_code_cells':len(code_cells),'errors':0},
              'gdpr_acceptance':[{'id':i,'status':s,'evidence_or_gap':d} for i,s,d in privacy],
              'live_email_sent':False,'system_scheduler_installed':False,
              'browser_check':json.loads((REPORTS/'phase-05-browser-session-check.json').read_text()),
              'remaining':['coordinated_erasure','backup_restore_enforcement','scheduled_cleanup_deployment',
                           'complete_rights_resolution','third_party_free_text_review','inactive_account_lifecycle',
                           'organizational_controller_notice_provider_transfer_approvals','shared_deployment_security_review']}
(REPORTS/'phase-05-validation.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2))

story = []
def p(text,style='Body5'):
    return Paragraph(escape(text),styles[style])
def para(text,style='Body5'):
    story.append(p(text,style))
def title(text): para(text,'Head5')
def table(headers,rows,widths):
    data = [[p(c,'Small5') for c in headers]]+[[p(str(c),'Small5') for c in row] for row in rows]
    obj = Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
    obj.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#dcecf3')),
          ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f4f7fa')]),
          ('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),
          ('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),3),
          ('LINEBELOW',(0,0),(-1,0),.6,colors.HexColor('#87a4b8'))]))
    story.append(obj)

def page(): story.append(PageBreak())
para('MaintiDoc SAN','Title5')
para('Phase 5 · Comptes, permissions et gouvernance','Head5')
para('Rapport d’implémentation et cas de test · 1 décembre 2026')
para('État : socle fonctionnel livré ; phase encore en cours. Les tests établissent des contrôles techniques locaux. Ils ne certifient pas la conformité RGPD et ne clôturent pas les tâches d’effacement global ou de restauration.')
table(['Preuve','Résultat observé'],[
 ('Suite automatisée',f"{summary['passed']} tests réussis sur {summary['tests']} ; {summary['failures']} échec ; {summary['errors']} erreur ; {summary['skipped']} ignoré."),
 ('Durée de la suite',f"{summary['seconds']:.2f} secondes. Ce temps mesure les tests, pas la latence des réponses LLM."),
 ('Cas spécifiques Phase 5',f"{len(cases)} tests nouveaux : identité, installation, rôles, invitations, MCP, interface et gouvernance."),
 ('Notebook',f"{len(code_cells)} cellules de code exécutées, aucune sortie d’erreur."),
 ('Navigateur réel','Sept vérifications Chrome : deux comptes, refresh, nouvel onglet, HttpOnly, logout, désactivation et expiration.'),
 ('Réseau / données','MCP local réel et Qdrant Docker de test ; transport mail simulé ; comptes et bases isolés.'),
 ('Actions réelles','Aucun mail envoyé, aucune attribution de ticket réel et aucun job système installé.')
], [48*mm,126*mm])
story.append(Spacer(1,9*mm))
title('Ce qui est livré')
para('Connexion nominative, invitations EmailJS à usage unique, réinitialisation, sessions révoquables, rôles et périmètres, Mes tickets, affectation technicien, notes internes, approbation humaine et acteurs distincts, attribution des anciens tickets, export local lisible en français (HTML et JSON) et suivi des droits, registre d’incidents, blocage des prestataires et nettoyage local configurable.')
para('Les modèles cloud restent soumis aux décisions de mise en service. Les invitations EmailJS disposent désormais d’un contexte personnel local confirmé, limité à une adresse d’activation loopback. Cette autorisation ne valide ni les DPA ni les transferts pour une organisation ; un arrêt d’urgence continue de bloquer l’envoi.')

page()
title('Architecture et décisions techniques')
table(['Composant','But et contrôle'],[
 ('identity.py / Argon2id','Protéger les mots de passe ; invitations et sessions aléatoires dont seules les empreintes sont persistées.'),
 ('access_ui / browser_sessions','Administration, profil et confidentialité ; cookie HttpOnly restauré après refresh, anti-CSRF et révocation serveur.'),
 ('auth_boundary.py / storage.py','Revalider identité et groupes ; limiter les recherches et l’ouverture des sources au périmètre actif.'),
 ('workflow / workers','Conserver les budgets et validations des phases précédentes ; isoler le propriétaire et lier les checkpoints à une empreinte de session.'),
 ('maintenance_store / MCP stdio','Filtrer propriétaires et affectations avant pagination ; empêcher doublons privés et écritures sans approbation exacte.'),
 ('governance / provider_policy','Suivre les demandes de droits et incidents ; bloquer les prestataires non approuvés ou suspendus.'),
 ('retention.py / SQLite','Simuler puis supprimer les copies locales éligibles avec transactions, références et conservations justifiées.')
], [53*mm,121*mm])
story.append(Spacer(1,6*mm))
table(['Rôle','Droits de démonstration'],[
 ('Utilisateur','Ses tickets et réponses publiques ; documents autorisés ; validation de son brouillon.'),
 ('Technicien','Tickets affectés dans son périmètre ; réponses, notes internes et clôture confirmée.'),
 ('Superviseur','Dossiers du périmètre ; affectation d’un technicien habilité et opérations de suivi.'),
 ('Administrateur','Comptes et gouvernance ; attribution historique explicite ; aucun droit métier automatique.')
], [39*mm,135*mm])
story.append(Spacer(1,5*mm))
para('L’exécution reste locale : Streamlit et MCP stdio sont des processus de confiance sur la machine. Le compte système et ses fichiers restent une autorité d’opérateur. Aucune API publique FastAPI ni authentification MCP HTTP partagée n’a été déployée. HTTPS, politiques de référent et isolation d’un hébergement partagé nécessitent une configuration supplémentaire.','Small5')
para('Attribution : requester_user_id et approved_by_user_id identifient la personne ; executed_by et execution_channel identifient MaintiDoc et le canal. Les événements historiques local-demo sont préservés lors d’une attribution explicite.','Small5')

page()
title('Cas de test de la phase 5')
para('Chaque ligne correspond à un test automatisé distinct. Les preuves détaillées figurent dans phase-05-tests.xml et phase-05-validation.json.','Small5')
for start in range(0,len(cases),15):
    if start:
        page()
        title('Cas de test de la phase 5 — suite')
    table(['Cas','Résultat attendu et vérifié','État'],[(c['case'],c['expected'],'Réussi' if c['passed'] else 'Échec') for c in cases[start:start+15]],[45*mm,112*mm,17*mm])

page()
title('Matrice RGPD : preuve et reste à faire')
para('Cette matrice compare l’implémentation aux 16 critères du plan. « Partiel » signifie qu’une portion testée ne suffit pas à satisfaire le critère complet. Les décisions organisationnelles ne sont pas remplacées par un test automatisé.','Small5')
table(['ID','État','Preuve ou écart'],privacy,[20*mm,33*mm,121*mm])

page()
title('Démarrer et utiliser la phase')
para('1. Depuis la racine : uv sync --locked. Créer le premier administrateur avec uv run python -m maintidoc.identity bootstrap --email admin@example.com, en remplaçant l’adresse d’exemple. Le nom et le mot de passe sont saisis dans le terminal.')
para('2. Lancer uv run streamlit run app.py. L’entrée st.App active la route locale de cookie. Après connexion, un rafraîchissement retrouve le compte jusqu’à l’expiration absolue de sa session (une heure). La déconnexion révoque la session et supprime le cookie. L’administrateur dispose du portail Utilisateurs ; une personne ordinaire arrive sur Mes tickets.')
para('3. La démonstration personnelle locale confirmée utilise la notice effective et config/invitation-settings.json, avec le compte administrateur et les clés EmailJS existantes. Le formulaire demande seulement nom, e-mail et rôle. Ouvrir le lien reçu sur le Mac hébergeant MaintiDoc. Aucun mail réel n’a été envoyé pendant les tests. Un usage organisationnel exige une revue supplémentaire des prestataires, de la notice et des transferts.')
para('4. Tester le nettoyage avec uv run python -m maintidoc.retention. Ajouter --apply uniquement pour appliquer la politique locale retenue. Le modèle launchd fourni n’est pas installé automatiquement.')
title('Conditions de clôture encore ouvertes')
para('Terminer l’effacement coordonné des bases, actifs, checkpoints, vecteurs et copies externes ; gérer les exceptions et les destinataires ; revoir les textes libres ; implémenter l’inactivité des comptes et la résolution complète des demandes de droits. Installer et surveiller le nettoyage après validation de la politique. Tester les suppressions après restauration de sauvegarde.')
para('Pour un usage organisationnel, le porteur doit aussi valider le responsable et son contact, l’analyse Maroc/EEE, les finalités et bases légales, les durées, la notice, les comptes/DPA/transferts des prestataires, les contacts d’incident et l’examen AIPD/DPO/représentant. Aucun de ces choix n’a été inventé ni déclaré approuvé.')
title('Livrables et reproduction')
para('Guide : docs/phase-05-security.md. Plan mis à jour : phases/05-security-and-governance.md. Notebook : notebooks/06-comptes-permissions-et-gouvernance.ipynb. Tests : test_identity.py, test_phase5_access.py, test_access_admin_ui.py, test_installation.py et test_browser_sessions.py et test_personal_export.py dans tests/. Preuves : docs/reports/phase-05-tests.xml et phase-05-validation.json.','Small5')
para('Commande de reproduction : MAINTIDOC_TEST_QDRANT_URL=http://127.0.0.1:6333 uv run python -m pytest -q. Les modèles réels et la livraison effective d’un mail ne sont pas couverts par ces tests.','Small5')

def footer(canvas,doc):
    canvas.setFont('Phase5',8)
    canvas.setFillColor(colors.HexColor('#516b80'))
    canvas.drawString(18*mm,12*mm,'MaintiDoc · Phase 5 · Démonstration locale · 01/12/2026')
    canvas.drawRightString(192*mm,12*mm,str(doc.page))

output = REPORTS/'phase-05-implementation-report.pdf'
SimpleDocTemplate(str(output),pagesize=(210*mm,297*mm),rightMargin=18*mm,leftMargin=18*mm,topMargin=17*mm,bottomMargin=20*mm,
                  title='MaintiDoc — Rapport Phase 5',author='MaintiDoc').build(story,onFirstPage=footer,onLaterPages=footer)
print(json.dumps({'report':str(output),'tests':summary,'phase5_cases':len(cases),'notebook_cells':len(code_cells)},ensure_ascii=False))
