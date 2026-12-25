"""Model-cache contract checks without downloading model weights."""
import json
import sys
from types import SimpleNamespace
import pytest
from maintidoc.embeddings import LocalEncoders, MODELS, MODEL_FILES, IGNORED_FILES, provision


def test_provision_and_offline_load_use_same_file_selection(tmp_path, monkeypatch):
    calls = []
    def snapshot(*args, **kwargs):
        calls.append(kwargs)
        return str(tmp_path)
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace(
        HfApi=lambda: SimpleNamespace(model_info=lambda name: SimpleNamespace(sha='fixed-commit')),
        snapshot_download=snapshot))
    monkeypatch.setitem(sys.modules, 'sentence_transformers', SimpleNamespace(
        SentenceTransformer=lambda *args, **kwargs: SimpleNamespace(get_sentence_embedding_dimension=lambda: 1024)))
    lock = tmp_path / 'models.json'
    provision(lock)
    LocalEncoders(lock)._load('text')
    assert len(calls) == 3
    assert all(c['allow_patterns'] == MODEL_FILES and c['ignore_patterns'] == IGNORED_FILES for c in calls)
    assert calls[-1]['local_files_only'] is True
    assert all(c['revision'] == 'fixed-commit' for c in calls)


def test_missing_model_lock_has_explicit_provision_instruction(tmp_path):
    with pytest.raises(RuntimeError, match='maintidoc provision'):
        LocalEncoders(tmp_path / 'missing.json').descriptors()
