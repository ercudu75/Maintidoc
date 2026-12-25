"""Phase 5 acceptance: role boundaries, real MCP, UI, privacy and retention."""
import json
import time
from uuid import uuid4

import pytest
from streamlit.testing.v1 import AppTest

from maintidoc.identity import IdentityStore, IdentityError, NOTICE_VERSION
from maintidoc.auth_boundary import authenticated_user, principal_context
from maintidoc.maintenance_store import MaintenanceStore, MaintenanceError
from maintidoc.maintenance_contracts import TicketDraft, TicketReview, TicketIssue
from maintidoc.governance import Governance
from maintidoc.retention import purge_maintenance, RetentionPolicy
from maintidoc.workflow import ControlledWorkflow
from maintidoc.contracts import QuestionRequest
from test_workflow import FixtureBackend
from test_maintenance import mcp

PASSWORD = 'Phase cinq comptes fictifs 2026!'
EQUIPMENT = 'SAN-LAB-2000'


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    path = tmp_path/'identity.sqlite3'
    with IdentityStore(path) as identities:
        identities.bootstrap('admin@example.com','Admin',PASSWORD)
        sessions = {'admin':identities.login('admin@example.com',PASSWORD)}
        for name,role,groups in [('alice','user',['san-demo']),('bob','user',['san-other']),
                                 ('tech','technician',['san-demo']),('supervisor','supervisor',['san-demo'])]:
            token = identities.invite(sessions['admin'],name+'@example.com',name,role,groups)
            identities.activate(token,PASSWORD,NOTICE_VERSION)
            sessions[name] = identities.login(name+'@example.com',PASSWORD)
        principals = {name:identities.principal(token) for name,token in sessions.items()}
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB',str(path))
    return path,sessions,principals


def create_ticket(path, principal, code='AL-07', *, equipment=EQUIPMENT):
    draft = TicketDraft(draft_id=str(uuid4()),request_id=str(uuid4()),revision=1,equipment_id=equipment,
                        created_by=principal.subject,title='Signal '+code,description='Le panneau affiche '+code,
                        citations=[],records=[],uncertainties=[],issue=TicketIssue(kind='alarm',value=code.lower()))
    with MaintenanceStore(path) as store:
        store.save_draft(principal,draft,'scope',time.time()+600)
        store.review(principal,draft.draft_id,TicketReview(decision='approve',revision=1,digest=draft.digest()),'scope')
        args = store.creation_arguments(principal,draft.draft_id)
        receipt = store.create_ticket(principal,draft,args['approval_ref'],args['idempotency_key'],deadline=time.monotonic()+10)
    return receipt.record_id


def test_role_assignment_user_visible_messages_and_closure(accounts,tmp_path):
    identity,sessions,p = accounts
    path = tmp_path/'maintenance.sqlite3'
    ticket = create_ticket(path,p['alice'])
    with MaintenanceStore(path) as store:
        with pytest.raises(MaintenanceError):
            store.ticket_detail(p['admin'],EQUIPMENT,ticket)
        with pytest.raises(MaintenanceError):
            store.ticket_detail(p['tech'],EQUIPMENT,ticket)
        for actor in ('alice','tech','admin'):
            with pytest.raises(MaintenanceError,match='maintenance_access_denied'):
                store.assign_ticket(p[actor],EQUIPMENT,ticket,p['tech'].subject)
        store.db.execute('UPDATE ticket_security SET restricted=1 WHERE ticket_id=?', (ticket,))
        with pytest.raises(MaintenanceError,match='maintenance_access_denied'):
            store.assign_ticket(p['supervisor'],EQUIPMENT,ticket,p['tech'].subject)
        store.db.execute('UPDATE ticket_security SET restricted=0 WHERE ticket_id=?', (ticket,))
        store.assign_ticket(p['supervisor'],EQUIPMENT,ticket,p['tech'].subject)
        store.add_message(p['tech'],EQUIPMENT,ticket,'Réponse destinée au demandeur')
        store.add_message(p['tech'],EQUIPMENT,ticket,'Note interne technique',internal=True)
        detail = store.ticket_detail(p['alice'],EQUIPMENT,ticket)
        assert len(detail['messages'])==1 and 'interne' not in json.dumps(detail)
        assert detail['actors']['requester_user_id']==p['alice'].subject
        assert detail['actors']['approved_by_user_id']==p['alice'].subject
        assert detail['actors']['executed_by']=='maintidoc'
        assert detail['actors']['execution_channel']=='mcp-stdio'
        with pytest.raises(MaintenanceError):
            store.approve_ticket_closure(p['alice'],'req',EQUIPMENT,ticket,'Terminé')
        approval = store.approve_ticket_closure(p['tech'],'req',EQUIPMENT,ticket,'Contrôles terminés')
        store.close_ticket(p['tech'],'req',ticket,approval,deadline=time.monotonic()+5)
        assert store.ticket_detail(p['alice'],EQUIPMENT,ticket)['ticket']['status']=='closed'
        with pytest.raises(MaintenanceError,match='tickets ouverts'):
            store.assign_ticket(p['supervisor'],EQUIPMENT,ticket,p['tech'].subject)
        with pytest.raises(MaintenanceError):
            store.ticket_detail(p['bob'],EQUIPMENT,ticket)


