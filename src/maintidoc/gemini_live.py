"""Authenticated audio and camera relay for Gemini Live."""
import asyncio
from base64 import b64encode
from contextlib import asynccontextmanager
import json
import os
import sqlite3
from threading import Event, Lock

from dotenv import dotenv_values

from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocketDisconnect, WebSocketState

from .auth_boundary import authenticated_user
from .cloud_text import configured_cloud_keys
from .config import PROJECT_ROOT
from .identity import IdentityError, IdentityStore, valid_token
from .invitations import invitation_settings
from .live_camera import PANEL_INSTRUCTION, PANEL_TOOL, PANEL_TOOL_NAME, PanelCapture, PanelReading, decode_camera_frame
from .live_conversation import (LiveConversation, demo_document_available, is_greeting,
                                local_camera_transcript, select_panel_transcript)
from .provider_policy import provider_allowed, provider_suspended
from .voice import prepare_transcription

LIVE_MODEL = 'gemini-3.8-live'
LIVE_AUDIO_CATEGORY = 'live_audio'
LIVE_VIDEO_CATEGORY = 'live_video'
LIVE_URL = ('wss://generativelanguage.googleapis.com/ws/'
            'google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent')
MAX_CALL_SECONDS = 180
MAX_TURN_BYTES = 30 * 16_000 * 2
MAX_CHUNK_BYTES = 8192
MAX_TURNS = 6
# Includes the browser's 800 ms of trailing silence and its short audio lead-in.
MAX_GREETING_BYTES = 56_000  # 1.75 seconds of 16 kHz mono PCM
TRANSCRIPT_GRACE_SECONDS = 0.5
READBACK_GRACE_SECONDS = 1.0
CAMERA_PROVIDER_SECONDS = 12
CAMERA_LOCAL_SECONDS = 1.8
MAX_LOCAL_CAMERA_BYTES = 6 * 16_000 * 2
_active = set()
_lock = Lock()


class LiveError(ValueError):
    pass


class LiveTurnTimeout(LiveError):
    pass


def _provider_enabled(category, option, local):
    settings = dotenv_values(PROJECT_ROOT / '.env', interpolate=False)
    demo_enabled = os.getenv(option, settings.get(option)) == '1'
    demo_allowed = local and demo_enabled and invitation_settings().get('mode') == 'personal-demo'
    return not provider_suspended('Gemini') and (
        demo_allowed or provider_allowed('Gemini', category=category, organizational=True)
    )


def camera_allowed(*, local=True):
    return _provider_enabled(LIVE_VIDEO_CATEGORY, 'MAINTIDOC_LIVE_CAMERA_DEMO', local)


def live_blocker(*, local=True):
    if not _provider_enabled(LIVE_AUDIO_CATEGORY, 'MAINTIDOC_LIVE_AUDIO_DEMO', local):
        return 'L’envoi du microphone à Gemini Live attend l’autorisation de la catégorie audio.'
    settings = dotenv_values(PROJECT_ROOT / '.env', interpolate=False)
    if os.getenv('MAINTIDOC_GEMINI_LIVE_FREE_TIER', settings.get('MAINTIDOC_GEMINI_LIVE_FREE_TIER')) != '1':
        return 'Confirmez le palier gratuit du projet Gemini avant d’activer les appels.'
    if not configured_cloud_keys().get('GEMINI_API_KEY'):
        return 'La clé Gemini est absente de la configuration du serveur.'
    return None


@asynccontextmanager
async def connect_live(key, *, camera=False):
    from websockets.asyncio.client import connect

    async with connect(LIVE_URL, additional_headers={'x-goog-api-key': key},
                       open_timeout=8, close_timeout=2, max_size=512 * 1024, proxy=None) as upstream:
        instruction = (
            'Transcris la voix de l’utilisateur en français. Pour la sortie vocale, '
            'dis seulement « Reçu ». MaintiDoc traite la demande séparément.'
        )
        setup = {
            'model': 'models/' + LIVE_MODEL,
            'generationConfig': {'responseModalities': ['AUDIO'], 'maxOutputTokens': 128},
            'inputAudioTranscription': {},
            'realtimeInputConfig': {'automaticActivityDetection': {'disabled': True}},
            'systemInstruction': {'parts': [{'text': instruction + (' ' + PANEL_INSTRUCTION if camera else '')}]},
        }
        if camera:
            setup['tools'] = [{'functionDeclarations': [PANEL_TOOL]}]
        await upstream.send(json.dumps({'setup': setup}))
        async with asyncio.timeout(8):
            if 'setupComplete' not in json.loads(await upstream.recv()):
                raise LiveError('Gemini Live a refusé la session.')
        yield upstream


