"""UI script mounted by the authenticated ASGI application in app.py."""
import streamlit as st
from maintidoc.access_ui import main


def portal():
    main(require_browser_cookie=True)


st.navigation([st.Page(portal, title='MaintiDoc', default=True)],position='hidden').run()
