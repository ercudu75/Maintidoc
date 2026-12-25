"""Storage lifecycle checks use real local Qdrant with small synthetic vectors."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from maintidoc.storage import Store


ENCODERS = {
    "text": {"name": "synthetic-text", "revision": "test-v1", "dimensions": 3, "normalized": True},
    "image": {"name": "synthetic-image", "revision": "test-v1", "dimensions": 2, "normalized": True},
}


def stage(store, tmp_path, doc="A", revision="1", text="synthetic manual", groups=None, encoders=None):
    source = tmp_path / f"source-{doc}-{revision}.pdf"
    source.write_bytes(text.encode())
    spec = {"document_id": doc, "revision": revision, "source": source.name,
            "equipment_family": "fictional", "allowed_groups": groups or ["lab"]}
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    fingerprint = f"{sha}-{revision}"
    build = store.start_build(spec, sha, fingerprint, encoders or ENCODERS)
    evidence = [{"id": f"{doc}:{revision}:P1-TEXT", "page": 1, "type": "text", "text": text, "bbox": [0, 0, 10, 10]}]
    return build, source, evidence, {"text": [[1.0, 0.0, 0.0]], "image": []}


def publish(store, tmp_path, **kwargs):
    build, source, evidence, vectors = stage(store, tmp_path, **kwargs)
    store.publish(build, evidence, vectors, source, report={"page_count": 1, "warnings": []})
    return build


def test_restart_and_identical_build_reuse(tmp_path):
    root = tmp_path / "library"
    with Store(root) as store:
        build = publish(store, tmp_path)
        metadata = store.get_build(build)
        assert store.matching_build("A", metadata["fingerprint"])["build_id"] == build
        assert metadata["extraction_report"]["page_count"] == 1
        assert store.inventory()[0]["build_count"] == 1
    script = """
import json,sys
from pathlib import Path
from maintidoc.storage import Store
with Store(Path(sys.argv[1])) as store:
 print(json.dumps(store.search([1,0,0], 'text', ['lab'])))
