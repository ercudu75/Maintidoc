"""Exercise hands-free calls without cloud billing."""
import asyncio
from base64 import b64encode
from contextlib import asynccontextmanager
from io import BytesIO
import json
from types import SimpleNamespace

from PIL import Image
import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from streamlit.testing.v1 import AppTest

from maintidoc import gemini_live, gemini_live_ui, live_conversation
from maintidoc.browser_sessions import BrowserSessions
from maintidoc.identity import IdentityStore
from maintidoc.live_camera import LocalPanelCheck, PanelCapture, PanelReading, decode_camera_frame
from maintidoc.live_conversation import LiveConversation, SpokenReply


@pytest.fixture
def relay(tmp_path, monkeypatch):
    path = tmp_path / 'identity.sqlite3'
    password = 'Mot de passe de démonstration Live 2026!'
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB', str(path))
    with IdentityStore(path) as identities:
        identities.bootstrap('admin@example.com', 'Admin', password)
        token = identities.login('admin@example.com', password)
    browser = BrowserSessions(path)
    app = Starlette(routes=[gemini_live.live_route(browser)])
    return app, browser, token


def test_checks_provider_audio_scope_and_free_setting(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini_live, 'PROJECT_ROOT', tmp_path)
    monkeypatch.setattr(gemini_live, 'provider_allowed', lambda *args, **options: False)
    assert 'autorisation' in gemini_live.live_blocker()
    monkeypatch.setattr(gemini_live, 'provider_allowed',
                        lambda *args, **options: options == {'category': 'live_audio', 'organizational': True})
    monkeypatch.delenv('MAINTIDOC_GEMINI_LIVE_FREE_TIER', raising=False)
    assert 'palier gratuit' in gemini_live.live_blocker()
    monkeypatch.setenv('MAINTIDOC_GEMINI_LIVE_FREE_TIER', '1')
    monkeypatch.setattr(gemini_live, 'configured_cloud_keys', lambda: {})
    assert 'clé Gemini' in gemini_live.live_blocker()


def test_personal_demo_flag_is_local_and_respects_provider_suspension(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini_live, 'PROJECT_ROOT', tmp_path)
    (tmp_path / '.env').write_text('MAINTIDOC_LIVE_AUDIO_DEMO=1\nMAINTIDOC_GEMINI_LIVE_FREE_TIER=1\n')
    monkeypatch.setattr(gemini_live, 'invitation_settings', lambda: {'mode': 'personal-demo'})
    monkeypatch.setattr(gemini_live, 'provider_allowed', lambda *args, **kwargs: False)
    monkeypatch.setattr(gemini_live, 'configured_cloud_keys', lambda: {'GEMINI_API_KEY': 'fixture'})
    assert gemini_live.live_blocker() is None
    assert 'autorisation' in gemini_live.live_blocker(local=False)
    monkeypatch.setattr(gemini_live, 'provider_suspended', lambda provider: True)
    assert 'autorisation' in gemini_live.live_blocker()


def test_relay_denies_unapproved_unauthenticated_and_foreign_origins(relay, monkeypatch):
    app, browser, token = relay
    monkeypatch.setattr(gemini_live, 'live_blocker', lambda **options: 'blocked')
    with TestClient(app) as client:
        for headers in ({'Origin': 'http://testserver'},
                        {'Origin': 'https://example.com', 'Cookie': f'{browser.cookie_name}={token}'},
                        {'Origin': 'https://testserver', 'Cookie': f'{browser.cookie_name}={token}'}):
            with pytest.raises(WebSocketDisconnect) as exc, client.websocket_connect(
                    'wss://testserver/_maintidoc/live-audio', headers=headers):
                pytest.fail('Le WebSocket ne doit pas accepter cette session.')
            assert exc.value.code == 1008


def test_consent_pcm_two_turns_and_no_generated_audio(relay, monkeypatch):
    app, browser, token = relay
    monkeypatch.setattr(gemini_live, 'live_blocker', lambda **options: None)
    monkeypatch.setattr(gemini_live, 'provider_allowed', lambda *args, **options: True)
    monkeypatch.setattr(gemini_live, 'camera_allowed', lambda **options: False)
    monkeypatch.setattr(gemini_live, 'configured_cloud_keys', lambda: {'GEMINI_API_KEY': 'fixture'})
    monkeypatch.setattr(gemini_live, 'demo_document_available', lambda *args: True)
    spoken = []
    preloaded = []

    def speak(transcript):
        spoken.append(transcript)
        return SpokenReply('Réponse locale', run_id='same-run', wav=b'Piper fixture')

    monkeypatch.setattr(gemini_live, 'LiveConversation', lambda *args: SimpleNamespace(
        speak=speak, prepare_voice=lambda: preloaded.append(True), is_complete_alarm_readback=lambda text: False,
    ))
    received = []
    transcripts = iter(('Le voyant orange clignote.', 'Le code est AL-02.'))

    class Upstream:
        def __init__(self):
            self.events = asyncio.Queue()

        async def send(self, message):
            incoming = json.loads(message)['realtimeInput']
            received.append(incoming)
            if 'audio' in incoming:
                self.events.put_nowait({'serverContent': {'interimInputTranscription': {'text': 'Son…'}}})
            if 'activityEnd' in incoming:
                self.events.put_nowait({'serverContent': {
                    'modelTurn': {'parts': [{'text': 'Diagnostic inventé'}]}, 'turnComplete': True,
                }})
                self.events.put_nowait({'serverContent': {'inputTranscription': {'text': next(transcripts)}}})

        async def recv(self):
            return json.dumps(await self.events.get())

    @asynccontextmanager
    async def mock_live(key):
        assert key == 'fixture'
        received.append('connected')
        yield Upstream()

    monkeypatch.setattr(gemini_live, 'connect_live', mock_live)
    headers = {'Origin': 'https://testserver', 'Cookie': f'{browser.cookie_name}={token}'}
    with TestClient(app) as client:
        with client.websocket_connect('wss://testserver/_maintidoc/live-audio', headers=headers) as socket:
            socket.send_text('begin')
            assert socket.receive_json() == {'type': 'unavailable'}
        assert received == []
        with client.websocket_connect('wss://testserver/_maintidoc/live-audio', headers=headers) as socket:
            socket.send_text('consent')
            assert socket.receive_json() == {'type': 'ready'}
            for number, wording in enumerate(('Le voyant orange clignote.', 'Le code est AL-02.'), 1):
                socket.send_text('begin')
                assert socket.receive_json() == {'type': 'recording', 'turn': number}
                socket.send_bytes(b'\x01\x00')
                assert socket.receive_json() == {'type': 'partial', 'text': 'Son…', 'turn': number}
                socket.send_text('end')
                assert socket.receive_json() == {'type': 'transcript', 'text': wording, 'turn': number}
                reply = socket.receive_json()
                assert reply['text'] == 'Réponse locale' and reply['runId'] == 'same-run'
                assert reply['turn'] == number
                assert socket.receive_bytes() == b'Piper fixture'
                assert socket.receive_json() == {'type': 'ready', 'turn': number}
            socket.send_text('hangup')
            assert socket.receive()['type'] == 'websocket.close'
    one_turn = [{'activityStart': {}}, {'audio': {'data': 'AQA=', 'mimeType': 'audio/pcm;rate=16000'}}, {'activityEnd': {}}]
    assert received == ['connected', *one_turn, *one_turn]
    assert spoken == ['Le voyant orange clignote.', 'Le code est AL-02.']
    assert preloaded == [True]


