"""Authenticated Streamlit entry point; permissions also apply inside services."""
import json
import os
import streamlit as st

from .config import DATA_ROOT, PROJECT_ROOT
from .identity import IdentityStore, IdentityError, NOTICE_VERSION, valid_token, email_address
from .invitations import send_invitation, invite_and_send, invitation_blockers, invitation_settings
from .governance import Governance, RIGHTS, TERMINAL
from .compliance import formalities_recorded, deployment_policy, notice_ready, recovery_journal
from .personal_export import REQUEST_LABELS, ROLE_LABELS, RIGHT_LABELS, build_readable_export, render_personal_export
from .browser_session_ui import begin_login, begin_logout, finish_browser_action, restored_session




def _notice(path, *, for_activation=False):
    try:
        content = path.read_text(encoding='utf-8').strip()
    except (OSError,UnicodeError):
        content = ''
    if not notice_ready(content, organizational=for_activation and invitation_settings().get('mode') != 'personal-demo'):
        st.error('Notice de confidentialité indisponible. Activation et invitations suspendues.')
        return False
    st.markdown(content)
    return True


def _display_date(value):
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    date = datetime.fromtimestamp(value,timezone.utc) if isinstance(value,(int,float)) else datetime.fromisoformat(value)
    return date.astimezone(ZoneInfo('Africa/Casablanca')).strftime('%d/%m/%Y à %H:%M')


def _case_deadline(case):
    constraints = case['constraints']
    ma = constraints.get('ma', {})
    due = _display_date(case['deadline']) if case['deadline'] else ''
    if ma.get('rule') == 'without_delay' and not ma['due']:
        label = 'CNDP · À traiter sans délai'
    elif ma.get('rule') == 'clear_days' and not ma['due']:
        label = 'CNDP · 10 jours francs, date à vérifier'
    elif ma.get('rule') in {'case_review', 'qualify_scope'}:
        label = 'CNDP · Portée à examiner'
    else:
        label = ''
    if due:
        return f'{label} · {due} (RGPD)' if label else due
    return label or 'Cadre à qualifier'


def _case_table(identities, cases):
    names = {row['id']:row['name'] for row in identities.db.execute('SELECT id,name FROM users')}
    return [{'Référence':c['id'][:8], 'Personne':names.get(c['user_id'],'Compte indisponible'),
             'Demande':RIGHT_LABELS.get(c['right_name'],c['right_name']),
             'Reçue le':_display_date(c['received']), 'Échéance':_case_deadline(c),
             'État de la demande':REQUEST_LABELS.get(c['status'],c['status']),
             'Réponse':c['response'] or '—'} for c in cases]


def _account(identities, session):
    user = identities.user(session)
    st.title('Mon compte')
    st.markdown(f"**Adresse e-mail :** {user['email']}")
    st.markdown(f"**Rôle :** {ROLE_LABELS[user['role']]}")
    st.success('Compte actif. Votre rôle est déjà attribué ; aucune approbation supplémentaire n’est attendue.')
    with st.form('profile'):
        name = st.text_input('Nom affiché',user['name'])
        if st.form_submit_button('Enregistrer mon nom'):
            Governance(identities).rectify_name(session,name)
            st.success('Nom enregistré.')
    st.caption('L’administrateur gère les rôles depuis Administration. Les demandes relatives aux données personnelles se trouvent dans Confidentialité.')
    from dotenv import dotenv_values
    telegram_enabled = os.environ.get('MAINTIDOC_TELEGRAM_ENABLED')
    if telegram_enabled is None:
        local_settings = dotenv_values(PROJECT_ROOT / '.env', interpolate=False)
        telegram_enabled = local_settings.get('MAINTIDOC_TELEGRAM_ENABLED')
        if telegram_enabled == '1' and local_settings.get('MAINTIDOC_TELEGRAM_KIRI_ONLY') == '1':
            st.subheader('Telegram')
            st.info('Le bot utilise les comptes de Kiri. Ouvrez MaintiDoc dans Kiri, puis Mon compte → Telegram pour générer un code ou révoquer votre accès.')
            st.link_button('Ouvrir MaintiDoc dans Kiri', 'http://127.0.0.1:18501/')
            return
    if telegram_enabled == '1':
        from .telegram_identity import issue_code, unlink
        st.subheader('Telegram')
        st.caption('Le bot reçoit vos messages et réponses via Telegram. Utilisez uniquement des données de démonstration. Le code est valable cinq minutes et la session une heure.')
        if st.button('Générer un code Telegram'):
            st.code('/start ' + issue_code(identities, session), language=None)
            st.caption('Envoyez cette commande au bot MaintiDoc en conversation privée.')
        if st.button('Révoquer mon accès Telegram'):
            unlink(identities, session)
            st.success('Accès Telegram révoqué.')



