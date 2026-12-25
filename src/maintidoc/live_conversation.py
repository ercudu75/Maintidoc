"""Keep hands-free conversations inside the local documentary workflow."""
from dataclasses import dataclass, replace
from functools import lru_cache
from io import BytesIO
import re
from uuid import uuid4
import wave

from .auth_boundary import principal_context
from .cloud_text import DEMO_DOCUMENT, is_cloud_demo
from .contracts import QuestionRequest
from .lexical import exact_codes, normalize
from .live_camera import LocalPanelCheck, PanelReading, dominant_color
from .photo_alarm import (displayed_alarm_reply, equipment_key, matching_alarm_rows, needs_displayed_alarm_code, photo_alarm_intent,
                          read_displayed_alarm, text_alarm_lookup)
from .provider_policy import PRIVATE_MARKERS
from .storage import Store
from .voice import DIGITS, SAMPLE_RATE, VoiceError, synthesize_answer, transcribe_audio
from .workflow import ControlledWorkflow
from .workflow_backend import CatalogAlarmBackend
from .workflow_contracts import ClarificationReply, WorkflowLimits


_DIGITS = tuple(normalize(word) for word in DIGITS)
_DIGIT = '|'.join(_DIGITS)
_ALARM_PREFIX = r"\ba(?:[ .-]*|\s+point\s+)l\.?\s*(?:-\s*|(?:tiret|point)\s+)?"
_CODE = re.compile(rf'{_ALARM_PREFIX}(?:,\s*)?(?:(\d[ -]?\d)|({_DIGIT})[ ,-]+({_DIGIT}))\b')
_AMBIGUOUS = re.compile(r'\b(?:(?:l|el)\s*[-. ]?\s*|a\s*\.\s*(?:1\s*\.\s*)?)(\d{2})\b')
_CONFIRMATION = re.compile(r'\b(?:confirm(?:e|er|ez|es(?: tu)?) que|est ce bien)\b')
_YES = {'oui', 'oui c est ca', 'oui c est le code affiche', 'oui je confirme', 'je confirme'}
_NO = {'non', 'non ce n est pas ca', 'non ce n est pas le code affiche'}
_GREETINGS = {'bonjour', 'bonsoir', 'salut', 'allo', 'hello'}
_GREETING_PREFIX = re.compile(r'^\s*(?:bonjour|bonsoir|salut|all[oô]|hello)\b[\s,.!:…–-]+', re.IGNORECASE)
_GREETING_REPLY = 'Bonjour ! Posez-moi une question sur le manuel du SAN-LAB-2000.'
_MANUAL_FRAGMENT = re.compile(r'(?:(?:dans|selon) )?(?:le )?manuel(?: (?:du|de|des)(?: [a-z0-9]+){1,5})?')
_QUESTION_WORDS = {'que', 'quel', 'quelle', 'quels', 'quelles', 'comment', 'pourquoi', 'ou',
                   'signifie', 'explique', 'indique'}