def camera_jpeg(size=(64, 48)):
    output = BytesIO()
    Image.new('RGB', size).save(output, 'JPEG')
    return output.getvalue()


def test_camera_demo_requires_its_own_local_permission(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini_live, 'PROJECT_ROOT', tmp_path)
    monkeypatch.setattr(gemini_live, 'provider_allowed', lambda *args, **options: False)
    monkeypatch.setattr(gemini_live, 'invitation_settings', lambda: {'mode': 'personal-demo'})
    monkeypatch.setenv('MAINTIDOC_LIVE_AUDIO_DEMO', '1')
    monkeypatch.delenv('MAINTIDOC_LIVE_CAMERA_DEMO', raising=False)
    assert not gemini_live.camera_allowed()
    monkeypatch.setenv('MAINTIDOC_LIVE_CAMERA_DEMO', '1')
    assert gemini_live.camera_allowed()
    assert not gemini_live.camera_allowed(local=False)


def test_camera_stream_uses_one_bounded_image_during_speech():
    frame = 'frame:' + b64encode(camera_jpeg()).decode()
    end = {'type': 'websocket.disconnect'}

    async def check():
        incoming = asyncio.Queue()
        messages = []

        async def send(message):
            messages.append(json.loads(message))

        async def notify(message):
            messages.append(message)

        turn = gemini_live.MicrophoneTurn()
        upstream = SimpleNamespace(send=send)
        socket = SimpleNamespace(receive=incoming.get, send_json=notify)
        for control in ('camera:share', 'begin', frame, frame, 'end', 'camera:stop'):
            incoming.put_nowait({'type': 'websocket.receive', 'text': control})
        incoming.put_nowait(end)
        await gemini_live._browser_input(socket, upstream, turn, lambda: True)
        sent = [item['realtimeInput'] for item in messages if 'realtimeInput' in item]
        assert [tuple(event) for event in sent] == [('activityStart',), ('video',), ('activityEnd',)]
        assert sent[1]['video']['mimeType'] == 'image/jpeg'
        assert turn.frame is None and not turn.sharing

        incoming.put_nowait({'type': 'websocket.receive', 'text': frame})
        with pytest.raises(gemini_live.LiveError, match='Autorisation caméra'):
            await gemini_live._browser_input(socket, upstream, turn, lambda: True)

    asyncio.run(check())


def test_camera_accepts_only_valid_small_jpeg():
    jpg = camera_jpeg()
    assert decode_camera_frame(b64encode(jpg)) == jpg
    with pytest.raises(ValueError, match='Dimensions'):
        decode_camera_frame(b64encode(camera_jpeg((961, 48))))
    with pytest.raises(ValueError, match='volumineuse'):
        decode_camera_frame('A' * 400_000)
    with pytest.raises(OSError):
        decode_camera_frame(b64encode(b'wrong content'))


