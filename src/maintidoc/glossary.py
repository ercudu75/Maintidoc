"""Read exact, unambiguous definitions from the authorized technical glossary."""
import re

from .contracts import Answer, Citation, Claim
from .lexical import normalize
from .photo_alarm import equipment_key

DEFINITION_QUESTION = re.compile(
    r"(?:que signifie (?:le sigle )?|quel est le role (?:du |de (?:l['’])?)"
    r"|qu['’]est-ce que (?:le |l['’])?|definition (?:du |de (?:l['’])?))"
    r"(wwpn|mpio)(?: dans (?:ce|le) manuel)?\s*[?.]?"
)


def glossary_term(question):
    """Only handle single-term definition questions, never comparisons or diagnoses."""
    match = DEFINITION_QUESTION.fullmatch(' '.join(normalize(question).split()))
    return match[1] if match else None


def answer_glossary(request, store):
    term = glossary_term(request.question)
    if request.photo or not term or not request.equipment:
        return None

    matches = []
    for element in store.authorized_elements(request.groups, request.document_ids):
        if element['type'] != 'table' or equipment_key(element.get('equipment_family')) != equipment_key(request.equipment):
            continue
        header = [normalize(col).strip() for col in element.get('header', [])]
        if len(header) != 2 or header[0] != 'terme' or not header[1].startswith('definition'):
            continue
        for row in element.get('rows', [])[1:]:
            if len(row) == 2 and normalize(row[0]).strip() == term and all(col.strip() for col in row):
                matches.append((element, row))
    if len(matches) != 1:
        return None

    element, (label, definition) = matches[0]
    text = f'Dans le glossaire, {label.strip()} : {definition.strip().rstrip(".")}.'
    if len(text) > 400:
        return None
    citation = Citation(**{key: element[key] for key in ('id', 'document_id', 'revision', 'build_id', 'page')})
    excerpt = ' | '.join((label, definition))
    evidence = [{**citation.model_dump(), 'type': 'table', 'content': excerpt}]
    answer = Answer(
        request_id=request.request_id, status='answered', answer=text, citations=[citation],
        claims=[Claim(text=text, citations=[citation.id])],
    )
    from .answering import AnswerResult, validate_grounding

    validate_grounding(answer, evidence)
    checks = [{'claim_index': 0, 'verdict': 'supported',
               'reason': 'Définition reproduite depuis la ligne du glossaire citée.',
               'quotes': [excerpt], 'source_spans': []}]
    return AnswerResult(answer, evidence, support_checks=checks,
                        versions={'support_review_scope': 'exact_glossary_v1'})
