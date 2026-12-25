"""Select numbered procedures and cite their original document blocks."""
import re

from .contracts import Answer, Citation, Claim
from .lexical import normalize, tokens
from .photo_alarm import equipment_key


STEP_NUMBER = re.compile(r'(?<!\S)(\d{1,2})[.)](?=\s|$)')
CHECK_QUESTION = re.compile(
    r"quels controles (?:faire|le manuel recommande-t-il)"
    r"(?: sur l['’]hote et sur le reseau)? (?:apres|en cas de) "
    r"(?:un |une |la )?([a-z0-9]+(?:[ -][a-z0-9]+)*)\s*\??"
)
PROCEDURE_REFERENCE = re.compile(r'\b(?!FIG-)[A-Z]{3,}(?:-[A-Z]+)*-\d+\b')
PROCEDURE_TITLE = re.compile(r'^(?:controles?|verifications?|procedures?)\b')
SECTION_TITLE = re.compile(r'^\d+\. \D')
PROCEDURE_END = re.compile(r'^(?:fin de la procedure\s*[.!]?\s*$|reference de diagnostic\s*:)')


def procedure_subject(question):
    """Recognize requests for documented checks tied to a named event."""
    match = CHECK_QUESTION.fullmatch(normalize(question).strip())
    if not match:
        return set()
    subject = set(tokens(match[1])) - {'de', 'du', 'des'}
    return subject if len(subject) >= 2 else set()


def _matching_titles(elements, subject):
    for title in elements:
        heading = normalize(title['text']).strip()
        words = set(tokens(heading))
        if not PROCEDURE_TITLE.match(heading) or len(words & subject) < 2:
            continue
        # The procedure heading can abbreviate the event. Use the enclosing
        # numbered section on the same page to resolve the remaining terms.
        earlier_sections = [block for block in elements
                            if block['build_id'] == title['build_id'] and block['page'] == title['page']
                            and block['bbox'][3] <= title['bbox'][1]
                            and SECTION_TITLE.match(block['text'].strip())]
        if earlier_sections:
            section = max(earlier_sections, key=lambda block: block['bbox'][3])
            words.update(tokens(section['text']))
        if subject <= words:
            yield title


def answer_procedure(request, store, subject, policy):
    """Copy a complete numbered list from a unique authorized procedure."""
    elements = [element for element in store.authorized_elements(request.groups, request.document_ids)
                if element['type'] == 'text' and element.get('bbox')
                and equipment_key(element.get('equipment_family')) == equipment_key(request.equipment)]
    matches = list(_matching_titles(elements, subject))
    if len(matches) != 1:
        return None
    title = matches[0]
    evidence = procedure_evidence([{**title, 'content': title['text']}], elements, policy)[1:]
    text = ' '.join(block['content'] for block in evidence)
    parts = STEP_NUMBER.split(text)
    numbers = parts[1::2]
    from .answering import AnswerResult, limited_answer, validate_grounding

    if (len(numbers) < 2 or list(map(int, numbers)) != list(range(1, len(numbers) + 1))
            or not all(step.strip() for step in parts[2::2])
            or not re.search(r'[.!?]$', text) or len(text) > 400
            or not _has_procedure_end(evidence[-1], elements)):
        return limited_answer(request, 'procedure_incomplete')

    citations = [Citation(**{key: block[key] for key in ('id', 'document_id', 'revision', 'build_id', 'page')})
                 for block in evidence]
    claim = Claim(text=text, citations=[citation.id for citation in citations])
    answer = Answer(request_id=request.request_id, status='answered', answer=text, claims=[claim], citations=citations)
    validate_grounding(answer, evidence)
    checks = [{'claim_index': 0, 'verdict': 'supported',
               'reason': 'Étapes numérotées reproduites depuis les blocs cités.',
               'quotes': [block['content'] for block in evidence], 'source_spans': []}]
    return AnswerResult(answer, evidence, support_checks=checks,
                        versions={'support_review_scope': 'numbered_procedure_v1'})