class MicrophoneTurn:
    """Bound each turn and keep transcription events separate from model output."""

    def __init__(self, is_alarm_readback=None):
        self.phase = 'idle'
        self.byte_count = 0
        self.number = 0
        self.text = ''
        self.interim = ''
        self.sharing = False
        self.camera_sent = False
        self.frame = None
        self.observation = None
        self.observation_received = False
        self.tool_calls = 0
        self.camera_deadline = None
        self.local_deadline = None
        self.local_task = None
        self.is_alarm_readback = is_alarm_readback
        self.readback_deadline = None
        self.pcm = None
        self.receive_timeout = None

    def begin(self):
        if self.phase != 'idle' or self.number >= MAX_TURNS:
            raise LiveError('Terminez le tour en cours ou démarrez un nouvel appel.')
        self.phase = 'recording'
        self.byte_count = 0
        self.text = ''
        self.interim = ''
        self.camera_sent = False
        self.frame = self.observation = None
        self.observation_received = False
        self.tool_calls = 0
        self.camera_deadline = None
        self.local_deadline = None
        self.readback_deadline = None
        self.pcm = bytearray() if self.sharing else None
        self.number += 1

    def add_audio(self, data):
        if self.phase != 'recording' or not 0 < len(data) <= MAX_CHUNK_BYTES or len(data) % 2:
            raise LiveError('Fragment audio invalide.')
        self.byte_count += len(data)
        if self.byte_count > MAX_TURN_BYTES:
            raise LiveError('La prise de parole dépasse 30 secondes.')
        if self.pcm is not None:
            if self.byte_count <= MAX_LOCAL_CAMERA_BYTES:
                self.pcm.extend(data)
            else:
                self.pcm = None

    def end(self, local_check=None):
        if self.phase != 'recording':
            raise LiveError('Aucun tour en cours.')
        self.phase = 'waiting'
        if self.camera_sent:
            now = asyncio.get_running_loop().time()
            self.camera_deadline = now + CAMERA_PROVIDER_SECONDS
            if local_check and self.frame is not None and self.pcm:
                self.local_deadline = now + CAMERA_LOCAL_SECONDS
                self.local_task = asyncio.create_task(local_check(self.frame, bytes(self.pcm)))
                self.local_task.add_done_callback(self._local_reading_ready)
            if self.receive_timeout is not None:
                self.receive_timeout.reschedule(self.local_deadline or self.camera_deadline)
        else:
            self._update_readback_deadline()
        self.pcm = None

    def _update_readback_deadline(self):
        if self.phase != 'waiting' or self.camera_sent or self.is_alarm_readback is None:
            return
        # Give any additional transcript fragment time to invalidate a standalone readback.
        complete = not self.interim and self.is_alarm_readback(self.text)
        self.readback_deadline = asyncio.get_running_loop().time() + READBACK_GRACE_SECONDS if complete else None
        if self.receive_timeout is not None and not self.receive_timeout.expired():
            self.receive_timeout.reschedule(self.readback_deadline)

    def local_reading(self, *, require_cloud):
        task = self.local_task
        if (self.frame is None or self.interim or task is None or not task.done() or task.cancelled()
                or task.exception() is not None or (require_cloud and not self.text)):
            return None
        local = task.result()
        if local:
            panel = PanelCapture(self.frame, self.observation, self.observation_received,
                                 local_code=local.reading.code if local.reading else None, local_checked=True)
            if transcript := select_panel_transcript(local.transcript, self.text, panel):
                return transcript, panel
        return None

    def next_deadline(self):
        if self.local_deadline is not None and self.local_reading(require_cloud=True):
            return asyncio.get_running_loop().time()
        return self.local_deadline or self.camera_deadline or self.readback_deadline

    def _local_reading_ready(self, task):
        timer = self.receive_timeout
        if self.local_task is task and timer is not None and not timer.expired():
            timer.reschedule(self.next_deadline())

    def clear_local_audio(self):
        self.pcm = None
        if self.local_task is not None:
            self.local_task.cancel()
            self.local_task = None

    def collect(self, content):
        if self.phase == 'idle':
            return None
        final = content.get('inputTranscription', {}).get('text', '')
        interim = content.get('interimInputTranscription', {}).get('text', '')
        if final:
            self.text = (self.text + final)[:2000]
            self.interim = ''
        if interim:
            self.interim = interim[:2000]
        if final or interim:
            self._update_readback_deadline()
        return (self.text + interim)[:2000] if final or interim else None

    def short_greeting(self):
        return (self.frame is None and self.byte_count <= MAX_GREETING_BYTES and is_greeting(self.text)
                and (not self.interim or is_greeting(self.interim)))


