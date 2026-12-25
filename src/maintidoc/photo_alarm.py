"""Read labelled alarm codes and match unambiguous authorized table rows."""
import re

from .lexical import normalize, tokens
from .ocr import ocr_figure

ALARM_CODE = re.compile(r'\bal-\d{2}\b')
DOCUMENT_LOOKUP = re.compile(r'que signifie (?:le code )?(al-\d{2})(?: dans le manuel)?\s*\??')
TEXT_LOOKUP = re.compile(
    r'(?:que signifie (?:le code )?|(?:quelle est la )?signification (?:du code |de ))'
    r'(al-\d{2})(?: dans le manuel)?(?: (?:sur|pour) (?:le )?([a-z0-9][a-z0-9_-]*))?\s*[?.]?'
)
ACTION_LOOKUP = re.compile(
    r"que faire (?:pour|avec|quand|si|en cas (?:de |d['’])|face a) ?(?:le code |l['’]alarme )?(al-\d{2})"
    r"(?: (?:est affiche|est active|s['’]affiche|apparait))?(?: dans le manuel)?\s*[?.]?"
)
TICKET_LOOKUP = re.compile(
    r'(?:prepare[rz]?|redige[rz]?|cree[rz]?) un (?:brouillon de )?ticket(?: de maintenance)?'
    r' (?:pour|sur) (?:le code )?(al-\d{2})\s*[?.]?'
)
COLOR_REQUEST = re.compile(r'(?:decris|indiquer|indique) (?:aussi )?les couleurs(?: visibles)? sur cette (?:image|photo)\s*\.?')
PHOTO_TERMS = {'photo', 'image', 'ecran', 'panneau', 'voyant', 'voyants'}
SIGNAL_TERMS = {'alarme', 'alarmes', 'code', 'panne', 'defaut', 'signal', 'diagnostic', 'erreur'}
READ_TERMS = {'confirme', 'confirmer', 'confirmation', 'lis', 'lire', 'lisible', 'affiche', 'affichee', 'visible'}


def text_alarm_lookup(question):
    """Recognize a definition request and preserve any explicit equipment qualifier."""
    match = TEXT_LOOKUP.fullmatch(normalize(question).strip())
    return match.groups() if match else None


def alarm_action_lookup(question):
    """Recognize a request for the documented response to one exact alarm code."""
    match = ACTION_LOOKUP.fullmatch(normalize(question).strip())
    return (match[1], None) if match else None


def ticket_alarm_lookup(question):
    """Recognize a draft request whose only documentary input is an exact alarm code."""
    match = TICKET_LOOKUP.fullmatch(normalize(question).strip())
    return (match[1], None) if match else None


def needs_displayed_alarm_code(question):
    """An orange indicator needs an alarm code even when a disk ID is given."""
    words = set(tokens(question))
    return bool(words & {'voyant', 'voyants'} and 'orange' in words
                and not ALARM_CODE.search(normalize(question)))


def displayed_alarm_reply(details):
    """Recognize a bare code or an explicit report of the displayed code."""
    match = re.fullmatch(
        r"(?:le code(?: d['’]alarme)?(?: affiche)?(?: est|\s*:)?\s+)?(al-\d{2})[.!?]?",
        normalize(details).strip(),
    )
    return match[1].upper() if match else None


def photo_alarm_intent(question):
    """Return the action and explicit code, if this is a supported photo question."""
    text = normalize(question).strip()
    first, separator, rest = text.partition('?')
    match = DOCUMENT_LOOKUP.fullmatch(first.strip())
    if match and (not rest.strip() or (separator and COLOR_REQUEST.fullmatch(rest.strip()))):
        return 'document', match[1]
    words = set(tokens(text))
    codes = set(ALARM_CODE.findall(text))
    if (words & SIGNAL_TERMS or codes) and (words & PHOTO_TERMS or words & READ_TERMS or 'manuel' not in words):
        return 'photo', next(iter(codes)) if len(codes) == 1 else None
    return None


def equipment_key(value):
    return re.sub(r'[^a-z0-9]', '', normalize(value or ''))


def _labeled_values(text):
    models, codes = set(), set()
    for line in normalize(text).splitlines():
        line = line.strip()
        if match := re.fullmatch(r'(?:modele|model)\s*:\s*([a-z0-9][a-z0-9 -]{0,60})', line):
            models.add(equipment_key(match[1]))
        if match := re.fullmatch(r'(?:alarme active|code affiche)\s*:\s*(al-\d{2})', line):
            codes.add(match[1])
    return models, codes


def _validate_reading(models, codes, expected_model, requested_code):
    if not expected_model or models != {expected_model} or len(codes) != 1:
        return None, 'photo_alarm_unreadable'
    code, = codes
    if requested_code and code != requested_code:
        return None, 'photo_alarm_mismatch'
    return code, None


def read_displayed_alarm(photo, equipment, requested_code, *, fallback=None):
    """Require both literal labels from one engine and retain any conflict from local OCR."""
    expected_model = equipment_key(equipment)
    models, codes = _labeled_values(ocr_figure(photo))
    code, reason = _validate_reading(models, codes, expected_model, requested_code)
    if fallback is None or reason != 'photo_alarm_unreadable' or not expected_model:
        return code, reason
    if models - {expected_model} or len(codes) > 1 or (requested_code and codes - {requested_code}):
        return code, reason

    cloud_models, cloud_codes = _labeled_values(fallback(photo))
    if codes and cloud_codes != codes:
        return None, 'photo_alarm_unreadable'
    return _validate_reading(cloud_models, cloud_codes, expected_model, requested_code)


def matching_alarm_rows(elements, equipment, value, *, column=0):
    """Find rows by exact code, or by state with column=1, for the selected equipment."""
    matches = []
    for element in elements:
        if element['type'] != 'table' or equipment_key(element.get('equipment_family')) != equipment_key(equipment):
            continue
        rows = element.get('rows', [])
        header = element.get('header') or (rows[0] if rows else [])
        columns = [normalize(cell).strip() for cell in header]
        if len(columns) < 3 or columns[:2] != ['code', 'etat'] or not columns[2].startswith('signification'):
            continue
        data = rows if element.get('header_external') else rows[1:]
        for row in data:
            if len(row) >= 3 and normalize(row[column]).strip() == value:
                matches.append((element, header, row))
    return matches