def _privacy(identities, session):
    from .maintenance_store import MaintenanceStore
    from .protected_ui import private_download
    from .workflow_ui import _maintenance_path
    governance = Governance(identities)
    user = identities.user(session)
    st.title('Confidentialité')
    st.caption('Ces demandes concernent les données personnelles. Elles ne changent pas le rôle ou le statut de votre compte.')
    with MaintenanceStore(_maintenance_path()) as maintenance:
        export = build_readable_export(governance.export(session,maintenance))
    with st.container(horizontal=True):
        private_download('Télécharger la version lisible (HTML)',render_personal_export(export),
                         'mes-donnees-maintidoc.html','text/html',identity_path=DATA_ROOT/'identity.sqlite3')
        private_download('Télécharger mes données (JSON en français)',json.dumps(export,ensure_ascii=False,indent=2),
                         'mes-donnees-maintidoc.json','application/json',identity_path=DATA_ROOT/'identity.sqlite3')
    st.caption('Les dates sont affichées à l’heure du Maroc. Les identifiants complets restent dans les références techniques.')
    st.caption('L’export couvre les données structurées locales. Les textes libres et copies externes peuvent nécessiter un complément du responsable.')
    with st.expander('Faire une demande concernant mes données'):
        with st.form('rights'):
            right = st.selectbox('Type de demande',RIGHTS,format_func=RIGHT_LABELS.__getitem__)
            if st.form_submit_button('Envoyer ma demande de confidentialité'):
                case_id = governance.request(session,right)
                st.success('Demande enregistrée : '+case_id[:8])
    cases = governance.cases(session)
    st.subheader('Demandes reçues' if user['role']=='admin' else 'Mes demandes')
    if not cases:
        st.info('Aucune demande de confidentialité.')
        return
    st.dataframe(_case_table(identities,cases),hide_index=True)
    st.caption('« En attente d’examen » décrit une demande de confidentialité. Le compte reste actif. Une évaluation ne signifie pas qu’un effacement a été réalisé.')
    if user['role']!='admin':
        return
    pending = [case for case in cases if case['status'] not in TERMINAL]
    if pending:
        names = {r['id']:r['name'] for r in identities.db.execute('SELECT id,name FROM users')}
        case = st.selectbox('Demande à examiner',pending,
                            format_func=lambda c:names.get(c['user_id'],'Compte indisponible')+' · '+RIGHT_LABELS[c['right_name']]+' · '+c['id'][:8])
        with st.form('privacy_assessment'):
            response = st.text_area('Réponse à la demande',placeholder='Indiquez la réponse et les actions effectivement réalisées.',max_chars=2000)
            target = identities.db.execute('SELECT role FROM users WHERE id=?',(case['user_id'],)).fetchone()
            restrict = False
            if target and target['role']!='admin':
                restrict = st.checkbox('Appliquer une limitation du traitement à ce compte')
            if st.form_submit_button('Enregistrer la réponse'):
                governance.respond(session,case['id'],response,restrict=restrict,
                                   journal=recovery_journal(DATA_ROOT, PROJECT_ROOT) if restrict else None)
                st.success('Réponse enregistrée.')
                st.rerun()
        _privacy_actions(governance, session, case)


ACTION_LABELS = {
    'identity':'Compte et accès', 'workflow':'Parcours et photos', 'maintenance':'Tickets et messages',
    'catalog':'Corpus et index', 'backups':'Sauvegardes', 'providers':'Prestataires et messagerie',
    'delivery':'Remise des données', 'correction':'Correction réalisée', 'recipients':'Suivi des destinataires',
    'restriction':'Limitation appliquée', 'decision':'Décision et mesures',
}
ACTION_OUTCOMES = {'pending':'À traiter','done':'Réalisée','not_applicable':'Sans objet','retained':'Conservation justifiée'}


