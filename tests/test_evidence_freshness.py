"""Reimport/source races must not crash or expose stale generated content."""
import json
from types import SimpleNamespace
import pytest

from maintidoc.answering import answer_request
from maintidoc.contracts import QuestionRequest
from maintidoc.retrieval import RetrievalEngine, StaleEvidenceError
from maintidoc.service import ingest
from maintidoc.storage import Store
from maintidoc.workflow_worker import classify_error
from test_service import FakeEncoders, make_spec


class Rank:
    def descriptors(self): return {'fixture': 'no-model-load'}
    def visual_query(self, question): return [0, 1, 0]
    def release(self): pass


class ChangingClient:
    """Mutate real catalog state at an exact inference boundary, without an LLM."""
    def __init__(self, request, bundle, change, *, when=1, fail=False):
        self.request, self.bundle, self.change = request, bundle, change
        self.when, self.fail, self.calls, self.unloaded = when, fail, 0, False

    def show(self, model): return SimpleNamespace(capabilities=['completion'], details='fixture')
    def chat(self, **kwargs):
        self.calls += 1
        if self.calls == self.when:
            self.change()
            if self.fail: raise RuntimeError('provider failed after catalog change')
        evidence = next(e for e in self.bundle.evidence if e['type'] != 'image')
        if self.calls == 1:
            citation = {k: evidence[k] for k in ('id','document_id','revision','build_id','page')}
            value = {'request_id': self.request.request_id, 'status': 'answered', 'answer': 'fixture',
                     'claims': [{'text': evidence['content'], 'citations': [evidence['id']]}], 'citations': [citation]}
        else:
            spans = json.loads(kwargs['messages'][-1]['content'])['source_spans']
            value = {'checks': [{'claim_index':0,'verdict':'supported','reason':'fixture',
                                  'source_spans':[next(iter(spans))]}]}
        return SimpleNamespace(message=SimpleNamespace(content=json.dumps(value)))

    def generate(self, **kwargs): self.unloaded = True


@pytest.fixture
def prepared(tmp_path):
    with Store(tmp_path / 'library') as store:
        spec, encoders = make_spec(tmp_path), FakeEncoders()
        ingest(store, spec, encoders)
        request = QuestionRequest(question='AL-01 ?', groups=['san-demo'], document_ids=['A'])
        engine = RetrievalEngine(store, encoders, Rank())
        bundle = engine.prepare(request)
        yield store, spec, encoders, request, engine, bundle


def assert_discarded(result, reason):
    assert result.error == f'stale_evidence:{reason}'
    assert result.answer.status == 'error'
    assert not result.evidence and not result.support_checks
    assert not result.answer.citations and not result.answer.claims and not result.answer.observations
    assert 'Relancez la recherche' in result.answer.answer
    assert classify_error(ValueError(result.error)) == 'stale_sources'


def test_unchanged_reimport_during_answer_keeps_evidence_current(prepared):
    store, spec, encoders, request, engine, bundle = prepared
    before = store.inventory()[0]['policy_version']
    client = ChangingClient(request, bundle, lambda: ingest(store, spec, encoders))
    result = answer_request(engine, request, bundle, client=client)
    assert result.answer.status == 'answered' and result.error is None
    assert client.calls == 2 and client.unloaded
    assert store.inventory()[0]['policy_version'] == before
    engine.assert_current(request, bundle)


@pytest.mark.parametrize('when,fail', [(1,False),(2,False),(1,True),(2,True)])
def test_real_access_change_is_returned_once_without_stale_content(prepared, when, fail):
    store, _, _, request, engine, bundle = prepared
    client = ChangingClient(request, bundle, lambda: store.set_groups('A',['private']), when=when, fail=fail)
    result = answer_request(engine, request, bundle, client=client)
    assert_discarded(result, 'source_scope_changed')
    assert client.calls == when and client.unloaded


def test_new_build_during_inference_discards_old_answer(prepared, tmp_path):
    store, _, encoders, request, engine, bundle = prepared
    replacement = make_spec(tmp_path, revision='2', text='Replacement AL-01 documentation.')
    client = ChangingClient(request, bundle, lambda: ingest(store, replacement, encoders))
    result = answer_request(engine, request, bundle, client=client)
    assert_discarded(result, 'source_scope_changed')
    assert client.calls == 1


@pytest.mark.parametrize('field,value', [('question','AL-02 ?'),('model','another-model'),('equipment','other-equipment')])
def test_input_change_during_inference_is_distinguished(prepared, field, value):
    _, _, _, request, engine, bundle = prepared
    client = ChangingClient(request, bundle, lambda: setattr(request, field, value))
    result = answer_request(engine, request, bundle, client=client)
    assert_discarded(result, 'request_changed')
    assert client.calls == 1


def test_stale_preflight_never_contacts_model(prepared):
    store, _, _, request, engine, bundle = prepared
    store.deactivate('A')
    assert_discarded(answer_request(engine, request, bundle, client=object()), 'source_scope_changed')


def test_noop_acl_is_stable_but_revoke_then_restore_still_invalidates(prepared):
    store, _, _, request, engine, bundle = prepared
    epoch = store.inventory()[0]['policy_version']
    store.set_groups('A',['san-demo','san-demo'])
    assert store.inventory()[0]['policy_version'] == epoch
    engine.assert_current(request,bundle)
    store.set_groups('A',['private'])
    store.set_groups('A',['san-demo'])
    assert store.inventory()[0]['policy_version'] == epoch + 2
    with pytest.raises(StaleEvidenceError) as error:
        engine.assert_current(request,bundle)
    assert error.value.reason == 'source_scope_changed'
    assert classify_error(error.value) == 'stale_sources'
    with pytest.raises(KeyError): store.set_groups('missing',['san-demo'])


def test_notebook_refreshes_a_stale_bundle_before_generation(prepared, tmp_path):
    """Execute the actual notebook cell against real catalog state and fake vectors."""
    import contextlib
    import time
    import nbformat
    import pandas as pd
    from maintidoc.config import PROJECT_ROOT
    store, _, encoders, request, _, old_bundle = prepared
    replacement = make_spec(tmp_path, revision='2', text='Replacement AL-01 documentation.')
    new_build = ingest(store, replacement, encoders)['build_id']
    client = ChangingClient(request, old_bundle, lambda: None)
    def generate(engine, current, bundle, *, client):
        client.bundle = bundle
        return answer_request(engine,current,bundle,client=client)
    notebook = nbformat.read(PROJECT_ROOT/'notebooks/02-recherche-et-reponses-sourcees.ipynb',4)
    cell = next(c for c in notebook.cells if c.cell_type=='code' and c.source.startswith('answer_started ='))
    values = {'time':time,'pd':pd,'display':lambda *args:None,'Markdown':lambda text:text,
              'Store':lambda root:contextlib.nullcontext(store),'LIBRARY_ROOT':store.root,
              'RetrievalEngine':RetrievalEngine,'StaleEvidenceError':StaleEvidenceError,
              'encoders':encoders,'ranking':Rank(),'request':request,'bundle':old_bundle,
              'client':client,'answer_request':generate,'QUESTION':request.question}
    exec(compile(cell.source,'<phase2-answer-cell>','exec'),values)
    assert values['bundle'].scope != old_bundle.scope
    assert values['result'].answer.status=='answered' and not values['result'].error
    assert {c.build_id for c in values['result'].answer.citations}=={new_build}
    assert client.calls==2