@pytest.mark.parametrize('role',['tech','supervisor','admin'])
def test_only_requester_can_prepare_review_or_create_tickets(accounts,tmp_path,role):
    from test_maintenance import seed_draft, decide

    _, _, principals = accounts
    path = tmp_path/'maintenance.sqlite3'
    draft = seed_draft(path,principals['alice'])
    principal = principals[role]
    with MaintenanceStore(path) as store:
        own_draft = draft.model_copy(update={'created_by':principal.subject})
        operations = [
            lambda: store.save_draft(principal,own_draft,'scope',time.time()+600),
            lambda: store.review(principal,draft.draft_id,decide(draft,'approve'),'scope'),
            lambda: store.creation_arguments(principal,draft.draft_id),
            lambda: store.create_ticket(principal,own_draft,'invalid','invalid',deadline=time.monotonic()+5),
        ]
        before = list(store.db.iterdump())
        for operation in operations:
            with pytest.raises(MaintenanceError,match='ticket_creation_forbidden'):
                operation()
        assert list(store.db.iterdump()) == before


@pytest.mark.parametrize('role',['tech','supervisor'])
def test_staff_workflow_blocks_ticket_creation_before_document_or_model_calls(accounts,tmp_path,role):
    from test_maintenance import manager

    _, _, principals = accounts
    with manager(tmp_path) as flow:
        result = flow.start(QuestionRequest(
            question='Prépare un ticket pour le code AL-03 sur le disque B77.',
            equipment=EQUIPMENT),principals[role])
        assert result['error'] == 'ticket_creation_forbidden'
        assert not result.get('ticket_draft')
        assert result['calls'] == 0 and result['mcp_calls'] == 0
        result = flow.start(QuestionRequest(question='Que signifie AL-03 ?',equipment=EQUIPMENT),
                            principals[role])
        assert result.get('error') != 'ticket_creation_forbidden'


@pytest.mark.parametrize('role',['tech','supervisor'])
def test_direct_mcp_ticket_creation_is_denied_for_staff(accounts,tmp_path,role):
    from test_maintenance import seed_draft

    _, _, principals = accounts
    path = tmp_path/'maintenance.sqlite3'
    draft = seed_draft(path,principals['alice'])
    principal = principals[role]
    draft = draft.model_copy(update={'created_by':principal.subject})
    with pytest.raises(MaintenanceError,match='ticket_creation_forbidden'):
        mcp(path,principal,draft.request_id,'create_ticket',draft=draft.model_dump(),
            approval_ref=str(uuid4()),idempotency_key=str(uuid4()))
    with MaintenanceStore(path) as store:
        assert store.db.execute('SELECT count(*) FROM records WHERE operation_key IS NOT NULL').fetchone()[0] == 0