def _privacy_actions(governance, session, case):
    from datetime import datetime, timezone
    from .compliance import CASABLANCA

    case_id = case['id']
    with st.expander('Actions réalisées et clôture'):
        history = governance.history(session, case_id)
        if history:
            st.dataframe([{'Date':_display_date(item['at']),
                           'Action':ACTION_LABELS.get(item['action'], item['action']),
                           'Résultat':ACTION_OUTCOMES.get(item['outcome'], item['outcome']),
                           'Référence ou motif':item['evidence']} for item in history],hide_index=True)
        with st.form('privacy_action_'+case_id):
            action = st.selectbox('Action à documenter', case['required_actions'], format_func=ACTION_LABELS.__getitem__)
            outcome = st.selectbox('Résultat', ACTION_OUTCOMES, format_func=ACTION_OUTCOMES.__getitem__)
            evidence = st.text_input('Justificatif ou motif', max_chars=2000)
            if st.form_submit_button('Enregistrer cette action'):
                governance.record_action(session, case_id, action, outcome, evidence)
                st.rerun()
        with st.form('privacy_closure_'+case_id):
            decisions = {'completed':'Toutes les suites ont été traitées', 'refused':'Refus motivé'}
            outcome = st.selectbox('Décision finale', decisions, format_func=decisions.__getitem__)
            response = st.text_area('Réponse finale à la personne',max_chars=2000)
            if st.form_submit_button('Clôturer la demande'):
                governance.close_case(session, case_id, outcome, response)
                st.rerun()
    with st.expander('Cadre applicable et échéances'):
        with st.form('privacy_qualify_'+case_id):
            evidence = st.text_input('Référence de la revue du cadre', max_chars=2000)
            article8 = False
            if case['right_name'] in ('erasure', 'restriction'):
                article8 = st.checkbox('Le responsable a qualifié cette demande au titre de l’article 8 de la loi 09-08')
            if st.form_submit_button('Appliquer le cadre configuré à cette demande'):
                governance.qualify(session, case_id, evidence, ma_article8=article8)
                st.rerun()
        if (eu := case['constraints'].get('eu')) and not eu.get('original_due'):
            with st.form('privacy_eu_extension_'+case_id):
                evidence = st.text_input('Motif et référence de la notification de prolongation RGPD', max_chars=2000)
                if st.form_submit_button('Consigner la prolongation déjà notifiée'):
                    governance.extend_eu(session, case_id, evidence)
                    st.rerun()
        ma = case['constraints'].get('ma', {})
        if ma.get('rule') in {'without_delay', 'clear_days'}:
            with st.form('privacy_report_'+case_id):
                report = st.text_input('Référence de l’accusé motivé ou de la saisine', max_chars=2000)
                if st.form_submit_button('Consigner le report'):
                    governance.record_report(session, case_id, report)
                    st.rerun()
            if not ma.get('due'):
                with st.form('privacy_due_'+case_id):
                    date = st.date_input('Date d’échéance vérifiée', value=datetime.fromtimestamp(case['received'], CASABLANCA).date())
                    hour = st.time_input('Heure du Maroc', value=datetime.fromtimestamp(case['received'], CASABLANCA).time())
                    evidence = st.text_input('Référence du calcul validé ou de la décision CNDP', max_chars=2000)
                    if st.form_submit_button('Enregistrer l’échéance vérifiée'):
                        governance.record_due(session, case_id, 'ma',
                                              datetime.combine(date, hour, CASABLANCA).astimezone(timezone.utc), evidence)
                        st.rerun()
    if case['right_name'] == 'erasure':
        target = governance.db.execute('SELECT role FROM users WHERE id=?', (case['user_id'],)).fetchone()
        if target and target['role'] != 'admin':
            with st.expander('Effacer le compte et les parcours locaux'):
                st.caption('Cette action retire les accès et les parcours de ce compte. Les tickets partagés, les sauvegardes et les copies externes suivent leur propre traitement.')
                journal = recovery_journal(DATA_ROOT, PROJECT_ROOT)
                if not journal:
                    st.info('Configurez un journal de reprise distinct du dossier de données avant cet effacement.')
                else:
                    confirm = st.checkbox('Je confirme l’effacement local pour cette demande', key='erase_confirm_'+case_id)
                    if st.button('Exécuter l’effacement local', disabled=not confirm, key='erase_'+case_id):
                        governance.erase_local(session, case_id, journal, DATA_ROOT)
                        st.rerun()


def _closure_actor_name(identities, actor_id):
    actor = identities.db.execute('SELECT name FROM users WHERE id=?', (actor_id,)).fetchone()
    if actor:
        return actor['name']
    if actor_id == 'local-demo':
        return 'Session de démonstration (auteur non identifié)'
    return 'Compte historique non identifié'


