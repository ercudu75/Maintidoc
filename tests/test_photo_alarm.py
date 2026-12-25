"""Boundaries for photo alarm confirmation and exact documentary lookup."""
from types import SimpleNamespace

import pytest

from maintidoc.answering import answer_alarm_action, answer_photo_alarm, answer_text_alarm
from maintidoc.contracts import QuestionRequest
from maintidoc.photo_alarm import alarm_action_lookup, photo_alarm_intent, read_displayed_alarm, text_alarm_lookup
from test_phase2 import photo_bytes


@pytest.mark.parametrize(('question', 'expected'), [
    ('Est-ce AL-01 ?', ('photo', 'al-01')),
    ('Quel code est affiché sur cette photo ?', ('photo', None)),
    ('Que signifie AL-01 dans le manuel ? Décris aussi les couleurs visibles sur cette image.', ('document', 'al-01')),
    ('Explique les différences entre AL-01 et AL-02 dans le manuel.', None),
])
def test_photo_questions_do_not_confuse_a_manual_lookup_with_confirmation(question, expected):
    assert photo_alarm_intent(question) == expected


@pytest.mark.parametrize('question', [
    'Que signifie AL-01 et comment le résoudre ?',
    'Que signifie AL-01 ? Compare avec AL-02.',
    'Le voyant orange signifie-t-il AL-01 ?',
])
def test_text_lookup_keeps_questions_requiring_interpretation_outside_fast_route(question):
    assert text_alarm_lookup(question) is None


def test_text_lookup_rejects_conflicting_rows_and_defers_to_prose():
    request = QuestionRequest(question='Que signifie AL-01 ?', equipment='SAN-LAB-2000', document_ids=['manual'])
    lookup = text_alarm_lookup(request.question)
    header = ['Code', 'État', 'Signification']
    table = {'type': 'table', 'equipment_family': 'SAN-LAB-2000', 'header': header,
             'rows': [header, ['AL-01', 'Orange', 'Chemin FC dégradé']]}
    conflict = {**table, 'rows': [header, ['AL-01', 'Rouge', 'Autre définition']]}
    store = SimpleNamespace(authorized_elements=lambda *_: [table, conflict])
    result = answer_text_alarm(request, store, lookup)
    assert result.answer.uncertainties == ['conflicting_sources'] and not result.answer.citations

    prose = {'type': 'text', 'equipment_family': 'SAN-LAB-2000', 'text': 'AL-01 correspond à un chemin FC dégradé.'}
    store.authorized_elements = lambda *_: [prose]
    assert answer_text_alarm(request, store, lookup) is None


@pytest.mark.parametrize(('ocr_text', 'reason'), [
    ('Voyant orange', 'photo_alarm_unreadable'),
    ('MODELE: SAN-LAB-2000\nAL-01', 'photo_alarm_unreadable'),
    ('MODELE: OTHER-DEVICE\nCODE AFFICHE: AL-01', 'photo_alarm_unreadable'),
    ('MODELE: SAN-LAB-2000\nCODE AFFICHE: AL-03', 'photo_alarm_mismatch'),
    ('MODELE: SAN-LAB-2000\nCODE AFFICHE: AL-01\nALARME ACTIVE: AL-03', 'photo_alarm_unreadable'),
])
def test_photo_requires_matching_model_and_unambiguous_displayed_code(monkeypatch, ocr_text, reason):
    monkeypatch.setattr('maintidoc.photo_alarm.ocr_figure', lambda _: ocr_text)
    assert read_displayed_alarm(b'fixture', 'SAN-LAB-2000', 'al-01') == (None, reason)


@pytest.mark.parametrize('local,cloud,requested,expected,sent', [
    ('MODELE: SAN-LAB-2000\nCODE AFFICHE: AL-02', '', None, 'al-02', False),
    ('MODELE: SAN-LAB-9999', 'MODELE: SAN-LAB-2000\nCODE AFFICHE: AL-02', None, None, False),
    ('CODE AFFICHE: AL-02\nALARME ACTIVE: AL-03', '', None, None, False),
    ('CODE AFFICHE: AL-03', '', 'al-02', None, False),
    ('', 'MODELE: SAN-LAB-2000\nCODE AFFICHE: AL-02', None, 'al-02', True),
    ('CODE AFFICHE: AL-02', 'MODELE: SAN-LAB-2000\nCODE AFFICHE: AL-03', None, None, True),
    ('MODELE: SAN-LAB-2000', 'CODE AFFICHE: AL-02', None, None, True),
    ('', 'MODELE: SAN-LAB-2000\nCODE AFFICHE: AL-02\nALARME ACTIVE: AL-03', None, None, True),
    ('', 'MODELE: SAN-LAB-9999\nCODE AFFICHE: AL-02', None, None, True),
])
def test_cloud_ocr_fills_an_incomplete_reading_without_overriding_conflicts(
    monkeypatch, local, cloud, requested, expected, sent,
):
    monkeypatch.setattr('maintidoc.photo_alarm.ocr_figure', lambda _: local)
    calls = []

    def fallback(photo):
        calls.append(photo)
        return cloud

    code, reason = read_displayed_alarm(b'fixture', 'SAN-LAB-2000', requested, fallback=fallback)
    assert code == expected
    assert reason == (None if expected else 'photo_alarm_unreadable')
    assert calls == ([b'fixture'] if sent else [])


