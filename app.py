"""Streamlit ASGI entry point, including same-origin HTTP-only session cookies."""
from pathlib import Path
import sys

# Run the checkout directly, even if the editable install is not on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
import streamlit as st
from maintidoc.config import DATA_ROOT
from maintidoc.browser_sessions import configure_browser_sessions
from maintidoc.gemini_live import live_route

browser = configure_browser_sessions(DATA_ROOT/'identity.sqlite3',base_path=st.get_option('server.baseUrlPath'))
app = st.App(str(Path(__file__).resolve().parent/'src/maintidoc/web_ui.py'),
             routes=[*browser.routes, live_route(browser)],middleware=browser.middleware)
