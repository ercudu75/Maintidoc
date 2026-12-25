"""Mount the authenticated hands-free call in the documentary assistant."""
from pathlib import Path

import streamlit as st

from .browser_sessions import browser_sessions
from .gemini_live import MAX_TURNS, camera_allowed, live_blocker

LIVE_MODE = 'Appel · Gemini Live'


@st.cache_resource
def _microphone():
    avatar = Path(__file__).with_name('live_avatar.svg').read_text(encoding='utf-8')
    return st.components.v2.component(
        'maintidoc_live_microphone',
        html=f"""
        <div class="controls">
          <button type="button" data-live="start">Démarrer l’appel</button>
          <button type="button" data-live="hangup" disabled>Raccrocher</button>
          <button type="button" data-live="camera-button" hidden disabled>Activer la caméra</button>
        </div>
        <div class="stage">
        <div class="assistant">
          {avatar}
          <p role="status" data-live="status"></p>
        </div>
        <div data-live="camera-panel" hidden>
          <video data-live="preview" aria-label="Aperçu du panneau" autoplay muted playsinline></video>
          <label>
            <input type="checkbox" data-live="camera-consent">
            Partager une image du panneau fictif à chaque prise de parole
          </label>
        </div>
        </div>
        <p role="status" data-live="camera-status"></p>
        <p data-live="transcript"></p>
        <p data-live="reading"></p>
        <p aria-live="polite" data-live="reply"></p>
        <p data-live="sources"></p>
        """,
        css="""
        .controls { display:flex; flex-wrap:wrap; gap:.5rem; }
        button { padding:.35rem .75rem; border:1px solid color-mix(in srgb, currentColor 28%, transparent);
                 border-radius:.5rem; background:transparent; color:inherit; font:inherit; }
        button:disabled { opacity:.45; }
        p { margin:.35rem 0; }
        p:empty { display:none; }
        .stage { display:flex; flex-wrap:wrap; align-items:center; gap:1rem; margin:.75rem 0; }
        .assistant { flex:0 1 220px; margin:0 auto; text-align:center; }
        [data-live="camera-panel"] { flex:1 1 280px; max-width:520px; }
        video { display:block; width:100%; margin:0 0 .35rem; border-radius:.5rem; }
        svg { display:block; width:min(100%, 200px); margin:0 auto; }
        .ring { fill:none; stroke:#8a97a3; stroke-width:5; transition:stroke .2s; }
        .eyes { transform-box:fill-box; transform-origin:center; animation:blink 4.5s infinite; }
        .head { transform-origin:100px 150px; transition:transform .3s; }
        .mouth, .dots { visibility:hidden; }
        .dots { fill:#fff; }
        [data-state="listening"] .ring, [data-state="hearing"] .ring { stroke:#2e9e5b; }
        [data-state="hearing"] .ring { animation:pulse 1s infinite; }
        [data-state="hearing"] .head { transform:rotate(-4deg); }
        [data-state="thinking"] .ring { stroke:#f28c28; }
        [data-state="thinking"] .dots { visibility:visible; }
        [data-state="thinking"] .dots circle { animation:pulse 1.2s infinite; }
        [data-state="thinking"] .dots circle:nth-child(2) { animation-delay:.2s; }
        [data-state="thinking"] .dots circle:nth-child(3) { animation-delay:.4s; }
        [data-state="speaking"] .ring { stroke:#2f7fc1; }
        [data-state="speaking"] .mouth { visibility:visible; }
        [data-state="speaking"] .smile { visibility:hidden; }
        @keyframes blink { 0%, 95%, 100% { transform:scaleY(1); } 97% { transform:scaleY(.1); } }
        @keyframes pulse { 50% { opacity:.3; } }
        @media (prefers-reduced-motion: reduce) {
          svg * { animation:none !important; transition:none !important; }
          .mouth { ry:5px; }
        }
        [hidden] { display:none; }
        """,
        js=Path(__file__).with_name('live_microphone.js').read_text(encoding='utf-8'),
    )


def render_live_call(data_root):
    browser = browser_sessions(data_root / 'identity.sqlite3')
    if blocker := live_blocker():
        st.info(blocker + ' Utilisez « Message vocal » pour transcrire en local.')
    elif browser is None:
        st.info('L’appel audio est disponible dans le portail MaintiDoc.')
    elif st.checkbox('J’autorise l’envoi de ma voix de test à Gemini Live. '
                     'Je vais utiliser des données fictives, sans information personnelle ni confidentielle.',
                     key='live_voice_consent'):
        st.caption('Parlez quand « À vous de parler » s’affiche. MaintiDoc répond à voix haute après une pause.')
        _microphone()(key='gemini_live_call', data={'endpoint': browser.base_path + '/_maintidoc/live-audio',
                                                   'maxTurns': MAX_TURNS, 'cameraEnabled': camera_allowed()})