def test_camera_timeout_reconnects_without_losing_call_or_camera(relay, monkeypatch):
    app, browser, token = relay
    monkeypatch.setattr(gemini_live, 'CAMERA_PROVIDER_SECONDS', 0.03)
    monkeypatch.setattr(gemini_live, 'live_blocker', lambda **options: None)
    monkeypatch.setattr(gemini_live, 'camera_allowed', lambda **options: True)
    monkeypatch.setattr(gemini_live, 'configured_cloud_keys', lambda: {'GEMINI_API_KEY': 'fixture'})
    monkeypatch.setattr(gemini_live, 'demo_document_available', lambda *args: True)
    frame = camera_jpeg()
    opened = []
    spoken = []

    def speak(transcript, *, panel):
        spoken.append((transcript, panel))
        return SpokenReply('Réponse du manuel', wav=b'Piper fixture')

    monkeypatch.setattr(gemini_live, 'LiveConversation',
                        lambda *args: SimpleNamespace(speak=speak, prepare_voice=lambda: None,
                                                       is_complete_alarm_readback=lambda text: False))

    class Upstream:
        def __init__(self, session):
            self.session = session
            self.events = asyncio.Queue()

        async def send(self, message):
            event = json.loads(message)
            if 'activityEnd' in event.get('realtimeInput', {}):
                self.events.put_nowait({'serverContent': {
                    'inputTranscription': {'text': 'Quel code est affiché ?'},
                }})
                if self.session == 2:
                    self.events.put_nowait({'toolCall': {'functionCalls': [{
                        'id': 'reading', 'name': 'observe_panel',
                        'args': {'model': 'SAN-LAB-2000', 'alarm_code': 'AL-02'},
                    }]}})
                    self.events.put_nowait({'serverContent': {'turnComplete': True}})

        async def recv(self):
            return json.dumps(await self.events.get())

    @asynccontextmanager
    async def connect(key, *, camera):
        assert key == 'fixture' and camera
        opened.append(True)
        yield Upstream(len(opened))

    monkeypatch.setattr(gemini_live, 'connect_live', connect)
    headers = {'Origin': 'https://testserver', 'Cookie': f'{browser.cookie_name}={token}'}
    with TestClient(app) as client, client.websocket_connect(
            'wss://testserver/_maintidoc/live-audio', headers=headers) as socket:
        socket.send_text('consent')
        assert socket.receive_json() == {'type': 'ready'}
        socket.send_text('camera:share')
        assert socket.receive_json() == {'type': 'camera', 'enabled': True}
        for number in (1, 2):
            socket.send_text('begin')
            assert socket.receive_json() == {'type': 'recording', 'turn': number}
            socket.send_text('frame:' + b64encode(frame).decode())
            assert socket.receive_json() == {'type': 'camera_frame', 'turn': number}
            socket.send_text('end')
            assert socket.receive_json()['type'] == 'partial'
            assert socket.receive_json()['type'] == 'transcript'
            reply = socket.receive_json()
            assert reply['type'] == 'reply' and reply['reconnecting'] is (number == 1)
            assert socket.receive_bytes() == b'Piper fixture'
            assert socket.receive_json() == {'type': 'ready', 'turn': number}
        socket.send_text('hangup')
        assert socket.receive()['type'] == 'websocket.close'
    assert len(opened) == 2
    assert spoken == [
        ('Quel code est affiché ?', PanelCapture(frame, None)),
        ('Quel code est affiché ?', PanelCapture(frame, PanelReading('sanlab2000', 'AL-02'), True)),
    ]


@pytest.mark.parametrize(('local_code', 'cloud_text', 'cloud_code', 'cloud_first', 'expected'), [
    ('AL-02', 'Quel code est affiché sur ce panneau ?', None, True, 'Pré-alerte'),
    ('AL-02', 'Quel code est affiché sur ce panneau ?', None, False, 'Pré-alerte'),
    (None, 'Quel code est affiché sur ce panneau ?', None, True, 'Recadrez'),
    ('AL-03', 'Peux-tu confirmer AL-02 sur le panneau ?', None, False, 'diffère'),
    ('AL-03', 'Peux-tu confirmer que A.02 est affiché sur ce panneau ?', None, False, 'Relisez'),
    ('AL-02', 'Quel code est affiché sur ce panneau ?', 'AL-03', False, 'divergent'),
    ('AL-02', 'Que signifie WWPN ?', None, False, None),
])
def test_early_camera_selects_a_verified_reading_or_a_clarification(
        tmp_path, monkeypatch, local_code, cloud_text, cloud_code, cloud_first, expected):
    monkeypatch.setattr(gemini_live, 'CAMERA_LOCAL_SECONDS', 0.8)
    monkeypatch.setattr(gemini_live, 'CAMERA_PROVIDER_SECONDS', 2)

    async def check():
        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
        finish_local = asyncio.Event()
        if not cloud_first:
            finish_local.set()
        lookups = []
        frame = camera_jpeg()
        turn = gemini_live.MicrophoneTurn()
        turn.sharing = True
        turn.begin()
        pcm = b'\x01\x00' * 80
        turn.add_audio(pcm)
        turn.camera_sent = True
        turn.frame = frame
        turn.observation = PanelReading('sanlab2000', cloud_code) if cloud_code else None
        turn.observation_received = cloud_code is not None

        async def local_check(image, audio):
            assert (image, audio) == (frame, pcm)
            await finish_local.wait()
            reading = PanelReading('sanlab2000', local_code) if local_code else None
            return LocalPanelCheck('Quel code est affiché sur ce panneau ?', reading)

        call = LiveConversation(tmp_path, None, None)

        def look_up(text, **options):
            lookups.append(text)
            return SpokenReply('Pré-alerte', citations=({'page': 5},), kind='answer')

        monkeypatch.setattr(call, '_document_reply', look_up)
        monkeypatch.setattr(live_conversation, 'read_displayed_alarm', lambda *args:
                            pytest.fail('La lecture locale déjà effectuée ne doit pas être relancée.'))
        async def respond(text, *, panel):
            return call.reply(text, panel=panel)

        upstream = SimpleNamespace(recv=incoming.get)
        socket = SimpleNamespace(send_json=outgoing.put)
        turn.end(local_check)
        await incoming.put(json.dumps({'serverContent': {'inputTranscription': {'text': cloud_text}}}))
        worker = asyncio.create_task(gemini_live._collect_transcript(socket, upstream, turn, respond))
        try:
            assert (await asyncio.wait_for(outgoing.get(), 1))['type'] == 'partial'
            finish_local.set()
            if expected is None:
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(outgoing.get(), 0.12)
                await incoming.put(json.dumps({'serverContent': {'turnComplete': True}}))
            assert (await asyncio.wait_for(outgoing.get(), 0.4 if expected else 0.9))['type'] == 'transcript'
            reply = await asyncio.wait_for(outgoing.get(), 0.9)
            assert reply['type'] == 'reply' and reply['reconnecting'] is (expected is not None)
            if expected:
                assert expected in reply['text']
                if expected == 'Pré-alerte':
                    assert lookups == ['Que signifie le code AL-02 ?'] and reply['citations'] == ({'page': 5},)
                else:
                    assert reply['kind'] == 'clarification'
                    assert not lookups and not reply['citations'] and not reply['runId'] and not reply['panelCode']
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    asyncio.run(check())


