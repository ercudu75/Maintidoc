"""Regression checks for model handoffs and the shared model-call budget."""

from io import BytesIO
import json
import sys
import time
from types import SimpleNamespace

import httpx
from PIL import Image
import pytest

from maintidoc import cloud_text
from maintidoc.answering import answer_request
from maintidoc.cloud_text import CloudTextClient, GEMINI_MODEL, GROQ_MODELS
from maintidoc.contracts import Answer, QuestionRequest
from maintidoc.retrieval import RetrievalBundle, RetrievalEngine
from maintidoc.workflow_backend import ProcessBackend
from maintidoc.workflow_worker import MeteredOllama


VISION_MODEL = 'maintidoc-qwen3-vl:2b'


class DemoStore:
    def __init__(self, source):
        self.source = source

    def scope_token(self, groups, document_ids):
        return 'demo-scope'

    def authorized_elements(self, groups, document_ids):
        return [self.source]


def answer_fixture(with_photo=False):
    photo_options = {}
    question = 'Quel est le rôle du WWPN ?'
    if with_photo:
        image = BytesIO()
        Image.new('RGB', (40, 40), 'orange').save(image, format='PNG')
        photo_options = {'photo': image.getvalue(), 'vision_model': VISION_MODEL}
        question += ' Décris aussi les couleurs visibles sur cette image.'
    request = QuestionRequest(question=question, document_ids=['SAN-MAN-001'],
                              cloud_text=True, **photo_options)
    citation = {'id': 'definition', 'page': 3, 'revision': '1.1', 'document_id': 'SAN-MAN-001', 'build_id': 'test'}
    text = 'Le WWPN est un identifiant de port Fibre Channel.'
    draft = Answer(request_id=request.request_id, status='answered', answer=text, citations=[citation],
                   claims=[{'text': text, 'citations': [citation['id']]}]).model_dump_json()
    review = '{"checks":[{"claim_index":0,"verdict":"supported","reason":"Définition.","source_spans":["S0-L0"]}]}'
    source = {**citation, 'type': 'table', 'content': 'WWPN | Identifiant de port Fibre Channel'}
    engine = RetrievalEngine(DemoStore(source), None, None)
    scope = engine.scope(request)
    bundle = RetrievalBundle(request.fingerprint(scope), scope, request.request_id, evidence=[source])
    return request, engine, bundle, draft, review


class FixtureOllama:
    def __init__(self, request, *responses):
        self.request = request
        self.responses = iter(responses)
        self.inspections = 0

    def show(self, model):
        capabilities = ['vision', 'thinking'] if model == VISION_MODEL else ['thinking']
        return SimpleNamespace(capabilities=capabilities, details='test fixture')

    def chat(self, *, model, messages, **kwargs):
        if model == VISION_MODEL:
            assert messages[0]['images'] == [self.request.photo]
            self.inspections += 1
            content = '{"content_kind":"technical_diagram","relevant_to_san":true,"visible_colors":["orange"]}'
        else:
            assert not any(message.get('images') for message in messages)
            content = next(self.responses)
        return SimpleNamespace(message=SimpleNamespace(content=content))

    def generate(self, **kwargs):
        pass