def _own_tickets(identities, principal, maintenance):
    from .maintenance_contracts import MAX_RECORDS
    from .workflow_ui import _maintenance_card

    st.title('Mes tickets')
    found = False
    for closed, label in ((False,'ouverts'),(True,'clôturés')):
        key = f'own_tickets_offset_{label}'
        offset = st.session_state.get(key, 0)
        page = maintenance.list_own_tickets(principal, closed=closed, offset=offset)
        if offset and not page.records:
            offset = st.session_state[key] = 0
            page = maintenance.list_own_tickets(principal, closed=closed)
        if not page.records:
            continue
        found = True
        st.subheader(f'Tickets {label}')
        for ticket in page.records:
            card = ticket.model_dump()
            if ticket.closure:
                card['closure']['closed_by'] = _closure_actor_name(identities, ticket.closure.closed_by)
            _maintenance_card(card, show_equipment=False)
            detail = maintenance.ticket_detail(principal, ticket.equipment_id, ticket.record_id)
            if detail['messages']:
                with st.expander(f'Réponses de maintenance · {ticket.record_id}'):
                    for message in detail['messages']:
                        st.caption(_display_date(message['timestamp']))
                        st.text(message['text'])
        if offset and st.button(f'Tickets {label} précédents',key=f'own_previous_{label}'):
            st.session_state[key] = max(0,offset-MAX_RECORDS)
            st.rerun()
        if page.next_offset is not None and st.button(f'Tickets {label} suivants',key=f'own_next_{label}'):
            st.session_state[key] = page.next_offset
            st.rerun()
    if not found:
        st.info('Vous n’avez encore aucun ticket.')


def _tickets(identities, session, role):
    from .maintenance_store import MaintenanceStore
    from .workflow_ui import _maintenance_card, _maintenance_path
    principal = identities.principal(session)
    with MaintenanceStore(_maintenance_path()) as maintenance:
        if role == 'user':
            _own_tickets(identities, principal, maintenance)
            return
        st.title('Suivi des tickets' if role == 'supervisor' else 'Tickets affectés')
        equipment_scopes = maintenance.ticket_equipment(principal)
        if not equipment_scopes:
            st.info('Aucun équipement disponible dans votre périmètre.')
            return
        equipment = st.selectbox('Équipement', list(equipment_scopes))
        if role == 'supervisor':
            if equipment_scopes[equipment]:
                st.caption('Affectez un ticket ouvert à un technicien habilité pour cet équipement.')
            else:
                st.info('Vous disposez d’un accès en lecture seule pour cet équipement.')
            if assigned := st.session_state.pop('ticket_assignment_success', None):
                st.success(f'Ticket {assigned} affecté au technicien.')
        for closed in (False,True):
            st.subheader('Tickets clôturés' if closed else 'Tickets ouverts')
            page = int(st.number_input('Page',min_value=1,value=1,key=f'ticket_page_{closed}'))
            result = maintenance.list_records(principal,equipment,'ticket',8,(page-1)*8,'account-tickets',closed=closed)
            can_assign = role == 'supervisor' and not closed and equipment_scopes[equipment]
            technicians = {}
            if can_assign and result.records:
                technicians = {person['id']:person for person in maintenance.ticket_assignment_technicians(principal,equipment)}
            technician_labels = {uid: f"{person['name']} · {person['email']}" for uid, person in technicians.items()}
            for record in result.records:
                _maintenance_card(record.model_dump())
                detail = maintenance.ticket_detail(principal,equipment,record.record_id)
                with st.expander('Historique et intervenants · '+record.record_id):
                    st.json(detail)
                if role in {'technician','supervisor'}:
                    with st.form('reply_'+record.record_id):
                        text = st.text_area('Réponse',key='reply_text_'+record.record_id)
                        internal = st.checkbox('Note interne',key='internal_'+record.record_id)
                        if st.form_submit_button('Enregistrer la réponse'):
                            maintenance.add_message(principal,equipment,record.record_id,text,internal=internal)
                            st.success('Réponse enregistrée.')
                    if can_assign:
                        actors = detail['actors']
                        if actors.get('ownership') == 'unresolved':
                            st.caption('L’affectation initiale de ce ticket historique se fait dans l’administration.')
                        elif not technicians:
                            st.info('Aucun technicien actif habilité pour cet équipement.')
                        else:
                            if current := technicians.get(actors.get('assigned_technician_id')):
                                st.caption(f"Technicien affecté · {current['name']}")
                            technician_id = st.selectbox(
                                'Technicien à affecter', list(technicians), index=None,
                                format_func=technician_labels.__getitem__,
                                key='assign_'+record.record_id)
                            if st.button('Affecter',key='assign_button_'+record.record_id,disabled=technician_id is None):
                                maintenance.assign_ticket(principal,equipment,record.record_id,technician_id)
                                st.session_state['ticket_assignment_success'] = record.record_id
                                st.rerun()
                    if not closed:
                        with st.form('close_'+record.record_id):
                            reason = st.text_input('Motif de clôture',key='reason_'+record.record_id)
                            confirmed = st.checkbox('Je confirme la clôture de '+record.record_id,key='confirm_'+record.record_id)
                            if st.form_submit_button('Clôturer ce ticket') and confirmed:
                                import time
                                request_id = 'portal-close-'+record.record_id
                                approval = maintenance.approve_ticket_closure(principal,request_id,equipment,record.record_id,reason)
                                maintenance.close_ticket(principal,request_id,record.record_id,approval,deadline=time.monotonic()+5,execution_channel='streamlit')
                                st.rerun()
            if not result.records:
                st.info('Aucun ticket ouvert à affecter pour cet équipement.' if can_assign and page == 1
                        else 'Aucun ticket accessible dans cette page.')


