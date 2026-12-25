"""Capability routing keeps text-only models from claiming image evidence."""
from types import SimpleNamespace
import json
import pytest
from maintidoc.generation import generate_answer, validate_citations
from maintidoc.contracts import QuestionRequest

EVIDENCE = [{'id': 'doc:1:p5:table1', 'page': 5, 'type': 'table', 'content': 'AL-01: chemin FC dégradé.'},
            {'id': 'doc:1:p5:image1', 'page': 5, 'type': 'image', 'content': 'Original image'}]
IMAGES = [{'id': 'doc:1:p5:image1', 'bytes': b'fixture-image'}]


class FakeClient:
    def __init__(self, capabilities):
        self.capabilities = capabilities
        self.request = None
    def show(self, model):
        return SimpleNamespace(capabilities=self.capabilities)
    def chat(self, **kwargs):
        self.request = kwargs
        return SimpleNamespace(message=SimpleNamespace(content='{"answer":"fixture"}'))


def test_qwen_text_only_excludes_images_and_their_citation_ids():
    client = FakeClient(['completion', 'thinking'])
    result = generate_answer('AL-01 ?', EVIDENCE, IMAGES, client=client)
    assert client.request['model'] == QuestionRequest(question='AL-01 ?').model
    assert client.request['think'] is False
    assert 'images' not in client.request['messages'][1]
    assert 'doc:1:p5:image1' not in client.request['messages'][1]['content']
    assert result.evidence == EVIDENCE[:1]
    assert not result.used_images
    assert validate_citations({'citations':[{'id':'doc:1:p5:image1','page':5}]}, result.evidence)[0][1] is False


def test_vision_model_receives_original_images_and_allowed_ids():
    client = FakeClient(['completion', 'vision'])
    result = generate_answer('Indicator ?', EVIDENCE, IMAGES, model='vision-fixture', client=client)
    assert 'think' not in client.request
    assert client.request['messages'][1]['images'] == [b'fixture-image']
    assert result.evidence == EVIDENCE
    assert result.used_images


def test_image_only_evidence_does_not_become_textual_observation():
    with pytest.raises(ValueError, match='No usable evidence'):
        generate_answer('Photo ?', EVIDENCE[1:], IMAGES, client=FakeClient(['completion']))