def test_local_camera_preserves_the_complete_question_and_unreadable_ocr_result(tmp_path, monkeypatch):
    monkeypatch.setattr(live_conversation, 'read_displayed_alarm', lambda *args: ('al-02', None))
    monkeypatch.setattr(live_conversation, 'transcribe_audio', lambda *args: 'Quel code est affiché sur ce panneau ?')
    assert live_conversation.local_camera_transcript(tmp_path, b'jpeg', b'\x00\x00').reading.code == 'AL-02'
    longer_question = 'Quel code est affiché sur ce panneau ? Je pense que c’est AL-03.'
    monkeypatch.setattr(live_conversation, 'transcribe_audio', lambda *args: longer_question)
    monkeypatch.setattr(live_conversation, 'read_displayed_alarm', lambda *args: (None, 'unreadable'))
    result = live_conversation.local_camera_transcript(tmp_path, b'jpeg', b'\x00\x00')
    assert result == LocalPanelCheck(longer_question, None)


@pytest.mark.parametrize(('reading', 'ocr_code', 'question', 'expected'), [
    (PanelReading('sanlab2000', 'AL-02'), 'al-02', 'Quel code est affiché sur ce panneau ?', 'AL-02'),
    (PanelReading('sanlab2000', 'AL-03'), 'al-03', 'Peux-tu confirmer AL-02 sur ce panneau ?', 'diffère'),
    (PanelReading('sanlab2000', 'AL-03'), 'al-02', 'Quel code est affiché sur ce panneau ?', 'divergent'),
    (PanelReading('sanlab2000', 'AL-02'), None, 'Quel code est affiché sur ce panneau ?', 'Recadrez'),
    (None, 'al-02', 'Quel code est affiché sur ce panneau ?', 'Recadrez'),
])
def test_camera_only_answers_from_corroborated_panel_reading(tmp_path, monkeypatch, reading, ocr_code, question, expected):
    monkeypatch.setattr(live_conversation, 'read_displayed_alarm', lambda *args: (ocr_code, None))
    call = LiveConversation(tmp_path, None, None)
    submitted = []

    def documentary(text):
        submitted.append(text)
        return SpokenReply('Pré-alerte du manuel', citations=({'page': 5},), kind='answer')

    monkeypatch.setattr(call, '_document_reply', documentary)
    reply = call.reply(question, panel=PanelCapture(b'fixture', reading, observation_received=True))
    if expected == 'AL-02':
        assert submitted == ['Que signifie le code AL-02 ?']
        assert reply.panel_code == expected and reply.citations[0]['page'] == 5
    else:
        assert expected in reply.text
        assert not submitted and not reply.citations and reply.panel_code is None


def test_camera_can_use_exact_local_reading_when_gemini_omits_observation(tmp_path, monkeypatch):
    monkeypatch.setattr(live_conversation, 'read_displayed_alarm', lambda *args: ('al-03', None))
    call = LiveConversation(tmp_path, None, None)
    monkeypatch.setattr(call, '_document_reply', lambda text, **options: SpokenReply(
        'Signification du manuel', citations=({'page': 5},), kind='answer',
    ))
    panel = PanelCapture(b'fixture', None)
    reply = call.reply('Quel code est affiché sur ce panneau ?', panel=panel)
    assert reply.panel_code == 'AL-03' and reply.panel_source == 'OCR local'
    for transcript in ('Peux-tu confirmer que le code A.02 est affiché sur ce panneau ?',
                       'Peux-tu confirmer que le code à point et le point 02 est affiché sur ce panneau ?'):
        conflict = call.reply(transcript, panel=panel)
        assert 'AL-03' in conflict.text and 'Relisez' in conflict.text and not conflict.citations


def test_live_catalog_alarm_cites_page_five_and_rechecks_access_after_synthesis(tmp_path, monkeypatch):
    from hashlib import sha256
    from threading import Event
    from maintidoc.storage import Store
    from maintidoc.workflow_backend import ProcessBackend
    from test_storage import ENCODERS
    from test_workflow import principal

    monkeypatch.setenv('MAINTIDOC_QDRANT_URL', ':local:')
    monkeypatch.setattr(live_conversation, 'is_cloud_demo', lambda build: build['document_id'] == 'SAN-MAN-001')
    source = tmp_path / 'manuel.pdf'
    source.write_bytes(b'Manuel fictif')
    source_hash = sha256(source.read_bytes()).hexdigest()
    spec = {'document_id': 'SAN-MAN-001', 'source': source.name, 'revision': '1.1',
            'equipment_family': 'SAN-LAB-2000', 'allowed_groups': ['san-demo']}
    header = ['Code', 'État', 'Signification']
    alarm_row = ['AL-02', 'Orange', 'Disque en pré-alerte']
    table = {'id': 'SAN-MAN-001:1.1:P5-TABLE', 'type': 'table', 'page': 5, 'bbox': [0, 0, 50, 50],
             'header': header, 'rows': [header, alarm_row], 'text': ' | '.join(alarm_row)}
    with Store(tmp_path) as store:
        build_id = store.start_build(spec, source_hash, 'alarm-fixture', ENCODERS)
        store.publish(build_id, [table], {'text': [[1, 0, 0]], 'image': []}, source)

    def unexpected_worker(*args, **kwargs):
        pytest.fail('La définition exacte doit lire le catalogue sans lancer de processus.')

    monkeypatch.setattr(ProcessBackend, 'run', unexpected_worker)
    monkeypatch.setattr(live_conversation, 'synthesize_answer', lambda *args: b'voix')
    call = LiveConversation(tmp_path, principal(), Event())
    panel = PanelCapture(camera_jpeg(), None, local_code='AL-02')
    question = 'Quel code est affiché sur ce panneau ?'
    reply = call.speak(question, panel=panel)
    assert reply.kind == 'answer' and 'pré-alerte' in reply.text and reply.wav
    assert [(cite['document_id'], cite['page'], cite['build_id']) for cite in reply.citations] == [
        ('SAN-MAN-001', 5, build_id),
    ]

    def revoke_access(*args):
        with Store(tmp_path) as store:
            store.set_groups('SAN-MAN-001', ['autre-equipe'])
        return b'voix'

    monkeypatch.setattr(live_conversation, 'synthesize_answer', revoke_access)
    revoked = call.speak(question, panel=panel)
    assert revoked.kind == 'blocked' and not revoked.wav and not revoked.citations