def test_real_mcp_ownership_revocation_and_cross_user_triage(accounts,tmp_path):
    identity,sessions,p = accounts
    with IdentityStore(identity) as ids:
        token = ids.invite(sessions['admin'],'carol@example.com','Carol')
        ids.activate(token,PASSWORD,NOTICE_VERSION)
        carol = ids.principal(ids.login('carol@example.com',PASSWORD))
    path = tmp_path/'maintenance.sqlite3'
    ticket = create_ticket(path,p['alice'])
    visible = mcp(path,p['alice'],'alice-read','get_open_tickets',equipment_id=EQUIPMENT)
    assert [r['record_id'] for r in visible['records']]==[ticket]
    assert not mcp(path,carol,'carol-read','get_open_tickets',equipment_id=EQUIPMENT)['records']
    with MaintenanceStore(path) as store:
        with pytest.raises(MaintenanceError,match='existing_ticket_restricted'):
            store.triage_tickets(carol,EQUIPMENT,TicketIssue(kind='alarm',value='al-07'),'triage')
    with IdentityStore(identity) as ids:
        ids.disable(sessions['admin'],p['alice'].subject)
    with pytest.raises(MaintenanceError):
        mcp(path,p['alice'],'revoked','get_open_tickets',equipment_id=EQUIPMENT)


def test_legacy_migration_preserves_historical_payload(accounts,tmp_path):
    _,_,p = accounts
    with MaintenanceStore(tmp_path/'maintenance.sqlite3') as store:
        before = dict(store.db.execute("SELECT * FROM records WHERE record_id='TKT-DEMO-001'").fetchone())
        with pytest.raises(MaintenanceError):
            store.ticket_detail(p['alice'],EQUIPMENT,'TKT-DEMO-001')
        store.migrate_owner(p['admin'],EQUIPMENT,'TKT-DEMO-001',p['alice'].subject,'Demandeur confirmé dans la démonstration isolée')
        assert dict(store.db.execute("SELECT * FROM records WHERE record_id='TKT-DEMO-001'").fetchone())==before
        assert store.ticket_detail(p['alice'],EQUIPMENT,'TKT-DEMO-001')['actors']['requester_user_id']==p['alice'].subject
        assert store.db.execute("SELECT count(*) FROM audit_events WHERE event='legacy_owner_assigned'").fetchone()[0]==1


def test_administrative_ticket_read_respects_role_equipment_and_restriction(accounts,tmp_path):
    _, _, p = accounts
    path = tmp_path/'maintenance.sqlite3'
    restricted = create_ticket(path, p['alice'])
    with MaintenanceStore(path) as store:
        store.db.execute('UPDATE ticket_security SET restricted=1 WHERE ticket_id=?', (restricted,))
        assert store.administration_equipment(p['admin']) == [EQUIPMENT]
        for actor, equipment in ((p['alice'], EQUIPMENT), (p['admin'], 'SAN-LAB-2099')):
            with pytest.raises(MaintenanceError,match='maintenance_access_denied'):
                store.administration_tickets(actor, equipment, closed=False)
        records = store.administration_tickets(p['admin'], EQUIPMENT, closed=False).records
        assert [ticket.record_id for ticket in records] == ['TKT-DEMO-001']
        with pytest.raises(MaintenanceError,match='maintenance_access_denied'):
            store.approve_ticket_closure(p['admin'], 'read-only', EQUIPMENT, 'TKT-DEMO-001', 'Test')