def _administration(identities, session, notice):
    st.title('Administration · Utilisateurs')
    st.caption('Invitez une personne et choisissez son rôle. À l’activation du lien, le rôle choisi est appliqué automatiquement.')
    blockers = invitation_blockers()
    if blockers:
        st.warning('L’envoi des invitations attend une configuration :')
        for message in blockers:
            st.caption('• '+message)
        st.caption('Consultez Paramètres. Aucun lien n’est créé tant que l’envoi est indisponible.')
    elif invitation_settings().get('mode')=='personal-demo':
        st.info('Invitations disponibles pour la démonstration personnelle locale. Le lien doit être ouvert sur cette machine.')
    with st.form('invite'):
        email = st.text_input('Adresse e-mail de la personne',key='invite_email')
        name = st.text_input('Nom',key='invite_name',max_chars=100)
        role = st.selectbox('Rôle',['user','technician','supervisor','admin'],format_func=ROLE_LABELS.__getitem__,key='invite_role')
        submit = st.form_submit_button('Inviter une personne',disabled=bool(blockers))
    if submit:
        try:
            invite_and_send(identities,session,email,name,role)
            st.success('Invitation acceptée par EmailJS. La personne choisira son mot de passe avec le lien reçu.')
        except IdentityError as exc:
            st.error(str(exc))
    st.subheader('Comptes du site')
    users = [dict(r) for r in identities.db.execute('SELECT id,name,email,role,active FROM users ORDER BY name,email')]
    st.dataframe([{'Nom':u['name'],'Adresse e-mail':u['email'],'Rôle':ROLE_LABELS[u['role']],
                   'Statut':'Actif' if u['active'] else 'Désactivé'} for u in users],hide_index=True)
    managed = identities.managed_users(session)
    if not managed:
        st.info('Aucun utilisateur à gérer pour le moment. Votre compte administrateur est protégé.')
    else:
        st.subheader('Attribuer un rôle ou gérer un utilisateur')
        candidate = st.selectbox('Compte à gérer',managed,format_func=lambda u:u['email'],key='managed_account')
        with st.form('change_access_'+candidate['id']):
            roles = list(ROLE_LABELS)
            role = st.selectbox('Rôle du compte',roles,index=roles.index(candidate['role']),
                                format_func=ROLE_LABELS.__getitem__,key='role_'+candidate['id'])
            if st.form_submit_button('Enregistrer le rôle'):
                identities.change_access(session,candidate['id'],role)
                st.success('Rôle enregistré. Les anciennes sessions de cette personne sont révoquées.')
                st.rerun()
        if candidate['active']:
            if st.button('Désactiver ce compte',key='disable_user'):
                identities.disable(session,candidate['id'])
                st.rerun()
        elif st.button('Réactiver ce compte',key='enable_user'):
            identities.enable(session,candidate['id'])
            st.rerun()
        st.caption('Les comptes administrateurs sont exclus de ces actions. Les accès aux équipements sont conservés lors d’un changement de rôle.')
    pending = [dict(r) for r in identities.db.execute(
        'SELECT email,name,role,expires FROM invitations WHERE invalidated IS NULL AND expires>? ORDER BY expires DESC',(identities.clock(),))]
    if pending:
        with st.expander('Invitations en attente d’activation'):
            st.dataframe([{'Nom':r['name'],'Adresse e-mail':r['email'],'Rôle':ROLE_LABELS[r['role']],
                           'Expire le':_display_date(r['expires']),'État':'Activation attendue'} for r in pending],hide_index=True)
            with st.form('cancel_invitation'):
                invitation = st.selectbox('Invitation à annuler',pending,format_func=lambda r:r['email'])
                if st.form_submit_button('Annuler cette invitation'):
                    identities.cancel_invitation(session,invitation['email'])
                    st.rerun()
    _legacy_assignments(identities.principal(session))


