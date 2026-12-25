"""Exercise the opt-in image request and the local fallback through the same inspector."""

from base64 import b64decode
from hashlib import sha256
from types import SimpleNamespace

import httpx
import pytest

from maintidoc import cloud_vision
from maintidoc.answering import _inspect_visual
from maintidoc.cloud_text import DEMO_SOURCE_HASH
from maintidoc.contracts import PhotoAssessment, QuestionRequest
from maintidoc.workflow_worker import MeteredOllama, _cloud_inspector


LOCAL_VISION = 'maintidoc-qwen3-vl:2b'
PHOTO = b'normalized PNG for the contract test'
RELEVANT = '{"relevant_to_san": true, "content_kind": "technical_diagram", "visible_colors": ["red"]}'
UNCLEAR = '{"relevant_to_san": false, "content_kind": "unclear", "visible_colors": []}'


@pytest.mark.parametrize('remote_status, remote_text, local_called, expected', [
    (200, RELEVANT, False, RELEVANT),
    (200, UNCLEAR, False, UNCLEAR),
    (429, None, True, RELEVANT),
    (503, None, True, RELEVANT),
    (200, 'visible light', True, RELEVANT),
    (None, None, True, RELEVANT),
])
def test_gemini_once_and_immediate_local_fallback(monkeypatch, remote_status, remote_text, local_called, expected):
    events = []
    calls = []
    if remote_status is None:
        monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    else:
        monkeypatch.setenv('GEMINI_API_KEY', 'fake-vision-key')

    class FakeOllama:
        def show(self, model):
            assert model == LOCAL_VISION
            return SimpleNamespace(capabilities=['vision', 'thinking'])

        def chat(self, **kwargs):
            calls.append('local')
            assert kwargs['model'] == LOCAL_VISION
            assert kwargs['messages'][0]['images'] == [PHOTO]
            return SimpleNamespace(message=SimpleNamespace(content=RELEVANT))

    def fake_gemini(client, key, body):
        calls.append('gemini')
        assert key == 'fake-vision-key'
        assert body['model'] == cloud_vision.GEMINI_VISION_MODEL
        assert b64decode(body['input'][1]['data']) == PHOTO
        assert body['input'][1]['mime_type'] == 'image/png'
        if remote_status == 200:
            return httpx.Response(200, json={'status': 'completed', 'steps': [
                {'type': 'model_output', 'content': [{'type': 'text', 'text': remote_text}]},
            ]})
        return httpx.Response(remote_status, headers={'Retry-After': '60'})

    monkeypatch.setattr(cloud_vision, 'gemini_interaction', fake_gemini)
    local = MeteredOllama(events.append, 8, 1)
    local.client = FakeOllama()
    client = cloud_vision.GeminiVisionClient(local, lambda: None)
    versions = {}
    result = _inspect_visual(client, LOCAL_VISION, PHOTO, versions, None)
    client.record_versions(versions)
    assert result == PhotoAssessment.model_validate_json(expected)
    expected_calls = (['gemini'] if remote_status is not None else []) + (['local'] if local_called else [])
    assert calls == expected_calls
    assert len(events) == len(expected_calls)
    assert not any(event['retry'] for event in events)
    assert versions['vision_helper'] == (LOCAL_VISION if local_called else cloud_vision.GEMINI_VISION_MODEL)
    if remote_status == 429:
        assert [row['outcome'] for row in versions['vision_attempts']] == ['http_429', 'completed']


def test_cloud_inspection_requires_opt_in_and_exact_fictional_manual():
    request = QuestionRequest(question='Décris le schéma.', document_ids=['SAN-MAN-001'],
                              cloud_vision=True, vision_model=LOCAL_VISION).model_copy(update={'photo': PHOTO})
    demo = {'document_id': 'SAN-MAN-001', 'revision': '1.1', 'source_hash': DEMO_SOURCE_HASH}
    store = SimpleNamespace(authorized_builds=lambda groups, ids: [demo])
    job = {'cloud_vision': True}
    assert _cloud_inspector(job, store, request, object(), lambda: None) is not None
    assert _cloud_inspector({}, store, request, object(), lambda: None) is None
    assert _cloud_inspector(job, store, request.model_copy(update={'photo': None}), object(), lambda: None) is None
    demo['source_hash'] = 'different'
    assert _cloud_inspector(job, store, request, object(), lambda: None) is None


@pytest.mark.parametrize(('review','status','providers'), [
    ('same',200,['Gemini']),
    ('same',429,['Gemini','Ollama']),
    ('other',200,['Ollama']),
    (None,200,['Ollama']),
])
def test_authenticated_vision_sends_only_the_confirmed_photo(monkeypatch, review, status, providers):
    from maintidoc.provider_policy import REVIEWED_TECHNICAL_PHOTO

    passed = []
    monkeypatch.setenv('GEMINI_API_KEY', 'synthetic-key')
    monkeypatch.setattr('maintidoc.provider_policy.provider_allowed',
                        lambda provider, *, category: provider == 'Gemini' and category == REVIEWED_TECHNICAL_PHOTO)
    class Local:
        def show(self, model):
            return SimpleNamespace(capabilities=['vision'])
        def chat(self, **kwargs):
            passed.append('Ollama')
            return SimpleNamespace(message=SimpleNamespace(content=RELEVANT))

    def gemini(http, key, payload):
        passed.append('Gemini')
        assert b64decode(payload['input'][1]['data']) == PHOTO
        return httpx.Response(status, json={'status': 'completed', 'steps': [
            {'type': 'model_output', 'content': [{'type': 'text', 'text': RELEVANT}]},
        ]})

    monkeypatch.setattr(cloud_vision,'gemini_interaction',gemini)
    local = MeteredOllama(lambda event: None, 6, 0)
    local.client = Local()
    reviewed = sha256(PHOTO if review == 'same' else b'previous picture').hexdigest() if review else None
    client = cloud_vision.GeminiVisionClient(local, lambda: None, reviewed_photo=reviewed)
    assert _inspect_visual(client, LOCAL_VISION, PHOTO, {}, None) == PhotoAssessment.model_validate_json(RELEVANT)
    assert passed == providers
