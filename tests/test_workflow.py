"""Phase 3 transitions use deterministic doubles; timing kills a real subprocess."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import json
import sqlite3
import sys
import threading
import time
from uuid import uuid4
import pytest

from maintidoc.contracts import QuestionRequest
from maintidoc.procedure import answer_procedure, procedure_subject
from maintidoc.workflow import ControlledWorkflow, WorkflowAccessError, WorkflowBusyError
from maintidoc.workflow_backend import ProcessBackend
from maintidoc.workflow_contracts import Principal, WorkflowLimits, ClarificationReply, FutureToolRequest
from maintidoc.workflow_worker import WorkerFailure, MeteredOllama, procedure_evidence


class FixtureBackend:
    """No generated authority or external writes; meaningful corruptions are selectable."""
    def __init__(self, reason=None, failure=None, invalid=None):
        self.reason, self.failure, self.invalid = reason, failure, invalid
        self.scope = 'scope-v1'
        self.seen = []

    def current_scope(self, state, principal):
        return self.scope if principal.groups == ['san-demo'] else 'revoked'

    def run(self, stage, state, deadline, cancelled, event):
        self.seen.append((stage, deepcopy(state['request'])))
        request = state['request']
        if stage == 'inspect':
            return {'scope': self.scope, 'accessible': request['groups'] == ['san-demo'],
                    'equipment_known': request.get('equipment') == 'SAN-LAB-2000'}
        citation = {'id': 'manual:1:p5:table', 'document_id': 'manual', 'revision': '1', 'build_id': 'build1', 'page': 5}
        evidence = {**citation, 'type': 'table', 'content': 'AL-01 | Orange | Chemin FC dégradé'}
        if stage == 'alarm_lookup':
            from dataclasses import asdict
            from types import SimpleNamespace
            from maintidoc.answering import answer_text_alarm
            from maintidoc.photo_alarm import text_alarm_lookup, ticket_alarm_lookup
            header = ['Code', 'État', 'Signification']
            table = {**evidence, 'equipment_family': 'SAN-LAB-2000', 'header': header,
                     'rows': [header, ['AL-01', 'Orange', 'Chemin FC dégradé'],
                              ['AL-02', 'Orange', 'Disque en pré-alerte']]}
            store = SimpleNamespace(authorized_elements=lambda *_: [table])
            lookup = ticket_alarm_lookup if state.get('intent') == 'ticket_draft' else text_alarm_lookup
            result = answer_text_alarm(QuestionRequest.model_validate(request), store, lookup(request['question']))
            return {'scope': self.scope, 'result': {**asdict(result), 'answer': result.answer.model_dump()}}
        if stage == 'retrieve':
            return {'scope': self.scope, 'request_id': request['request_id'], 'evidence': [evidence],
                    'images': [], 'reason': self.reason, 'versions': {'retrieval': 'fixture'}}
        if self.failure: raise WorkerFailure(self.failure)
        event({'event': 'model_call', 'retry': False})
        event({'event': 'model_call', 'retry': False})
        answer = {'request_id': request['request_id'], 'status': 'answered',
                  'answer': 'AL-01 indique un chemin FC dégradé.',
                  'claims': [{'text': 'AL-01 indique un chemin FC dégradé.', 'citations': [citation['id']]}],
                  'citations': [citation], 'observations': [], 'uncertainties': [], 'clarification_question': None}
        checks = [{'claim_index': 0, 'verdict': 'supported', 'reason': 'fixture', 'quotes': [evidence['content']], 'source_spans': []}]
        if self.invalid == 'page': answer['citations'][0]['page'] = 99
        if self.invalid == 'request': answer['request_id'] = 'other-request'
        if self.invalid == 'support': checks = []
        if self.invalid in {'uncertain', 'contradicted'}:
            checks[0]['verdict'] = self.invalid
        if self.invalid == 'json': answer = {'bad': 'not an answer'}
        if self.invalid == 'stale': self.scope = 'changed-after-generation'
        return {'answer': answer, 'evidence': [evidence], 'support_checks': checks, 'versions': {'model': 'fixture'}, 'error': None}


def principal(**changes):
    return Principal(subject='local-demo', session_id=changes.get('session_id', 'session-abcdefghijklmnop'),
                     groups=changes.get('groups', ['san-demo']))


def request(**changes):
    return QuestionRequest(**{'question': 'Quelles vérifications faire pour AL-01 ?', 'equipment': 'SAN-LAB-2000', **changes})


def manager(tmp_path, backend=None, limits=None):
    return ControlledWorkflow(tmp_path / 'library', tmp_path / 'workflow', backend=backend or FixtureBackend(), limits=limits)


def test_direct_answer_has_trace_versions_and_verified_claims(tmp_path):
    with manager(tmp_path) as flow:
        result = flow.start(request(), principal())
        assert result['execution'] == 'finished' and result['response']['status'] == 'answered'
        assert result['calls'] == 2
        assert [t['node'] for t in result['trace']] == ['validate', 'intent', 'retrieve', 'assess', 'generate', 'verify', 'finish']
        trace = json.dumps(result['trace'])
        assert 'AL-01' not in trace and 'session-' not in trace
        assert set(result['versions']['prompts']) == {'answer_v2.txt', 'evidence_check_v1.txt', 'photo_assessment_v1.txt', 'workflow_policy_v1.json'}


@pytest.mark.parametrize('cloud', [False, True])
def test_orange_disk_light_requests_alarm_code_before_retrieval(tmp_path, cloud):
    backend = FixtureBackend()
    with manager(tmp_path, backend) as flow:
        result = flow.start(request(
            question='Le voyant orange signifie que le disque B03 est en panne, c’est bien ça ?',
            cloud_text=cloud,
        ), principal())
        assert result['execution'] == 'waiting_for_clarification'
        assert 'Quel code d’alarme est affiché' in result['response']['clarification_question']
        assert not result['response']['claims']
        assert result['calls'] == 0
        assert [stage for stage, _ in backend.seen] == ['inspect']


@pytest.mark.parametrize(('code', 'expected_status'), [
    ('AL-02', 'answered'),
    ('AL-99', 'needs_clarification'),
])
def test_confirmed_display_code_uses_manual_meaning_without_diagnosing_disk(tmp_path, code, expected_status):
    backend = FixtureBackend()
    question = 'Le voyant orange signifie que le disque B03 est en panne, c’est bien ça ?'
    with manager(tmp_path, backend) as flow:
        pending = flow.start(request(question=question), principal())
        assert pending['execution'] == 'waiting_for_clarification'
        resumed = flow.resume(pending['run_id'], principal(),
                              ClarificationReply(details=f'Le code affiché est {code}.'))
    assert resumed['run_id'] == pending['run_id']
    assert resumed['response']['status'] == expected_status and resumed['calls'] == 0
    assert 'retrieve' not in [stage for stage, _ in backend.seen]
    if expected_status == 'answered':
        assert 'pré-alerte' in resumed['response']['answer']
        assert 'B03' not in resumed['response']['answer']
        assert resumed['response']['citations'][0]['page'] == 5
    else:
        assert not resumed['response']['claims']


@pytest.mark.parametrize(('question', 'status'), [
    ('Que signifie le code AL-01 sur le SAN-LAB-2000 ?', 'answered'),
    ('Que signifie AL-99 ?', 'needs_clarification'),
    ('Que signifie AL-01 sur le SAN-LAB-3000 ?', 'needs_clarification'),
])
def test_exact_text_alarm_skips_vector_search_and_model_review(tmp_path, question, status):
    backend = FixtureBackend()
    with manager(tmp_path, backend) as flow:
        result = flow.start(request(question=question), principal())
        assert result['response']['status'] == status and result['calls'] == 0
        stages = [stage for stage, _ in backend.seen]
        if status == 'answered':
            assert stages == ['inspect', 'alarm_lookup', 'inspect']
            assert result['response']['citations'][0]['page'] == 5
            backend.scope = 'revoked'
            assert not flow.view(result['run_id'], principal())['response']['citations']
        else:
            assert stages == ['inspect', 'alarm_lookup']
            assert result['execution'] == 'waiting_for_clarification'
            assert not result['response']['citations']


def test_procedure_evidence_preserves_adjacent_steps_and_their_own_citations():
    def block(identifier, y, text, build='build1'):
        return {'id': identifier, 'document_id': 'manual', 'revision': '1', 'build_id': build,
                'page': 3, 'type': 'text', 'bbox': [55, y, 400, y + 9], 'text': text}

    heading = block('title', 502, 'Contrôle non intrusif')
    title = {**heading, 'content': heading['text']}
    selected = [{**title, 'id': 'other', 'bbox': [20, 10, 400, 19]}, title]
    first = block('host', 522, '1. Consulter les journaux et l’état des chemins. 2.')
    second = block('network', 536, 'Vérifier les ports et les switches.')
    reference = block('ref', 571, 'Référence de la procédure.')
    other_manual = block('unrelated', 516, '1. Autre contrôle.', build='build2')
    elements = [reference, second, first, heading, other_manual]
    policy = {'max_text_elements': 4, 'max_text_chars': 2400}

    result = procedure_evidence(selected, elements, policy)
    assert [source['id'] for source in result] == ['title', 'host', 'network']
    assert [source['content'] for source in result[1:]] == [first['text'], second['text']]
    assert procedure_evidence(selected, elements, {**policy, 'max_text_elements': 2}) == selected


def test_direct_procedure_requires_one_matching_title_and_complete_numbered_steps():
    def block(identifier, y, text, build='build1'):
        return {'id': identifier, 'document_id': 'manual', 'revision': '1', 'build_id': build,
                'equipment_family': 'SAN-LAB-2000', 'page': 3, 'type': 'text',
                'bbox': [55, y, 400, y + 9], 'text': text}

    demand = request(question='Quels contrôles faire après une perte de chemin Fibre Channel ?')
    subject = procedure_subject(demand.question)
    assert subject == {'perte', 'chemin', 'fibre', 'channel'}
    assert not procedure_subject('Quelle est la cause probable de la perte de chemin Fibre Channel ?')
    section = block('section', 80, '2. Réseau Fibre Channel et multipathing')
    title = block('title', 502, 'Contrôle non intrusif - perte de chemin')
    host = block('host', 522, '1. Vérifier les journaux et les chemins sur l’hôte.')
    network = block('network', 536, '2. Vérifier les ports FC et les deux switches.')
    end = block('end', 595, 'Référence de diagnostic : DIAG-FC-01.')
    blocks = [section, title, host, network, end]
    store = SimpleNamespace(authorized_elements=lambda *_: blocks)
    policy = {'max_text_elements': 4, 'max_text_chars': 2400}
    result = answer_procedure(demand, store, subject, policy)
    assert result.answer.answer == host['text'] + ' ' + network['text']
    assert [citation.id for citation in result.answer.citations] == ['host', 'network']
    assert result.support_checks[0]['quotes'] == [host['text'], network['text']]

    blocks[3] = {**network, 'text': network['text'] + ' 3.'}
    assert answer_procedure(demand, store, subject, policy).answer.uncertainties == ['procedure_incomplete']
    blocks[3] = network
    blocks.insert(4, block('spaced', 562, '3. Vérifier les alertes sur les commutateurs.'))
    incomplete = answer_procedure(demand, store, subject, policy).answer
    assert incomplete.status == 'needs_clarification' and incomplete.uncertainties == ['procedure_incomplete']
    assert not incomplete.claims and not incomplete.citations
    blocks.pop(4)
    blocks.pop()
    assert answer_procedure(demand, store, subject, policy).answer.uncertainties == ['procedure_incomplete']
    blocks.append(end)
    blocks.extend({**block, 'id': f"other-{block['id']}", 'build_id': 'other-build'} for block in blocks[:])
    assert answer_procedure(demand, store, subject, policy) is None


def test_clarification_resumes_in_new_process_and_preserves_identity(tmp_path):
    with manager(tmp_path) as flow:
        pending = flow.start(request(equipment=None), principal())
        run_id, request_id = pending['run_id'], pending['request']['request_id']
        assert pending['execution'] == 'waiting_for_clarification'
        assert pending['response']['status'] == 'needs_clarification'
    script = '''
import sys,json
from pathlib import Path
from test_workflow import manager,principal
from maintidoc.workflow_contracts import ClarificationReply
with manager(Path(sys.argv[1])) as flow:
 result=flow.resume(sys.argv[2],principal(),ClarificationReply(equipment='SAN-LAB-2000'))
 print(json.dumps({'id':result['request']['request_id'],'status':result['response']['status']}))
'''
    import subprocess, os
    env = {**os.environ, 'PYTHONPATH': str(Path(__file__).parent) + os.pathsep + str(Path(__file__).resolve().parents[1] / 'src')}
    output = subprocess.run([sys.executable, '-c', script, str(tmp_path), run_id], env=env, text=True, capture_output=True, check=True)
    assert json.loads(output.stdout) == {'id': request_id, 'status': 'answered'}


def test_wrong_session_resume_and_changed_groups_cannot_use_saved_sources(tmp_path):
    with manager(tmp_path) as flow:
        pending = flow.start(request(equipment=None), principal())
        other = principal(session_id='session-OTHER-abcdefghijklmnop')
        with pytest.raises(WorkflowAccessError): flow.view(pending['run_id'], other)
        with pytest.raises(WorkflowAccessError): flow.resume(pending['run_id'], other, ClarificationReply(equipment='SAN-LAB-2000'))
        blocked = flow.resume(pending['run_id'], principal(groups=['private']), ClarificationReply(equipment='SAN-LAB-2000'))
        assert blocked['error'] == 'inaccessible_sources' and not blocked['response']['citations']


@pytest.mark.parametrize('reason,execution,code', [
    ('conflicting_sources', 'waiting_for_clarification', 'conflicting_sources'),
    ('unknown_code', 'waiting_for_clarification', 'unknown_code'),
    ('no_relevant_evidence', 'failed', 'no_evidence'),
    ('no_accessible_sources', 'failed', 'inaccessible_sources'),
])
def test_evidence_routing(tmp_path, reason, execution, code):
    backend = FixtureBackend(reason=reason)
    with manager(tmp_path, backend) as flow:
        result = flow.start(request(), principal())
        assert result['execution'] == execution and result['error'] == code
        assert 'answer' not in [stage for stage, _ in backend.seen]
        assert not result['response']['claims']


@pytest.mark.parametrize('bad,code', [('page','citation_failure'),('request','citation_failure'),
                                    ('support','citation_failure'),('uncertain','citation_failure'),
                                    ('contradicted','citation_failure'),('json','malformed_output'),('stale','stale_sources')])
def test_no_invalid_answer_is_exposed(tmp_path, bad, code):
    with manager(tmp_path, FixtureBackend(invalid=bad)) as flow:
        result = flow.start(request(), principal())
        assert result['error'] == code and result['response']['status'] == 'error'
        assert not result['response']['claims'] and not result['result']
        if bad in {'support', 'uncertain', 'contradicted'}:
            expected = 'REJECTED' if bad == 'contradicted' else 'UNCERTAIN'
            assert result['verification']['verdict'] == expected
            assert result['verification']['issues_found']
            assert result['calls'] == 2


@pytest.mark.parametrize('failure', ['model_unavailable','transient_model_error','malformed_output'])
def test_typed_model_failures(tmp_path, failure):
    with manager(tmp_path, FixtureBackend(failure=failure)) as flow:
        result = flow.start(request(), principal())
        assert result['error'] == failure and result['execution'] == 'failed'


def test_cumulative_call_budget_and_no_repeat_generation_loop(tmp_path):
    with manager(tmp_path, limits=WorkflowLimits(model_calls=1)) as flow:
        result = flow.start(request(), principal())
        assert result['error'] == 'model_call_budget'
        assert sum(t['node'] == 'generate' for t in result['trace']) == 1
    with manager(tmp_path / 'second', limits=WorkflowLimits(clarification_rounds=2)) as flow:
        result = flow.start(request(equipment=None), principal())
        result = flow.resume(result['run_id'], principal(), ClarificationReply(details='Je ne sais pas.'))
        result = flow.resume(result['run_id'], principal(), ClarificationReply(details='Toujours inconnu.'))
        assert result['error'] == 'clarification_limit' and result['rounds'] == 2


def test_real_subprocess_deadline_stops_slow_work(tmp_path):
    marker = tmp_path / 'must-not-exist'
    command = [sys.executable, '-c', f'import time,pathlib;time.sleep(2);pathlib.Path({str(marker)!r}).touch()']
    backend = ProcessBackend(tmp_path / 'library', command=command)
    started = time.monotonic()
    with manager(tmp_path, backend, WorkflowLimits(seconds=.25)) as flow:
        result = flow.start(request(), principal())
        assert result['error'] == 'deadline_exceeded'
    assert time.monotonic() - started < 1.5
    time.sleep(2)
    assert not marker.exists()


def test_partial_worker_line_cannot_block_deadline(tmp_path):
    backend = ProcessBackend(tmp_path/'library', command=[sys.executable, '-c',
        'import sys,time;sys.stdout.write("partial-message");sys.stdout.flush();time.sleep(3)'])
    with manager(tmp_path, backend, WorkflowLimits(seconds=.2)) as flow:
        start = time.monotonic()
        result = flow.start(request(), principal())
        assert result['error'] == 'deadline_exceeded' and time.monotonic()-start < 1


def test_human_wait_is_excluded_and_pending_photo_is_deleted_on_cancel(tmp_path):
    from test_phase2 import photo_bytes
    with manager(tmp_path, limits=WorkflowLimits(seconds=.5)) as flow:
        pending = flow.start(request(equipment=None), principal())
        time.sleep(.6)
        resumed = flow.resume(pending['run_id'], principal(), ClarificationReply(equipment='SAN-LAB-2000'))
        assert resumed['response']['status'] == 'answered' and resumed['elapsed'] < .5
    with manager(tmp_path/'photos') as flow:
        pending = flow.start(request(equipment=None, photo=photo_bytes()), principal())
        asset = flow.assets / f"{pending['run_id']}.png"
        assert asset.is_file()
        flow.cancel(pending['run_id'], principal())
        assert not asset.exists()
        with pytest.raises(WorkflowAccessError): flow.resume(pending['run_id'], principal(), ClarificationReply(equipment='SAN-LAB-2000'))


def test_resume_keeps_saved_budget_even_when_new_request_profile_changes(tmp_path):
    with manager(tmp_path, limits=WorkflowLimits(seconds=60)) as flow:
        pending=flow.start(request(equipment=None),principal())
    with manager(tmp_path, limits=WorkflowLimits(seconds=180)) as reopened:
        result=reopened.resume(pending['run_id'],principal(),ClarificationReply(equipment='SAN-LAB-2000'))
        assert result['limits']['seconds']==60
        new=reopened.start(request(),principal())
        assert new['limits']['seconds']==180 and new['run_id']!=pending['run_id']


def test_cancellation_interrupts_real_subprocess_and_blocks_resume(tmp_path):
    backend = ProcessBackend(tmp_path / 'library', command=[sys.executable, '-c', 'import time;time.sleep(10)'])
    run_id = str(uuid4())
    result = {}
    def work():
        with manager(tmp_path, backend) as flow: result.update(flow.start(request(), principal(), run_id=run_id))
    thread = threading.Thread(target=work)
    thread.start()
    for _ in range(100):
        try:
            with manager(tmp_path) as control: control.cancel(run_id, principal())
            break
        except (WorkflowAccessError, sqlite3.OperationalError): time.sleep(.02)
    thread.join(timeout=2)
    assert not thread.is_alive() and result['error'] == 'cancelled'


def test_cancel_before_job_initialization_never_calls_backend(tmp_path):
    backend = FixtureBackend()
    with ControlledWorkflow(tmp_path/'library', tmp_path/'workflow', backend=backend, cancel_check=lambda: True) as flow:
        result = flow.start(request(), principal())
        assert result['error'] == 'cancelled' and backend.seen == []


def test_duplicate_id_and_changed_question_do_not_reuse_answer(tmp_path):
    with manager(tmp_path) as flow:
        original = flow.start(request(), principal())
        with pytest.raises(WorkflowBusyError): flow.start(request(question='AL-02 ?'), principal(), run_id=original['run_id'])
        new = flow.start(request(question='AL-02 ?'), principal())
        assert new['run_id'] != original['run_id']
        assert new['request']['request_id'] != original['request']['request_id']
        with pytest.raises(ValueError): flow.resume(original['run_id'], principal(), ClarificationReply(details='AL-02'))


@pytest.mark.parametrize(('question', 'operation'), [
    ('Afficher l’historique de AL-01', 'equipment_history'),
    ('Afficher les tickets ouverts', 'open_tickets'),
    ('Lancer une intervention automatique pour AL-01', 'automatic_intervention'),
])
def test_future_tools_are_unavailable_and_authority_fields_forbidden(tmp_path, question, operation):
    with manager(tmp_path) as flow:
        result = flow.start(request(question=question), principal())
        assert result['tool_request']['availability'] == 'unavailable_phase_3'
        assert result['tool_request']['operation'] == operation
        assert result['calls'] == 0 and result['response']['status'] == 'insufficient_evidence'
        assert not result.get('maintenance_draft')
    with pytest.raises(ValueError): FutureToolRequest(operation='shell', command='rm')
    with pytest.raises(ValueError): ClarificationReply(details='bonjour', groups=['admin'])


def test_maintenance_draft_uses_verified_documentary_findings_and_current_scope(tmp_path):
    backend = FixtureBackend()
    demand = request(question='Prépare un ticket pour AL-01')
    with manager(tmp_path, backend) as flow:
        result = flow.start(demand, principal())
        draft = result['maintenance_draft']
        assert draft['status'] == 'draft_only' and draft['maintenance_records'] == 'unavailable'
        assert draft['request_id'] == demand.request_id and draft['equipment'] == demand.equipment
        assert draft['reported_context'] == demand.question
        assert draft['findings'] == result['response']['claims']
        assert draft['citations'] == result['response']['citations']
        assert result['calls'] == 2 and not result.get('tool_request')
        assert [entry['agent'] for entry in result['trace'][-3:]] == ['verifier', 'maintenance', 'orchestrator']
        assert result['verification'] == {'verdict': 'APPROVED', 'issues_found': []}
        document_requests = [data for stage, data in backend.seen if stage in {'retrieve', 'answer'}]
        assert len(document_requests) == 2 and document_requests[0] == document_requests[1]
        assert 'AL-01' in document_requests[0]['question'] and document_requests[0]['question'] != demand.question
        assert flow.view(result['run_id'], principal())['maintenance_draft'] == draft
        backend.scope = 'revoked'
        assert flow.view(result['run_id'], principal())['maintenance_draft'] is None


def test_ticket_without_verified_evidence_never_reaches_maintenance(tmp_path):
    with manager(tmp_path, FixtureBackend(invalid='support')) as flow:
        result = flow.start(request(question='Préparer un ticket pour AL-01'), principal())
        assert result['error'] == 'citation_failure'
        assert not result.get('maintenance_draft')
        assert all(entry['agent'] != 'maintenance' for entry in result['trace'])


def test_scope_revocation_hides_completed_answer_and_ttl_cleans_checkpoint(tmp_path):
    backend = FixtureBackend()
    with manager(tmp_path, backend) as flow:
        result = flow.start(request(), principal())
        backend.scope = 'revoked'
        assert flow.view(result['run_id'], principal())['error'] == 'stale_sources'
        with flow.db: flow.db.execute('UPDATE workflow_runs SET expires=0')
        assert flow.cleanup_expired() == 1
        assert not flow.graph.get_state(flow._config(result['run_id'])).values
        with pytest.raises(WorkflowAccessError): flow.view(result['run_id'], principal())


def test_metered_client_retries_once_total_and_counts_attempts():
    from types import SimpleNamespace
    class Unavailable(Exception): status_code = 503
    class Client:
        def __init__(self): self.calls = 0
        def chat(self, **kwargs):
            self.calls += 1
            if self.calls in (1, 3): raise Unavailable()
            return SimpleNamespace(message='ok')
    events = []
    client = MeteredOllama(events.append, 6, 1)
    client.client = Client()
    client.chat(options={})
    with pytest.raises(WorkerFailure, match='transient_model_error'): client.chat(options={})
    assert len(events) == 3 and sum(e['retry'] for e in events) == 1