def test_legacy_assignment_checks_scope_role_and_status_without_rewriting_history(accounts,tmp_path):
    path, sessions, p = accounts
    store_path = tmp_path/'maintenance.sqlite3'
    current = create_ticket(store_path,p['alice'])
    with IdentityStore(path) as ids:
        token = ids.invite(sessions['admin'],'other-tech@example.com','Other tech','technician',['san-other'])
        other = ids.activate(token,PASSWORD,NOTICE_VERSION)
        token = ids.invite(sessions['admin'],'inactive-tech@example.com','Inactive tech','technician')
        inactive = ids.activate(token,PASSWORD,NOTICE_VERSION)
        ids.disable(sessions['admin'],inactive)
    with MaintenanceStore(store_path) as store:
        ticket = 'TKT-DEMO-001'
        store.db.execute("""
            INSERT INTO records(record_id,equipment_id,kind,timestamp,title,description,status)
            SELECT 'TKT-CLOSED',equipment_id,kind,timestamp,title,description,'closed'
            FROM records WHERE record_id=?
        """, (ticket,))
        before = dict(store.db.execute('SELECT * FROM records WHERE record_id=?', (ticket,)).fetchone())
        assert [row['record_id'] for row in store.list_unassigned_legacy_tickets(p['admin'])] == [ticket]
        assert store.list_unassigned_legacy_tickets(p['admin'])[0]['status'] == 'open'
        with pytest.raises(MaintenanceError,match='doit être ouvert'):
            store.assign_legacy_ticket(p['admin'],'TKT-CLOSED',p['tech'].subject,'Revue')
        with pytest.raises(MaintenanceError):
            store.list_unassigned_legacy_tickets(p['alice'])
        with pytest.raises(MaintenanceError):
            store.assign_legacy_ticket(p['supervisor'],ticket,p['tech'].subject,'Revue')
        for forbidden in (p['alice'].subject,p['supervisor'].subject,other,inactive):
            with pytest.raises(MaintenanceError):
                store.assign_legacy_ticket(p['admin'],ticket,forbidden,'Revue')
        with pytest.raises(MaintenanceError):
            store.assign_legacy_ticket(p['admin'],current,p['tech'].subject,'Revue')
        store.assign_legacy_ticket(p['admin'],ticket,p['tech'].subject,'Revue de l’historique')
        assert dict(store.db.execute('SELECT * FROM records WHERE record_id=?', (ticket,)).fetchone()) == before
        assert store.ticket_detail(p['tech'],EQUIPMENT,ticket)['ticket']['status'] == 'open'
        with pytest.raises(MaintenanceError):
            store.ticket_detail(p['alice'],EQUIPMENT,ticket)
        assert not store.list_unassigned_legacy_tickets(p['admin'])
        with pytest.raises(MaintenanceError):
            store.assign_legacy_ticket(p['admin'],ticket,p['tech'].subject,'Double clic')
        event = store.db.execute("SELECT subject,outcome FROM audit_events WHERE event='legacy_technician_assigned'").fetchone()
        assert tuple(event) == (p['admin'].subject,'Revue de l’historique')


def test_scoped_sources_reject_forgery_and_revocation(accounts,tmp_path,monkeypatch):
    from maintidoc.storage import Store
    from test_storage import publish
    identity,sessions,p = accounts
    monkeypatch.delenv('MAINTIDOC_IDENTITY_DB')
    with Store(tmp_path/'library') as store:
        a = publish(store,tmp_path,doc='A',groups=['san-demo'])
        b = publish(store,tmp_path,doc='B',groups=['san-other'])
        monkeypatch.setenv('MAINTIDOC_IDENTITY_DB',str(identity))
        with pytest.raises(IdentityError):
            store.scope_token(['san-demo'])
        with principal_context(p['alice']):
            assert {r['document_id'] for r in store.authorized_builds(['san-demo'])}=={'A'}
            with pytest.raises(IdentityError):
                store.scope_token(['san-other'])
            with pytest.raises(ValueError):
                store.asset_path(b,'original.pdf')
            with pytest.raises(ValueError):
                store.asset_path(a,'../original.pdf')
            with IdentityStore(identity) as ids:
                ids.change_access(sessions['admin'],p['alice'].subject,'user',['san-other'])
            with pytest.raises(IdentityError):
                store.asset_path(a,'original.pdf')


def test_password_reset_cancellation_and_session_expiry(accounts):
    path,s,p = accounts
    with IdentityStore(path) as ids:
        token = ids.invite(s['admin'],'other@example.com','Other')
        ids.cancel_invitation(s['admin'],'other@example.com')
        with pytest.raises(IdentityError):
            ids.activate(token,PASSWORD,NOTICE_VERSION)
        reset = ids.request_reset('alice@example.com')
        ids.reset_password(reset,'Le nouveau mot de passe 2026!')
        with pytest.raises(IdentityError):
            ids.user(s['alice'])
        with pytest.raises(IdentityError):
            ids.reset_password(reset,PASSWORD)
        assert ids.login('alice@example.com','Le nouveau mot de passe 2026!')
        assert ids.request_reset('absent@example.com') is None
    with IdentityStore(path,clock=lambda:time.time()+3601) as ids:
        with pytest.raises(IdentityError):
            ids.user(s['bob'])


def test_workflow_session_token_is_not_persisted_and_is_owned(accounts,tmp_path):
    path,s,p = accounts
    directory = tmp_path/'workflow'
    with ControlledWorkflow(tmp_path/'library',directory,backend=FixtureBackend()) as flow:
        result = flow.start(QuestionRequest(question='Que signifie AL-01 ?',equipment=EQUIPMENT),p['alice'])
        with pytest.raises(Exception):
            flow.view(result['run_id'],p['bob'])
        for row in flow.db.execute('SELECT session_id FROM workflow_runs'):
            assert row[0].startswith('sha256:')
    for file in directory.glob('*.sqlite3*'):
        assert s['alice'].encode() not in file.read_bytes()


