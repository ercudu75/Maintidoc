"""Public UI coverage through the mounted Streamlit router."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from maintidoc import access_ui, ui, workflow_ui


ENTRY = Path(access_ui.__file__).with_name('web_ui.py')
PRIVATE_VIEWS = (
    'Administration', 'Consultation des tickets', 'Mon compte', 'Confidentialité',
    'Paramètres', 'Mes tickets', 'Tickets affectés', 'Suivi des tickets', 'Assistant documentaire',
)


def _unexpected(*_args, **_kwargs):
    pytest.fail('A public page attempted to open protected data.')


@pytest.fixture
def public_app(tmp_path, monkeypatch):
    monkeypatch.setenv('MAINTIDOC_IDENTITY_DB', str(tmp_path/'identity.sqlite3'))
    monkeypatch.setattr(access_ui, 'PROJECT_ROOT', tmp_path)
    monkeypatch.setattr(access_ui, 'DATA_ROOT', tmp_path)
    monkeypatch.setattr(access_ui, 'IdentityStore', _unexpected)
    monkeypatch.setattr(ui, 'library', _unexpected)
    monkeypatch.setattr(workflow_ui, '_open_workflow', _unexpected)
    (tmp_path/'config').mkdir()
    (tmp_path/'config/privacy-notice.md').write_text('Notice publique de test.', encoding='utf-8')
    return AppTest.from_file(str(ENTRY), default_timeout=20)


def _no_private_ui(app):
    assert not app.exception
    assert not app.dataframe and not app.json
    assert not app.get('link_button') and not app.get('download_button')
    assert not app.get('file_uploader')
    assert not any(radio.label == 'Navigation' for radio in app.sidebar.radio)
    assert not any(title.value in PRIVATE_VIEWS for title in app.title)


@pytest.mark.parametrize('view', PRIVATE_VIEWS)
def test_unauthenticated_view_selection_cannot_render_protected_data(public_app, view):
    public_app.query_params['page'] = view
    public_app.run()
    assert public_app.title[0].value == 'Connexion à MaintiDoc'
    _no_private_ui(public_app)


@pytest.mark.parametrize(('email','password'), [
    ('', ''), ('adresse-mal-formee','mot de passe fictif'),
    ('user@example.com',''), ('user@example.com','trop court'),
])
def test_invalid_login_stays_public_without_opening_the_database(public_app, email, password):
    public_app.run()
    next(field for field in public_app.text_input if field.label=='Adresse e-mail').set_value(email)
    next(field for field in public_app.text_input if field.label=='Mot de passe').set_value(password)
    next(button for button in public_app.button if button.label=='Se connecter').click().run()
    _no_private_ui(public_app)
    assert any(error.value=='Identifiants invalides.' for error in public_app.error)
    assert 'auth_session' not in public_app.session_state


@pytest.mark.parametrize('route', ['invite', 'reset'])
def test_invalid_public_link_is_rejected_without_database(public_app, route):
    public_app.query_params[route] = 'invalid'
    public_app.run()
    _no_private_ui(public_app)
    assert public_app.error


def test_public_notice_loads_without_opening_identity_database(public_app):
    public_app.query_params['privacy'] = '1'
    public_app.run()
    _no_private_ui(public_app)
    assert any(element.value=='Notice publique de test.' for element in public_app.markdown)


def test_standalone_assistant_entry_denies_access_before_opening_library(monkeypatch):
    monkeypatch.setattr(ui, 'library', _unexpected)
    app = AppTest.from_string('from maintidoc.ui import main\nmain()').run()
    _no_private_ui(app)
    assert any(error.value=='Connexion requise.' for error in app.error)
