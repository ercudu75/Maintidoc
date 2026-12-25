"""Acceptance checks for glossary lookup and the Phase 6 data workflows."""
import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from maintidoc.contracts import QuestionRequest
from maintidoc.glossary import answer_glossary, glossary_term
from maintidoc.storage import Store
from maintidoc.workflow import ControlledWorkflow
from maintidoc.workflow_contracts import Principal
from test_storage import stage


def entry(term='WWPN', definition='Identifiant de port Fibre Channel.'):
    header = ['Terme', 'Définition / vérification']
    return {'id': 'A:1:p3:table-1', 'document_id': 'A', 'revision': '1', 'build_id': 'fixture-build',
            'equipment_family': 'fictional', 'page': 3, 'type': 'table', 'header': header,
            'rows': [header, [term, definition]], 'text': 'terme et définition', 'bbox': [0, 0, 10, 10]}


@pytest.mark.parametrize('question,term', [
    ('Quel est le rôle du WWPN ?', 'wwpn'), ('Que signifie MPIO dans ce manuel ?', 'mpio'),
    ('Qu’est-ce que le WWPN ?', 'wwpn'), ('Définition de MPIO.', 'mpio'),
    ('Que signifie WWPN et comment régler un incident ?', None), ('Comparer WWPN et MPIO', None),
    ('Diagnostiquer une panne MPIO', None), ('Quel est le rôle du WWPN1 ?', None),
])
def test_route_only_handles_exact_definition_questions(question, term):
    assert glossary_term(question) == term


@pytest.mark.parametrize('definition,term', [
    ('Identifiant de port Fibre Channel.', 'WWPN'),
    ('Gestion des chemins multiples et basculement selon configuration.', 'MPIO'),
])
def test_workflow_glossary_cites_page_three_without_model_even_with_cloud_selected(tmp_path, definition, term):
    library = tmp_path / 'library'
    with Store(library) as store:
        build, source, _, vectors = stage(store, tmp_path)
        table = {key: value for key, value in entry(term, definition).items()
                 if key not in {'document_id', 'revision', 'build_id', 'equipment_family'}}
        store.publish(build, [table], vectors, source, report={'page_count': 3})
    with ControlledWorkflow(library, tmp_path / 'workflow') as flow:
        request = QuestionRequest(question=f'Que signifie {term} ?', equipment='fictional',
                                  document_ids=['A'], cloud_text=True)
        principal = Principal(subject='test', session_id='phase6-test-123456', groups=['lab'])
        result = flow.start(request, principal)
        forbidden = flow.start(request, principal.model_copy(update={'groups': ['other']}))
    assert result['response']['status'] == 'answered'
    assert result['response']['citations'][0]['page'] == 3
    assert result['verification']['verdict'] == 'APPROVED'
    assert result['calls'] == 0 and result['mcp_calls'] == 0
    assert 'glossary_lookup' in [step['stage'] for step in result['progress']['steps']]
    assert forbidden['error'] == 'inaccessible_sources'
    assert not forbidden['response']['citations']


def test_glossary_missing_or_conflicting_entries_go_to_normal_retrieval():
    request = QuestionRequest(question='Que signifie MPIO ?', equipment='fictional')
    missing = SimpleNamespace(authorized_elements=lambda *_: [entry()])
    ambiguous = SimpleNamespace(authorized_elements=lambda *_: [entry('MPIO'), entry('MPIO', 'Autre définition')])
    assert answer_glossary(request, missing) is None
    assert answer_glossary(request, ambiguous) is None
    assert answer_glossary(request.model_copy(update={'photo': b'image'}), ambiguous) is None