async def _send_input(upstream, **message):
    await upstream.send(json.dumps({'realtimeInput': message}))


async def _browser_input(socket, upstream, turn, allow_camera, local_check=None, warm_camera=None):
    while True:
        event = await socket.receive()
        control = event.get('text') or ''
        if event['type'] == 'websocket.disconnect' or control == 'hangup':
            return
        if event.get('bytes') is not None:
            data = event['bytes']
            turn.add_audio(data)
            await _send_input(upstream, audio={'data': b64encode(data).decode('ascii'),
                                               'mimeType': 'audio/pcm;rate=16000'})
        elif control == 'begin':
            turn.begin()
            await _send_input(upstream, activityStart={})
            await socket.send_json({'type': 'recording', 'turn': turn.number})
        elif control == 'end':
            turn.end(local_check)
            await _send_input(upstream, activityEnd={})
        elif control == 'camera:share':
            turn.sharing = allow_camera()
            if turn.sharing and warm_camera:
                warm_camera()
            await socket.send_json({'type': 'camera', 'enabled': turn.sharing})
        elif control == 'camera:stop':
            turn.sharing = False
            turn.frame = turn.observation = None
            turn.observation_received = False
            turn.clear_local_audio()
        elif control.startswith('frame:'):
            if not turn.sharing or not allow_camera():
                raise LiveError('Autorisation caméra requise.')
            if turn.phase != 'recording' or turn.camera_sent:
                continue
            frame = decode_camera_frame(control.removeprefix('frame:'))
            turn.frame = frame
            turn.camera_sent = True
            await _send_input(upstream, video={'data': b64encode(frame).decode('ascii'), 'mimeType': 'image/jpeg'})
            await socket.send_json({'type': 'camera_frame', 'turn': turn.number})
        else:
            raise LiveError('Événement audio invalide.')


async def _provider_content(upstream, turn):
    try:
        async with asyncio.timeout_at(turn.next_deadline()) as timer:
            turn.receive_timeout = timer
            message = json.loads(await upstream.recv())
    except TimeoutError as exc:
        raise LiveTurnTimeout('Gemini Live n’a pas terminé le tour dans le délai prévu.') from exc
    finally:
        turn.receive_timeout = None
    if 'goAway' in message:
        raise LiveError('Gemini Live a terminé la connexion. Redémarrez l’appel ou utilisez le mode local.')
    if message.get('toolCall'):
        calls = message['toolCall']['functionCalls']
        responses = []
        for call in calls:
            turn.tool_calls += 1
            if turn.tool_calls > 4:
                raise LiveError('Trop de lectures du panneau pour ce tour.')
            recognized = call.get('name') == PANEL_TOOL_NAME and turn.frame is not None and turn.phase != 'idle'
            if recognized:
                reading = PanelReading.from_args(call.get('args'))
                if not turn.observation_received:
                    turn.observation = reading
                elif turn.observation != reading:
                    turn.observation = None
                turn.observation_received = True
            responses.append({'id': call['id'], 'name': call['name'], 'response': {'received': recognized}})
        await upstream.send(json.dumps({'toolResponse': {'functionResponses': responses}}))
    return message.get('serverContent', {})


