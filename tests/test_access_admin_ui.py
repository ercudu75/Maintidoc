"""User-facing administration: role assignment, protected admins and real invite flow."""
from pathlib import Path
import json

import httpx
import pytest
from streamlit.testing.v1 import AppTest

from maintidoc.identity import IdentityStore, IdentityError, NOTICE_VERSION
from maintidoc.governance import Governance
from test_phase5_access import accounts, create_ticket, EQUIPMENT, PASSWORD


@pytest.fixture
def portal(accounts,tmp_path,monkeypatch):
    from maintidoc import access_ui, invitations, provider_policy
    for module in (access_ui,invitations,provider_policy):
        monkeypatch.setattr(module,'PROJECT_ROOT',tmp_path)
    monkeypatch.setattr(access_ui,'DATA_ROOT',tmp_path)
    monkeypatch.setenv('MAINTIDOC_MAINTENANCE_DB',str(tmp_path/'maintenance.sqlite3'))
    _,sessions,_ = accounts
    app = AppTest.from_string('from maintidoc.access_ui import main\nmain()',default_timeout=20)
    app.session_state['auth_session'] = sessions['admin']
    app.run()
    return app


def test_account_page_explains_active_role_without_privacy_request_form(portal):
    portal.sidebar.radio[0].set_value('Mon compte').run()
    assert not portal.exception
    assert portal.title[0].value=='Mon compte'
    assert any('Administrateur' in item.value for item in portal.markdown)
    assert any('actif' in item.value.lower() for item in portal.success)
    assert not any(item.label=='Droit à exercer' for item in portal.selectbox)
    assert not any(button.label=='Enregistrer ma demande' for button in portal.button)


def test_admin_cannot_select_itself_and_role_prefills_technician(portal,accounts):
    _,_,principals = accounts
    selection = portal.selectbox('managed_account')
    assert 'admin@example.com' not in selection.options
    assert not portal.multiselect
    with IdentityStore(Path(__import__('os').environ['MAINTIDOC_IDENTITY_DB'])) as identities:
        technician = next(user for user in identities.managed_users(accounts[1]['admin']) if user['role']=='technician')
    selection.set_value(technician).run()
    assert not portal.exception
    assert portal.selectbox('role_'+technician['id']).value=='technician'


def test_admin_selects_legacy_ticket_and_assigns_only_a_technician(portal,accounts,tmp_path):
    from maintidoc.maintenance_store import MaintenanceStore

    _, _, principals = accounts
    ticket = portal.selectbox('legacy_ticket')
    assert ticket.value == 'TKT-DEMO-001'
    assert ticket.options == ['TKT-DEMO-001 · Suivi du signal AL-02 · SAN-LAB-2000 · Ouvert']
    technician = portal.selectbox('legacy_technician_TKT-DEMO-001')
    assert technician.options == ['tech · tech@example.com']
    technician.set_value(principals['tech'].subject).run()
    next(field for field in portal.text_input if field.label == 'Motif de l’affectation').set_value('Suivi du signal')
    next(button for button in portal.button if button.label == 'Affecter ce ticket').click().run()
    assert not portal.exception and not portal.error
    assert any('affecté au technicien' in item.value for item in portal.success)
    assert any('Aucun ticket historique ouvert à affecter' in item.value for item in portal.info)
    with MaintenanceStore(tmp_path/'maintenance.sqlite3') as maintenance:
        detail = maintenance.ticket_detail(principals['tech'], 'SAN-LAB-2000', 'TKT-DEMO-001')
        assert detail['actors']['requester_user_id'] == 'local-demo'
        assert detail['actors']['assigned_technician_id'] == principals['tech'].subject


def test_admin_closed_legacy_ticket_does_not_appear_in_assignment(portal,tmp_path):
    from maintidoc.maintenance_store import MaintenanceStore

    with MaintenanceStore(tmp_path/'maintenance.sqlite3') as maintenance:
        maintenance.db.execute("UPDATE records SET status='closed' WHERE record_id='TKT-DEMO-001'")
    portal.run()
    assert not portal.exception
    assert not any(selection.key == 'legacy_ticket' for selection in portal.selectbox)
    assert any('Aucun ticket historique ouvert à affecter' in item.value for item in portal.info)