_OUTSIDE_DEMO = re.compile(
    r'^(?:quelle est la meteo|quel temps fait il|quelle est la capitale|'
    r'(?:donne moi|peux tu me donner) une recette de cuisine)\b'
)
# Speech adds words that a typed question lacks. Anything left over keeps the full document search.
_FILLER = re.compile(
    r'\b(?:bonjour|bonsoir|salut|allo|hello|maintidoc|donc|alors|euh|heu|hum|ben|bah|bon|ok|d accord|voila|merci|'
    r's il (?:te|vous) plait|svp|(?:est ce que )?(?:tu peux|vous pouvez|peux tu|pouvez vous) (?:me |m )?(?:dire|expliquer)|'
    r'(?:dis|dites) moi|je (?:veux|voudrais|voulais|aimerais) savoir|dans le manuel(?: (?:du|de la baie) san lab 2000)?|'
    r'(?:sur|pour) (?:le |la baie )?san lab 2000)\b'
)
_SPOKEN_CODE = r'(?:(?:le |la |l |ce |cette |du |de l |de la |de )?(?:code d alarme |code alarme |code |alarme )?al (\d{2}))'
_MEANS = r'(?:signifie|signifient|veut dire|veux dire|correspond a)'
_SPOKEN_DEFINITION = re.compile('|'.join((
    rf'(?:que|qu|quoi|ce que|qu est ce que|c est quoi ce que) (?:ca )?{_MEANS} {_SPOKEN_CODE}',
    rf'{_SPOKEN_CODE} (?:(?:ca|il|elle) )?(?:{_MEANS} quoi|c est quoi|que {_MEANS} (?:il|t il|elle|t elle))',
    rf'(?:ca )?{_MEANS} quoi {_SPOKEN_CODE}',
    rf'(?:c est quoi|qu est ce que c est(?: que)?|qu est ce que) {_SPOKEN_CODE}',
    rf'(?:(?:quelle est|c est quoi|donne moi) )?(?:la )?(?:signification|definition) {_SPOKEN_CODE}',
)))
_ASK_ACTION = (
    r'(?:que faire|quoi faire|(?:que|quoi|ce que|ce qu|qu est ce que|qu est ce qu) (?:je |on |il )?'
    r'(?:dois je|doit on|faut il|puis je|peut on|dois|doit|faut) (?:faire|verifier)|'
    r'comment (?:(?:dois je|doit on|faut il|je dois|on doit) )?(?:(?:le|la|l) )?'
    r'(?:reagir|traiter|resoudre|regler|corriger|gerer)|'
    r'(?:quelle|quelles|quels) (?:procedure|action|actions|verifications|controles) (?:faire|suivre|effectuer|appliquer))'
)
_SITUATION = (r'(?:pour|avec|contre|devant|face a|apres|en cas de|en cas d|quand|lorsque|si|j ai|on a|il y a|'
              r'(?:quand|si|lorsque) (?:j ai|on a|je vois|il y a)|s il y a)')
_SHOWN = r'(?: (?:qui )?(?:est |s )?(?:affiche|allume|active|actif|apparait|apparu))?'
_SPOKEN_ACTION = re.compile('|'.join((
    rf'{_ASK_ACTION} (?:{_SITUATION} )?{_SPOKEN_CODE}{_SHOWN}',
    rf'(?:{_SITUATION} )?{_SPOKEN_CODE}{_SHOWN} (?:et )?{_ASK_ACTION}',
    rf'(?:que|qu est ce que|ce que) {_MEANS} {_SPOKEN_CODE} et {_ASK_ACTION}',
)))
_COLOR = r'(orange|rouge|verte|vert|jaune|bleue|bleu)'
_INDICATOR = (
    r'(?:(?:de |pour |avec |quand |si )?(?:le |la |l |ce |cet |cette |un |une |du )?(?:'
    rf'(?:couleur|voyant|led|lumiere|temoin|lampe)(?: (?:est |de couleur |en )?{_COLOR})?|(?:ecran |panneau )?(?:est )?{_COLOR})'
    r'(?: (?:est )?(?:allume|allumee|affiche|affichee|s allume|s affiche))?'
    r'(?: (?:sur|de|du) (?:le |la |l |ce |cet |cette |mon )?(?:panneau|ecran|image|telephone|baie))?)'
)
_COLOR_QUESTION = re.compile('|'.join((
    rf'(?:que|qu est ce que|ce que) {_MEANS} {_INDICATOR}',
    rf'{_INDICATOR} (?:(?:ca|il|elle) )?(?:{_MEANS} quoi|c est quoi)',
    rf'(?:ca )?{_MEANS} quoi {_INDICATOR}',
    rf'(?:c est quoi|qu est ce que c est(?: que)?|quelle est) {_INDICATOR}',
    rf'(?:quelle est )?la signification {_INDICATOR}',
    rf'{_ASK_ACTION} {_INDICATOR}',
    rf'(?:(?:c est|il est|elle est) )?(?:(?:la )?couleur |le |de l |du )?{_COLOR}',
)))
_NO_IMAGE = ('Je n’ai pas reçu d’image. Cochez le partage d’image sous la caméra, '
             'ou dites-moi la couleur, par exemple orange.')
_UNCLEAR_COLOR = 'Je ne distingue pas bien la couleur. Rapprochez la caméra du voyant, ou dites-moi la couleur.'
_REPEAT_CODE = 'Épelez le code complet affiché, puis lisez les deux chiffres.'
_DEMO_SCOPE = 'Je peux vous aider avec le manuel du SAN-LAB-2000. Donnez-moi un code ou une question sur cet équipement.'
_UNVERIFIED = 'Je ne peux pas confirmer la réponse avec les sources accessibles.'
_TOO_SLOW = ('La recherche dans le manuel a pris trop de temps. '
             'Demandez ce que signifie un code précis, ou que faire pour ce code.')