def test_photo_lookup_uses_visible_code_and_rejects_conflicting_rows(monkeypatch):
    monkeypatch.setattr('maintidoc.photo_alarm.ocr_figure', lambda _: 'MODELE: SAN-LAB-2000\nALARME ACTIVE: AL-03')
    request = QuestionRequest(question='Quel code est affiché sur cette photo et que signifie-t-il ?',
                              equipment='SAN-LAB-2000', document_ids=['manual'], photo=photo_bytes())
    header = ['Code', 'État', 'Signification']
    row = ['AL-03', 'Rouge', 'Volume indisponible']
    table = {'id':'p5-table','type':'table','document_id':'manual','revision':'1.1','page':5,
             'build_id':'current','equipment_family':'SAN-LAB-2000','header':header,'rows':[header,row]}
    tables = [table]

    def authorized_elements(groups, documents):
        assert groups == ['san-demo'] and documents == ['manual']
        return tables

    store = SimpleNamespace(authorized_elements=authorized_elements)
    result = answer_photo_alarm(request, store, photo_alarm_intent(request.question), client=object())
    assert result.answer.status == 'answered' and 'Volume indisponible' in result.answer.answer
    assert result.answer.citations[0].page == 5
    assert 'ne confirme pas l’état actuel' in result.answer.observations[-1]

    tables.append({**table, 'id':'other-table','rows':[header,['AL-03','Orange','Autre sens']]})
    result = answer_photo_alarm(request, store, photo_alarm_intent(request.question), client=object())
    assert result.answer.status == 'needs_clarification' and not result.answer.claims


def _manual(response='Consulter FIG-03 et DISC-02', *, last='remplacement ni de reconstruction.'):
    source = {'document_id': 'manual', 'revision': '1', 'build_id': 'b1', 'equipment_family': 'SAN-LAB-2000'}
    header = ['Code', 'Etat', 'Signification', 'Reponse documentaire']
    rows = [header, ['AL-02', 'Orange', 'Disque en pre-alerte', response],
            ['AL-01', 'Orange', 'Chemin FC degrade', 'Verifier DIAG-FC-01 et FIG-02']]
    lines = [(4, 491, 11, 'Cas DISC-02 : disque en pre-alerte'), (4, 511, 9, 'Consulter l’horodatage de l’alerte. Preparer un'),
             (4, 525, 9, 'ticket, sans lancer automatiquement de'), (4, 539, 9, last), (4, 560, 9, 'Attention : autre paragraphe.'),
             (3, 502, 11, 'Controle non intrusif - perte de chemin'), (3, 522, 9, '1. Identifier le serveur. 2. Ne rien'),
             (3, 536, 9, 'modifier avant validation.'), (3, 557, 9, 'Reference de diagnostic : DIAG-FC-01, figure FIG-02.')]
    return [{**source, 'id': 'table', 'page': 5, 'type': 'table', 'header': header, 'rows': rows}] + [
        {**source, 'id': f't{index}', 'page': page, 'type': 'text', 'bbox': [55, top, 500, top + height], 'text': text}
        for index, (page, top, height, text) in enumerate(lines)]


def _action(code, elements):
    request = QuestionRequest(question=f'Que faire pour le code {code} ?', equipment='SAN-LAB-2000', document_ids=['manual'])
    store = SimpleNamespace(authorized_elements=lambda *_: elements)
    return answer_alarm_action(request, store, alarm_action_lookup(request.question))


@pytest.mark.parametrize(('code', 'steps', 'pages'), [
    ('AL-02', 'Procédure DISC-02 : Consulter l’horodatage de l’alerte. Preparer un ticket, sans lancer automatiquement '
              'de remplacement ni de reconstruction.', {4, 5}),
    ('AL-01', 'Procédure DIAG-FC-01 : 1. Identifier le serveur. 2. Ne rien modifier avant validation.', {3, 5}),
])
def test_alarm_action_copies_the_response_and_its_named_procedure(code, steps, pages):
    from maintidoc.verification import EvidenceVerificationAgent

    result = _action(code, _manual())
    assert result.answer.claims[1].text == steps
    assert {citation.page for citation in result.answer.citations} == pages
    report = EvidenceVerificationAgent.audit(result.answer, result.evidence, result.support_checks, result.answer.request_id)
    assert report.verdict == 'APPROVED'


def test_alarm_action_omits_an_incomplete_or_absent_procedure():
    for elements in (_manual(last='remplacement ni de'), _manual('Escalade prioritaire au responsable SAN')):
        claims = _action('AL-02', elements).answer.claims
        assert len(claims) == 1 and 'Réponse prévue par le manuel' in claims[0].text
    assert _action('AL-02', _manual(' ')) is None
    assert _action('AL-09', _manual()).answer.uncertainties == ['unknown_code']