def _lines_below(title, blocks):
    """Return the paragraph under a heading and the first block after it."""
    x, _, _, bottom = title['bbox']
    lines = []
    for block in sorted((block for block in blocks if block['bbox'][1] >= bottom), key=lambda block: block['bbox'][1]):
        left, top, _, end = block['bbox']
        if abs(left - x) > 4 or top - bottom > (end - top) * (0.8 if lines else 1.5):
            return lines, block
        lines.append(block)
        bottom = end
    return lines, None


def referenced_procedure(elements, build_id, response):
    """Find the one complete passage that an alarm response names, such as DISC-02."""
    found = []
    for reference in PROCEDURE_REFERENCE.findall(response.upper()):
        label = re.escape(reference.lower())
        for title in elements:
            if title['type'] != 'text' or not title.get('bbox') or title['build_id'] != build_id:
                continue
            blocks = [block for block in elements if block['type'] == 'text' and block.get('bbox')
                      and block['build_id'] == build_id and block['page'] == title['page']]
            heading = normalize(title['text']).strip()
            named = re.match(rf'cas {label}\s*:', heading)
            if not named and not PROCEDURE_TITLE.match(heading):
                continue
            lines, following = _lines_below(title, blocks)
            if not lines or following is None:
                continue
            sources = [title, *lines]
            if not named:
                if not re.match(rf'reference de diagnostic\s*: {label}\b', normalize(following['text']).strip()):
                    continue
                sources.append(following)
            text = ' '.join(line['text'].strip() for line in lines)
            if text.endswith(('.', '!', '?')) and len(text) <= 350 and len(sources) <= 5:
                found.append((reference, text, sources))
    return found[0] if len(found) == 1 else None


def _has_procedure_end(last, elements):
    """A gap or page break cannot certify the end of a numbered procedure."""
    following = (element for element in elements
                 if element['build_id'] == last['build_id'] and element['page'] == last['page']
                 and element['bbox'][1] > last['bbox'][1] and element['text'].strip())
    next_block = min(following, key=lambda element: (element['bbox'][1], element['bbox'][0]), default=None)
    return next_block is not None and bool(PROCEDURE_END.match(normalize(next_block['text']).strip()))


def procedure_evidence(selected, elements, policy):
    """Keep adjacent numbered instructions with a retrieved title, using original citations."""
    for title in selected:
        if title['type'] != 'text' or not title.get('bbox'):
            continue
        x, _, _, bottom = title['bbox']
        below = sorted(
            (element for element in elements
             if element['build_id'] == title['build_id'] and element['page'] == title['page']
             and element['type'] == 'text' and element.get('bbox')
             and element['bbox'][1] >= bottom and abs(element['bbox'][0] - x) <= 4),
            key=lambda element: element['bbox'][1],
        )
        if not below or not re.match(r'1[.)]\s+', below[0]['text'].lstrip()):
            continue
        # The first line follows the heading. Wrapped lines within the list
        # use a tighter gap so the next paragraph stays outside the excerpt.
        passage = [title]
        for line in below:
            _, top, _, end = line['bbox']
            line_height = end - top
            gap = top - bottom
            if gap < 0 or gap > line_height * (1.5 if len(passage) == 1 else 0.8):
                break
            passage.append({key: line[key] for key in ('id', 'document_id', 'revision', 'build_id', 'page', 'type', 'bbox')}
                           | {'content': line['text'], 'extraction_method': line.get('extraction_method', 'native')})
            bottom = end
        numbers = STEP_NUMBER.findall(' '.join(part['content'] for part in passage[1:]))
        if (numbers[:2] == ['1', '2']
                and len(passage) <= policy['max_text_elements']
                and sum(len(part['content']) for part in passage) <= policy['max_text_chars']):
            return passage
    return selected