_DEMO_EQUIPMENT = 'SAN-LAB-2000'
_REPEAT_PANEL = 'Recadrez le panneau pour que le modèle et le code affiché soient lisibles, puis reparlez.'
_PANEL_QUESTIONS = {
    'quel code est affiche sur ce panneau', 'quel est le code affiche sur ce panneau',
    'que signifie le code affiche sur ce panneau', 'lis le code affiche sur ce panneau',
}


def is_greeting(text):
    words = ' '.join(re.findall(r'\w+', normalize(text)))
    return words.removesuffix(' maintidoc') in _GREETINGS


def is_simple_panel_question(text):
    """Accept a complete, standalone read request that does not name a code."""
    question = _GREETING_PREFIX.sub('', text, count=1)
    return ' '.join(re.findall(r'\w+', normalize(question))) in _PANEL_QUESTIONS


def _mentions_panel(words):
    return bool({'panneau', 'image', 'camera', 'photo'} & set(words.split())
                or words.startswith(('que vois tu', 'qu est ce que tu vois')))


def _code_digits(match):
    if match[1]:
        return re.sub(r'\D', '', match[1])
    return f'{_DIGITS.index(match[2])}{_DIGITS.index(match[3])}'


def _spoken_codes(normalized):
    return {_code_digits(match) for match in _CODE.finditer(normalized)}


def _read_back_code(transcript):
    """Separate a standalone code report from a new question about a code."""
    wording = re.sub(r"^(?:(?:oui|non)[,\s]+)?(?:c['’]est\s+)?", '', normalize(transcript).strip(), count=1)
    stated = displayed_alarm_reply(_CODE.sub(lambda match: 'AL-' + _code_digits(match), wording))
    if stated:
        return stated, None
    ambiguous = displayed_alarm_reply(_AMBIGUOUS.sub(lambda match: 'AL-' + match[1], wording))
    return None, ambiguous


def spoken_alarm_question(transcript):
    """Return the direct manual lookup when speech only asks what one code means or what to do about it."""
    words = ' '.join(re.findall(r'\w+', _CODE.sub(lambda match: ' al ' + _code_digits(match), normalize(transcript))))
    words = ' '.join(_FILLER.sub(' ', words).split())
    for pattern, question in ((_SPOKEN_DEFINITION, 'Que signifie'), (_SPOKEN_ACTION, 'Que faire pour')):
        if match := pattern.fullmatch(words):
            return f'{question} le code AL-{next(filter(None, match.groups()))} ?'
    return None


def spoken_color_question(transcript):
    """Return (named color or None,) when speech only asks about an indicator color."""
    words = ' '.join(re.findall(r'\w+', normalize(transcript)))
    words = re.sub(r'\b(\w+)(?: \1\b)+', r'\1', words)
    match = _COLOR_QUESTION.fullmatch(' '.join(_FILLER.sub(' ', words).split()))
    if not match:
        return None
    named = next(filter(None, match.groups()), None)
    return ({'verte': 'vert', 'bleue': 'bleu'}.get(named, named),)


def _asks_about_photo(text):
    """An explicit code question stays a manual lookup while the camera is shared."""
    intent = None if spoken_alarm_question(text) else photo_alarm_intent(text)
    return bool(intent and intent[0] == 'photo')


def _uncertain_panel_code(normalized, words, codes):
    return not codes and bool(_AMBIGUOUS.search(normalized) or _CONFIRMATION.search(words))


def _panel_clarification(panel, code, requested_codes, uncertain_code):
    if not code or (panel.observation_received and panel.reading is None):
        return _REPEAT_PANEL
    if panel.reading and (panel.reading.model != equipment_key(_DEMO_EQUIPMENT) or panel.reading.code != code):
        return 'Les lectures du panneau divergent. ' + _REPEAT_PANEL
    if uncertain_code:
        return f'Le panneau affiche {code}. Relisez le code que vous voulez comparer.'
    if requested_codes and requested_codes != {code.removeprefix('AL-')}:
        return f'Le panneau affiche {code}. Le code lu diffère de celui demandé. Relisez le code à comparer.'
    return None


