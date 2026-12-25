"""Unit/lifecycle tests retain isolated embedded databases, without Docker."""
import pytest


@pytest.fixture(autouse=True)
def isolated_vector_backend(monkeypatch):
    monkeypatch.setenv('MAINTIDOC_QDRANT_URL', ':local:')
    # A real key in .env must never make the test suite send traces.
    monkeypatch.setenv('LANGSMITH_TRACING', 'false')
