"""Optional LangSmith traces of the LangGraph workflow, without user content.

Only step names, durations, statuses and exception types leave the machine.
Questions, answers, evidence, photos, metadata and error messages stay local.
A local demo can opt in to full content with full_content_tracing(); no
environment variable enables it and authenticated deployments refuse it.
"""
from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import logging
import os
import re

from dotenv import dotenv_values
from langsmith import Client
from langsmith.run_helpers import get_current_run_tree, tracing_context

from .config import PROJECT_ROOT
from .provider_policy import provider_suspended

DEFAULT_ENDPOINT = 'https://api.smith.langchain.com'
DEFAULT_PROJECT = 'maintidoc-san'
logger = logging.getLogger(__name__)
_full_content = ContextVar('maintidoc_full_content_tracing', default=None)


def _error_type(error):
    """Keep the exception class; its message and traceback can quote user data."""
    if not error:
        return error
    match = re.match(r'[A-Za-z_][\w.]*', str(error))
    return match.group() if match else 'Error'


class ContentFreeClient(Client):
    def create_run(self, *args, **kwargs):
        if 'error' in kwargs:
            kwargs['error'] = _error_type(kwargs['error'])
        return super().create_run(*args, **kwargs)

    def update_run(self, *args, **kwargs):
        if 'error' in kwargs:
            kwargs['error'] = _error_type(kwargs['error'])
        return super().update_run(*args, **kwargs)


def langsmith_settings() -> dict[str, str] | None:
    """Read .env without exporting it; exported values have priority."""
    values = dotenv_values(PROJECT_ROOT / '.env', interpolate=False)
    read = lambda name: (os.environ[name] if name in os.environ else values.get(name) or '').strip()
    key = read('LANGSMITH_API_KEY')
    if read('LANGSMITH_TRACING').lower() != 'true' or not key or provider_suspended('LangSmith'):
        return None
    return {'api_key': key, 'project': read('LANGSMITH_PROJECT') or DEFAULT_PROJECT,
            'endpoint': read('LANGSMITH_ENDPOINT') or DEFAULT_ENDPOINT}


@lru_cache(maxsize=1)
def _client(api_key: str, endpoint: str) -> Client:
    return ContentFreeClient(api_url=endpoint, api_key=api_key, hide_inputs=True, hide_outputs=True,
                             hide_metadata=True, omit_traced_runtime_info=True)


@contextmanager
def full_content_tracing():
    """Send complete inputs and outputs for a local demo on the fictional manual."""
    if os.environ.get('MAINTIDOC_IDENTITY_DB'):
        raise RuntimeError('La trace complète est réservée à la démo locale sans comptes.')
    settings = langsmith_settings()
    if not settings:
        raise RuntimeError('Renseigner LANGSMITH_API_KEY et LANGSMITH_TRACING=true dans .env.')
    client = Client(api_url=settings['endpoint'], api_key=settings['api_key'],
                    hide_inputs=False, hide_outputs=False, hide_metadata=False)
    token = _full_content.set(client)
    try:
        with tracing_context(enabled=True, client=client, project_name=settings['project']):
            yield client
    finally:
        _full_content.reset(token)
        client.flush(timeout=30)


@contextmanager
def workflow_tracing():
    """Yield callbacks and block LangChain's automatic, unredacted env-based tracer."""
    callbacks, context = [], {'enabled': False}
    try:
        if settings := langsmith_settings():
            from langchain_core.tracers.langchain import LangChainTracer
            full = None if os.environ.get('MAINTIDOC_IDENTITY_DB') else _full_content.get()
            client = full or _client(settings['api_key'], settings['endpoint'])
            callbacks.append(LangChainTracer(project_name=settings['project'], client=client))
            # An explicit tracer replaces the automatic one; both use this client.
            context = {'enabled': True, 'client': client, 'project_name': settings['project'],
                       'parent': get_current_run_tree() if full else False}
    except Exception as exc:
        # Observability must never prevent a maintenance answer.
        logger.warning('LangSmith tracing unavailable (%s).', type(exc).__name__)
    with tracing_context(**context):
        yield callbacks