def _legacy_assignments(principal):
    from .maintenance_store import MaintenanceStore
    from .workflow_ui import _maintenance_path

    with st.expander('Affectation des tickets historiques'), MaintenanceStore(_maintenance_path()) as maintenance:
        if assigned := st.session_state.pop('legacy_assigned', None):
            st.success(f'Ticket {assigned} affecté au technicien.')
        tickets = {row['record_id']:row for row in maintenance.list_unassigned_legacy_tickets(principal)}
        if not tickets:
            st.info('Aucun ticket historique ouvert à affecter dans votre périmètre.')
            return

        def label(ticket_id):
            ticket = tickets[ticket_id]
            return f"{ticket_id} · {ticket['title']} · {ticket['equipment_id']} · Ouvert"

        ticket_id = st.selectbox('Ticket historique', list(tickets), format_func=label, key='legacy_ticket')
        technicians = {row['id']:row for row in maintenance.legacy_ticket_technicians(principal,ticket_id)}
        if not technicians:
            st.info('Aucun technicien actif habilité pour cet équipement.')
            return
        technician_id = st.selectbox('Technicien à affecter', list(technicians),
                                      format_func=lambda uid: f"{technicians[uid]['name']} · {technicians[uid]['email']}",
                                      key='legacy_technician_'+ticket_id, index=None)
        with st.form('legacy_'+ticket_id):
            reason = st.text_input('Motif de l’affectation', max_chars=300)
            if st.form_submit_button('Affecter ce ticket', disabled=technician_id is None):
                maintenance.assign_legacy_ticket(principal,ticket_id,technician_id,reason)
                st.session_state['legacy_assigned'] = ticket_id
                st.rerun()


def _admin_tickets(identities, session):
    from .maintenance_store import ADMIN_TICKETS_PAGE_SIZE, MaintenanceStore
    from .workflow_ui import _maintenance_path

    identities.administrator(session)
    principal = identities.principal(session)
    st.title('Consultation des tickets')
    with MaintenanceStore(_maintenance_path()) as maintenance:
        equipment = maintenance.administration_equipment(principal)
        if not equipment:
            st.info('Aucun équipement disponible dans votre périmètre.')
            return
        selected = st.selectbox('Équipement', equipment)
        closed = st.radio('État des tickets', ['Clôturés', 'Ouverts'], horizontal=True) == 'Clôturés'
        page_key = f'admin_ticket_offset_{selected}_{closed}'
        offset = st.session_state.get(page_key, 0)
        page = maintenance.administration_tickets(principal, selected, closed=closed, offset=offset)
        if not page.records:
            st.info('Aucun ticket à afficher sur cette page.')
        for ticket in page.records:
            with st.expander(f'{ticket.record_id} · {ticket.title}', expanded=len(page.records) == 1):
                st.caption(f'Créé le {_display_date(ticket.timestamp)}')
                st.text(ticket.description)
                if ticket.closure:
                    closure = ticket.closure
                    name = _closure_actor_name(identities, closure.closed_by)
                    st.text(f'Clôturé par : {name}')
                    st.text(f'Clôturé le : {_display_date(closure.closed_at)}')
                    st.text(f'Motif de clôture : {closure.reason}')
                elif closed:
                    st.info('Auteur et motif de clôture non renseignés.')
        if offset or page.next_offset is not None:
            previous, following = st.columns(2)
            if previous.button('Page précédente', disabled=offset == 0):
                st.session_state[page_key] = max(0, offset - ADMIN_TICKETS_PAGE_SIZE)
                st.rerun()
            if following.button('Page suivante', disabled=page.next_offset is None):
                st.session_state[page_key] = page.next_offset
                st.rerun()