"""
    result = subprocess.run([sys.executable, "-c", script, str(root)], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)[0]["build_id"] == build


def test_failure_preserves_old_active_build_and_cleanup(tmp_path, monkeypatch):
    with Store(tmp_path / "library") as store:
        old = publish(store, tmp_path)
        new, source, elements, vectors = stage(store, tmp_path, revision="2", text="new")
        original = store.qdrant.upsert
        monkeypatch.setattr(store.qdrant, "upsert", lambda **kwargs: (_ for _ in ()).throw(RuntimeError("simulated disk failure")))
        with pytest.raises(RuntimeError, match="simulated disk failure"):
            store.publish(new, elements, vectors, source)
        assert store.get_build(new)["status"] == "failed"
        monkeypatch.setattr(store.qdrant, "upsert", original)
        assert store.search([1, 0, 0], "text", ["lab"])[0]["build_id"] == old
        assert store.cleanup_failed()["removed_builds"] == [new]
        assert not (store.root / "builds" / new).exists()
        assert store.get_build(new)["status"] == "cleaned"


def test_successful_update_and_rollback(tmp_path):
    with Store(tmp_path / "library") as store:
        old = publish(store, tmp_path)
        token = store.scope_token(["lab"])
        new = publish(store, tmp_path, revision="2", text="new")
        assert store.scope_token(["lab"]) != token
        hits = store.search([1, 0, 0], "text", ["lab"])
        assert {h["build_id"] for h in hits} == {new}
        store.set_groups("A", ["private"])
        store.rollback("A", old)
        assert store.search([1, 0, 0], "text", ["lab"]) == []
        assert store.search([1, 0, 0], "text", ["private"])[0]["build_id"] == old


def test_same_page_different_documents_and_acl_changes(tmp_path):
    with Store(tmp_path / "library") as store:
        publish(store, tmp_path)
        publish(store, tmp_path, doc="B", groups=["private"])
        assert [h["document_id"] for h in store.search([1, 0, 0], "text", ["lab"])] == ["A"]
        both = store.search([1, 0, 0], "text", ["lab", "private"])
        assert len({h["id"] for h in both}) == 2
        assert store.search([1, 0, 0], "text", ["lab"], document_ids=["B"]) == []
        token = store.scope_token(["lab"])
        store.set_groups("A", ["private"])
        assert store.scope_token(["lab"]) != token
        assert store.search([1, 0, 0], "text", ["lab"]) == []
        assert store.search([1, 0, 0], "text", []) == []


def test_deactivation_and_reactivation(tmp_path):
    with Store(tmp_path / "library") as store:
        build = publish(store, tmp_path)
        fingerprint = store.get_build(build)["fingerprint"]
        store.deactivate("A")
        assert store.matching_build("A", fingerprint) is None
        assert store.search([1, 0, 0], "text", ["lab"]) == []
        store.rollback("A", build)
        assert store.matching_build("A", fingerprint)["build_id"] == build


def test_dimension_and_immutable_source_validation(tmp_path):
    with Store(tmp_path / "library") as store:
        publish(store, tmp_path)
        with pytest.raises(ValueError, match="dimension mismatch"):
            store.search([1, 0], "text", ["lab"])
        with pytest.raises(ValueError, match="different source bytes"):
            stage(store, tmp_path, text="changed source same revision")
        new, source, elements, vectors = stage(store, tmp_path, revision="2")
        vectors["text"] = [[1, 0]]
        with pytest.raises(ValueError, match="dimension mismatch"):
            store.publish(new, elements, vectors, source)
        assert store.get_build(new)["status"] == "failed"
        assert store.inventory()[0]["revision"] == "1"


def test_profiles_cannot_mix(tmp_path):
    with Store(tmp_path / "library") as store:
        publish(store, tmp_path)
        encoders = {**ENCODERS, "text": {**ENCODERS["text"], "revision": "test-v2"}}
        publish(store, tmp_path, doc="B", encoders=encoders)
        with pytest.raises(ValueError, match="different encoder profiles"):
            store.search([1, 0, 0], "text", ["lab"])
        assert len(store.search([1, 0, 0], "text", ["lab"], document_ids=["A"])) == 1


def test_image_original_copy_and_path_guard(tmp_path):
    with Store(tmp_path / "library") as store:
        build, source, elements, vectors = stage(store, tmp_path)
        original = tmp_path / "figure.png"
        original.write_bytes(b"synthetic-image-bytes")
        elements.append({"id": "A:1:P1-IMG", "page": 1, "type": "image", "text": "", "asset": str(original)})
        vectors["image"] = [[1, 0]]
        store.publish(build, elements, vectors, source)
        hit = store.search([1, 0], "image", ["lab"])[0]
        assert not Path(hit["asset"]).is_absolute()
        assert store.asset_path(build, hit["asset"]).read_bytes() == original.read_bytes()
        assert store.asset_path(build, "original.pdf").read_bytes() == source.read_bytes()
        with pytest.raises(ValueError, match="escapes"):
            store.asset_path(build, "../../catalog.sqlite3")


def test_staging_build_invisible_and_explicit_recovery(tmp_path):
    with Store(tmp_path / "library") as store:
        old = publish(store, tmp_path)
        staged, *_ = stage(store, tmp_path, revision="2")
        assert store.search([1, 0, 0], "text", ["lab"])[0]["build_id"] == old
    with Store(tmp_path / "library") as store:
        assert store.cleanup_failed()["removed_builds"] == [staged]
        assert store.search([1, 0, 0], "text", ["lab"])[0]["build_id"] == old


def test_local_store_lock_has_actionable_error(tmp_path):
    with Store(tmp_path / "library"):
        with pytest.raises(RuntimeError, match="Stop the other MaintiDoc"):
            Store(tmp_path / "library")


def test_policy_change_during_ingestion_cannot_restore_old_access(tmp_path):
    with Store(tmp_path / "library") as store:
        publish(store, tmp_path)
        new, source, elements, vectors = stage(store, tmp_path, revision="2")
        store.set_groups("A", ["private"])
        with pytest.raises(ValueError, match="changed while this build was staging"):
            store.publish(new, elements, vectors, source)
        assert store.search([1, 0, 0], "text", ["lab"]) == []
        assert store.search([1, 0, 0], "text", ["private"])[0]["revision"] == "1"
