"""UI smoke checks open real persistent fixtures without loading model weights."""
import pymupdf
import pytest
from streamlit.testing.v1 import AppTest

from maintidoc import ui
from maintidoc.contracts import QuestionRequest
from maintidoc.service import ingest
from maintidoc.storage import Store


class FixtureEncoders:
    def descriptors(self):
        return {kind: {"name": f"synthetic-{kind}", "revision": "fixture-v1", "dimensions": 2,
                       "normalized": True} for kind in ("text", "image")}

    def encode_texts(self, texts):
        return [[1.0, 0.0] for _ in texts]

    def encode_images(self, paths):
        return [[0.0, 1.0] for _ in paths]


@pytest.fixture
def local_ui(tmp_path, monkeypatch):
    monkeypatch.delenv('MAINTIDOC_IDENTITY_DB', raising=False)
    library = tmp_path / "library"
    monkeypatch.setattr(ui, "DATA_ROOT", library)
    monkeypatch.setattr(ui, "load_manifest", lambda: [])
    def forbidden_model_load(*args, **kwargs):
        raise AssertionError("UI inventory must not load or provision an encoder")
    monkeypatch.setattr(ui, "encoders", forbidden_model_load)
    ui.library.clear()
    yield library
    ui.library(str(library)).close()
    ui.library.clear()


def test_empty_library_explains_ingestion_without_models(local_ui):
    app = AppTest.from_string("from maintidoc.ui import _render\n_render(offline_demo=True)", default_timeout=20).run()
    assert not app.exception
    assert any("Aucun document actif accessible" in message.value for message in app.info)
    assert len(app.selectbox) == 0


def test_vision_mode_explains_answer_and_helper_models(local_ui):
    app = AppTest.from_string("from maintidoc.ui import _render\n_render(offline_demo=True)", default_timeout=20).run()
    assert app.text_input[0].value == QuestionRequest(question='AL-01 ?').model
    app.radio[0].set_value('Vision').run()
    assert app.text_input[0].label == 'Modèle de réponse Ollama'
    assert app.text_input[0].value == QuestionRequest(question='AL-01 ?').model
    assert any('inspectée séparément' in caption.value for caption in app.caption)
    app.text_input[0].set_value('maintidoc-qwen3-vl:2b').run()
    assert any('appelé automatiquement' in warning.value for warning in app.warning)


def test_persisted_inventory_renders_without_models(local_ui, tmp_path):
    source = tmp_path / "source.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40, 60), "Fictional source used only in the UI test.")
        pdf.save(source)
    with Store(local_ui) as store:
        ingest(store, {"document_id": "UI-FIXTURE", "revision": "1", "source": str(source),
                       "equipment_family": "synthetic", "allowed_groups": ["san-demo"]}, FixtureEncoders())
    app = AppTest.from_string("from maintidoc.ui import _render\n_render(offline_demo=True)", default_timeout=20).run()
    assert not app.exception
    assert app.selectbox[0].value["document_id"] == "UI-FIXTURE"
    assert any("SHA-256" in caption.value for caption in app.caption)
    assert len(app.dataframe) == 1


def test_vision_option_is_visible_when_gemini_is_not_authorized(monkeypatch):
    monkeypatch.setattr(ui,'provider_allowed',lambda *args, **kwargs: False)
    app = AppTest.from_string('from maintidoc.ui import _vision_option\n_vision_option(authenticated=True)').run()
    options = app.radio[0].options
    assert app.radio[0].value == 'Qwen3-VL local'
    assert 'Gemini 3.5 Flash-Lite → Qwen3-VL local' in options
    app.radio[0].set_value(options[1]).run()
    assert not app.exception
    assert any('attend l’autorisation du prestataire' in item.value for item in app.info)