@pytest.mark.parametrize('with_photo', [False, True])
def test_gemini_reviews_the_existing_groq_draft(monkeypatch, with_photo):
    monkeypatch.setenv('GROQ_API_KEY', 'test-groq')
    monkeypatch.setenv('GEMINI_API_KEY', 'test-gemini')
    request, engine, bundle, draft, review = answer_fixture(with_photo)
    missing_photo = "Aucune image n'est transmise, il est donc impossible de décrire les couleurs visibles."
    source_limit = 'Le manuel ne précise pas le format du WWPN.'
    draft = Answer.model_validate_json(draft).model_copy(
        update={'uncertainties': [missing_photo, source_limit]}).model_dump_json()
    events, sent = [], []

    def api(req):
        body = json.loads(req.content)
        sent.append(body)
        if req.url.host == 'api.groq.com':
            assert req.headers['Authorization'] == 'Bearer test-groq'
            assert all('images' not in message for message in body['messages'])
            if len(sent) == 1:
                inputs = json.loads(body['messages'][1]['content'])
                assert inputs['image_order'] == []
                schema = body['response_format']['json_schema']['schema']
                assert schema['properties']['observations']['maxItems'] == 0
                if with_photo:
                    assert inputs['photo_analysis'] == 'observations_displayed_separately'
                    assert 'photo_observations_unconfirmed' not in inputs
                    assert 'Ne reprends pas les observations de la photo dans answer ou claims' in body['messages'][0]['content']
                assert inputs['question'] == 'Quel est le rôle du WWPN ?'
                return httpx.Response(200, json={'choices': [{'message': {'content': draft}}]})
            return httpx.Response(429)
        assert req.headers['x-goog-api-key'] == 'test-gemini'
        assert body['store'] is False
        assert body['model'] == GEMINI_MODEL
        assert ('considère le volet documentaire' in body['system_instruction']) is with_photo
        review_inputs = json.loads(body['input'])
        assert review_inputs['question'] == 'Quel est le rôle du WWPN ?'
        assert review_inputs['claims'][0]['text'] == Answer.model_validate_json(draft).answer
        return httpx.Response(200, json={'status': 'completed', 'steps': [
            {'type': 'model_output', 'content': [{'type': 'text', 'text': review}]},
        ]})

    local = MeteredOllama(events.append, 7 if with_photo else 6, 1)
    local.client = FixtureOllama(request)
    with CloudTextClient(local, lambda: engine.assert_current(request, bundle)) as client:
        client.http.close()
        client.http = httpx.Client(transport=httpx.MockTransport(api))
        result = answer_request(engine, request, bundle, client=client, vision_client=local)
        assert [row['stage'] for row in client.trace] == ['generation', 'review', 'review', 'review', 'review']
        assert [row['model'] for row in client.trace] == [GROQ_MODELS[0], *GROQ_MODELS, GEMINI_MODEL]
        assert not client.used_local
    assert result.answer.status == 'answered'
    assert local.client.inspections == int(with_photo)
    if with_photo:
        assert result.versions['vision_helper'] == VISION_MODEL
        assert 'orange' in result.answer.observations[-1]
    assert result.answer.uncertainties == ([source_limit] if with_photo else [missing_photo, source_limit])
    assert result.support_checks[0]['quotes'] == ['WWPN | Identifiant de port Fibre Channel']
    assert len(events) == 5 + int(with_photo) and not any(event['retry'] for event in events)


def test_completed_photo_inspection_rejects_a_conflicting_claim():
    request, engine, bundle, draft, _ = answer_fixture(with_photo=True)
    data = json.loads(draft)
    data['claims'][0]['text'] = 'Aucune photo n’a été jointe.'
    client = FixtureOllama(request, json.dumps(data))
    result = answer_request(engine, request, bundle, client=client)
    assert result.answer.status == 'error'
    assert result.error == 'citation_failure'
    assert result.verification == {
        'verdict': 'REJECTED',
        'issues_found': [{'claim_index': None, 'reason': 'Le brouillon contredit l’analyse de la photo.'}],
    }
    assert not result.answer.claims


