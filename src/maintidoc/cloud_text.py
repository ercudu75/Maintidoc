"""Optional text inference for the exact fictional MaintiDoc manual."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import httpx
from dotenv import dotenv_values

from .config import PROJECT_ROOT
from .contracts import ANSWER_FORMAT, Answer, SupportReview
from .verification import require_claim_coverage, validate_grounding


CLOUD_KEY_NAMES = ('GROQ_API_KEY', 'GEMINI_API_KEY')
OCR_SPACE_KEY = 'OCR_SPACE_API_KEY'
GROQ_MODELS = ('qwen/qwen3.8-27b', 'openai/gpt-oss-20b', 'openai/gpt-oss-120b')
GEMINI_MODEL = 'gemini-3.1-flash-lite'
DEMO_DOCUMENT = 'SAN-MAN-001'
DEMO_SOURCE_HASH = 'caec09fa5cadf68924ac1c75194498aaa9329d8c5e5cf1071939b3b50002b3f9'
REFUSAL_FORMAT = '\nSi status diffère de answered, retourne claims=[] et citations=[]. Explique la limite dans answer.'


def configured_cloud_keys() -> dict[str, str]:
    """Read just the provider keys, giving exported values priority."""
    values = dotenv_values(PROJECT_ROOT / '.env', interpolate=False)
    return {name: key for name in (*CLOUD_KEY_NAMES, OCR_SPACE_KEY)
            if (key := os.getenv(name, '').strip() or (values.get(name) or '').strip())}


def is_cloud_demo(document: dict) -> bool:
    return (document.get('document_id'), document.get('revision'), document.get('source_hash')) == (
        DEMO_DOCUMENT, '1.1', DEMO_SOURCE_HASH,
    )


def _strict_schema(node):
    """Require explicit fields in provider JSON and leave validation to MaintiDoc."""
    if isinstance(node, list):
        return [_strict_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    result = {key: _strict_schema(value) for key, value in node.items() if key != 'default'}
    if result.get('type') == 'object':
        result['additionalProperties'] = False
        result['required'] = list(result['properties'])
    return result


def gemini_interaction(http, key, body):
    return http.post(
        'https://generativelanguage.googleapis.com/v1beta/interactions',
        headers={'x-goog-api-key': key, 'Api-Revision': '2026-05-20'},
        json={**body, 'store': False},
    )


def gemini_response_text(payload):
    if payload.get('status') != 'completed':
        return None
    return ''.join(part['text'] for step in payload['steps'] if step['type'] == 'model_output'
                   for part in step['content'] if part['type'] == 'text')


def _validate_output(stage, content, inputs):
    """Reject unusable provider output while keeping substantive review verdicts."""
    if stage == 'generation':
        answer = ANSWER_FORMAT.validate_json(content)
        if answer.request_id != inputs['request_id'] or answer.observations:
            raise ValueError('Draft does not match the request or text-only route.')
        validate_grounding(answer, inputs['evidence'])
        return

    review = SupportReview.model_validate_json(content)
    require_claim_coverage(review, (claim['claim_index'] for claim in inputs['claims']))


class CloudTextClient:
    """Try each remote model once, then reuse the local Ollama call budget."""

    def __init__(self, local, check_current):
        self.local = local
        self.check_current = check_current
        self.credentials = {name: os.environ.get(name, '').strip() for name in CLOUD_KEY_NAMES}
        self.models = []
        if self.credentials['GROQ_API_KEY']:
            self.models.extend(('Groq', model) for model in GROQ_MODELS)
        if self.credentials['GEMINI_API_KEY']:
            self.models.append(('Gemini', GEMINI_MODEL))
        self.position = 0
        self.used_local = False
        self.trace = []
        self.http = httpx.Client(timeout=httpx.Timeout(12, connect=3), trust_env=False)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.http.close()

    def show(self, model):
        return SimpleNamespace(capabilities=['completion', 'thinking'], details='Parcours texte de démonstration', modelfile='')

    @property
    def last_error(self):
        return self.local.last_error

    def generate(self, **kwargs):
        if self.used_local:
            self.local.generate(**kwargs)

    def chat(self, **kwargs):
        schema = kwargs['format']
        stage = 'review' if 'checks' in schema.get('properties', {}) else 'generation'
        if any(message.get('images') for message in kwargs['messages']):
            raise ValueError('Image data is outside the cloud text route.')
        inputs = json.loads(kwargs['messages'][-1]['content'])
        if stage == 'generation':
            schema = Answer.model_json_schema()
            schema['properties']['observations']['maxItems'] = 0
        schema = _strict_schema(schema)
        options = {**kwargs.get('options', {}), **self.local.generation_policy}
        while self.position < len(self.models):
            provider, model = self.models[self.position]
            from .provider_policy import provider_allowed
            if not provider_allowed(provider, category='technical_text',
                                    text=kwargs['messages'][-1]['content']):
                self._log(stage, provider, model, 'policy_blocked')
                self._advance(provider)
                continue
            self.check_current()
            self.local.record_attempt()
            try:
                response = self._request(provider, model, stage, kwargs['messages'], schema, options)
            except httpx.RequestError:
                self._log(stage, provider, model, 'transport_error')
                self._advance(provider)
                continue
            if not response.is_success:
                self._log(stage, provider, model, f'http_{response.status_code}')
                self._advance(provider if response.status_code == 401 else None)
                continue
            try:
                content = self._text(provider, response.json())
                if not content:
                    raise ValueError('Empty model output')
            except (KeyError, IndexError, TypeError, ValueError):
                self._log(stage, provider, model, 'missing_output')
                self.position += 1
                continue
            try:
                _validate_output(stage, content, inputs)
            except ValueError:
                self._log(stage, provider, model, 'invalid_output')
                self.position += 1
                continue
            self._log(stage, provider, model, 'completed')
            return SimpleNamespace(message=SimpleNamespace(content=content))

        self.check_current()
        self.used_local = True
        # The selected Ollama model keeps its existing capabilities and options.
        if 'thinking' not in (self.local.show(kwargs['model']).capabilities or []):
            kwargs.pop('think', None)
        result = self.local.chat(**kwargs)
        self._log(stage, 'Ollama', kwargs['model'], 'completed')
        return result

    def _advance(self, provider=None):
        self.position += 1
        while self.position < len(self.models) and self.models[self.position][0] == provider:
            self.position += 1

    def _log(self, stage, provider, model, outcome):
        self.trace.append({'stage': stage, 'provider': provider, 'model': model, 'outcome': outcome})

    def _request(self, provider, model, stage, messages, schema, options):
        instruction, user = messages
        system_text = instruction['content'] + (REFUSAL_FORMAT if stage == 'generation' else '')
        if provider == 'Groq':
            return self.http.post(
                'https://api.groq.com/openai/v1/chat/completions',
                headers={'Authorization': f"Bearer {self.credentials['GROQ_API_KEY']}"},
                json={
                    'model': model,
                    'messages': [{**instruction, 'content': system_text}, user],
                    'reasoning_effort': 'none' if model == GROQ_MODELS[0] else 'low',
                    'temperature': options['temperature'],
                    'max_completion_tokens': options['num_predict'],
                    'response_format': {'type': 'json_schema', 'json_schema': {
                        'name': f'maintidoc_{stage}', 'strict': True, 'schema': schema,
                    }},
                },
            )
        return gemini_interaction(self.http, self.credentials['GEMINI_API_KEY'], {
            'model': model, 'system_instruction': system_text, 'input': user['content'],
            'generation_config': {'thinking_level': 'minimal', 'temperature': options['temperature'],
                                  'max_output_tokens': options['num_predict']},
            'response_format': {'type': 'text', 'mime_type': 'application/json', 'schema': schema},
        })

    @staticmethod
    def _text(provider, payload):
        if provider == 'Groq':
            return payload['choices'][0]['message']['content']
        return gemini_response_text(payload)