def select_panel_transcript(local_text, cloud_text, panel):
    """Choose a clarification if either complete reading of the question requires one."""
    candidates = (cloud_text, local_text) if cloud_text else (local_text,)
    clarifications = []
    for candidate in candidates:
        normalized = normalize(candidate)
        words = ' '.join(re.findall(r'\w+', normalized))
        if not (_mentions_panel(words) or _asks_about_photo(candidate)):
            return None
        codes = _spoken_codes(normalized)
        if _panel_clarification(panel, panel.local_code, codes, _uncertain_panel_code(normalized, words, codes)):
            clarifications.append(candidate)
    if clarifications:
        return clarifications[0]
    if all(is_simple_panel_question(candidate) for candidate in candidates):
        return candidates[0]
    return None


def local_camera_transcript(data_root, frame, pcm):
    """Check both panel labels and transcribe the entire bounded microphone turn locally."""
    code, _ = read_displayed_alarm(frame, _DEMO_EQUIPMENT, None)
    output = BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setparams((1, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
        wav.writeframes(pcm)
    try:
        transcript = transcribe_audio(output.getvalue(), data_root)
    except VoiceError:
        return None
    reading = PanelReading(equipment_key(_DEMO_EQUIPMENT), code.upper()) if code else None
    return LocalPanelCheck(transcript, reading)


@lru_cache(maxsize=2)
def _greeting_wav(data_root):
    return synthesize_answer(_GREETING_REPLY, data_root)


def demo_document_available(data_root, principal):
    with principal_context(principal), Store(data_root) as store:
        return any(is_cloud_demo(document) for document in store.authorized_inventory(principal.groups))


@dataclass(frozen=True)
class SpokenReply:
    text: str
    run_id: str | None = None
    citations: tuple[dict, ...] = ()
    kind: str = 'clarification'
    wav: bytes = b''
    panel_code: str | None = None
    panel_source: str | None = None


class LiveConversation:
    """Associate the next utterance with any outstanding documentary clarification."""

    def __init__(self, data_root, principal, cancelled):
        self.data_root = data_root
        self.principal = principal
        self.cancelled = cancelled
        self.waiting_run = None
        self.waiting_for_alarm = False
        self.pending_code = None

    def prepare_voice(self):
        """Load Piper and generate the fixed greeting while the call connects."""
        try:
            _greeting_wav(self.data_root)
        except VoiceError:
            pass

    def _confirm_code(self, question, code):
        self.pending_code = (question, code)
        return SpokenReply(f'Avez-vous bien dit {code} ? Répondez oui, ou relisez le code complet.', self.waiting_run)

    def is_complete_alarm_readback(self, transcript):
        """Allow early completion only for a pending definition with one explicit code."""
        if not self.pending_code:
            return False
        stated, _ = _read_back_code(transcript)
        return bool(stated and spoken_alarm_question(_AMBIGUOUS.sub(stated, self.pending_code[0])))

    def reply(self, transcript, *, panel=None):
        if not transcript.strip():
            return SpokenReply('Je n’ai pas entendu de question. Vous pouvez reprendre la parole.')
        if PRIVATE_MARKERS.search(transcript):
            return SpokenReply('Reformulez votre question de démonstration en retirant les informations personnelles.')

        if is_greeting(transcript):
            text = 'Bonjour ! Quel code est affiché ?' if self.waiting_for_alarm else _GREETING_REPLY
            return SpokenReply(text, self.waiting_run)
        transcript = _GREETING_PREFIX.sub('', transcript, count=1)
        words = ' '.join(re.findall(r'\w+', normalize(transcript)))
        if not self.waiting_run:
            manual_fragment = _MANUAL_FRAGMENT.fullmatch(words) and not _QUESTION_WORDS.intersection(words.split())
            if manual_fragment or _OUTSIDE_DEMO.match(words):
                return SpokenReply(_DEMO_SCOPE, kind='blocked')

        if self.pending_code:
            previous, proposed = self.pending_code
            if words in _NO or (words in _YES and proposed is None):
                self.pending_code = (previous, None)
                return SpokenReply(_REPEAT_CODE, self.waiting_run)
            if words in _YES:
                confirmed = proposed
            else:
                confirmed, ambiguous = _read_back_code(transcript)
                if ambiguous:
                    return self._confirm_code(previous, ambiguous)
            self.pending_code = None
            if confirmed:
                transcript = _AMBIGUOUS.sub(confirmed, previous)
                words = ' '.join(re.findall(r'\w+', normalize(transcript)))

        if color := spoken_color_question(transcript):
            return self._color_reply(color[0], panel)

        normalized = normalize(transcript)
        codes = _spoken_codes(normalized)
        lookup = spoken_alarm_question(transcript)
        if lookup:
            # A complete code question starts over instead of extending an unanswered clarification.
            self.waiting_run = None
            self.waiting_for_alarm = False
        visible_request = _mentions_panel(words)
        if panel is not None and (visible_request or _asks_about_photo(transcript)):
            uncertain_code = _uncertain_panel_code(normalized, words, codes)
            return self._panel_reply(panel, codes, uncertain_code=uncertain_code)
        if visible_request and (photo_alarm_intent(transcript) or words.startswith(('que vois tu', 'qu est ce que tu vois'))):
            return SpokenReply('Partagez une image du panneau pendant votre prochaine prise de parole.')
        # A partial prefix can sound like "L02". Ask the caller before using it as a code.
        alarm_definition = (re.search(rf'\b{_MEANS}\b', words)
                            and re.search(rf'\d|\b(?:{_DIGIT}) (?:{_DIGIT})\b', words))
        if not codes and (self.waiting_for_alarm or alarm_definition or {'code', 'alarme'} & set(words.split())):
            uncertain = {match[1] for match in _AMBIGUOUS.finditer(normalized)}
            if len(uncertain) == 1:
                return self._confirm_code(normalized, 'AL-' + uncertain.pop())
            if not self.waiting_run and alarm_definition and not exact_codes(transcript):
                self.waiting_for_alarm = True
                return SpokenReply(_REPEAT_CODE)
        if len(codes) == 1:
            transcript = _CODE.sub('AL-' + codes.pop(), normalized)
            if not text_alarm_lookup(transcript):
                transcript = lookup or transcript
        if self.waiting_for_alarm:
            displayed_code = displayed_alarm_reply(transcript)
            if not displayed_code:
                return SpokenReply(_REPEAT_CODE, self.waiting_run)
            transcript = displayed_code if self.waiting_run else f'Que signifie le code {displayed_code} ?'
        return self._document_reply(transcript)

    def _color_reply(self, color, panel):
        """List the documented codes for a color. The manual forbids a diagnosis from the color alone."""
        self.waiting_run = None
        self.waiting_for_alarm = False
        seen = ''
        if color is None:
            if panel is None:
                return SpokenReply(_NO_IMAGE)
            code = panel.local_code
            if code is None and not panel.local_checked:
                code, _ = read_displayed_alarm(panel.image, _DEMO_EQUIPMENT, None)
            if code:
                return self._panel_reply(replace(panel, local_code=code, local_checked=True), set(), uncertain_code=False)
            color = dominant_color(panel.image)
            if color is None:
                return SpokenReply(_UNCLEAR_COLOR)
            seen = f'L’image semble montrer du {color}. ' if color != 'orange' else 'L’image semble montrer de l’orange. '

        with principal_context(self.principal), Store(self.data_root, catalog_only=True) as store:
            if not any(is_cloud_demo(document) for document in store.authorized_inventory(self.principal.groups)):
                return SpokenReply('Le manuel de démonstration est indisponible pour ce compte.', kind='blocked')
            rows = matching_alarm_rows(store.authorized_elements(self.principal.groups, [DEMO_DOCUMENT]),
                                       _DEMO_EQUIPMENT, color, column=1)
        # A code read back alone now answers with its definition.
        self.pending_code = ('que signifie le code l00', None)
        name = 'l’orange' if color == 'orange' else f'le {color}'
        if not rows:
            return SpokenReply(f'{seen}Le manuel n’associe aucun code à cette couleur : {color}. Quel code est affiché ?')
        meanings = ' ; '.join(f'{row[0].strip()}, {row[2].strip()}' for _, _, row in rows)
        label = 'au code' if len(rows) == 1 else 'à plusieurs codes :'
        sources = {element['id']: {key: element[key] for key in ('id', 'document_id', 'revision', 'build_id', 'page')}
                   for element, _, _ in rows}
        return SpokenReply(f'{seen}Dans le manuel, {name} correspond {label} {meanings}. '
                           'La couleur seule ne suffit pas pour conclure. Quel code est affiché ?',
                           citations=tuple(sources.values()))

    def _panel_reply(self, panel, requested_codes, *, uncertain_code):
        code = panel.local_code
        if code is None and not panel.local_checked:
            code, _ = read_displayed_alarm(panel.image, _DEMO_EQUIPMENT, None)
        code = code.upper() if code else None
        warning = _panel_clarification(panel, code, requested_codes, uncertain_code)
        if warning:
            return SpokenReply(warning)
        if self.waiting_run and self.waiting_for_alarm:
            reply = self._document_reply(code)
        else:
            self.waiting_run = None
            self.waiting_for_alarm = False
            self.pending_code = None
            reply = self._document_reply(f'Que signifie le code {code} ?')
        source = 'Gemini Live et OCR local' if panel.reading else 'OCR local'
        return replace(reply, panel_code=code, panel_source=source) if reply.kind == 'answer' else reply

    def _document_reply(self, transcript):
        if not demo_document_available(self.data_root, self.principal):
            return SpokenReply('Le manuel de démonstration est indisponible pour ce compte.', kind='blocked')
        request = QuestionRequest(question=transcript, equipment=_DEMO_EQUIPMENT,
                                  document_ids=[DEMO_DOCUMENT], groups=self.principal.groups)
        with ControlledWorkflow(self.data_root, self.data_root / 'workflow',
                                limits=WorkflowLimits(seconds=60),
                                cancel_check=self.cancelled.is_set,
                                backend=CatalogAlarmBackend(self.data_root)) as flow:
            if self.waiting_run:
                if len(transcript) > 600:
                    return SpokenReply('Donnez une précision plus courte, en une phrase.', self.waiting_run)
                run_id = self.waiting_run
                flow.resume(run_id, self.principal, ClarificationReply(details=transcript))
            else:
                if not flow.is_document_question(request):
                    return SpokenReply('Pour agir sur un ticket, utilisez son espace dans MaintiDoc.', kind='blocked')
                run_id = str(uuid4())
                flow.start(request, self.principal, run_id=run_id)
            state = flow.view(run_id, self.principal)

        response = state.get('response', {})
        if (state.get('execution') == 'waiting_for_clarification'
                and response.get('clarification_question')):
            if lookup := None if self.waiting_run else spoken_alarm_question(transcript):
                # Keep the question so that a corrected code alone is enough to answer it.
                self.pending_code = (normalize(lookup).replace('al-', 'l'), None)
                return SpokenReply(response['clarification_question'], run_id)
            self.waiting_run = run_id
            self.waiting_for_alarm = needs_displayed_alarm_code(transcript) or (
                'code d’alarme' in response['clarification_question'].lower())
            return SpokenReply(response['clarification_question'], run_id)
        self.waiting_run = None
        self.waiting_for_alarm = False
        if (state.get('execution') == 'finished' and not state.get('error')
                and response.get('status') == 'answered' and response.get('citations') and response.get('claims')
                and (state.get('verification') or {}).get('verdict') == 'APPROVED'):
            return SpokenReply(response['answer'], run_id, tuple(response['citations']), 'answer')
        text = _TOO_SLOW if state.get('error') == 'deadline_exceeded' else _UNVERIFIED
        return SpokenReply(text, run_id, kind='blocked')

    def speak(self, transcript, *, panel=None):
        reply = self.reply(transcript, panel=panel)
        spoken = f'Le panneau affiche {reply.panel_code}. {reply.text}' if reply.panel_code else reply.text
        try:
            wav = (_greeting_wav(self.data_root) if reply.text == _GREETING_REPLY
                   else synthesize_answer(spoken, self.data_root))
        except VoiceError:
            return reply
        if reply.citations and reply.run_id is None and not demo_document_available(self.data_root, self.principal):
            return SpokenReply(_UNVERIFIED, kind='blocked')
        if reply.kind == 'answer':
            # Recheck access after synthesis, before the browser receives any recording.
            with ControlledWorkflow(self.data_root, self.data_root / 'workflow') as flow:
                current = flow.view(reply.run_id, self.principal)
                if current.get('error') or current.get('response', {}).get('answer') != reply.text:
                    return SpokenReply(_UNVERIFIED, reply.run_id, kind='blocked')
        return replace(reply, wav=wav)