def test_privacy_cases_exports_rectification_and_restriction(accounts,tmp_path):
    path,s,p = accounts
    ticket = create_ticket(tmp_path/'maintenance.sqlite3',p['alice'])
    with IdentityStore(path) as ids, MaintenanceStore(tmp_path/'maintenance.sqlite3') as maintenance:
        privacy = Governance(ids)
        case = privacy.request(s['alice'],'restriction')
        assert not privacy.cases(s['bob'])
        privacy.rectify_name(s['alice'],'Alice corrigée')
        output = privacy.export(s['alice'],maintenance)
        assert output['account']['name']=='Alice corrigée'
        assert output['tickets'][0]['record_id']==ticket
        assert 'password_hash' not in json.dumps(output) and 'session_id' not in json.dumps(output)
        assert not privacy.export(s['bob'],maintenance)['tickets']
        with pytest.raises(IdentityError):
            privacy.respond(s['bob'],case,'Traitement refusé')
        privacy.respond(s['admin'],case,'Limiter le traitement pendant la revue.',restrict=True)
        assert privacy.cases(s['admin'])[0]['status']=='assessed'
    with pytest.raises(IdentityError):
        authenticated_user(p['alice'])
    with IdentityStore(path) as ids:
        new = ids.principal(ids.login('alice@example.com',PASSWORD))
    with pytest.raises(IdentityError,match='suspendu'):
        authenticated_user(new)


def test_incident_revokes_and_tracks_72_hours(accounts):
    path,s,p = accounts
    with IdentityStore(path) as ids:
        privacy = Governance(ids)
        incident = privacy.incident(s['admin'],risk='Démonstration de session compromise',decision='Pas de données réelles; exercice',compromised_user=p['alice'].subject,high_risk=True)
        row = ids.db.execute('SELECT * FROM security_incidents WHERE id=?',(incident,)).fetchone()
        assert row['decision_due']-row['aware_at']==72*3600 and row['high_risk']==1
        with pytest.raises(IdentityError):
            ids.user(s['alice'])


def test_work_limits_are_per_account_and_released(accounts):
    path,s,p = accounts
    with IdentityStore(path) as ids:
        ids.acquire_work(s['alice'],'run1')
        with pytest.raises(IdentityError,match='déjà'):
            ids.acquire_work(s['alice'],'run2')
        ids.release_work(p['alice'].subject,'run1')
        ids.acquire_work(s['alice'],'run2')
        ids.release_work(p['alice'].subject,'run2')
        for _ in range(18):
            ids.acquire_work(s['alice'],'x')
            ids.release_work(p['alice'].subject,'x')
        with pytest.raises(IdentityError,match='horaire'):
            ids.acquire_work(s['alice'],'last')


def test_authenticated_cloud_requires_documented_provider_release(accounts, tmp_path, monkeypatch):
    from maintidoc import provider_policy
    from maintidoc.cloud_ocr import OCRSpaceFallback
    monkeypatch.setattr(provider_policy,'PROJECT_ROOT',tmp_path)
    assert not provider_policy.provider_allowed('Groq')
    assert not provider_policy.provider_allowed('Gemini')
    assert OCRSpaceFallback(lambda:None)(b'no outbound bytes')==''
    (tmp_path/'config').mkdir()
    (tmp_path/'config/provider-approvals.json').write_text(json.dumps({'Groq':{'approved':True}}))
    assert not provider_policy.provider_allowed('Groq')


