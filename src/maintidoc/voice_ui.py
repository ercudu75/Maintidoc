"""Keep raw audio in the active browser session and require transcript review."""
from base64 import b64encode
from hashlib import sha256

import streamlit as st

from .voice import AUDIO_FORMATS, MAX_AUDIO_MB, MAX_AUDIO_SECONDS, VoiceError, normalize_audio, synthesize_answer, transcribe_audio


def _player(wav):
    # Deliver audio over the existing Streamlit session, without a shared media URL.
    payload = b64encode(wav).decode('ascii')
    st.html(f'<audio controls preload="none" src="data:audio/wav;base64,{payload}"></audio>')


def _discard_recording():
    st.session_state['voice_input_revision'] = st.session_state.get('voice_input_revision', 0) + 1
    for key in ('voice_recording', 'voice_transcript', 'voice_confirmed'):
        st.session_state.pop(key, None)


def render_voice_question(data_root):
    """Return only the text approved for the normal workflow launch."""
    st.caption(f'Traitement local · {MAX_AUDIO_SECONDS} secondes et {MAX_AUDIO_MB} Mo maximum.')
    source = st.radio('Source audio', ['Microphone', 'Fichier audio'], horizontal=True)
    revision = st.session_state.get('voice_input_revision', 0)
    if source == 'Microphone':
        upload = st.audio_input('Enregistrer un message', sample_rate=16_000, key=f'voice_microphone_{revision}')
    else:
        upload = st.file_uploader('Importer un fichier audio', type=list(AUDIO_FORMATS),
                                  max_upload_size=MAX_AUDIO_MB, key=f'voice_file_{revision}')
    if upload is None:
        for key in ('voice_recording', 'voice_transcript', 'voice_confirmed'):
            st.session_state.pop(key, None)
        return None

    audio = upload.getvalue()
    identity = (upload.name, sha256(audio).hexdigest())
    recording = st.session_state.get('voice_recording')
    if recording is None or recording[0] != identity:
        st.session_state.pop('voice_recording', None)
        st.session_state.pop('voice_transcript', None)
        st.session_state.pop('voice_confirmed', None)
        try:
            recording = (identity, normalize_audio(audio, upload.name))
        except VoiceError as exc:
            st.warning(str(exc))
            st.button('Supprimer l’audio', on_click=_discard_recording)
            return None
        st.session_state['voice_recording'] = recording

    _player(recording[1])
    st.button('Supprimer l’audio', on_click=_discard_recording)
    if 'voice_transcript' not in st.session_state:
        if st.button('Transcrire en local'):
            try:
                with st.spinner('Transcription avec Faster-Whisper…', show_time=True):
                    st.session_state['voice_transcript'] = transcribe_audio(recording[1], data_root)
            except VoiceError as exc:
                st.warning(str(exc))
        if 'voice_transcript' not in st.session_state:
            return None

    transcript = st.text_area('Transcription à vérifier', key='voice_transcript').strip()
    if st.session_state.get('voice_confirmed') != transcript:
        st.session_state.pop('voice_confirmed', None)
        if len(transcript) > 2000:
            st.warning('Réduisez la transcription à 2 000 caractères pour lancer la demande.')
        if st.button('Utiliser cette transcription', disabled=not 3 <= len(transcript) <= 2000):
            st.session_state['voice_confirmed'] = transcript
    return st.session_state.get('voice_confirmed')


def render_spoken_answer(response, data_root):
    """Synthesize only sourced text from a response already published by MaintiDoc."""
    if response.get('status') != 'answered' or not response.get('claims') or not response.get('citations'):
        st.session_state.pop('voice_playback', None)
        return
    text = response['answer']
    identity = (response['request_id'], sha256(text.encode()).hexdigest())
    playback = st.session_state.get('voice_playback')
    if playback and playback[0] != identity:
        st.session_state.pop('voice_playback', None)
        playback = None
    if st.button('Écouter la réponse', key=f'voice_read_{identity[0]}'):
        try:
            with st.spinner('Lecture avec Piper…', show_time=True):
                playback = (identity, synthesize_answer(text, data_root))
        except VoiceError as exc:
            st.warning(str(exc))
        else:
            st.session_state['voice_playback'] = playback
    if playback:
        _player(playback[1])