async def _collect_late_transcript(upstream, turn, completed):
    # Input transcription can arrive independently of the provider's completion signals.
    try:
        async with asyncio.timeout(TRANSCRIPT_GRACE_SECONDS):
            while True:
                content = await _provider_content(upstream, turn)
                turn.collect(content)
                completed = completed or bool(content.get('turnComplete'))
    except TimeoutError:
        return completed


async def _collect_transcript(socket, upstream, turn, respond):
    while True:
        reconnect = False
        local_panel = None
        try:
            content = await _provider_content(upstream, turn)
            if (text := turn.collect(content)) is not None:
                await socket.send_json({'type': 'partial', 'text': text, 'turn': turn.number})
            if turn.phase != 'waiting':
                continue
            completed = bool(content.get('turnComplete'))
            if not completed and not (content.get('generationComplete') and turn.short_greeting()):
                continue
            if completed:
                turn.local_deadline = turn.camera_deadline = turn.readback_deadline = None
            completed = await _collect_late_transcript(upstream, turn, completed)
            if not completed and not turn.short_greeting():
                continue
        except LiveTurnTimeout:
            if turn.local_deadline is not None:
                fallback_due = asyncio.get_running_loop().time() >= turn.local_deadline
                local = turn.local_reading(require_cloud=not fallback_due)
                if fallback_due or local:
                    turn.local_deadline = None
                if not local:
                    continue
                turn.text, local_panel = local
            reconnect = completed = True
        turn.camera_deadline = turn.readback_deadline = None
        turn.clear_local_audio()

        text = turn.text.strip()
        await socket.send_json({'type': 'transcript', 'text': text, 'turn': turn.number})
        if turn.frame is None:
            reply = await respond(text)
        else:
            panel = local_panel or PanelCapture(turn.frame, turn.observation, turn.observation_received)
            reply = await respond(text, panel=panel)
        await socket.send_json({'type': 'reply', 'text': reply.text, 'citations': reply.citations,
                                'kind': reply.kind, 'runId': reply.run_id, 'turn': turn.number,
                                'hasAudio': bool(reply.wav), 'panelCode': reply.panel_code,
                                'panelSource': reply.panel_source, 'reconnecting': reconnect})
        if reply.wav:
            await socket.send_bytes(reply.wav)
        if reconnect:
            turn.phase = 'closing'
            turn.frame = turn.observation = None
            return True
        if not completed:
            # Piper can play the short greeting while Gemini finishes its reply.
            while not (await _provider_content(upstream, turn)).get('turnComplete'):
                pass
            await _collect_late_transcript(upstream, turn, True)
        turn.phase = 'idle'
        turn.frame = turn.observation = None
        await socket.send_json({'type': 'ready', 'turn': turn.number})