def test_input_limits(monkeypatch):
    monkeypatch.setattr(gemini_live, 'MAX_TURN_BYTES', 4)
    turn = gemini_live.MicrophoneTurn()
    with pytest.raises(gemini_live.LiveError):
        turn.add_audio(b'00')
    turn.begin()
    with pytest.raises(gemini_live.LiveError):
        turn.add_audio(b'0')
    turn.add_audio(b'0000')
    with pytest.raises(gemini_live.LiveError, match='30 secondes'):
        turn.add_audio(b'00')


def test_early_greeting_keeps_microphone_closed_until_gemini_completes(monkeypatch):
    monkeypatch.setattr(gemini_live, 'TRANSCRIPT_GRACE_SECONDS', 0.01)

    async def check():
        incoming, outgoing = asyncio.Queue(), asyncio.Queue()

        async def respond(text):
            assert text == 'Bonjour.'
            return SpokenReply('Bonjour !', wav=b'Piper test')

        turn = gemini_live.MicrophoneTurn()
        turn.begin()
        turn.add_audio(bytes(320))
        turn.end()
        upstream = SimpleNamespace(recv=incoming.get)
        socket = SimpleNamespace(send_json=outgoing.put, send_bytes=outgoing.put)
        task = asyncio.create_task(gemini_live._collect_transcript(socket, upstream, turn, respond))
        try:
            async with asyncio.timeout(2):
                await incoming.put(json.dumps({'serverContent': {'inputTranscription': {'text': 'Bonjour.'}}}))
                await incoming.put(json.dumps({'serverContent': {'generationComplete': True}}))
                assert (await outgoing.get())['type'] == 'partial'
                assert (await outgoing.get())['type'] == 'transcript'
                assert (await outgoing.get())['type'] == 'reply'
                assert await outgoing.get() == b'Piper test'
                assert turn.phase == 'waiting' and outgoing.empty()
                await incoming.put(json.dumps({'serverContent': {'turnComplete': True}}))
                assert await outgoing.get() == {'type': 'ready', 'turn': 1}
                assert turn.phase == 'idle'
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(check())


@pytest.mark.parametrize('audio_bytes', [320, gemini_live.MAX_GREETING_BYTES + 2])
def test_greeting_prefix_does_not_publish_before_following_question(monkeypatch, audio_bytes):
    monkeypatch.setattr(gemini_live, 'TRANSCRIPT_GRACE_SECONDS', 0.01)

    async def check():
        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
        submitted = []

        async def respond(text):
            submitted.append(text)
            return SpokenReply('Réponse avec preuve', wav=b'Piper test')

        turn = gemini_live.MicrophoneTurn()
        turn.begin()
        for offset in range(0, audio_bytes, 4096):
            turn.add_audio(bytes(min(4096, audio_bytes - offset)))
        turn.end()
        upstream = SimpleNamespace(recv=incoming.get)
        socket = SimpleNamespace(send_json=outgoing.put, send_bytes=outgoing.put)
        task = asyncio.create_task(gemini_live._collect_transcript(socket, upstream, turn, respond))
        try:
            async with asyncio.timeout(2):
                for content in ({'inputTranscription': {'text': 'Bonjour,'}},
                                {'generationComplete': True},
                                {'inputTranscription': {'text': ' que signifie AL-02 ?'}}):
                    await incoming.put(json.dumps({'serverContent': content}))
                assert (await outgoing.get())['type'] == 'partial'
                while not incoming.empty():
                    await asyncio.sleep(0)
                assert not submitted
                await incoming.put(json.dumps({'serverContent': {'turnComplete': True}}))
                while (await outgoing.get())['type'] == 'partial':
                    pass
                assert (await outgoing.get())['type'] == 'reply'
                assert await outgoing.get() == b'Piper test'
                assert await outgoing.get() == {'type': 'ready', 'turn': 1}
                assert submitted == ['Bonjour, que signifie AL-02 ?']
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(check())


def test_live_opens_controls_only_after_consent(tmp_path, monkeypatch):
    monkeypatch.setattr(gemini_live_ui, 'browser_sessions', lambda path: SimpleNamespace(base_path=''))
    monkeypatch.setattr(gemini_live_ui, 'live_blocker', lambda: None)
    mounts = []
    monkeypatch.setattr(gemini_live_ui, '_microphone', lambda: lambda **options: mounts.append(options))
    app = AppTest.from_string(f"""
from pathlib import Path
from maintidoc.gemini_live_ui import render_live_call
render_live_call(Path({str(tmp_path)!r}))
""").run()
    assert not mounts
    app.checkbox[0].check().run()
    assert mounts[0]['data']['endpoint'] == '/_maintidoc/live-audio'


@pytest.mark.parametrize(('transcript', 'expected'), [
    ('Bonjour.', 'Bonjour !'),
    ('Salut MaintiDoc !', 'Bonjour !'),
    ('Dans le manuel du Saint-Hilaire-20.', 'Je peux vous aider avec le manuel du SAN-LAB-2000.'),
    ('Quel temps fait-il à Casablanca ?', 'Je peux vous aider avec le manuel du SAN-LAB-2000.'),
])
def test_simple_live_reply_skips_the_document_workflow(tmp_path, monkeypatch, transcript, expected):
    from threading import Event

    def unexpected(*args, **kwargs):
        pytest.fail('Cette demande ne doit jamais lancer une recherche dans le manuel.')

    monkeypatch.setattr(live_conversation, 'demo_document_available', unexpected)
    monkeypatch.setattr(live_conversation, 'synthesize_answer', lambda *args: b'Piper test')
    reply = LiveConversation(tmp_path, None, Event()).speak(transcript)
    assert reply.text.startswith(expected) and reply.wav
    assert reply.run_id is None and not reply.citations


