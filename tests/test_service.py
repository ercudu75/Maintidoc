"""Exercise the orchestration with real PDFs/Qdrant and explicit synthetic encoders."""
from copy import deepcopy
import io

import pymupdf
import pytest
from PIL import Image

from maintidoc.extraction import extract_pdf
from maintidoc.service import evidence_for_pages, ingest, search
from maintidoc.storage import Store


class FakeEncoders:
    """Small deterministic vectors test lifecycle behavior, not semantic quality."""

    def __init__(self, revision="fixture-v1", fail=False):
        self.revision, self.fail, self.calls = revision, fail, []

    def descriptors(self):
        return {
            kind: {"name": f"synthetic-{kind}", "revision": self.revision,
                   "dimensions": 3, "normalized": True}
            for kind in ("text", "image")
        }

    def encode_texts(self, texts):
        self.calls.append("text")
        if self.fail:
            raise RuntimeError("simulated encoder failure")
        return [[1.0, 0.0, 0.0] for _ in texts]

    def encode_images(self, paths):
        self.calls.append("image")
        return [[0.0, 1.0, 0.0] for _ in paths]

    def query(self, text, modality):
        self.calls.append(f"query:{modality}")
        return [1.0, 0.0, 0.0] if modality == "text" else [0.0, 1.0, 0.0]


def make_spec(tmp_path, document="A", revision="1", text="Fictional alarm AL-01: inspect documentation."):
    path = tmp_path / f"{document}-{revision}.pdf"
    image = io.BytesIO()
    Image.new("RGB", (120, 90), "orange").save(image, format="PNG")
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 60), text)
        page.insert_image(pymupdf.Rect(40, 100, 160, 190), stream=image.getvalue())
        page.insert_text((40, 210), "FIG-01 : fictional indicator")
        pdf.save(path)
    return {"document_id": document, "revision": revision, "source": str(path),
            "equipment_family": "synthetic-test", "allowed_groups": ["san-demo"]}


def test_ingest_reuse_and_restart_preserves_real_pdf_evidence(tmp_path, monkeypatch):
    transcriptions = []

    def transcribe(image):
        transcriptions.append(image)
        return 'Étiquette de la figure'

    monkeypatch.setattr('maintidoc.extraction.ocr_figure', transcribe)
    spec = make_spec(tmp_path)
    encoders = FakeEncoders()
    with Store(tmp_path / "library") as store:
        first = ingest(store, spec, encoders)
        assert first["extraction_report"]["pages"] == 1
        assert first["extraction_report"]["counts"]["image"] == 1
        assert encoders.calls == ["text", "image"]
        encoders.calls.clear()
        scope_before = store.scope_token(["san-demo"], [spec["document_id"]])
        policy_before = store.inventory()[0]["policy_version"]
        reused = ingest(store, spec, encoders)
        assert reused == {"build_id": first["build_id"], "reused": True}
        assert encoders.calls == []
        assert store.inventory()[0]["build_count"] == 1
        assert store.scope_token(["san-demo"], [spec["document_id"]]) == scope_before, "An unchanged reimport must not invalidate retrieved evidence."
        assert store.inventory()[0]["policy_version"] == policy_before
    with Store(tmp_path / "library") as store:
        result = search(store, encoders, "AL-01", ["san-demo"], visual_query="orange")
        assert {p["build_id"] for p in result["pages"]} == {first["build_id"]}
        evidence, images = evidence_for_pages(store, result["pages"])
        assert any("AL-01" in item["content"] for item in evidence)
        assert images[0]["bytes"].startswith(b"\x89PNG")
        figure, = [e for e in store.elements(first["build_id"]) if e['type'] == 'image']
        assert figure['page'] == 1 and figure['figure_ocr'] == 'Étiquette de la figure'
        assert transcriptions == [images[0]["bytes"]]


