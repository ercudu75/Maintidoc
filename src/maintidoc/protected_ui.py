"""Authenticated file links and image previews delivered through the current UI."""
from base64 import b64encode
from pathlib import Path

import streamlit as st

from .browser_sessions import browser_sessions
from .config import DATA_ROOT
from .identity import IdentityError


def private_download(label, data, filename, mime, *, identity_path=None, check=None):
    service = browser_sessions(identity_path or DATA_ROOT/'identity.sqlite3')
    if not service:
        st.link_button(label, '#', disabled=True, help='Téléchargement disponible dans le portail MaintiDoc.')
        return
    try:
        url = service.publish(st.session_state.get('auth_session',''), data, filename, mime, check=check)
    except IdentityError as exc:
        st.info(str(exc))
        return
    st.link_button(label, url, help='Lien privé valable dix minutes. Actualisez la page pour obtenir un nouveau lien.')


def document_download_check(library, document_ids, scope):
    """Recheck active builds and account scope when the browser fetches the file."""
    def check(principal):
        from .auth_boundary import principal_context
        from .storage import Store
        with principal_context(principal), Store(Path(library)) as store:
            return store.scope_token(principal.groups, document_ids) == scope
    return check


def inline_preview(data, *, caption, width):
    # The previews contain validated image bytes and travel on the authenticated
    # Streamlit connection rather than through a separate shared media URL.
    uri = 'data:image/png;base64,'+b64encode(data).decode('ascii')
    st.image(uri,caption=caption,width=width)
