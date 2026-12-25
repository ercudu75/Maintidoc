"""Audio input, transcript confirmation, and playback boundaries."""
from io import BytesIO
from types import SimpleNamespace
import wave

import pytest
from streamlit.testing.v1 import AppTest

from maintidoc import voice, voice_ui


def wav_bytes(seconds=1, rate=8000, channels=2):
    output = BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setparams((channels, 2, rate, 0, 'NONE', 'not compressed'))
        wav.writeframes(b'\x00\x00' * (rate * seconds * channels))
    return output.getvalue()


def test_normalization_validates_audio_and_bounds_duration(monkeypatch):
    pytest.importorskip('av')
    with wave.open(BytesIO(voice.normalize_audio(wav_bytes(), 'note.wav'))) as result:
        assert (result.getnchannels(), result.getframerate(), result.getnframes()) == (1, 16_000, 16_000)
    with pytest.raises(voice.VoiceError, match='illisible'):
        voice.normalize_audio(b'<html>wrong contents</html>', 'not-audio.wav')
    with pytest.raises(voice.VoiceError, match='non pris en charge'):
        voice.normalize_audio(wav_bytes(), 'note.m3u')
    monkeypatch.setattr(voice, 'MAX_AUDIO_SECONDS', 1)
    with pytest.raises(voice.VoiceError, match='durée'):
        voice.normalize_audio(wav_bytes(seconds=2), 'long.wav')


def test_five_minutes_of_uncompressed_microphone_audio_fit_default_limits():
    pytest.importorskip('av')
    accepted = wav_bytes(seconds=300, rate=16_000, channels=1)
    with wave.open(BytesIO(voice.normalize_audio(accepted, 'microphone.wav'))) as result:
        assert result.getnframes() == 300 * 16_000
    with pytest.raises(voice.VoiceError, match='300 secondes'):
        voice.normalize_audio(wav_bytes(seconds=301, rate=16_000, channels=1), 'microphone.wav')


def test_voice_only_returns_the_current_explicitly_confirmed_transcript(tmp_path, monkeypatch):
    upload = SimpleNamespace(name='note.wav', getvalue=wav_bytes)
    monkeypatch.setattr(voice_ui.st, 'audio_input',
                        lambda *args, key, **kwargs: upload if key.endswith('_0') else None)
    monkeypatch.setattr(voice_ui, 'normalize_audio', lambda data, filename: data)
    calls = []

    def transcribe(audio, data_root):
        calls.append(audio)
        return 'Que signifie le code AL-03 ?'

    monkeypatch.setattr(voice_ui, 'transcribe_audio', transcribe)
    app = AppTest.from_string(
        f"from pathlib import Path\nimport streamlit as st\n"
        f"from maintidoc.voice_ui import render_voice_question\n"
        f"st.session_state['confirmed'] = render_voice_question(Path({str(tmp_path)!r}))\n"
    ).run()
    assert app.session_state['confirmed'] is None
    next(button for button in app.button if button.label == 'Transcrire en local').click().run()
    assert calls == [wav_bytes()] and app.session_state['confirmed'] is None
    app.text_area[0].set_value('Que signifie le code AL-02 ?').run()
    next(button for button in app.button if button.label == 'Utiliser cette transcription').click().run()
    assert app.session_state['confirmed'] == 'Que signifie le code AL-02 ?'
    app.text_area[0].set_value('Que signifie le code AL-01 ?').run()
    assert app.session_state['confirmed'] is None
    next(button for button in app.button if button.label == 'Supprimer l’audio').click().run()
    assert not app.exception and not app.text_area
    assert 'voice_recording' not in app.session_state


def test_playback_is_available_for_sourced_answers_and_cleared_on_rejection(tmp_path, monkeypatch):
    voiced = []
    monkeypatch.setattr(voice_ui, 'synthesize_answer',
                        lambda text, root: voiced.append(text) or wav_bytes())
    app = AppTest.from_string(f"""
from pathlib import Path
import streamlit as st
from maintidoc.voice_ui import render_spoken_answer

approved = st.checkbox('Approved', value=True)
render_spoken_answer({{
    'status': 'answered' if approved else 'error',
    'request_id': 'voice-fixture',
    'answer': 'Le code AL-02 signale un disque en pré-alerte.',
    'claims': [{{'text': 'Signal AL-02'}}],
    'citations': [{{'page': 5}}],
}}, Path({str(tmp_path)!r}))
""").run()
    assert not voiced
    app.button('voice_read_voice-fixture').click().run()
    assert voiced == ['Le code AL-02 signale un disque en pré-alerte.']
    assert 'voice_playback' in app.session_state and not app.exception
    app.checkbox[0].set_value(False).run()
    assert not app.button and 'voice_playback' not in app.session_state


def test_missing_local_weights_report_recoverable_errors(tmp_path):
    with pytest.raises(voice.VoiceError, match='modèle de transcription est absent'):
        voice.transcribe_audio(wav_bytes(), tmp_path)
    with pytest.raises(voice.VoiceError, match='voix française est absente'):
        voice.synthesize_answer('AL-02', tmp_path)