def _settings(identities, session, notice):
    identities.administrator(session)
    st.title('Paramètres de la démonstration')
    settings = invitation_settings()
    if settings.get('mode')=='personal-demo':
        st.info('Démonstration personnelle locale. Cette configuration n’active pas un usage organisationnel ni les modèles cloud.')
        st.markdown('**Contact :** '+str(settings.get('contact_email','Non configuré')))
        st.markdown('**Adresse d’activation :** '+str(settings.get('base_url','Non configurée')))
    blockers = invitation_blockers()
    if blockers:
        for message in blockers:
            st.warning(message)
    else:
        st.success('L’envoi des invitations est configuré. La réception effective dépend du service de messagerie.')
    with st.expander('Notice présentée aux personnes invitées'):
        _notice(notice)
    with st.expander('Cadre de protection des données'):
        policy = deployment_policy()
        if governance_scope := policy.get('assessment_reference'):
            st.write('Référence de l’analyse du contexte', governance_scope)
        else:
            st.info('Le cadre de cette installation reste à qualifier.')
        if formalities_recorded(policy.get('formalities')):
            st.write('Justificatif de la formalité renseigné pour revue.')
    with st.expander('Dernière purge planifiée'):
        try:
            status = json.loads((DATA_ROOT/'retention-status.json').read_text(encoding='utf-8'))
            st.write('Dernière tentative', _display_date(status['last_attempt']))
            st.write('Dernier passage réussi', _display_date(status['last_success']) if status['last_success'] else 'Aucun')
            if status.get('outcome') == 'failed':
                st.error('Le dernier passage a échoué. Consultez le journal du planificateur.')
            elif (status.get('counts') or {}).get('closed_ticket_cleanup_deferred'):
                st.info('Le nettoyage des tickets est reporté pendant les parcours actifs.')
        except (OSError, ValueError, KeyError, TypeError):
            st.info('Aucun passage planifié enregistré.')
    governance = Governance(identities)
    with st.expander('Registre des incidents de sécurité'):
        with st.form('incident'):
            risk = st.text_area('Risque constaté (sans secrets)')
            decision = st.text_area('Décision et mesures à suivre')
            high = st.checkbox('Risque élevé pour les personnes')
            block = st.checkbox('Suspendre immédiatement les prestataires cloud et EmailJS')
            if st.form_submit_button('Enregistrer cet incident'):
                reference = governance.incident(session,risk=risk,decision=decision,high_risk=high,disable_cloud=block)
                st.success('Incident enregistré : '+reference+'. La rotation des clés et les notifications restent à suivre.')
        incidents = [dict(r) for r in identities.db.execute('SELECT * FROM security_incidents ORDER BY aware_at DESC')]
        if incidents:
            st.dataframe([{'Référence':r['id'][:8],'Détecté le':_display_date(r['aware_at']),
                           'Décision avant le':_display_date(r['decision_due']),'Risque':r['risk'],'Décision':r['decision']} for r in incidents],hide_index=True)


def _public_link(path, notice):
    params = st.query_params
    routes = [key for key in ('privacy', 'invite', 'reset') if key in params]
    if not routes:
        return False
    if len(routes) != 1 or len(params.get_all(routes[0])) != 1:
        st.error('Lien MaintiDoc invalide.')
        return True
    route = routes[0]
    value = params[route]
    if route == 'privacy':
        st.title('Confidentialité · MaintiDoc')
        _notice(notice)
        return True
    if not valid_token(value):
        st.error('Lien d’activation ou de réinitialisation invalide.')
        return True
    reset = route == 'reset'
    st.title('Réinitialiser mon mot de passe' if reset else 'Activer mon compte MaintiDoc')
    if not reset and not _notice(notice, for_activation=True):
        return True
    with st.form('activate'):
        password = st.text_input('Choisissez un mot de passe (12 caractères minimum)', type='password', max_chars=128)
        acknowledge = st.checkbox('J’ai pris connaissance de la notice') if not reset else True
        activate = st.form_submit_button('Confirmer')
    if activate:
        try:
            if not 12 <= len(password) <= 128:
                raise IdentityError('Le mot de passe doit contenir entre 12 et 128 caractères.')
            with IdentityStore(path) as identities:
                if reset:
                    identities.reset_password(value, password)
                else:
                    identities.activate(value, password, NOTICE_VERSION if acknowledge else '')
            st.query_params.clear()
            st.success('Opération terminée. Connectez-vous.')
        except ValueError as exc:
            st.error(str(exc))
    return True