def test_retention_dryrun_hold_and_repeat(accounts,tmp_path):
    _,_,p = accounts
    path = tmp_path/'maintenance.sqlite3'
    ticket = create_ticket(path,p['alice'])
    with MaintenanceStore(path) as store:
        approval = store.approve_ticket_closure(p['supervisor'],'close',EQUIPMENT,ticket,'Résolu')
        store.close_ticket(p['supervisor'],'close',ticket,approval,deadline=time.monotonic()+5)
        store.db.execute("UPDATE ticket_closure_approvals SET closed_at='2025-01-01T00:00:00+00:00' WHERE record_id=?",(ticket,))
    assert purge_maintenance(path)['expired_closed_tickets']==1
    with MaintenanceStore(path) as store:
        assert store.db.execute('SELECT 1 FROM records WHERE record_id=?',(ticket,)).fetchone()
        store.db.execute('INSERT INTO retention_holds VALUES(?,?,?)',(ticket,'Exercice de conservation',time.time()+1000))
    assert purge_maintenance(path,apply=True)['expired_closed_tickets']==0
    with MaintenanceStore(path) as store:
        store.db.execute('DELETE FROM retention_holds')
    assert purge_maintenance(path,apply=True,active_workflows=True)['expired_closed_tickets']==0
    assert purge_maintenance(path,apply=True)['expired_closed_tickets']==1
    assert purge_maintenance(path,apply=True)['expired_closed_tickets']==0


def test_streamlit_login_own_tickets_logout_and_missing_notice(accounts,tmp_path,monkeypatch):
    from maintidoc import access_ui
    path,s,p = accounts
    monkeypatch.setattr(access_ui,'DATA_ROOT',tmp_path)
    monkeypatch.setattr(access_ui,'PROJECT_ROOT',tmp_path)
    monkeypatch.setenv('MAINTIDOC_MAINTENANCE_DB',str(tmp_path/'maintenance.sqlite3'))
    ticket = create_ticket(tmp_path/'maintenance.sqlite3',p['alice'])
    app = AppTest.from_string('from maintidoc.access_ui import main\nmain()',default_timeout=20).run()
    assert not app.exception and app.title[0].value=='Connexion à MaintiDoc'
    app.text_input[0].set_value('alice@example.com')
    app.text_input[1].set_value(PASSWORD)
    app.button[0].click().run()
    assert not app.exception and app.title[0].value=='Mes tickets'
    assert ticket in [x.value for x in app.text]
    app.sidebar.button[0].click().run()
    assert not app.exception and app.title[0].value=='Connexion à MaintiDoc'
    assert ticket not in [x.value for x in app.text]
    from secrets import token_urlsafe
    app.query_params['invite']=token_urlsafe(32)
    app.run()
    assert not app.exception and any('indisponible' in e.value for e in app.error)


def test_ordinary_ticket_page_lists_only_owned_tickets_across_equipment(accounts,tmp_path,monkeypatch):
    from maintidoc import access_ui

    path,s,p = accounts
    maintenance_path = tmp_path/'maintenance.sqlite3'
    monkeypatch.setattr(access_ui,'DATA_ROOT',tmp_path)
    monkeypatch.setattr(access_ui,'PROJECT_ROOT',tmp_path)
    monkeypatch.setenv('MAINTIDOC_MAINTENANCE_DB',str(maintenance_path))
    with IdentityStore(path) as identities:
        identities.change_access(s['admin'],p['alice'].subject,'user',['san-demo','san-other'])
        alice_session = identities.login('alice@example.com',PASSWORD)
        alice = identities.principal(alice_session)

    app = AppTest.from_string('from maintidoc.access_ui import main\nmain()',default_timeout=20)
    app.session_state['auth_session'] = alice_session
    app.run()
    assert not app.exception and not app.error
    assert [item.value for item in app.info] == ['Vous n’avez encore aucun ticket.']
    assert not app.selectbox and not app.number_input

    closed = create_ticket(maintenance_path,alice,'AL-03')
    opened = create_ticket(maintenance_path,alice,'AL-07',equipment='SAN-LAB-2099')
    other = create_ticket(maintenance_path,p['bob'],'AL-04',equipment='SAN-LAB-2099')
    supervisor = p['supervisor']
    with MaintenanceStore(maintenance_path) as store:
        store.add_message(supervisor,EQUIPMENT,closed,'Réponse visible par le demandeur.')
        store.add_message(supervisor,EQUIPMENT,closed,'Note interne de vérification.',internal=True)
        approval = store.approve_ticket_closure(supervisor,'own-tickets',EQUIPMENT,closed,'Contrôle terminé.')
        store.close_ticket(supervisor,'own-tickets',closed,approval,deadline=time.monotonic()+5)
    app.run()
    assert not app.exception and not app.error
    assert not app.selectbox and not app.number_input and not app.json
    rendered = [item.value for item in app.text]
    assert opened in rendered and closed in rendered
    assert other not in rendered and 'TKT-DEMO-001' not in rendered
    assert 'Réponse visible par le demandeur.' in rendered
    assert 'Note interne de vérification.' not in rendered
    assert 'Motif : Contrôle terminé.' in rendered
    assert not any('SAN-LAB-' in item.value for item in app.caption)
    assert not any(button.label.startswith('Tickets ') for button in app.button)


