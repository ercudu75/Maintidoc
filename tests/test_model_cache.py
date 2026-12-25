"""Search models fall back to the project cache and never trigger a download."""
import huggingface_hub
import pytest

from maintidoc import embeddings
from maintidoc.workflow import ERROR_TEXT
from maintidoc.workflow_worker import classify_error

REVISION = 'a' * 40


def snapshot():
    return embeddings.local_snapshot('org/model', REVISION, allow_patterns=['*.json'], ignore_patterns=[])


@pytest.fixture
def calls(monkeypatch, tmp_path):
    seen, available = [], set()

    def download(name, *, cache_dir=None, local_files_only=False, **options):
        assert local_files_only and options['revision'] == REVISION
        place = 'project' if cache_dir else 'user'
        seen.append(place)
        if place not in available:
            raise FileNotFoundError(name)
        return place
    monkeypatch.setattr(huggingface_hub, 'snapshot_download', download)
    monkeypatch.setattr(embeddings, 'PROJECT_CACHE', tmp_path)
    return seen, available


def test_user_cache_has_priority(calls):
    calls[1].update({'user', 'project'})
    assert snapshot() == 'user' and calls[0] == ['user']


def test_project_cache_is_the_fallback(calls):
    calls[1].add('project')
    assert snapshot() == 'project' and calls[0] == ['user', 'project']


def test_missing_models_have_a_specific_message(calls):
    with pytest.raises(embeddings.MissingModelError, match='provision --phase2') as caught:
        snapshot()
    assert classify_error(caught.value) == 'search_models_missing'
    assert 'modèles de recherche' in ERROR_TEXT['search_models_missing']