@pytest.fixture
def script_modules(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    names = ['split_phase6_dataset', 'export_phase6_annotation', 'merge_phase6_annotations', 'benchmark_phase6_reranking']
    return [importlib.import_module(name) for name in names]


def case(id_, equipment, question, *, equipment_type='SAN', docs=(), passage=None):
    return {'case_id': id_, 'equipment_id': equipment, 'equipment_type': equipment_type,
            'question': question, 'document_ids': list(docs), 'reference_element_ids': [],
            'passage': passage, 'training_eligible': True}


def test_group_split_keeps_canonical_equipment_together_and_reports_types(script_modules):
    splitter, *_ = script_modules
    rows = [case('A1', 'S-1', 'Mémoire du contrôleur', docs=['A']),
            case('A2', 's 1', 'Débit des ports', docs=['A']),
            case('B1', 'B-3', 'Capacité du volume réseau', equipment_type='NAS', docs=['B'])]
    train, evaluation, report = splitter.split(rows, .5, 42, .88, 16)
    assert report['status'] == 'complete'
    assert {splitter.group(row) for row in train}.isdisjoint(splitter.group(row) for row in evaluation)
    assert report['checks']['duplicate_count'] == 0
    assert report['input']['SAN'] == {'rows': 2, 'equipment_ids': 1}


@pytest.mark.parametrize('contaminant', ['identical_question', 'near_question', 'passage', 'source'])
def test_group_split_refuses_cross_split_leakage(script_modules, contaminant):
    splitter, *_ = script_modules
    first = case('A1', 'S-1', 'Comment vérifier la mémoire du contrôleur principal ?', docs=['A'],
                 passage='Déconnecter le module après validation.')
    second = case('B1', 'S-2', 'Quel débit supportent les interfaces du réseau ?', docs=['B'])
    if contaminant == 'identical_question':
        second['question'] = 'COMMENT verifier la memoire du controleur principal!'
    elif contaminant == 'near_question':
        second['question'] = 'Comment vérifier la mémoire du contrôleur primaire ?'
    elif contaminant == 'passage':
        second['passage'] = first['passage']
    else:
        second['document_ids'] = ['A']
    train, evaluation, report = splitter.split([first, second], .5, 7, .88, 8)
    assert train is evaluation is None
    assert report['checks']['duplicate_count'] or report['checks']['document_overlap']


def test_annotation_packet_is_blind_and_kappa_requires_paired_ratings(script_modules):
    _, exporter, merger, _ = script_modules
    pairs = [{'case_id': f'case-{i}', 'passage_id': f'p-{i}', 'question': f'Question {i}',
              'passage': f'Passage {i}', 'category': 'text', 'equipment_type': 'SAN',
              'reference_match': i % 2 == 0, 'ranks': {'reranked': i}, 'score': 0.95}
             for i in range(1, 5)]
    blind, index, counts = exporter.sample_pairs(pairs, 2, 43)
    assert len(index) == 4 and len(counts) == 2
    assert all(set(row) == {'pair_id', 'question', 'passage', 'label'} for row in blind)
    assert exporter.csv_safe(' =1+1').startswith("'")
    labels_a = ['relevant', 'relevant', 'irrelevant', 'irrelevant']
    labels_b = ['relevant', 'irrelevant', 'irrelevant', 'irrelevant']
    ratings = [[{'pair_id': row['pair_id'], 'label': label} for row, label in zip(blind, labels, strict=True)]
               for labels in [labels_a, labels_b]]
    _, report = merger.merge(blind, *ratings)
    assert report['cohen_kappa'] == pytest.approx(.5)
    assert report['needs_adjudication'] == 1
    assert merger.merge(blind, ratings[0], [])[1]['cohen_kappa'] is None
    with pytest.raises(ValueError, match='Unknown pair'):
        merger.merge(blind, ratings[0], [{'pair_id': 'foreign', 'label': 'relevant'}])


def test_evaluation_exports_unseen_failures_only_with_training_groups(script_modules):
    *_, ranking = script_modules
    cases = [
        {**case('miss', 'S2', 'Question manque'), 'unseen_in_train': True,
         'category': 'text', 'profiles': {'baseline': {'pass': True}, 'reranked': {'pass': False}}},
        {**case('pass', 'S3', 'Question réussit'), 'unseen_in_train': True,
         'category': 'text', 'profiles': {'baseline': {'pass': True}, 'reranked': {'pass': True}}},
        {**case('seen', 'S1', 'Question déjà vue'), 'unseen_in_train': False,
         'category': 'text', 'profiles': {'baseline': {'pass': False}, 'reranked': {'pass': False}}},
    ]
    assert ranking.unseen_failures(cases, None) == []
    assert [row['case_id'] for row in ranking.unseen_failures(cases, {'s1'})] == ['miss']
    assert ranking.case_metrics(['a', 'a', 'b'], ['a', 'b'], [1, 2])['recall_at_2'] == 1.0