def test_authenticated_workflow_opens_after_exact_approval_without_internal_history(accounts,tmp_path):
    from test_maintenance import manager, decide
    _,_,p = accounts
    with manager(tmp_path) as flow:
        state = flow.start(QuestionRequest(question='Prépare un ticket pour le code AL-03 sur le disque B77.',equipment=EQUIPMENT),p['alice'])
        assert state['execution']=='waiting_for_approval', state.get('error')
        assert 'get_equipment_history' not in state['maintenance_records']
        draft = TicketDraft.model_validate(state['ticket_draft'])
        state = flow.review_ticket(state['run_id'],p['alice'],decide(draft,'approve'))
        assert state['ticket_outcome']['status']=='created'
    with MaintenanceStore(tmp_path/'maintenance.sqlite3') as store:
        rows = store.list_records(p['alice'],EQUIPMENT,'ticket',8,0,'req').records
        assert len(rows)==1
        dump = '\n'.join(store.db.iterdump())
        assert p['alice'].session_id not in dump
        detail = store.ticket_detail(p['alice'],EQUIPMENT,rows[0].record_id)
        assert detail['actors']['requester_user_id']==p['alice'].subject


def test_revocation_while_waiting_for_approval_blocks_write(accounts,tmp_path):
    from test_maintenance import manager, decide
    path,s,p = accounts
    with manager(tmp_path) as flow:
        state = flow.start(QuestionRequest(question='Prépare un ticket pour AL-03 sur B77.',equipment=EQUIPMENT),p['alice'])
        assert state['execution']=='waiting_for_approval'
        draft = TicketDraft.model_validate(state['ticket_draft'])
        with IdentityStore(path) as ids:
            ids.disable(s['admin'],p['alice'].subject)
        with pytest.raises(Exception):
            flow.review_ticket(state['run_id'],p['alice'],decide(draft,'approve'))
    with MaintenanceStore(tmp_path/'maintenance.sqlite3') as store:
        assert store.db.execute('SELECT count(*) FROM records WHERE operation_key IS NOT NULL').fetchone()[0]==0


def test_rights_target_and_emergency_provider_shutdown(accounts):
    path,s,p = accounts
    now = [time.time()]
    with IdentityStore(path,clock=lambda:now[0]) as ids:
        privacy = Governance(ids)
        privacy.request(s['alice'],'erasure')
        now[0] += 22*86400
        # The account logs back in; expired sessions confer no access.
        admin = ids.login('admin@example.com',PASSWORD)
        assert privacy.cases(admin)[0]['internal_target_overdue'] is True
        privacy.incident(admin,risk='Exercice de clé compromise',decision='Désactiver les routes puis remplacer les clés',disable_cloud=True)
        assert ids.db.execute('SELECT count(*) FROM provider_blocks').fetchone()[0]==4
        from maintidoc.provider_policy import provider_allowed
        assert not provider_allowed('Groq')


def test_streamlit_admin_portal_is_restricted_to_admin(accounts,tmp_path,monkeypatch):
    from maintidoc import access_ui
    _,s,p = accounts
    monkeypatch.setattr(access_ui,'DATA_ROOT',tmp_path)
    monkeypatch.setattr(access_ui,'PROJECT_ROOT',tmp_path)
    app = AppTest.from_string('from maintidoc.access_ui import main\nmain()',default_timeout=20)
    app.session_state['auth_session'] = s['admin']
    app.run()
    assert not app.exception and app.title[0].value=='Administration · Utilisateurs'
    assert any(button.label=='Inviter une personne' for button in app.button)
    app.session_state['auth_session'] = s['alice']
    app.run()
    assert not app.exception and app.title[0].value=='Mes tickets'
    assert not any(button.label=='Inviter une personne' for button in app.button)