def test_supervisor_assigns_an_open_ticket_to_an_eligible_technician(portal,accounts,tmp_path):
    from maintidoc.maintenance_store import MaintenanceStore

    identity_path, sessions, principals = accounts
    path = tmp_path/'maintenance.sqlite3'
    ticket_id = create_ticket(path,principals['alice'])
    with IdentityStore(identity_path) as identities:
        invitation = identities.invite(sessions['admin'],'elsewhere@example.com','Autre technicien',
                                       'technician',['san-other'])
        identities.activate(invitation,PASSWORD,NOTICE_VERSION)
    portal.session_state['auth_session'] = sessions['supervisor']
    del portal.session_state['auth_subject']
    portal.run()
    assert not portal.exception and not portal.error
    assert next(box for box in portal.selectbox if box.label == 'Équipement').options == [EQUIPMENT]
    assignments = [box for box in portal.selectbox if box.label == 'Technicien à affecter']
    assert len(assignments) == 1
    assert assignments[0].options == ['tech · tech@example.com']
    assignments[0].set_value(principals['tech'].subject).run()
    portal.button('assign_button_'+ticket_id).click().run()
    assert not portal.exception and not portal.error
    assert any(ticket_id in item.value and 'affecté' in item.value for item in portal.success)
    with MaintenanceStore(path) as maintenance:
        detail = maintenance.ticket_detail(principals['tech'],EQUIPMENT,ticket_id)
        assert detail['actors']['assigned_technician_id'] == principals['tech'].subject
        assert detail['actors']['requester_user_id'] == principals['alice'].subject


def test_supervisor_sees_why_closed_tickets_cannot_be_assigned(portal,accounts,tmp_path):
    import time
    from maintidoc.maintenance_store import MaintenanceStore

    _, sessions, principals = accounts
    path = tmp_path/'maintenance.sqlite3'
    ticket_id = create_ticket(path,principals['alice'])
    with MaintenanceStore(path) as maintenance:
        supervisor = principals['supervisor']
        approval = maintenance.approve_ticket_closure(supervisor,'close',EQUIPMENT,ticket_id,'Résolu')
        maintenance.close_ticket(supervisor,'close',ticket_id,approval,deadline=time.monotonic()+5)
        maintenance.db.execute("UPDATE records SET status='closed' WHERE record_id='TKT-DEMO-001'")
    portal.session_state['auth_session'] = sessions['supervisor']
    del portal.session_state['auth_subject']
    portal.run()
    assert not portal.exception and not portal.error
    assert any('Aucun ticket ouvert à affecter' in item.value for item in portal.info)
    assert not any(button.label == 'Affecter' for button in portal.button)


@pytest.mark.parametrize('role,page',[('alice','Mes tickets'),('tech','Tickets affectés'),
                                      ('supervisor','Suivi des tickets')])
def test_ticket_navigation_matches_the_account_role(portal,accounts,role,page):
    portal.session_state['auth_session'] = accounts[1][role]
    del portal.session_state['auth_subject']
    portal.run()
    assert not portal.exception and not portal.error
    assert portal.title[0].value == page
    assert portal.sidebar.radio[0].options == [page,'Assistant documentaire','Mon compte','Confidentialité']


