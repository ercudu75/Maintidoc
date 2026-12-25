"""Deadline/cancellation boundary for fixed Phase 2 subprocess operations."""
from __future__ import annotations
import json
import os
from pathlib import Path
import selectors
import sqlite3
import subprocess
import sys
import tempfile
import time
from .config import PROJECT_ROOT
from .workflow_worker import WorkerFailure
from .cloud_text import CLOUD_KEY_NAMES, OCR_SPACE_KEY, configured_cloud_keys


class ProcessBackend:
    """Kill the child and close its inference connection at the request deadline.

    The parent retains counters/checkpoints. No uncancellable Python worker thread
    is left running retrieval or generation after a timeout.
    """
    def __init__(self, library: Path, *, command=None, cloud_keys=None):
        self.library = str(Path(library).resolve())
        self.command = command or [sys.executable, '-m', 'maintidoc.workflow_worker']
        self._cloud_keys = cloud_keys or {}

    def current_scope(self, state, principal):
        from .storage import Store
        from .auth_boundary import principal_context
        with principal_context(principal), Store(Path(self.library)) as store:
            return store.scope_token(principal.groups, state['request'].get('document_ids'))

    def run(self, stage, state, deadline, cancelled, event):
        if stage not in {'inspect', 'retrieve', 'answer', 'photo_check', 'alarm_lookup', 'procedure_lookup', 'glossary_lookup', 'mcp'}:
            raise WorkerFailure('invalid_operation')
        job = {'stage': stage, 'library': self.library, 'request': state['request'],
               'authenticated_principal': state.get('authenticated_principal'),
               'photo_ref': state.get('photo_ref'), 'bundle': state.get('bundle'),
               'remaining_calls': state['limits']['model_calls'] - state['calls'],
               'remaining_retries': max(0, state['limits']['transient_retries'] - state['retries']),
               'evidence_policy': state['evidence_policy'], 'generation_policy': state['generation_policy']}
        if stage == 'mcp':
            job.update(mcp=state['mcp_job'], deadline=deadline)
        elif stage == 'photo_check':
            job['include_figure'] = state.get('include_figure', False)
        elif stage == 'alarm_lookup':
            job['ticket_draft'] = state.get('intent') == 'ticket_draft'
        env = {**os.environ, 'PYTHONPATH': str(PROJECT_ROOT / 'src') + os.pathsep + os.environ.get('PYTHONPATH', '')}
        for name in (*CLOUD_KEY_NAMES, OCR_SPACE_KEY):
            env.pop(name, None)
        if state.get('intent') == 'document_question' and stage in {'answer', 'photo_check'}:
            cloud_text = stage == 'answer' and job['request'].get('cloud_text')
            cloud_vision = (stage in {'answer', 'photo_check'} and bool(job['photo_ref'])
                            and job['request'].get('cloud_vision') and job['request'].get('vision_model'))
            cloud_ocr = (stage == 'photo_check' and bool(job['photo_ref'])
                         and job['request'].get('cloud_ocr') and job['request'].get('vision_model'))
            if cloud_text or cloud_vision or cloud_ocr:
                configured = configured_cloud_keys()
                keys = {**self._cloud_keys, **configured}
                # An authenticated upload must use the configured service account.
                if job.get('authenticated_principal') and not configured.get('GEMINI_API_KEY'):
                    cloud_vision = False
                job.update(cloud_documentary=bool(cloud_text), cloud_vision=bool(cloud_vision),
                           cloud_ocr=bool(cloud_ocr))
                names = set(CLOUD_KEY_NAMES) if cloud_text else set()
                if cloud_vision:
                    names.add('GEMINI_API_KEY')
                if cloud_ocr:
                    names.add(OCR_SPACE_KEY)
                env.update({name: keys[name] for name in names if keys.get(name)})
        # A regular anonymous input file avoids blocking on a pipe while the
        # child imports libraries. Read stdout nonblocking, including partial lines.
        input_file = tempfile.TemporaryFile(mode='w+t')
        input_file.write(json.dumps(job) + '\n')
        input_file.seek(0)
        child = subprocess.Popen(self.command, stdin=input_file, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, env=env, cwd=PROJECT_ROOT)
        os.set_blocking(child.stdout.fileno(), False)
        selector = selectors.DefaultSelector()
        try:
            selector.register(child.stdout, selectors.EVENT_READ)
            buffer = b''
            while True:
                if cancelled():
                    raise WorkerFailure('cancelled')
                if time.monotonic() >= deadline:
                    raise WorkerFailure('deadline_exceeded')
                if selector.select(timeout=min(.05, max(0, deadline - time.monotonic()))):
                    chunk = os.read(child.stdout.fileno(), 65536)
                    if not chunk:
                        raise WorkerFailure('worker_failed')
                    buffer += chunk
                    if len(buffer) > 2_000_000: raise WorkerFailure('worker_failed')
                    while b'\n' in buffer:
                        line, buffer = buffer.split(b'\n', 1)
                        message = json.loads(line)
                        if message['event'] in {'model_call', 'stage'}:
                            event(message)
                        elif message['event'] == 'failure':
                            raise WorkerFailure(message['code'])
                        elif message['event'] == 'result':
                            return message['value']
        finally:
            selector.close()
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=.3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=.3)
            child.stdout.close()
            input_file.close()


class CatalogAlarmBackend(ProcessBackend):
    """Read an exact spoken-camera alarm from SQLite within the workflow budget."""

    def run(self, stage, state, deadline, cancelled, event):
        from .photo_alarm import alarm_action_lookup, text_alarm_lookup

        question = state['request']['question']

        if (stage not in {'inspect', 'alarm_lookup'} or state.get('photo_ref')
                or state.get('intent') not in {None, 'document_question'}
                or not (text_alarm_lookup(question) or alarm_action_lookup(question))):
            return super().run(stage, state, deadline, cancelled, event)

        from .auth_boundary import principal_context
        from .contracts import QuestionRequest
        from .storage import Store
        from .workflow_contracts import Principal
        from .workflow_worker import inspect_catalog, lookup_catalog_alarm

        def check_budget():
            if cancelled():
                raise WorkerFailure('cancelled')
            if time.monotonic() >= deadline:
                raise WorkerFailure('deadline_exceeded')

        check_budget()
        request = QuestionRequest.model_validate(state['request'])
        principal = Principal.model_validate(state['authenticated_principal'])
        try:
            with principal_context(principal), Store(Path(self.library), catalog_only=True,
                                                    timeout=max(0, min(.25, deadline - time.monotonic()))) as catalog:
                catalog.db.set_progress_handler(lambda: int(cancelled() or time.monotonic() >= deadline), 1000)
                operation = inspect_catalog if stage == 'inspect' else lookup_catalog_alarm
                result = operation(request, catalog)
        except sqlite3.Error as exc:
            check_budget()
            raise WorkerFailure('storage_unavailable') from exc
        check_budget()
        return result
