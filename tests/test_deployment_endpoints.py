"""Keep the default native Ollama endpoint and support the Kiri host bridge."""
import pytest

from maintidoc.config import ollama_url


def test_ollama_defaults_to_native_loopback(monkeypatch):
    monkeypatch.delenv('MAINTIDOC_OLLAMA_URL', raising=False)
    assert ollama_url() == 'http://127.0.0.1:11434'


def test_ollama_accepts_kiri_host_bridge(monkeypatch):
    monkeypatch.setenv('MAINTIDOC_OLLAMA_URL', 'http://host.docker.internal:11434/')
    assert ollama_url() == 'http://host.docker.internal:11434'


@pytest.mark.parametrize('value', ['file:///tmp/socket', 'http://user@example.org', 'http://localhost/api/version',
                                   'http://localhost:0', 'http://localhost?query=test'])
def test_ollama_requires_an_http_origin(monkeypatch, value):
    monkeypatch.setenv('MAINTIDOC_OLLAMA_URL', value)
    with pytest.raises(ValueError):
        ollama_url()