@pytest.mark.parametrize('transcript', [
    'Bonjour, que signifie le code AL-02 ?',
    'Dans le manuel du SAN-LAB-2000, que signifie AL-02 ?',
    'Quels contrôles effectuer quand la baie est silencieuse ?',
])
def test_live_still_routes_substantive_questions_to_the_manual(tmp_path, monkeypatch, transcript):
    from threading import Event

    submitted = []
    call = LiveConversation(tmp_path, None, Event())
    monkeypatch.setattr(call, '_document_reply', lambda text: submitted.append(text))
    call.reply(transcript)
    assert len(submitted) == 1


@pytest.mark.parametrize('transcript', [
    'donc bonjour, que signifie le code AL-02?',
    'Euh, bonjour MaintiDoc, qu’est-ce que signifie le code AL02 s’il te plaît ?',
    'Ça signifie quoi le code AL-02 ?',
    'Le code AL 0 2, ça veut dire quoi ?',
    'Est-ce que tu peux me dire ce que signifie le code A L zéro deux ?',
    'C’est quoi le code d’alarme AL, 02 ?',
    'Quelle est la signification du code AL-02 dans le manuel du SAN-LAB-2000 ?',
])
def test_spoken_wording_reaches_the_direct_alarm_lookup(tmp_path, monkeypatch, transcript):
    from threading import Event

    submitted = []
    call = LiveConversation(tmp_path, None, Event())
    monkeypatch.setattr(call, '_document_reply', lambda text: submitted.append(text))
    call.reply(transcript)
    assert [live_conversation.text_alarm_lookup(text) for text in submitted] == [('al-02', None)]


@pytest.mark.parametrize('transcript', [
    'Que faire quand le code AL-02 est affiché ?',
    'Donc, qu’est-ce que je dois faire pour le code AL02 s’il te plaît ?',
    'J’ai le code AL zéro deux, qu’est-ce qu’il faut faire ?',
    'Quand le code AL-02 s’affiche, que dois-je faire ?',
    'Que signifie le code AL-02 et comment le corriger ?',
    'Quelles vérifications faire pour AL-02 ?',
])
def test_spoken_action_request_reads_the_documented_response(tmp_path, monkeypatch, transcript):
    from threading import Event

    submitted = []
    call = LiveConversation(tmp_path, None, Event())
    monkeypatch.setattr(call, '_document_reply', lambda text: submitted.append(text))
    call.reply(transcript, panel=PanelCapture(b'fixture', None, observation_received=True, local_checked=True))
    assert submitted == ['Que faire pour le code AL-02 ?']


def test_spoken_definition_answers_even_when_the_shared_panel_is_unreadable(tmp_path, monkeypatch):
    from threading import Event

    submitted = []
    call = LiveConversation(tmp_path, None, Event())
    monkeypatch.setattr(call, '_document_reply', lambda text: submitted.append(text))
    question = 'donc bonjour, que signifie le code AL-02 ?'
    panel = PanelCapture(b'fixture', None, observation_received=True, local_checked=True)
    assert live_conversation.select_panel_transcript(question, question, panel) is None
    call.reply(question, panel=panel)
    assert [live_conversation.text_alarm_lookup(text) for text in submitted] == [('al-02', None)]


@pytest.mark.parametrize('transcript', [
    'Que faire pour le code AL-02 sur le SAN-LAB-3000 ?',
    'Que faire si AL-02 et AL-03 sont affichés ?',
    'Que ne pas faire pour le code AL-02 ?',
    'Que faire quand le code AL-02 revient après un remplacement ?',
    'Que ne signifie pas le code AL-02 ?',
    'Que signifie le code AL-02 sur le SAN-LAB-3000 ?',
    'Que signifient les codes AL-02 et AL-03 ?',
])
def test_other_alarm_questions_keep_their_full_wording(transcript):
    assert live_conversation.spoken_alarm_question(transcript) is None


def test_live_unrecognized_alarm_number_asks_for_the_code_before_searching(tmp_path, monkeypatch):
    from threading import Event

    submitted = []
    call = LiveConversation(tmp_path, None, Event())
    monkeypatch.setattr(call, '_document_reply', lambda text: submitted.append(text))
    assert call.reply('Que signifie le code A.2.02 ?').text.startswith('Épelez le code complet')
    assert submitted == []
    call.reply('Le code affiché est A. L. zéro deux.')
    assert submitted == ['Que signifie le code AL-02 ?']


def test_preloaded_piper_greeting_reuses_the_audio(tmp_path, monkeypatch):
    from threading import Event

    synthesis = []
    def speak(text, root):
        synthesis.append(text)
        return b'Piper fixture'

    monkeypatch.setattr(live_conversation, 'synthesize_answer', speak)
    call = LiveConversation(tmp_path, None, Event())
    call.prepare_voice()
    assert len(synthesis) == 1
    assert call.speak('Bonjour.').wav == b'Piper fixture'
    assert len(synthesis) == 1


@pytest.mark.parametrize('transcript', ['Bonjour, que signifie AL-02 ?', 'Bonjour, que signifie à point L.02 ?'])
def test_greeting_then_alarm_question_reaches_the_manual_row(tmp_path, monkeypatch, transcript):
    from threading import Event
    from test_workflow import FixtureBackend, principal
    from maintidoc.workflow import ControlledWorkflow

    backend = FixtureBackend()
    monkeypatch.setattr(live_conversation, 'demo_document_available', lambda *args: True)
    monkeypatch.setattr(live_conversation, 'ControlledWorkflow',
                        lambda *args, **options: ControlledWorkflow(*args, **{**options, 'backend': backend}))
    call = LiveConversation(tmp_path, principal(), Event())
    reply = call.reply(transcript)
    assert reply.kind == 'answer' and 'pré-alerte' in reply.text and reply.citations[0]['page'] == 5
    assert [stage for stage, _ in backend.seen] == ['inspect', 'alarm_lookup', 'inspect']