@pytest.mark.parametrize('with_photo', [False, True])
def test_gemini_overload_falls_back_to_ollama_within_budget(monkeypatch, with_photo):
    monkeypatch.setenv('GROQ_API_KEY', 'test-groq')
    monkeypatch.setenv('GEMINI_API_KEY', 'test-gemini')
    request, engine, bundle, draft, review = answer_fixture(with_photo)
    events = []

    def api(req):
        return httpx.Response(503 if req.url.host == 'generativelanguage.googleapis.com' else 429)

    budget = 7 if with_photo else 6
    local = MeteredOllama(events.append, budget, 1)
    local.client = FixtureOllama(request, draft, review)
    with CloudTextClient(local, lambda: engine.assert_current(request, bundle)) as client:
        client.http.close()
        client.http = httpx.Client(transport=httpx.MockTransport(api))
        result = answer_request(engine, request, bundle, client=client, vision_client=local)
        assert [row['outcome'] for row in client.trace] == ['http_429'] * 3 + ['http_503', 'completed', 'completed']
        assert [row['provider'] for row in client.trace[-2:]] == ['Ollama', 'Ollama']
    assert result.answer.status == 'answered'
    assert len(events) == budget and local.remaining == 0


@pytest.mark.parametrize('with_photo', [False, True], ids=['sans-photo', 'avec-photo'])
@pytest.mark.parametrize('fault', ['groq-invalid-json', 'groq-wrong-request', 'gemini-review', 'gemini-negative-review'])
def test_cloud_handoff_validates_stage_output(monkeypatch, with_photo, fault):
    monkeypatch.setenv('GROQ_API_KEY', 'test-groq')
    monkeypatch.setenv('GEMINI_API_KEY', 'test-gemini')
    request, engine, bundle, draft, review = answer_fixture(with_photo)
    events = []
    invalid_draft = json.loads(draft)
    invalid_draft['request_id'] = 'another-request'
    generation_fault = fault.startswith('groq-')

    def api(req):
        body = json.loads(req.content)
        if req.url.host == 'api.groq.com':
            assert all('images' not in message for message in body['messages'])
            stage = body['response_format']['json_schema']['name']
            if stage == 'maintidoc_review':
                return httpx.Response(429)
            if fault == 'groq-invalid-json':
                content = '{"request_id":'
            else:
                content = json.dumps(invalid_draft) if generation_fault else draft
            return httpx.Response(200, json={'choices': [{'message': {'content': content}}]})

        user = json.loads(body['input'])
        if 'claims' not in user:
            assert generation_fault
            if with_photo:
                assert user['photo_analysis'] == 'observations_displayed_separately'
            else:
                assert 'photo_analysis' not in user
            content = draft
        elif fault == 'gemini-review':
            assert user['claims'][0]['text'] == json.loads(draft)['claims'][0]['text']
            content = draft  # The provider returned a draft instead of reviewing it.
        elif fault == 'gemini-negative-review':
            content = review.replace('"supported"', '"uncertain"')
        else:
            content = review
        return httpx.Response(200, json={'status': 'completed', 'steps': [
            {'type': 'model_output', 'content': [{'type': 'text', 'text': content}]},
        ]})

    local = MeteredOllama(events.append, 7 if with_photo else 6, 1)
    local.client = FixtureOllama(request, review)
    with CloudTextClient(local, lambda: engine.assert_current(request, bundle)) as client:
        client.http.close()
        client.http = httpx.Client(transport=httpx.MockTransport(api))
        result = answer_request(engine, request, bundle, client=client, vision_client=local)

    decisions = [(row['stage'], row['provider'], row['outcome']) for row in client.trace]
    if fault == 'gemini-negative-review':
        assert result.answer.status == 'error' and not result.answer.claims
        assert 'Claim support is uncertain' in result.error
        assert decisions[-1] == ('review', 'Gemini', 'completed')
        assert not client.used_local
        return
    assert result.answer.status == 'answered', result.error
    assert result.answer.request_id == request.request_id
    assert result.support_checks[0]['quotes'] == ['WWPN | Identifiant de port Fibre Channel']
    assert local.client.inspections == int(with_photo)
    assert bool(result.answer.observations) is with_photo
    if generation_fault:
        assert decisions == [('generation', 'Groq', 'invalid_output')] * len(GROQ_MODELS) + [
            ('generation', 'Gemini', 'completed'), ('review', 'Gemini', 'completed'),
        ]
        assert not client.used_local
    else:
        assert decisions[-2:] == [('review', 'Gemini', 'invalid_output'), ('review', 'Ollama', 'completed')]
        assert [stage for stage, _, _ in decisions].count('generation') == 1
        assert client.used_local
    assert len(events) == len(decisions) + int(with_photo)


