"""Acceptance checks use synthetic accounts and isolated databases."""
from datetime import datetime, timezone
import json
from hashlib import sha256

import pytest

from maintidoc import provider_policy
from maintidoc.governance import Governance
from maintidoc.identity import IdentityError, IdentityStore
from test_phase5_access import accounts


def test_ma06_ma07_keeps_both_frameworks_and_original_receipt(accounts):
    path, sessions, _ = accounts
    received = datetime(2028, 1, 31, 22, 30, tzinfo=timezone.utc)
    with IdentityStore(path, clock=lambda: received.timestamp()) as identities:
        identities.db.execute('UPDATE sessions SET expires=?', (received.timestamp() + 3600,))
        governance = Governance(identities, frameworks=('ma', 'eu'))
        governance.request(sessions['alice'], 'access')
        governance.request(sessions['alice'], 'rectification')
        cases = {row['right_name']: row for row in governance.cases(sessions['alice'])}
        assert cases['access']['constraints']['ma']['rule'] == 'without_delay'
        assert cases['access']['target'] == received.timestamp()
        assert cases['access']['constraints']['eu']['due'].startswith('2028-02-29')
        assert cases['rectification']['constraints']['ma'] == {
            'rule': 'clear_days', 'days': 10, 'due': None,
        }
        assert not governance.cases(sessions['bob'])


def test_ma07_ma08_clear_days_requires_review_and_report_keeps_receipt(accounts):
    path, sessions, _ = accounts
    with IdentityStore(path) as identities:
        governance = Governance(identities, frameworks=('ma',))
        cid = governance.request(sessions['alice'], 'rectification')
        original = governance.cases(sessions['alice'])[0]
        due = datetime.fromtimestamp(original['received'] + 11 * 86400, timezone.utc)
        with pytest.raises(IdentityError):
            governance.record_due(sessions['bob'], cid, 'ma', due, 'Calcul vérifié')
        governance.record_due(sessions['admin'], cid, 'ma', due, 'Calendrier confirmé en revue fictive')
        governance.record_report(sessions['admin'], cid, 'Accusé motivé enregistré en exercice')
        reviewed = governance.cases(sessions['alice'])[0]
        assert reviewed['received'] == original['received']
        assert reviewed['constraints']['ma']['due'] == due.isoformat()
        assert reviewed['deadline'] == due.isoformat()


def test_ma09_ma12_legacy_assessment_is_not_completion(accounts):
    path, sessions, _ = accounts
    with IdentityStore(path) as identities:
        governance = Governance(identities, frameworks=('ma',))
        cid = governance.request(sessions['alice'], 'erasure')
        governance.respond(sessions['admin'], cid, 'Vérification des copies en cours.')
        assert governance.cases(sessions['alice'])[0]['status'] == 'assessed'
        for action in ('identity', 'workflow', 'maintenance', 'catalog', 'backups', 'providers'):
            result = 'pending' if action == 'providers' else 'not_applicable'
            governance.record_action(sessions['admin'], cid, action, result, 'Justificatif synthétique')
        with pytest.raises(IdentityError):
            governance.close_case(sessions['admin'], cid, 'completed', 'Compte rendu')
        governance.record_action(sessions['admin'], cid, 'providers', 'done', 'Confirmation fictive')
        governance.close_case(sessions['admin'], cid, 'completed', 'Toutes les actions sont documentées.')
        assert Governance(identities).cases(sessions['alice'])[0]['status'] == 'completed'


def test_ma02_never_treats_a_filing_as_authorization():
    from maintidoc.compliance import formalities_recorded
    item = {'state': 'filed', 'reference': 'SYNTHETIC-1', 'scope': 'test'}
    assert not formalities_recorded({'kind': 'authorization', **item})
    assert formalities_recorded({'kind': 'authorization', **item, 'state': 'authorized'})
    assert formalities_recorded({'kind': 'declaration', **item, 'state': 'receipt'})