def test_admin_consults_real_closure_and_filters_open_tickets(portal,accounts,tmp_path):
    import time
    from maintidoc.maintenance_store import MaintenanceStore

    _, _, principals = accounts
    path = tmp_path/'maintenance.sqlite3'
    ticket_id = create_ticket(path, principals['alice'])
    supervisor = principals['supervisor']
    reason = 'Contrôle du disque terminé.'
    with MaintenanceStore(path) as maintenance:
        approval = maintenance.approve_ticket_closure(supervisor, 'admin-read', EQUIPMENT, ticket_id, reason)
        maintenance.close_ticket(supervisor, 'admin-read', ticket_id, approval, deadline=time.monotonic()+5)
        maintenance.db.execute("UPDATE records SET status='closed' WHERE record_id='TKT-DEMO-001'")

    portal.sidebar.radio[0].set_value('Consultation des tickets').run()
    assert not portal.exception and not portal.error
    assert portal.selectbox[0].options == [EQUIPMENT]
    assert any(item.value == 'Clôturé par : supervisor' for item in portal.text)
    assert any(item.value == f'Motif de clôture : {reason}' for item in portal.text)
    assert any(item.value == 'Auteur et motif de clôture non renseignés.' for item in portal.info)
    assert not any('Affecter' in button.label or 'Clôturer' in button.label for button in portal.button)
    next(radio for radio in portal.radio if radio.label == 'État des tickets').set_value('Ouverts').run()
    assert not any('Motif de clôture' in item.value for item in portal.text)


def test_only_admin_account_has_no_disable_control(tmp_path,monkeypatch):
    from maintidoc import access_ui, invitations, provider_policy
    for module in (access_ui,invitations,provider_policy):
        monkeypatch.setattr(module,'PROJECT_ROOT',tmp_path)
    monkeypatch.setattr(access_ui,'DATA_ROOT',tmp_path)
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB',str(tmp_path/'identity.sqlite3'))
    with IdentityStore(tmp_path/'identity.sqlite3') as identities:
        identities.bootstrap('admin@example.com','Admin',PASSWORD)
        session = identities.login('admin@example.com',PASSWORD)
    app = AppTest.from_string('from maintidoc.access_ui import main\nmain()',default_timeout=20)
    app.session_state['auth_session']=session
    app.run()
    assert not app.exception
    assert not any('Désactiver' in button.label for button in app.button)
    assert not any(box.label=='Compte à gérer' for box in app.selectbox)


def test_admin_protection_and_role_change_preserve_equipment_groups(accounts):
    path,sessions,principals=accounts
    with IdentityStore(path) as identities:
        with pytest.raises(IdentityError):
            identities.disable(sessions['admin'],principals['admin'].subject)
        other=identities.invite(sessions['admin'],'other-admin@example.com','Autre admin','admin')
        other_id=identities.activate(other,PASSWORD,NOTICE_VERSION)
        with pytest.raises(IdentityError):
            identities.disable(sessions['admin'],other_id)
        with pytest.raises(IdentityError):
            identities.change_access(sessions['admin'],other_id,'user')
        identities.change_access(sessions['admin'],principals['bob'].subject,'technician')
        new=identities.principal(identities.login('bob@example.com',PASSWORD))
        assert new.groups==['san-other']
        identities.disable(sessions['admin'],new.subject)
        identities.enable(sessions['admin'],new.subject)
        assert identities.login('bob@example.com',PASSWORD)


def demo_settings(tmp_path,principal):
    config=tmp_path/'config'
    config.mkdir(exist_ok=True)
    (config/'privacy-notice.md').write_text('Notice fictive de démonstration, responsable et contact de test.')
    (config/'invitation-settings.json').write_text(json.dumps({
        'mode':'personal-demo','enabled':True,'base_url':'http://127.0.0.1:8501',
        'controller_name':'Admin fictif','contact_email':'admin@example.com',
        'approved_by_user_id':principal.subject,'notice_version':NOTICE_VERSION}))


def mail_keys(monkeypatch):
    for key in ('EMAILJS_SERVICE_ID','EMAILJS_TEMPLATE_ID','EMAILJS_PUBLIC_KEY','EMAILJS_PRIVATE_KEY'):
        monkeypatch.setenv(key,'test-'+key.lower())
    monkeypatch.delenv('MAINTIDOC_INVITATIONS_APPROVED',raising=False)
    monkeypatch.delenv('MAINTIDOC_PUBLIC_BASE_URL',raising=False)