def _login_page(path, *, require_browser_cookie=False):
    st.title('Connexion à MaintiDoc')
    st.caption('Comptes sur invitation.')
    with st.form('login'):
        email = st.text_input('Adresse e-mail', max_chars=254)
        password = st.text_input('Mot de passe', type='password', max_chars=128)
        submit = st.form_submit_button('Se connecter')
    if submit:
        try:
            try:
                normalized = email_address(email)
            except ValueError:
                raise IdentityError('Identifiants invalides.') from None
            if not 12 <= len(password) <= 128:
                raise IdentityError('Identifiants invalides.')
            with IdentityStore(path) as identities:
                token = identities.login(normalized, password)
                begin_login(path, identities, token, require_browser_cookie=require_browser_cookie)
            st.rerun()
        except IdentityError as exc:
            st.error(str(exc))
    with st.form('forgot'):
        email = st.text_input('Adresse pour réinitialiser le mot de passe', max_chars=254)
        if st.form_submit_button('Demander un lien de réinitialisation'):
            try:
                normalized = email_address(email)
                if not invitation_blockers(require_notice=False):
                    with IdentityStore(path) as identities:
                        token = identities.request_reset(normalized)
                    if token:
                        send_invitation(normalized,'',token,reset=True)
            except ValueError:
                pass
            st.info('Si le compte est actif et l’envoi configuré, un lien sera envoyé. Contactez l’administrateur si vous ne le recevez pas.')


def _clear_expired_session():
    if st.session_state.get('workflow_cancel_event'):
        st.session_state['workflow_cancel_event'].set()
    future = st.session_state.get('workflow_future')
    if future:
        future.cancel()
    st.session_state.clear()


def main(*, require_browser_cookie=False):
    path = DATA_ROOT/'identity.sqlite3'
    os.environ['MAINTIDOC_IDENTITY_DB'] = str(path)
    if _public_link(path, PROJECT_ROOT/'config/privacy-notice.md'):
        return
    if st.session_state.get('_browser_pending'):
        with IdentityStore(path) as identities:
            if finish_browser_action(identities):
                return
    session = restored_session(path)
    try:
        if not valid_token(session):
            raise IdentityError('Connexion requise.')
        with IdentityStore(path, read_only=True) as identities:
            user = identities.user(session)
    except IdentityError:
        if st.session_state.get('auth_session') or st.session_state.get('auth_subject'):
            _clear_expired_session()
        _login_page(path, require_browser_cookie=require_browser_cookie)
        return

    if st.session_state.get('auth_subject', user['id']) != user['id']:
        _clear_expired_session()
    st.session_state['auth_session'] = session
    st.session_state['auth_subject'] = user['id']
    st.sidebar.caption(f"{user['name']} · {ROLE_LABELS[user['role']]}")
    ticket_page = {'user':'Mes tickets', 'technician':'Tickets affectés', 'supervisor':'Suivi des tickets'}
    choices = (['Administration','Consultation des tickets','Mon compte','Confidentialité','Paramètres']
               if user['role']=='admin' else [ticket_page[user['role']],'Assistant documentaire','Mon compte','Confidentialité'])
    page = st.sidebar.radio('Navigation',choices)
    try:
        with IdentityStore(path) as identities:
            identities.user(session)
            if st.sidebar.button('Se déconnecter'):
                begin_logout(path,identities,session)
                st.rerun()
            if page=='Mon compte':
                _account(identities,session)
            elif page=='Confidentialité':
                _privacy(identities,session)
            elif page=='Paramètres':
                _settings(identities,session,PROJECT_ROOT/'config/privacy-notice.md')
            elif page=='Administration':
                _administration(identities,session,PROJECT_ROOT/'config/privacy-notice.md')
            elif page=='Consultation des tickets':
                _admin_tickets(identities,session)
            elif page in ticket_page.values():
                _tickets(identities,session,identities.user(session)['role'])
            else:
                from .auth_boundary import principal_context
                from .ui import main as documentary_ui
                with principal_context(identities.principal(session)):
                    documentary_ui()
    except ValueError as exc:
        st.error(str(exc))
