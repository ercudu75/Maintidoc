"""Account activation, session revocation and ownership boundaries."""
from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from maintidoc.identity import IdentityStore, IdentityError, NOTICE_VERSION
from maintidoc.maintenance_store import MaintenanceStore, MaintenanceError
from maintidoc.maintenance_contracts import TicketDraft, TicketReview
from maintidoc.auth_boundary import authenticated_user

PASSWORD = 'Mot de passe de test 2026!'


def setup_accounts(path):
    with IdentityStore(path) as store:
        store.bootstrap('admin@example.com', 'Admin', PASSWORD)
        admin = store.login('admin@example.com', PASSWORD)
        token = store.invite(admin, 'alice@example.com', 'Alice')
        store.activate(token, PASSWORD, NOTICE_VERSION)
        alice = store.login('alice@example.com', PASSWORD)
        token = store.invite(admin, 'bob@example.com', 'Bob')
        store.activate(token, PASSWORD, NOTICE_VERSION)
        bob = store.login('bob@example.com', PASSWORD)
    return admin, alice, bob


def test_activation_is_atomic_and_never_stores_raw_secrets(tmp_path):
    path = tmp_path / 'identity.sqlite3'
    with IdentityStore(path) as store:
        store.bootstrap('admin@example.com', 'Admin', PASSWORD)
        admin = store.login('admin@example.com', PASSWORD)
        token = store.invite(admin, 'alice@example.com', 'Alice')
        with pytest.raises(IdentityError):
            store.activate(token, PASSWORD, '')
    def activate():
        try:
            with IdentityStore(path) as store:
                return store.activate(token, PASSWORD, NOTICE_VERSION)
        except IdentityError:
            return None
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: activate(), range(2)))
    assert sum(bool(result) for result in results) == 1
    with IdentityStore(path) as store:
        dump = '\n'.join(store.db.iterdump())
        assert PASSWORD not in dump and token not in dump and admin not in dump
        assert '$argon2id$' in dump


def test_invitation_replacement_expiry_purge_and_login_throttle(tmp_path):
    now = [100000.]
    with IdentityStore(tmp_path / 'identity.sqlite3', clock=lambda: now[0]) as store:
        store.bootstrap('admin@example.com', 'Admin', PASSWORD)
        admin = store.login('admin@example.com', PASSWORD)
        old = store.invite(admin, 'alice@example.com', 'Alice')
        new = store.invite(admin, 'alice@example.com', 'Alice')
        with pytest.raises(IdentityError):
            store.activate(old, PASSWORD, NOTICE_VERSION)
        now[0] += 86401
        with pytest.raises(IdentityError):
            store.activate(new, PASSWORD, NOTICE_VERSION)
        now[0] += 172801
        store.purge()
        assert store.db.execute('SELECT count(*) FROM invitations').fetchone()[0] == 0
        for _ in range(5):
            with pytest.raises(IdentityError):
                store.login('admin@example.com', 'incorrect-password')
        with pytest.raises(IdentityError, match='Trop'):
            store.login('admin@example.com', PASSWORD)


def test_revoked_session_and_forged_principal_cannot_access_mcp(tmp_path, monkeypatch):
    path = tmp_path / 'identity.sqlite3'
    admin, alice, _ = setup_accounts(path)
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB', str(path))
    with IdentityStore(path) as store:
        principal = store.principal(alice)
        user_id = store.user(alice)['id']
    assert authenticated_user(principal)['id'] == user_id
    with pytest.raises(IdentityError):
        authenticated_user(principal.model_copy(update={'groups': ['san-other']}))
    with IdentityStore(path) as store:
        with pytest.raises(IdentityError):
            store.invite(alice, 'evil@example.com', 'Evil', 'admin')
        store.disable(admin, user_id)
    with MaintenanceStore(tmp_path / 'maintenance.sqlite3') as maintenance:
        with pytest.raises(MaintenanceError):
            maintenance.authorize(principal, 'SAN-LAB-2000')


def test_ticket_lists_hide_other_users_and_legacy_records(tmp_path, monkeypatch):
    identity_path = tmp_path / 'identity.sqlite3'
    _, alice, bob = setup_accounts(identity_path)
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB', str(identity_path))
    with IdentityStore(identity_path) as identities:
        alice_principal, bob_principal = identities.principal(alice), identities.principal(bob)
    with MaintenanceStore(tmp_path / 'maintenance.sqlite3') as maintenance:
        maintenance.db.execute("""INSERT INTO records VALUES(
            'TKT-ALICE','SAN-LAB-2000','ticket','2026-12-01','Signalement','Texte','open',NULL,?)""",
            (json.dumps({'created_by': alice_principal.subject}),))
        visible = maintenance.list_records(alice_principal, 'SAN-LAB-2000', 'ticket', 8, 0, 'req')
        assert [record.record_id for record in visible.records] == ['TKT-ALICE']
        assert not maintenance.list_records(bob_principal, 'SAN-LAB-2000', 'ticket', 8, 0, 'req').records
        with pytest.raises(MaintenanceError):
            maintenance.list_records(alice_principal, 'SAN-LAB-2000', 'incident', 8, 0, 'req')
        with pytest.raises(MaintenanceError):
            maintenance.approve_ticket_closure(alice_principal, 'req', 'SAN-LAB-2000', 'TKT-ALICE', 'Terminé')


def test_email_transport_keeps_secrets_out_of_template(tmp_path, monkeypatch):
    import httpx
    from maintidoc.invitations import send_invitation
    from maintidoc import invitations
    monkeypatch.setattr(invitations, 'PROJECT_ROOT', tmp_path)
    (tmp_path/'config').mkdir()
    (tmp_path/'config/privacy-notice.md').write_text('Notice de test')
    # This test exercises the transport. Policy and notice are covered separately.
    monkeypatch.setattr(invitations, 'notice_ready', lambda *_args, **_kwargs: True)
    monkeypatch.setattr('maintidoc.provider_policy.provider_allowed', lambda *_args, **_kwargs: True)
    for key, value in {'EMAILJS_SERVICE_ID':'service', 'EMAILJS_TEMPLATE_ID':'template',
                       'EMAILJS_PUBLIC_KEY':'public', 'EMAILJS_PRIVATE_KEY':'secret',
                       'MAINTIDOC_PUBLIC_BASE_URL':'https://maintidoc.example',
                       'MAINTIDOC_INVITATIONS_APPROVED':'yes'}.items():
        monkeypatch.setenv(key, value)
    def api(request):
        body = json.loads(request.content)
        assert body['accessToken'] == 'secret'
        assert 'secret' not in json.dumps(body['template_params'])
        assert body['template_params']['to_email'] == 'alice@example.com'
        return httpx.Response(200, text='OK')
    with httpx.Client(transport=httpx.MockTransport(api)) as client:
        send_invitation('alice@example.com', 'Alice', 'invitation-token', client=client)
    monkeypatch.setenv('MAINTIDOC_INVITATIONS_APPROVED', '')
    with pytest.raises(IdentityError):
        send_invitation('alice@example.com', 'Alice', 'token')