def test_ready_demo_invitation_uses_correct_recipient_and_activates_chosen_role(portal,accounts,tmp_path,monkeypatch):
    from maintidoc import invitations
    path,sessions,principals=accounts
    demo_settings(tmp_path,principals['admin'])
    mail_keys(monkeypatch)
    captured=[]
    def transport(request):
        body=json.loads(request.content)
        captured.append(body)
        return httpx.Response(200,text='OK')
    sender=invitations.send_invitation
    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        monkeypatch.setattr(invitations,'send_invitation',lambda *args,**kwargs:sender(*args,**kwargs,client=client))
        portal.run()
        assert not portal.button('FormSubmitter:invite-Inviter une personne').disabled
        portal.text_input('invite_email').set_value('new@example.com')
        portal.text_input('invite_name').set_value('Nouveau technicien')
        portal.selectbox('invite_role').set_value('technician')
        portal.button('FormSubmitter:invite-Inviter une personne').click().run()
    assert not portal.exception and len(captured)==1
    assert captured[0]['template_params']['to_email']=='new@example.com'
    from urllib.parse import urlparse,parse_qs
    token=parse_qs(urlparse(captured[0]['template_params']['activation_url']).query)['invite'][0]
    with IdentityStore(path) as identities:
        identities.activate(token,PASSWORD,NOTICE_VERSION)
        session=identities.login('new@example.com',PASSWORD)
        assert identities.user(session)['role']=='technician'


def test_blocked_invitation_creates_no_token_and_failed_mail_revokes_link(portal,accounts,tmp_path,monkeypatch):
    from maintidoc import invitations
    path,sessions,principals=accounts
    with IdentityStore(path) as identities:
        before=identities.db.execute('SELECT count(*) FROM invitations').fetchone()[0]
        with pytest.raises(IdentityError):
            invitations.invite_and_send(identities,sessions['admin'],'new@example.com','Nouvelle personne')
        assert identities.db.execute('SELECT count(*) FROM invitations').fetchone()[0]==before
    demo_settings(tmp_path,principals['admin'])
    mail_keys(monkeypatch)
    tokens=[]
    def broken(email,name,token):
        tokens.append(token)
        raise IdentityError('Envoi incertain')
    monkeypatch.setattr(invitations,'send_invitation',broken)
    with IdentityStore(path) as identities:
        with pytest.raises(IdentityError):
            invitations.invite_and_send(identities,sessions['admin'],'new@example.com','Nouvelle personne')
        with pytest.raises(IdentityError):
            identities.activate(tokens[0],PASSWORD,NOTICE_VERSION)


def test_demo_mode_cannot_bypass_emergency_shutdown_or_shared_url(portal,accounts,tmp_path,monkeypatch):
    from maintidoc import invitations
    path,sessions,principals=accounts
    demo_settings(tmp_path,principals['admin'])
    mail_keys(monkeypatch)
    assert not invitations.invitation_blockers()
    monkeypatch.setenv('MAINTIDOC_PUBLIC_BASE_URL','https://shared.example.com')
    assert invitations.invitation_blockers()
    monkeypatch.delenv('MAINTIDOC_PUBLIC_BASE_URL')
    with IdentityStore(path) as identities:
        Governance(identities).incident(sessions['admin'],risk='Test',decision='Suspension fictive',disable_cloud=True)
    assert invitations.invitation_blockers()


def test_privacy_requests_are_separate_readable_and_not_account_approvals(portal,accounts):
    path,sessions,_=accounts
    with IdentityStore(path) as identities:
        privacy=Governance(identities)
        case=privacy.request(sessions['admin'],'erasure')
        assert privacy.request(sessions['admin'],'erasure')==case
        assert identities.user(sessions['admin'])['role']=='admin'
        with pytest.raises(IdentityError,match='réponse'):
            privacy.respond(sessions['admin'],case,'')
        with pytest.raises(IdentityError):
            privacy.respond(sessions['admin'],case,'Démonstration',restrict=True)
    portal.sidebar.radio[0].set_value('Confidentialité').run()
    assert not portal.exception
    frame=portal.dataframe[0].value
    assert 'État de la demande' in frame.columns
    assert frame.iloc[0]['État de la demande']=='En attente d’examen'
    assert not any('pending' in str(value) for value in frame.values.flatten())