def test_ma01_ma03_organizational_notice_requires_documented_qualification():
    from maintidoc.compliance import notice_ready
    from maintidoc.identity import NOTICE_VERSION
    text = 'Notice fictive complète'
    policy = dict(frameworks=['ma', 'eu'], controller='Fictif', reviewed_by='Opérateur fictif',
                  assessment_reference='Exercice territorial', contact='contact@example.com',
                  notice_review_reference='Exercice de revue', notice_version=NOTICE_VERSION,
                  notice_sha256=sha256(text.encode()).hexdigest(),
                  formalities=dict(kind='declaration', state='filed', reference='TEST', scope='Exercice'))
    assert notice_ready(text)
    assert not notice_ready(text, organizational=True, policy=policy)
    policy['formalities']['state'] = 'receipt'
    assert notice_ready(text, organizational=True, policy=policy)
    assert not notice_ready(text + ' modifiée', organizational=True, policy=policy)
    assert not notice_ready('', organizational=True, policy=policy)


def test_eu_extension_preserves_moroccan_article8(accounts):
    path, sessions, _ = accounts
    with IdentityStore(path) as identities:
        governance = Governance(identities, frameworks=('ma', 'eu'))
        case = governance.request(sessions['alice'], 'erasure')
        governance.qualify(sessions['admin'], case, 'Revue fictive de la portée', ma_article8=True)
        original = governance.cases(sessions['alice'])[0]['constraints']
        governance.extend_eu(sessions['admin'], case, 'Complexité et référence de notification fictive')
        current = governance.cases(sessions['alice'])[0]['constraints']
        assert current['ma']['rule'] == 'clear_days'
        assert current['ma'] == original['ma']
        assert current['eu']['original_due'] == original['eu']['due']
        assert current['eu']['due'] > original['eu']['due']
        with pytest.raises(IdentityError):
            governance.extend_eu(sessions['admin'], case, 'Seconde prolongation')


def test_ma04_ma05_provider_checks_stage_and_payload(accounts, tmp_path, monkeypatch):
    monkeypatch.setattr(provider_policy, 'PROJECT_ROOT', tmp_path)
    folder = tmp_path / 'config'
    folder.mkdir()
    decision = dict(approved=True, controller='fictif', purpose='assistance',
                    data_categories=['technical_text',provider_policy.REVIEWED_TECHNICAL_PHOTO], processing_location='test',
                    dpa_evidence='test', transfer_evidence={'ma': 'test', 'eu': 'test'}, retention='test',
                    approved_by='test', review_until='2099-01-01', service_account='Compte fictif')
    monkeypatch.setattr('maintidoc.compliance.PROJECT_ROOT', tmp_path)
    config = dict(frameworks=['ma', 'eu'], controller='fictif', assessment_reference='test',
                  reviewed_by='test', formalities={'kind': 'declaration', 'state': 'receipt',
                                                  'scope': 'test', 'reference': 'test'})
    (folder / 'privacy-deployment.json').write_text(json.dumps(config))
    (folder / 'provider-approvals.json').write_text(json.dumps({'Gemini': decision}))
    assert provider_policy.provider_allowed('Gemini', category='technical_text',
                                            text='Que signifie AL-02 ?')
    assert not provider_policy.provider_allowed('Gemini', category='photo')
    assert provider_policy.provider_allowed('Gemini', category=provider_policy.REVIEWED_TECHNICAL_PHOTO)
    assert not provider_policy.provider_allowed('Gemini', category='technical_text',
                                                text='alice@example.com voit AL-02.')
    assert not provider_policy.provider_allowed('Unknown', category='technical_text')
    decision['transfer_evidence'].pop('ma')
    (folder / 'provider-approvals.json').write_text(json.dumps({'Gemini': decision}))
    assert not provider_policy.provider_allowed('Gemini', category='technical_text')
    assert not provider_policy.provider_allowed('Gemini', category=provider_policy.REVIEWED_TECHNICAL_PHOTO)