def test_failed_embedding_retains_old_build_then_update_recovers(tmp_path):
    spec = make_spec(tmp_path)
    replacement = make_spec(tmp_path, revision="2", text="Updated fictional alarm AL-02.")
    with Store(tmp_path / "library") as store:
        old = ingest(store, spec, FakeEncoders())
        with pytest.raises(RuntimeError, match="previous active build retained.*simulated encoder failure"):
            ingest(store, replacement, FakeEncoders(fail=True))
        assert store.inventory()[0]["build_id"] == old["build_id"]
        assert {p["revision"] for p in search(store, FakeEncoders(), "alarm", ["san-demo"])["pages"]} == {"1"}
        failed = store.db.execute("SELECT build_id FROM builds WHERE status='failed'").fetchone()[0]
        assert store.cleanup_failed()["removed_builds"] == [failed]
        new = ingest(store, replacement, FakeEncoders())
        assert new["build_id"] != old["build_id"]
        assert {p["revision"] for p in search(store, FakeEncoders(), "alarm", ["san-demo"])["pages"]} == {"2"}


def test_reimport_acl_change_invalidates_scope_without_reembedding(tmp_path):
    spec = make_spec(tmp_path)
    with Store(tmp_path / "library") as store:
        original = ingest(store, spec, FakeEncoders())
        token = store.scope_token(["san-demo"], ["A"])
        revised_acl = {**spec, "allowed_groups": ["restricted"]}
        encoders = FakeEncoders()
        assert ingest(store, revised_acl, encoders)["build_id"] == original["build_id"]
        assert encoders.calls == []
        assert store.scope_token(["san-demo"], ["A"]) != token
        assert search(store, encoders, "alarm", ["san-demo"])["pages"] == []
        assert encoders.calls == []
        assert search(store, encoders, "alarm", ["restricted"])["pages"]


def test_same_page_in_two_documents_fuses_separately(tmp_path):
    with Store(tmp_path / "library") as store:
        for document in ("A", "B"):
            ingest(store, make_spec(tmp_path, document=document), FakeEncoders())
        result = search(store, FakeEncoders(), "alarm", ["san-demo"], visual_query="orange")
        assert {(p["document_id"], p["page"]) for p in result["pages"]} == {("A", 1), ("B", 1)}
        assert len(result["pages"]) == 2
        assert len({h["id"] for h in result["text_hits"]}) == len(result["text_hits"])


def test_missing_pdf_fails_before_creating_a_build(tmp_path):
    missing = tmp_path / "missing.pdf"
    with pytest.raises(FileNotFoundError, match="PDF does not exist"):
        extract_pdf(missing, "A", "1", tmp_path / "extracted")
    with Store(tmp_path / "library") as store:
        spec = {"document_id": "A", "revision": "1", "source": str(missing),
                "equipment_family": "synthetic", "allowed_groups": ["san-demo"]}
        with pytest.raises(FileNotFoundError):
            ingest(store, spec, FakeEncoders())
        assert store.inventory() == []


def test_profile_mismatch_rejected_before_query_embedding(tmp_path):
    with Store(tmp_path / "library") as store:
        ingest(store, make_spec(tmp_path), FakeEncoders())
        changed = FakeEncoders(revision="fixture-v2")
        with pytest.raises(ValueError, match="another encoder profile"):
            search(store, changed, "alarm", ["san-demo"])
        assert changed.calls == []


def test_corrupt_update_records_failure_and_keeps_existing_revision(tmp_path):
    with Store(tmp_path / "library") as store:
        spec = make_spec(tmp_path)
        original = ingest(store, spec, FakeEncoders())
        corrupt = tmp_path / "corrupt.pdf"
        corrupt.write_bytes(b"not a PDF")
        with pytest.raises(RuntimeError, match="Cannot open PDF"):
            ingest(store, {**spec, "revision": "2", "source": str(corrupt)}, FakeEncoders())
        assert store.inventory()[0]["build_id"] == original["build_id"]


def test_scope_change_during_two_branch_search_is_rejected(tmp_path):
    with Store(tmp_path / 'library') as store:
        ingest(store, make_spec(tmp_path), FakeEncoders())
        class ChangingEncoders(FakeEncoders):
            def query(self, text, modality):
                if modality == 'image':
                    store.set_groups('A', ['restricted'])
                return super().query(text, modality)
        with pytest.raises(RuntimeError, match='scope changed'):
            search(store, ChangingEncoders(), 'alarm', ['san-demo'], visual_query='orange')