@pytest.mark.parametrize(('clarifications', 'code'), [
    (('Le code affiché est A.L.02.',), 'AL-02'),
    (('A L zéro deux.',), 'AL-02'),
    (('Oui, je confirme.',), 'AL-02'),
    (('Non, le code affiché est AL-01.',), 'AL-01'),
    (('Non.', 'Oui.', 'AL-01.'), 'AL-01'),
    (('Le code affiché est L02.', 'Oui, je confirme.'), 'AL-02'),
])
def test_readback_after_ambiguous_alarm_keeps_the_original_lookup(tmp_path, monkeypatch, clarifications, code):
    from threading import Event
    from test_workflow import FixtureBackend, principal
    from maintidoc.workflow import ControlledWorkflow

    backend = FixtureBackend()
    monkeypatch.setattr(live_conversation, 'demo_document_available', lambda *args: True)
    monkeypatch.setattr(live_conversation, 'ControlledWorkflow',
                        lambda *args, **options: ControlledWorkflow(*args, **{**options, 'backend': backend}))
    monkeypatch.setattr(live_conversation, 'synthesize_answer', lambda *args: b'Piper test')
    call = LiveConversation(tmp_path, principal(), Event())
    initial = call.speak('Que signifie le code L02 ?')
    assert initial.kind == 'clarification' and 'Avez-vous bien dit AL-02' in initial.text
    for clarification in clarifications[:-1]:
        pending = call.speak(clarification)
        assert pending.kind == 'clarification' and not pending.citations and not backend.seen
    reply = call.speak(clarifications[-1])
    assert reply.kind == 'answer' and code in reply.text and reply.citations[0]['page'] == 5 and reply.wav
    assert [stage for stage, _ in backend.seen] == ['inspect', 'alarm_lookup', 'inspect']
    assert backend.seen[1][1]['question'] == f'que signifie le code {code} ?'


@pytest.mark.parametrize(('follow_up', 'question'), [
    ('AL-02.', 'que faire pour le code AL-02 ?'),
    ('Donc bonjour, que signifie le code AL-02 ?', 'Que signifie le code AL-02 ?'),
])
def test_unknown_code_does_not_slow_the_next_question(tmp_path, monkeypatch, follow_up, question):
    from threading import Event
    from test_workflow import FixtureBackend, principal
    from maintidoc.workflow import ControlledWorkflow

    class Backend(FixtureBackend):
        def run(self, stage, state, deadline, cancelled, event):
            if stage == 'alarm_lookup' and 'faire' in state['request']['question']:
                state = {**state, 'request': {**state['request'], 'question': state['request']['question'].replace(
                    'Que faire pour', 'Que signifie').replace('que faire pour', 'que signifie')}}
            return super().run(stage, state, deadline, cancelled, event)

    backend = Backend()
    monkeypatch.setattr(live_conversation, 'demo_document_available', lambda *args: True)
    monkeypatch.setattr(live_conversation, 'ControlledWorkflow',
                        lambda *args, **options: ControlledWorkflow(*args, **{**options, 'backend': backend}))
    call = LiveConversation(tmp_path, principal(), Event())
    assert call.reply('Que faire pour le code AL-07 ?').kind == 'clarification'
    submitted = []
    document_reply = call._document_reply
    monkeypatch.setattr(call, '_document_reply', lambda text: submitted.append(text) or document_reply(text))
    reply = call.reply(follow_up)
    assert reply.kind == 'answer' and 'AL-02' in reply.text
    assert len(submitted) == 1 and submitted[0].lower() == question.lower()
    assert 'retrieve' not in [stage for stage, _ in backend.seen]


@pytest.mark.parametrize('extra_field', [None, 'inputTranscription', 'interimInputTranscription'])
def test_stalled_live_turn_can_finish_a_readback_but_not_an_extended_question(tmp_path, monkeypatch, extra_field):
    monkeypatch.setattr(gemini_live, 'READBACK_GRACE_SECONDS', 0.06)

    async def check():
        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
        conversation = LiveConversation(tmp_path, None, None)
        assert 'AL-02' in conversation.reply('Que signifie le code L02 ?').text
        queries = []

        def lookup(question):
            queries.append(question)
            return SpokenReply('Pré-alerte disque', citations=({'page': 5},), kind='answer')

        monkeypatch.setattr(conversation, '_document_reply', lookup)
        turn = gemini_live.MicrophoneTurn(conversation.is_complete_alarm_readback)
        turn.begin()
        turn.end()

        async def respond(text):
            return conversation.reply(text)

        worker = asyncio.create_task(gemini_live._collect_transcript(SimpleNamespace(send_json=outgoing.put),
                                                                     SimpleNamespace(recv=incoming.get), turn, respond))
        try:
            await incoming.put(json.dumps({'serverContent': {'inputTranscription': {'text': 'Le code affiché est A.L.02.'}}}))
            assert (await asyncio.wait_for(outgoing.get(), 1))['type'] == 'partial'
            if extra_field:
                await incoming.put(json.dumps({'serverContent': {extra_field: {'text': ' Ou peut-être AL-03.'}}}))
                assert (await asyncio.wait_for(outgoing.get(), 1))['type'] == 'partial'
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(outgoing.get(), 0.15)
                assert not queries
                return
            assert (await asyncio.wait_for(outgoing.get(), 1))['type'] == 'transcript'
            reply = await asyncio.wait_for(outgoing.get(), 1)
            assert reply['reconnecting'] and reply['citations'] == ({'page': 5},)
            assert await worker is True
            assert queries == ['que signifie le code AL-02 ?']
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    asyncio.run(check())


