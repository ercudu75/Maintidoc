"""Local audio validation, transcription and synthesis for voice messages."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import re
from threading import Lock
import wave


MAX_AUDIO_MB = 12
MAX_AUDIO_SECONDS = 300
SAMPLE_RATE = 16_000
AUDIO_FORMATS = {
    'wav': 'wav', 'mp3': 'mp3', 'm4a': 'mov', 'flac': 'flac', 'ogg': 'ogg', 'webm': 'matroska',
}
WHISPER_REPO = 'Systran/faster-whisper-base'
WHISPER_REVISION = 'ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66'
WHISPER_FILES = ('config.json', 'model.bin', 'tokenizer.json', 'vocabulary.txt')
PIPER_REPO = 'rhasspy/piper-voices'
PIPER_REVISION = '0c9c5d340496a47205a799eb046aab69334a88e9'
PIPER_DIR = 'fr/fr_FR/siwis/medium'
PIPER_VOICE = 'fr_FR-siwis-medium.onnx'
DIGITS = ('zéro', 'un', 'deux', 'trois', 'quatre', 'cinq', 'six', 'sept', 'huit', 'neuf')

_inference_lock = Lock()


class VoiceError(ValueError):
    """A voice operation failed with a message suitable for the interface."""


def provision_audio(data_root: Path):
    """Download only the pinned public weights. Inference reads local files."""
    from huggingface_hub import hf_hub_download, snapshot_download

    root = data_root / 'audio-models'
    snapshot_download(WHISPER_REPO, revision=WHISPER_REVISION, local_dir=root / 'whisper-base',
                      allow_patterns=list(WHISPER_FILES), token=False)
    for name in (PIPER_VOICE, PIPER_VOICE + '.json', 'MODEL_CARD'):
        hf_hub_download(PIPER_REPO, filename=f'{PIPER_DIR}/{name}', revision=PIPER_REVISION,
                        local_dir=root / 'piper', token=False)
    return {'whisper': WHISPER_REVISION, 'piper': PIPER_REVISION, 'directory': str(root)}


def normalize_audio(data: bytes, filename: str) -> bytes:
    """Decode a bounded upload to 16 kHz mono PCM for playback and Whisper."""
    if not data or len(data) > MAX_AUDIO_MB * 1024 * 1024:
        raise VoiceError(f'Choisissez un fichier audio non vide de {MAX_AUDIO_MB} Mo maximum.')
    demuxer = AUDIO_FORMATS.get(Path(filename).suffix.lower().lstrip('.'))
    if not demuxer:
        raise VoiceError('Format audio non pris en charge.')
    try:
        import av
    except ImportError as exc:
        raise VoiceError('Installez les dépendances audio locales pour activer les messages vocaux.') from exc

    output = BytesIO()
    duration_error = f'La durée du message dépasse {MAX_AUDIO_SECONDS} secondes.'
    try:
        with av.open(BytesIO(data), mode='r', format=demuxer,
                     options={'protocol_whitelist': 'pipe', 'enable_drefs': '0'}) as media:
            if not media.streams.audio:
                raise VoiceError('Aucune piste audio lisible.')
            stream = media.streams.audio[0]
            if stream.duration is not None and stream.time_base * stream.duration > MAX_AUDIO_SECONDS:
                raise VoiceError(duration_error)
            resampler = av.AudioResampler(format='s16', layout='mono', rate=SAMPLE_RATE)
            frames = 0
            with wave.open(output, 'wb') as wav:
                wav.setparams((1, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
                for packet in media.demux(stream):
                    for frame in packet.decode():
                        for pcm in resampler.resample(frame):
                            frames += pcm.samples
                            if frames > SAMPLE_RATE * MAX_AUDIO_SECONDS:
                                raise VoiceError(duration_error)
                            wav.writeframesraw(bytes(pcm.planes[0])[:pcm.samples * 2])
                for pcm in resampler.resample(None):
                    frames += pcm.samples
                    if frames > SAMPLE_RATE * MAX_AUDIO_SECONDS:
                        raise VoiceError(duration_error)
                    wav.writeframesraw(bytes(pcm.planes[0])[:pcm.samples * 2])
                if not frames:
                    raise VoiceError('Aucune piste audio lisible.')
    except (av.FFmpegError, OSError, EOFError) as exc:
        raise VoiceError('Ce fichier audio est illisible ou endommagé.') from exc
    return output.getvalue()


@lru_cache(maxsize=1)
def _whisper(path: Path):
    from faster_whisper import WhisperModel

    return WhisperModel(str(path), device='cpu', compute_type='int8', cpu_threads=4, local_files_only=True)


def _transcription_model(data_root: Path):
    model_path = data_root / 'audio-models' / 'whisper-base'
    if not all((model_path / name).is_file() for name in WHISPER_FILES):
        raise VoiceError('Le modèle de transcription est absent. Préparez les modèles audio locaux.')
    return _whisper(model_path)


def prepare_transcription(data_root: Path):
    """Load the local weights before the first camera turn."""
    try:
        with _inference_lock:
            _transcription_model(data_root)
    except (ImportError, OSError, RuntimeError, ValueError):
        # Camera turns can still use Gemini when the optional local model is unavailable.
        pass


def transcribe_audio(wav: bytes, data_root: Path) -> str:
    try:
        with _inference_lock:
            segments, _ = _transcription_model(data_root).transcribe(
                BytesIO(wav), language='fr', beam_size=3, vad_filter=True, condition_on_previous_text=False,
            )
            transcript = ' '.join(segment.text.strip() for segment in segments if segment.text.strip())
    except VoiceError:
        raise
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        raise VoiceError('La transcription locale a échoué. Vérifiez l’installation audio ou saisissez la question.') from exc
    if len(transcript) < 3:
        raise VoiceError('Aucune parole exploitable n’a été détectée. Réessayez ou saisissez la question.')
    return transcript


@lru_cache(maxsize=1)
def _piper(path: Path):
    from piper_tts import PiperVoice

    return PiperVoice.load(str(path))


def synthesize_answer(text: str, data_root: Path) -> bytes:
    voice_path = data_root / 'audio-models' / 'piper' / PIPER_DIR / PIPER_VOICE
    if not voice_path.is_file() or not voice_path.with_suffix('.onnx.json').is_file():
        raise VoiceError('La voix française est absente. Préparez les modèles audio locaux.')
    # A digit-by-digit reading preserves leading zeroes in alarm identifiers.
    spoken = re.sub(r'\bAL-(\d{2})\b', lambda match: 'A L ' + ' '.join(DIGITS[int(d)] for d in match[1]),
                    text, flags=re.IGNORECASE | re.ASCII)
    output = BytesIO()
    try:
        with _inference_lock, wave.open(output, 'wb') as wav:
            _piper(voice_path).synthesize_wav(spoken, wav)
    except Exception as exc:
        raise VoiceError('La lecture vocale a échoué. La réponse écrite reste disponible.') from exc
    return output.getvalue()
