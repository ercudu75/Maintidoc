"""Fixed subprocess boundary for expensive Phase 2 work; no generated code runs."""
from __future__ import annotations
from dataclasses import asdict
import contextlib
import json
from pathlib import Path
import re
import sys
import time

from .config import ollama_url
from .contracts import QuestionRequest
from .procedure import answer_procedure, procedure_evidence, procedure_subject


PROCEDURE_TERMS = re.compile(r'\b(?:controles?|verifier|verifications?|etapes?|procedures?)\b')


class WorkerFailure(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def classify_error(exc) -> str:
    """Return stable codes without leaking prompts, model output or source text."""
    if isinstance(exc, WorkerFailure):
        return exc.code
    from .retrieval import StaleEvidenceError
    if isinstance(exc, StaleEvidenceError) or str(exc).startswith('stale_evidence:'):
        return 'stale_sources'
    from .embeddings import MissingModelError
    if isinstance(exc, MissingModelError):
        return 'search_models_missing'
    import httpx
    if isinstance(exc, httpx.TimeoutException): return 'transient_model_error'
    if isinstance(exc, httpx.ConnectError): return 'model_unavailable'
    status = getattr(exc, 'status_code', None)
    if status == 404 or isinstance(exc, (ConnectionError, OSError)):
        return 'model_unavailable'
    if status == 429 or (status and status >= 500):
        return 'transient_model_error'
    text = str(exc).lower()
    if 'citation' in text or 'source span' in text or 'claim support' in text:
        return 'citation_failure'
    if 'scope changed' in text or 'search again' in text or 'active authorized' in text:
        return 'stale_sources'
    return 'malformed_output'


def inspect_catalog(request, store):
    from .lexical import normalize

    builds = store.authorized_builds(request.groups, request.document_ids)
    equipment = {normalize(b['equipment_family']).replace('-', '').replace(' ', '') for b in builds}
    key = normalize(request.equipment or '').replace('-', '').replace(' ', '')
    return {'scope': store.scope_token(request.groups, request.document_ids),
            'accessible': bool(builds), 'equipment_known': bool(key and key in equipment)}


def catalog_result(scope, result):
    if result is None:
        return {'scope': scope, 'result': None}
    output = asdict(result)
    output['answer'] = result.answer.model_dump()
    return {'scope': scope, 'result': output}


def lookup_catalog_alarm(request, store, *, ticket_draft=False):
    from .answering import answer_alarm_action, answer_text_alarm
    from .photo_alarm import alarm_action_lookup, text_alarm_lookup, ticket_alarm_lookup

    lookup = (ticket_alarm_lookup if ticket_draft else text_alarm_lookup)(request.question)
    action = None if ticket_draft or lookup else alarm_action_lookup(request.question)
    if request.photo or not (lookup or action):
        raise WorkerFailure('invalid_operation')
    scope = store.scope_token(request.groups, request.document_ids)
    result = (answer_alarm_action if action else answer_text_alarm)(request, store, action or lookup)
    if scope != store.scope_token(request.groups, request.document_ids):
        raise WorkerFailure('stale_sources')
    return catalog_result(scope, result)


class MeteredOllama:
    """Count each chat attempt before sending it, including the one allowed retry."""
    def __init__(self, emit, remaining_calls, retries, generation_policy=None):
        from ollama import Client
        # The parent enforces the shorter cumulative request deadline by killing
        # this process. The transport timeout must not truncate an explicit lab run.
        self.client = Client(host=ollama_url(), timeout=600)
        self.emit, self.remaining, self.retry_budget = emit, remaining_calls, retries
        self.generation_policy = generation_policy or {'num_predict': 900}
        self.last_error = None

    def show(self, *args, **kwargs):
        try:
            return self.client.show(*args, **kwargs)
        except Exception as exc:
            self.last_error = 'model_unavailable'
            raise WorkerFailure(self.last_error) from exc

    def list(self):
        return self.client.list()

    def record_attempt(self, *, retry=False):
        if self.remaining <= 0:
            self.last_error = 'model_call_budget'
            raise WorkerFailure(self.last_error)
        self.remaining -= 1
        if retry:
            self.retry_budget -= 1
        self.emit({'event': 'model_call', 'retry': retry})

    def chat(self, **kwargs):
        kwargs['options'] = {**kwargs.get('options', {}), **self.generation_policy}
        allowed_retries = self.retry_budget
        for attempt in range(allowed_retries + 1):
            self.record_attempt(retry=bool(attempt))
            try:
                return self.client.chat(**kwargs)
            except Exception as exc:
                code = classify_error(exc)
                if code != 'transient_model_error' or attempt == allowed_retries:
                    self.last_error = code
                    raise WorkerFailure(code) from exc
        raise AssertionError('unreachable')

    def generate(self, **kwargs):
        # Phase 2 calls this only to unload weights (empty prompt, keep_alive=0).
        return self.client.generate(**kwargs)


def _demo_cloud_scope(store, request):
    from .cloud_text import DEMO_DOCUMENT, is_cloud_demo
    return request.document_ids == [DEMO_DOCUMENT] and any(
        is_cloud_demo(build) for build in store.authorized_builds(request.groups, request.document_ids)
    )


def _cloud_inspector(job, store, request, local, check_current):
    if (job.get('cloud_vision') and request.cloud_vision and request.photo and request.vision_model
            and _demo_cloud_scope(store, request)):
        from .cloud_vision import GeminiVisionClient
        return GeminiVisionClient(local, check_current, reviewed_photo=request.cloud_vision_review)
    return None


def perform(job, emit):
    """Run only the enumerated documentary and image stages."""
    import os
    if job.get('authenticated_principal') or os.environ.get('MAINTIDOC_IDENTITY_DB'):
        from .auth_boundary import authenticated_user
        from .workflow_contracts import Principal
        principal = Principal.model_validate(job.get('authenticated_principal'))
        authenticated_user(principal)
        from .auth_boundary import CURRENT_PRINCIPAL
        CURRENT_PRINCIPAL.set(principal)
        if sorted(job['request']['groups']) != sorted(principal.groups):
            raise WorkerFailure('invalid_operation')
    if job['stage'] == 'mcp':
        from .maintenance_client import call_maintenance
        from .maintenance_store import MaintenanceError
        from .workflow_contracts import Principal
        call = job['mcp']
        try:
            return call_maintenance(Path(call['database']), Principal.model_validate(call['principal']),
                                    job['request']['request_id'], call['operation'], call['arguments'], job['deadline'])
        except MaintenanceError as exc:
            raise WorkerFailure(exc.code) from exc
    from .storage import Store
    from .config import MODEL_LOCK
    from .embeddings import LocalEncoders
    from .ranking import RankingModels
    from .retrieval import RetrievalEngine, RetrievalBundle
    from .lexical import exact_codes, normalize
    from .answering import answer_request, answer_photo_alarm
    from .photo_alarm import photo_alarm_intent
    photo_ref = job.get('photo_ref') if job['stage'] != 'inspect' else None
    request = QuestionRequest(**job['request'], photo=Path(photo_ref).read_bytes() if photo_ref else None)
    if job['stage'] == 'glossary_lookup':
        from .glossary import answer_glossary
        with Store(Path(job['library']), catalog_only=True) as catalog:
            scope = catalog.scope_token(request.groups, request.document_ids)
            result = answer_glossary(request, catalog)
            if scope != catalog.scope_token(request.groups, request.document_ids):
                raise WorkerFailure('stale_sources')
            return catalog_result(scope, result)
    with Store(Path(job['library'])) as store:
        if job['stage'] == 'inspect':
            return inspect_catalog(request, store)
        if job['stage'] == 'alarm_lookup':
            return lookup_catalog_alarm(request, store, ticket_draft=job.get('ticket_draft', False))
        if job['stage'] in {'photo_check', 'procedure_lookup'}:
            scope = store.scope_token(request.groups, request.document_ids)

            def check_scope():
                if scope != store.scope_token(request.groups, request.document_ids):
                    raise WorkerFailure('stale_sources')

            if job['stage'] == 'photo_check':
                intent = photo_alarm_intent(request.question)
                if not request.photo or not intent:
                    raise WorkerFailure('invalid_operation')
                client = MeteredOllama(emit, job['remaining_calls'], job['remaining_retries'], job['generation_policy'])
                inspector = _cloud_inspector(job, store, request, client, check_scope)
                ocr_fallback = None
                if (job.get('cloud_ocr') and request.cloud_ocr and request.vision_model
                        and intent[0] == 'photo' and _demo_cloud_scope(store, request)):
                    from .cloud_ocr import OCRSpaceFallback
                    ocr_fallback = OCRSpaceFallback(check_scope)
                result = answer_photo_alarm(request, store, intent, client=inspector or client,
                    include_figure=job.get('include_figure', False), ocr_fallback=ocr_fallback,
                    on_stage=lambda name, status: emit({'event': 'stage', 'stage': name, 'status': status}))
                if inspector:
                    inspector.record_versions(result.versions)
                if ocr_fallback and ocr_fallback.outcome:
                    result.versions['ocr_space_outcome'] = ocr_fallback.outcome
                    if result.versions.get('photo_ocr') and ocr_fallback.outcome == 'completed':
                        result.versions['photo_ocr'] = 'ocr_space_engine2'
            else:
                subject = procedure_subject(request.question)
                if request.photo or not subject:
                    raise WorkerFailure('invalid_operation')
                result = answer_procedure(request, store, subject, job['evidence_policy'])
            check_scope()
            return catalog_result(scope, result)
        encoders, ranking = LocalEncoders(MODEL_LOCK), RankingModels()
        engine = RetrievalEngine(store, encoders, ranking)
        try:
            if job['stage'] == 'retrieve':
                bundle = engine.prepare(request)
                policy = job['evidence_policy']
                # Prefer complete exact-code table rows; retain original source identities.
                codes = exact_codes(request.question)
                text = [e for e in bundle.evidence if e['type'] != 'image']
                text.sort(key=lambda e: (e['type'] == 'table' and bool(codes & exact_codes(e['content']))), reverse=True)
                chosen, size = [], 0
                for evidence in text:
                    if len(chosen) >= policy['max_text_elements']:
                        break
                    if size + len(evidence['content']) <= policy['max_text_chars']:
                        chosen.append(evidence)
                        size += len(evidence['content'])
                if not request.photo and not codes and PROCEDURE_TERMS.search(normalize(request.question)):
                    elements = store.authorized_elements(request.groups, request.document_ids)
                    grouped = procedure_evidence(chosen, elements, policy)
                    if grouped is not chosen:
                        chosen = grouped
                        bundle.versions['procedure_context'] = 'adjacent-numbered-blocks-v1'
                images = bundle.images[:policy['max_images']]
                image_ids = {i['id'] for i in images}
                bundle.evidence = chosen + [e for e in bundle.evidence if e['type'] == 'image' and e['id'] in image_ids]
                bundle.images = [{k: v for k, v in i.items() if k != 'bytes'} for i in images]
                bundle.versions['workflow_evidence'] = policy['version']
                engine.assert_current(request, bundle)
                return asdict(bundle)
            if job['stage'] == 'answer':
                from .cloud_text import CloudTextClient

                bundle = RetrievalBundle(**job['bundle'])
                engine.assert_current(request, bundle)
                for image in bundle.images:
                    source = next(e for e in store.elements(image['build_id']) if e['id'] == image['id'])
                    image['bytes'] = store.asset_path(image['build_id'], source['asset']).read_bytes()
                local = MeteredOllama(emit, job['remaining_calls'], job['remaining_retries'], job['generation_policy'])
                cloud = (
                    job.get('cloud_documentary') and request.cloud_text
                    and (not request.photo or request.vision_model) and _demo_cloud_scope(store, request)
                )

                def check_current():
                    engine.assert_current(request, bundle)

                inspector = _cloud_inspector(job, store, request, local, check_current)
                context = CloudTextClient(local, check_current) if cloud else contextlib.nullcontext(local)
                local_attempts = []

                def report_stage(name, status):
                    emit({'event': 'stage', 'stage': name, 'status': status})
                    if not cloud and status == 'completed' and name in {'generation', 'review'}:
                        local_attempts.append({'stage': name, 'provider': 'Ollama',
                                               'model': request.model, 'outcome': 'completed'})

                with context as client:
                    result = answer_request(engine, request, bundle, client=client, vision_client=inspector or local,
                                            on_stage=report_stage)
                    if inspector:
                        inspector.record_versions(result.versions)
                    if cloud:
                        result.versions['model_attempts'] = client.trace
                        for attempt in client.trace:
                            if attempt['stage'] == 'generation' and attempt['outcome'] == 'completed':
                                result.versions['model'] = attempt['model']
                    elif local_attempts:
                        result.versions['model_attempts'] = local_attempts
                if client.last_error:
                    raise WorkerFailure(client.last_error)
                if result.error and not result.verification:
                    raise WorkerFailure(classify_error(ValueError(result.error)))
                output = asdict(result)
                output['answer'] = result.answer.model_dump()
                output['versions']['workflow_generation'] = job['generation_policy']
                return output
            raise WorkerFailure('invalid_operation')
        finally:
            encoders.release()
            ranking.release()


def main():
    protocol = sys.stdout
    def emit(message):
        protocol.write(json.dumps(message, ensure_ascii=False) + '\n')
        protocol.flush()
    try:
        job = json.loads(sys.stdin.readline())
        with contextlib.redirect_stdout(sys.stderr):
            result = perform(job, emit)
        emit({'event': 'result', 'value': result})
    except Exception as exc:
        code = classify_error(exc)
        if 'Cannot connect to Qdrant' in str(exc) or 'metadata database' in str(exc):
            code = 'storage_unavailable'
        emit({'event': 'failure', 'code': code})


if __name__ == '__main__':
    main()