@pytest.mark.parametrize(('clarification', 'needs_confirmation'), [
    ('Le code est A L zéro deux.', False),
    ('Le code est L02.', True),
    ('Le code est A.1.02.', True),
])
def test_spoken_clarification_resumes_existing_workflow(tmp_path, monkeypatch, clarification, needs_confirmation):
    from threading import Event
    from test_workflow import FixtureBackend, principal
    from maintidoc.workflow import ControlledWorkflow

    backend = FixtureBackend()
    monkeypatch.setattr(live_conversation, 'demo_document_available', lambda *args: True)
    monkeypatch.setattr(live_conversation, 'ControlledWorkflow',
                        lambda *args, **options: ControlledWorkflow(*args, **{**options, 'backend': backend}))
    monkeypatch.setattr(live_conversation, 'synthesize_answer', lambda *args: b'Piper test')
    call = LiveConversation(tmp_path, principal(), Event())
    first = call.speak('Le voyant orange clignote sur le disque B03.')
    assert 'Quel code' in first.text and first.wav and first.run_id
    second = call.speak(clarification)
    if needs_confirmation:
        assert second.kind == 'clarification' and 'Avez-vous bien dit AL-02' in second.text
        assert second.run_id == first.run_id
        second = call.speak('Oui, je confirme.')
    assert second.run_id == first.run_id
    assert 'pré-alerte' in second.text and second.citations[0]['page'] == 5 and second.wav
    assert [stage for stage, _ in backend.seen] == ['inspect', 'inspect', 'alarm_lookup', 'inspect']


def test_spoken_ticket_command_cannot_start_a_workflow(tmp_path, monkeypatch):
    from threading import Event
    from test_workflow import FixtureBackend, principal
    from maintidoc.workflow import ControlledWorkflow

    backend = FixtureBackend()
    monkeypatch.setattr(live_conversation, 'demo_document_available', lambda *args: True)
    monkeypatch.setattr(live_conversation, 'ControlledWorkflow',
                        lambda *args, **options: ControlledWorkflow(*args, **{**options, 'backend': backend}))
    call = LiveConversation(tmp_path, principal(), Event())
    reply = call.reply('Crée un ticket pour le code AL-02.')
    assert reply.kind == 'blocked' and reply.run_id is None and not backend.seen


@pytest.mark.parametrize(('transcript', 'expected'), [
    ('Que Que signifie cette couleur?', (None,)),
    ('Bonjour, c’est quoi cette couleur sur l’écran ?', (None,)),
    ('Que signifie le voyant orange ?', ('orange',)),
    ('Le voyant est rouge, ça veut dire quoi ?', ('rouge',)),
    ('Que faire quand le voyant est rouge ?', ('rouge',)),
    ('Orange.', ('orange',)),
    ('Le voyant orange clignote sur le disque B03.', None),
    ('Que signifie le code AL-02 ?', None),
    ('Pourquoi le voyant orange apparaît après une perte de chemin ?', None),
])
def test_spoken_color_questions_are_recognized(transcript, expected):
    assert live_conversation.spoken_color_question(transcript) == expected


def color_jpeg(color):
    output = BytesIO()
    Image.new('RGB', (320, 240), color).save(output, 'JPEG')
    return output.getvalue()


@pytest.mark.parametrize(('color', 'expected'), [
    ('#f0641e', 'orange'), ('#d01010', 'rouge'), ('#20a040', 'vert'), ('#808080', None), ('#101010', None),
])
def test_dominant_color_needs_a_clear_color(color, expected):
    from maintidoc.live_camera import dominant_color
    assert dominant_color(color_jpeg(color)) == expected


def test_color_question_lists_codes_without_a_diagnosis(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from threading import Event

    header = ['Code', 'Etat', 'Signification']
    table = {'id': 'table', 'document_id': 'SAN-MAN-001', 'revision': '1.1', 'build_id': 'b1', 'page': 5, 'type': 'table',
             'equipment_family': 'SAN-LAB-2000', 'header': header,
             'rows': [header, ['AL-01', 'Orange', 'Chemin FC degrade'], ['AL-02', 'Orange', 'Disque en pre-alerte'],
                      ['AL-03', 'Rouge', 'Volume indisponible']]}
    documents = ['manual']
    store = SimpleNamespace(authorized_inventory=lambda groups: documents, authorized_elements=lambda *args: [table])
    monkeypatch.setattr(live_conversation, 'Store', lambda *args, **options: nullcontext(store))
    monkeypatch.setattr(live_conversation, 'principal_context', lambda principal: nullcontext())
    monkeypatch.setattr(live_conversation, 'is_cloud_demo', lambda document: True)
    monkeypatch.setattr(live_conversation, 'read_displayed_alarm', lambda *args: (None, 'photo_alarm_unreadable'))
    monkeypatch.setattr(live_conversation, 'synthesize_answer', lambda *args: b'voix')
    call = LiveConversation(tmp_path, SimpleNamespace(groups=['san-demo']), Event())
    submitted = []
    monkeypatch.setattr(call, '_document_reply', lambda text: submitted.append(text) or SpokenReply('ok'))

    assert 'pas reçu d’image' in call.reply('Que signifie cette couleur ?').text
    seen = call.speak('Que signifie cette couleur ?', panel=PanelCapture(color_jpeg('#f0641e'), None))
    assert 'semble montrer de l’orange' in seen.text and 'AL-01' in seen.text and 'AL-02' in seen.text
    assert 'AL-03' not in seen.text and seen.kind == 'clarification' and seen.citations[0]['page'] == 5
    assert not submitted
    call.reply('AL-02.')
    assert submitted == ['que signifie le code AL-02 ?'.removesuffix(' ?')]

    monkeypatch.setattr(live_conversation, 'synthesize_answer', lambda *args: documents.clear() or b'voix')
    revoked = call.speak('Que signifie le voyant rouge ?')
    assert revoked.kind == 'blocked' and not revoked.wav and not revoked.citations