def live_route(browser):
    endpoint = browser.base_path + '/_maintidoc/live-audio'

    def check_access(principal, local):
        with IdentityStore(browser.path, read_only=True) as identities:
            authenticated_user(principal, identities=identities)
        if live_blocker(local=local):
            raise LiveError('Gemini Live est indisponible pour cette session.')

    async def authorize(principal, local, turn):
        while True:
            check_access(principal, local)
            if turn.sharing and not camera_allowed(local=local):
                raise LiveError('Partage caméra désactivé.')
            await asyncio.sleep(1)

    async def relay(socket):
        from websockets.exceptions import InvalidStatus, WebSocketException

        origin_scheme = 'https' if socket.url.scheme == 'wss' else 'http'
        expected_origin = f'{origin_scheme}://{socket.url.netloc}'
        local = socket.url.hostname in {'127.0.0.1', 'localhost', '::1'}
        token = socket.cookies.get(browser.cookie_name, '')
        if ((not local and origin_scheme != 'https') or socket.headers.get('origin') != expected_origin
                or not valid_token(token)):
            await socket.close(code=1008)
            return
        try:
            with IdentityStore(browser.path, read_only=True) as identities:
                principal = identities.principal(token)
                authenticated_user(principal, identities=identities)
        except (IdentityError, sqlite3.Error):
            await socket.close(code=1008)
            return
        if live_blocker(local=local):
            await socket.close(code=1008)
            return
        with _lock:
            available = principal.subject not in _active and len(_active) < 2
            if available:
                _active.add(principal.subject)
        if not available:
            await socket.close(code=1013)
            return

        cancelled = Event()
        data_root = browser.path.parent
        conversation = LiveConversation(data_root, principal, cancelled)

        async def local_check(frame, pcm):
            return await asyncio.to_thread(local_camera_transcript, data_root, frame, pcm)

        async def respond(text, *, panel=None):
            if panel is None:
                reply = await asyncio.to_thread(conversation.speak, text)
            else:
                reply = await asyncio.to_thread(conversation.speak, text, panel=panel)
            check_access(principal, local)
            if panel is not None and not camera_allowed(local=local):
                raise LiveError('Partage caméra désactivé.')
            return reply

        warming = None
        camera_warming = None

        def warm_camera():
            nonlocal camera_warming
            if camera_warming is None:
                camera_warming = asyncio.create_task(asyncio.to_thread(prepare_transcription, data_root))

        try:
            await socket.accept()
            async with asyncio.timeout(MAX_CALL_SECONDS):
                async with asyncio.timeout(5):
                    if await socket.receive_text() != 'consent':
                        raise LiveError('L’accord d’envoi du microphone est requis.')
                    check_access(principal, local)
                    if not await asyncio.to_thread(demo_document_available, data_root, principal):
                        raise LiveError('Le manuel de démonstration est indisponible pour ce compte.')
                warming = asyncio.create_task(asyncio.to_thread(conversation.prepare_voice))
                def allow_camera():
                    return camera_allowed(local=local)

                camera_options = {'camera': True} if allow_camera() else {}
                key = configured_cloud_keys()['GEMINI_API_KEY']
                turn = MicrophoneTurn(conversation.is_complete_alarm_readback)
                while True:
                    async with connect_live(key, **camera_options) as upstream:
                        event = {'type': 'ready'}
                        if turn.number:
                            turn.phase = 'idle'
                            event['turn'] = turn.number
                        await socket.send_json(event)
                        browser_input = asyncio.create_task(_browser_input(socket, upstream, turn, allow_camera,
                                                                           local_check, warm_camera))
                        transcript = asyncio.create_task(_collect_transcript(socket, upstream, turn, respond))
                        auth = asyncio.create_task(authorize(principal, local, turn))
                        tasks = (browser_input, transcript, auth)
                        reconnect = False
                        try:
                            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                            for task in done:
                                task.result()
                            reconnect = done == {transcript} and transcript.result()
                        finally:
                            turn.clear_local_audio()
                            if not reconnect:
                                cancelled.set()
                            for task in tasks:
                                task.cancel()
                            await asyncio.gather(*tasks, return_exceptions=True)
                    if not reconnect:
                        break
                    check_access(principal, local)
                    if turn.sharing and not allow_camera():
                        raise LiveError('Partage caméra désactivé.')
        except WebSocketDisconnect:
            pass
        except (IdentityError, TimeoutError, WebSocketException, OSError, ValueError, KeyError, sqlite3.Error) as exc:
            if socket.client_state == WebSocketState.CONNECTED:
                try:
                    quota = isinstance(exc, InvalidStatus) and exc.response.status_code == 429
                    event = 'quota' if quota else 'unavailable'
                    await socket.send_json({'type': event})
                except WebSocketDisconnect:
                    pass
        finally:
            cancelled.set()
            if warming is not None:
                warming.cancel()
                await asyncio.gather(warming, return_exceptions=True)
            if camera_warming is not None:
                camera_warming.cancel()
                await asyncio.gather(camera_warming, return_exceptions=True)
            with _lock:
                _active.discard(principal.subject)
            if socket.client_state == WebSocketState.CONNECTED:
                try:
                    await socket.close()
                except WebSocketDisconnect:
                    pass

    return WebSocketRoute(endpoint, relay)
