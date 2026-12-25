"""Traces go to a loopback server; no request reaches LangSmith."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
from typing import TypedDict

import pytest
from langgraph.graph import END, START, StateGraph

from maintidoc import observability

SECRET = 'QUESTION-CONFIDENTIELLE'


class State(TypedDict):
    question: str


def run_graph(fail=False):
    def step(state):
        if fail:
            raise ValueError(SECRET)
        return {'question': state['question'] + ' ok'}
    builder = StateGraph(State)
    builder.add_node('etape_visible', step)
    builder.add_edge(START, 'etape_visible')
    builder.add_edge('etape_visible', END)
    with observability.workflow_tracing() as callbacks:
        config = {'callbacks': callbacks, 'configurable': {'thread_id': SECRET}, 'metadata': {'note': SECRET}}
        return builder.compile().invoke({'question': SECRET}, config)


@pytest.fixture
def received(monkeypatch, tmp_path):
    bodies = []

    class Handler(BaseHTTPRequestHandler):
        def _reply(self):
            if self.headers.get('Transfer-Encoding') == 'chunked':
                body = b''
                while size := int(self.rfile.readline(), 16):
                    body += self.rfile.read(size)
                    self.rfile.readline()
                self.rfile.readline()
            else:
                body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
            bodies.append(body)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{}')
        do_GET = do_POST = do_PATCH = _reply

        def log_message(self, *args):
            pass

    server = HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(observability, 'PROJECT_ROOT', tmp_path)
    monkeypatch.delenv('MAINTIDOC_IDENTITY_DB', raising=False)
    monkeypatch.setenv('LANGSMITH_DISABLE_RUN_COMPRESSION', 'true')
    monkeypatch.setenv('LANGSMITH_TRACING', 'true')
    monkeypatch.setenv('LANGSMITH_API_KEY', 'test-key')
    monkeypatch.setenv('LANGSMITH_ENDPOINT', f'http://127.0.0.1:{server.server_port}')
    observability._client.cache_clear()
    yield bodies
    observability._client.cache_clear()
    server.shutdown()
    server.server_close()


def flush():
    settings = observability.langsmith_settings()
    observability._client(settings['api_key'], settings['endpoint']).flush()


@pytest.mark.parametrize('fail', [False, True])
def test_trace_has_steps_but_no_content(received, fail):
    if fail:
        with pytest.raises(ValueError):
            run_graph(fail=True)
    else:
        assert run_graph()['question'] == SECRET + ' ok'
    flush()
    sent = b''.join(received)
    assert b'etape_visible' in sent
    assert SECRET.encode() not in sent
    assert (b'ValueError' in sent) is fail


@pytest.mark.parametrize(('name', 'value'), [('LANGSMITH_API_KEY', ''), ('LANGSMITH_TRACING', 'false')])
def test_nothing_is_sent_without_key_or_when_disabled(received, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    run_graph()
    assert observability.langsmith_settings() is None and not received


def test_incident_block_disables_tracing(received, monkeypatch):
    monkeypatch.setattr(observability, 'provider_suspended', lambda provider: provider == 'LangSmith')
    run_graph()
    assert not received


def test_settings_come_from_dotenv(received, monkeypatch, tmp_path):
    for name in ('LANGSMITH_TRACING', 'LANGSMITH_API_KEY', 'LANGSMITH_ENDPOINT'):
        monkeypatch.delenv(name)
    monkeypatch.delenv('LANGSMITH_PROJECT', raising=False)
    (tmp_path / '.env').write_text('LANGSMITH_TRACING=true\nLANGSMITH_API_KEY=from-file\n')
    assert observability.langsmith_settings() == {
        'api_key': 'from-file', 'project': 'maintidoc-san', 'endpoint': 'https://api.smith.langchain.com'}


def test_exported_variables_cannot_enable_the_unredacted_tracer(received, monkeypatch):
    """Telegram exports .env; without our key LangChain must stay silent too."""
    monkeypatch.setenv('LANGSMITH_API_KEY', '')
    monkeypatch.setenv('LANGCHAIN_API_KEY', 'other-key')
    monkeypatch.setenv('LANGCHAIN_TRACING_V2', 'true')
    from langsmith import utils
    utils.get_env_var.cache_clear()
    run_graph()
    utils.get_env_var.cache_clear()
    assert not received


def test_full_content_is_an_explicit_nested_demo_mode(received):
    from langsmith import trace
    with observability.full_content_tracing() as client:
        with trace('racine') as root:
            run_graph()
        client.flush()
    sent = b''.join(received)
    assert SECRET.encode() in sent and b'etape_visible' in sent
    # The graph is a child of the demo root, not a second trace.
    assert sent.count(str(root.id).encode()) > 2
    received.clear()
    run_graph()
    flush()
    assert SECRET.encode() not in b''.join(received)


def test_full_content_is_refused_with_accounts(received, monkeypatch, tmp_path):
    monkeypatch.setattr(observability, 'provider_suspended', lambda provider: False)
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB', str(tmp_path / 'identity.sqlite3'))
    with pytest.raises(RuntimeError, match='sans comptes'):
        with observability.full_content_tracing():
            pass
    assert not received