def test_ma04_blocked_text_chain_reaches_local_without_http(accounts, monkeypatch):
    import httpx
    from maintidoc.answering import answer_request
    from maintidoc.cloud_text import CloudTextClient
    from maintidoc.workflow_worker import MeteredOllama
    from test_cloud_text import FixtureOllama, answer_fixture

    monkeypatch.setenv('GROQ_API_KEY', 'fictitious')
    monkeypatch.setenv('GEMINI_API_KEY', 'fictitious')
    request, engine, bundle, draft, review = answer_fixture()
    local = MeteredOllama(lambda _: None, 6, 1)
    local.client = FixtureOllama(request, draft, review)
    with CloudTextClient(local, lambda: None) as client:
        client.http.close()
        client.http = httpx.Client(transport=httpx.MockTransport(
            lambda req: pytest.fail(f'Transmission imprévue vers {req.url.host}')))
        result = answer_request(engine, request, bundle, client=client)
        assert result.answer.status == 'answered'
        assert [item['outcome'] for item in client.trace[:2]] == ['policy_blocked', 'policy_blocked']
        assert 'Ollama' == client.trace[-1]['provider']


def test_ma10_ma11_local_erasure_and_restore(accounts, tmp_path):
    from maintidoc.privacy_recovery import replay_recovery
    from maintidoc.workflow import ControlledWorkflow
    path, sessions, principals = accounts
    journal = tmp_path / 'separate' / 'recovery.sqlite3'
    restored = tmp_path / 'restored.sqlite3'
    run_id = 'a113dac7-cb30-479e-8a2e-15b4b2ae650e'
    with ControlledWorkflow(tmp_path, tmp_path/'workflow') as workflow:
        with workflow.db:
            workflow.db.execute('INSERT INTO workflow_runs(run_id,subject,session_id,expires) VALUES(?,?,?,?)',
                                (run_id, principals['alice'].subject, 'session-binding', 4070908800))
        (workflow.assets / f'{run_id}.png').write_bytes(b'synthetic image')
    with IdentityStore(path) as identities, IdentityStore(restored) as backup:
        identities.db.backup(backup.db)
        governance = Governance(identities)
        cid = governance.request(sessions['alice'], 'erasure')
        with pytest.raises(IdentityError):
            governance.erase_local(sessions['bob'], cid, journal, tmp_path)
        governance.erase_local(sessions['admin'], cid, journal, tmp_path)
        assert not (tmp_path/'workflow/photos' / f'{run_id}.png').exists()
        governance.erase_local(sessions['admin'], cid, journal, tmp_path)
        with pytest.raises(IdentityError):
            identities.user(sessions['alice'])
        assert identities.user(sessions['bob'])['email'] == 'bob@example.com'
        with pytest.raises(IdentityError):
            identities.enable(sessions['admin'], principals['alice'].subject)
        assert governance.cases(sessions['admin'])[0]['status'] == 'partial'
    for _ in range(2):
        assert replay_recovery(restored, journal, tmp_path)['identity'] == 1
    with IdentityStore(restored) as backup:
        with pytest.raises(IdentityError):
            backup.user(sessions['alice'])
        assert backup.user(sessions['bob'])['email'] == 'bob@example.com'
        assert not backup.db.execute("SELECT 1 FROM users WHERE email='alice@example.com'").fetchone()


def test_legacy_case_is_read_without_rewriting_original_fields(accounts):
    path, sessions, principals = accounts
    with IdentityStore(path) as identities:
        Governance(identities)
        received = identities.clock() - 600
        identities.db.execute('INSERT INTO privacy_cases VALUES(?,?,?,?,?,?,?,?)',
                              ('legacy', principals['alice'].subject, 'access', received, received + 10_000,
                               '2030-01-01T12:00:00+00:00', 'assessed', 'Évaluation historique'))
        for _ in range(2):
            current = Governance(identities, frameworks=('ma',)).cases(sessions['alice'])[0]
            assert current['constraints']['ma']['rule'] == 'without_delay'
            assert current['received'] == received and current['status'] == 'assessed'
            assert current['deadline'] == ''
        assert identities.db.execute("SELECT deadline FROM privacy_cases WHERE id='legacy'").fetchone()[0].startswith('2030')