def test_cloud_keys_go_only_to_the_opted_in_documentary_answer_worker(monkeypatch, tmp_path):
    monkeypatch.delenv('GROQ_API_KEY', raising=False)
    monkeypatch.delenv('OCR_SPACE_API_KEY', raising=False)
    monkeypatch.setenv('GEMINI_API_KEY', 'test-server-gemini')
    monkeypatch.setattr(cloud_text, 'PROJECT_ROOT', tmp_path)
    dotenv = tmp_path / '.env'
    dotenv.write_text('GROQ_API_KEY="test-file-groq"\nGEMINI_API_KEY=test-file-gemini\nOCR_SPACE_API_KEY=test-file-ocr\n')
    command = [sys.executable, '-c', """
import json, os, sys
raw = sys.stdin.readline()
data = json.loads(raw)
print(json.dumps({'event': 'result', 'value': {
    'cloud': data.get('cloud_documentary', False),
    'vision': data.get('cloud_vision', False),
    'ocr': data.get('cloud_ocr', False),
    'groq_file': os.getenv('GROQ_API_KEY') == 'test-file-groq',
    'groq_session': os.getenv('GROQ_API_KEY') == 'test-session-groq',
    'gemini_env': os.getenv('GEMINI_API_KEY') == 'test-server-gemini',
    'ocr_env': os.getenv('OCR_SPACE_API_KEY') == 'test-file-ocr',
    'leaked': any(key in raw for key in (
        'test-file-groq', 'test-session-groq', 'test-file-gemini', 'test-server-gemini', 'test-file-ocr')),
}}))
"""]
    backend = ProcessBackend(tmp_path, command=command, cloud_keys={'GROQ_API_KEY': 'test-session-groq'})
    state = {'request': {'cloud_text': True}, 'intent': 'document_question',
             'limits': {'model_calls': 6, 'transient_retries': 1}, 'calls': 0, 'retries': 0,
             'evidence_policy': {}, 'generation_policy': {}}

    def worker(stage, overrides):
        return backend.run(stage, {**state, **overrides}, time.monotonic() + 5, lambda: False, lambda event: None)

    received = {'cloud': True, 'vision': False, 'ocr': False, 'groq_file': True, 'groq_session': False,
                'gemini_env': True, 'ocr_env': False, 'leaked': False}
    assert worker('answer', {}) == received
    dotenv.write_text('GROQ_API_KEY=\nOCR_SPACE_API_KEY=test-file-ocr\n')
    assert worker('answer', {}) == {**received, 'groq_file': False, 'groq_session': True}
    for stage, overrides in [('answer', {'intent': 'ticket_draft'}), ('retrieve', {}),
                             ('answer', {'request': {'cloud_text': False}})]:
        assert worker(stage, overrides) == dict.fromkeys(received, False)
    vision = {'request': {'cloud_vision': True, 'vision_model': VISION_MODEL}, 'photo_ref': 'image.png'}
    vision_only = {**dict.fromkeys(received, False), 'vision': True, 'gemini_env': True}
    assert worker('answer', vision) == vision_only
    assert worker('photo_check', vision) == vision_only
    assert worker('photo_check', {**vision, 'intent': 'ticket_draft'}) == dict.fromkeys(received, False)
    ocr = {'request': {'cloud_ocr': True, 'vision_model': VISION_MODEL}, 'photo_ref': 'image.png'}
    assert worker('photo_check', ocr) == {**dict.fromkeys(received, False), 'ocr': True, 'ocr_env': True}
    assert worker('answer', ocr) == dict.fromkeys(received, False)
    assert worker('photo_check', {**ocr, 'intent': 'ticket_draft'}) == dict.fromkeys(received, False)
