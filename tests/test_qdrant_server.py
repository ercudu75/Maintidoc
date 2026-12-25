"""Server boundary checks; optional real-Docker tests use disposable namespaces."""
import os
import shutil
import pytest
from maintidoc import storage
from maintidoc.migration import migrate_qdrant
from maintidoc.storage import Store
from test_storage import publish


def server_url():
    value = os.environ.get('MAINTIDOC_TEST_QDRANT_URL')
    if not value:
        pytest.skip('Set MAINTIDOC_TEST_QDRANT_URL to run real Docker integration checks.')
    return value


def remove_collections(store):
    for collection in store.qdrant.get_collections().collections:
        if collection.name.startswith(store.namespace + '_'):
            store.qdrant.delete_collection(collection.name)


def test_server_connection_failure_does_not_create_embedded_fallback(tmp_path, monkeypatch):
    calls = []
    class Unavailable:
        def __init__(self, **kwargs): calls.append(kwargs)
        def get_collections(self): raise OSError('connection refused')
        def close(self): pass
    monkeypatch.setattr(storage, 'QdrantClient', Unavailable)
    with pytest.raises(RuntimeError, match='docker compose up'):
        Store(tmp_path, url='http://127.0.0.1:6333')
    assert calls == [{'url': 'http://127.0.0.1:6333', 'timeout': 15}]
    assert not (tmp_path / 'qdrant').exists()


def test_docker_libraries_are_isolated_and_namespace_survives_relocation(tmp_path):
    url = server_url()
    a = Store(tmp_path / 'a', url=url)
    b = Store(tmp_path / 'b', url=url)
    try:
        build_a = publish(a, tmp_path)
        build_b = publish(b, tmp_path)
        assert a.namespace != b.namespace
        assert {h['build_id'] for h in a.search([1, 0, 0], 'text', ['lab'])} == {build_a}
        assert {h['build_id'] for h in b.search([1, 0, 0], 'text', ['lab'])} == {build_b}
        assert a.search([1, 0, 0], 'text', ['unauthorized']) == []
        namespace = a.namespace
        a.close()
        shutil.copytree(tmp_path / 'a', tmp_path / 'moved-a')
        with Store(tmp_path / 'moved-a', url=url) as restored:
            assert restored.namespace == namespace
            assert restored.search([1, 0, 0], 'text', ['lab'])[0]['build_id'] == build_a
    finally:
        remove_collections(b)
        b.close()
        # Close is idempotent; cleanup uses a fresh client after the relocation check.
        a.close()
        with Store(tmp_path / 'a', url=url) as cleanup:
            remove_collections(cleanup)


def test_docker_migration_preserves_ids_history_and_is_rerunnable(tmp_path, monkeypatch):
    url = server_url()
    root = tmp_path / 'library'
    with Store(root, url=':local:') as source:
        old = publish(source, tmp_path)
        active = publish(source, tmp_path, revision='2', text='new')
        original = source.asset_path(old, 'original.pdf').read_bytes()
    monkeypatch.setenv('MAINTIDOC_QDRANT_URL', url)
    with Store(root) as target:
        try:
            first = migrate_qdrant(root)
            second = migrate_qdrant(root)
            assert first['copied'] == second['copied'] == 2
            assert target.search([1, 0, 0], 'text', ['lab'])[0]['build_id'] == active
            assert target.inventory()[0]['build_count'] == 2
            assert target.asset_path(old, 'original.pdf').read_bytes() == original
            target.rollback('A', old)
            assert target.search([1, 0, 0], 'text', ['lab'])[0]['build_id'] == old
            target.deactivate('A')
            assert target.search([1, 0, 0], 'text', ['lab']) == []
            assert (root / 'qdrant/meta.json').is_file()
        finally:
            remove_collections(target)
