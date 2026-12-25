"""UI transitions exercise background completion and stale-question invalidation."""
from threading import Event
import time
import pytest
import pymupdf
from streamlit.testing.v1 import AppTest
from maintidoc import ui, workflow_ui
from maintidoc.maintenance_store import MaintenanceStore
from maintidoc.workflow import ControlledWorkflow
from maintidoc.storage import Store
from maintidoc.service import ingest
from test_ui import FixtureEncoders
from test_maintenance import RealMCPBackend
from test_workflow import FixtureBackend
from maintidoc.workflow_contracts import Principal
from maintidoc.workflow_worker import WorkerFailure


@pytest.fixture
def workflow_app(tmp_path, monkeypatch):
    monkeypatch.delenv('MAINTIDOC_IDENTITY_DB', raising=False)
    library = tmp_path / 'library'
    source = tmp_path / 'manual.pdf'
    with pymupdf.open() as doc:
        doc.new_page().insert_text((40,60),'Fictional UI workflow fixture.')
        doc.save(source)
    with Store(library) as store:
        ingest(store, {'document_id':'SAN-MAN-001','revision':'1','source':str(source),
                       'equipment_family':'SAN-LAB-2000','allowed_groups':['san-demo']}, FixtureEncoders())
    monkeypatch.setattr(ui,'DATA_ROOT',library)
    monkeypatch.setattr(workflow_ui,'DATA_ROOT',library)
    monkeypatch.setattr(ui,'load_manifest',lambda:[])
    settings = {'backend': FixtureBackend()}
    monkeypatch.setattr(workflow_ui,'ControlledWorkflow',lambda lib,directory,**kw:
                        ControlledWorkflow(lib,directory,backend=settings['backend'],**kw))
    ui.library.clear()
    try:
        app=AppTest.from_string('from maintidoc.ui import _render\n_render(offline_demo=True)',default_timeout=20).run()
        yield app, library, settings
    finally:
        ui.library(str(library)).close()
        ui.library.clear()


def finish_job(app):
    run_id=app.session_state['workflow_run_id']
    for _ in range(80):
        time.sleep(.03)
        app.run()
        if app.session_state.get('workflow_refresh_done')==run_id: break
    assert not app.exception
    assert app.session_state.get('workflow_refresh_done')==run_id
    return run_id


def test_controlled_ui_launches_and_changed_question_clears_result(workflow_app):
    app, _, _ = workflow_app
    assert not app.exception
    next(b for b in app.button if b.label=='Lancer la demande contrôlée').click().run()
    finish_job(app)
    assert any('AL-01 signifie' in m.value for m in app.markdown)
    assert any('Lecture du tableau des alarmes' in frame.value['Étape'].values
               for frame in app.dataframe if 'Étape' in frame.value)
    app.text_area[0].set_value('Que signifie AL-02 ?').run()
    assert not app.exception
    assert 'workflow_run_id' not in app.session_state
    assert not any('AL-01 signifie' in m.value for m in app.markdown)


def test_confirmed_voice_question_reaches_controlled_workflow_without_cloud(workflow_app, monkeypatch):
    app, library, _ = workflow_app
    confirmed = None
    monkeypatch.setattr(ui, 'render_voice_question', lambda _: confirmed)
    next(widget for widget in app.radio if widget.label == 'Saisie de la question').set_value('Message vocal').run()
    assert not any(button.label == 'Lancer la demande contrôlée' for button in app.button)
    confirmed = 'Que signifie le code AL-02 ?'
    app.run()
    assert not any('Groq' in toggle.label for toggle in app.toggle)
    next(button for button in app.button if button.label == 'Lancer la demande contrôlée').click().run()
    run_id = finish_job(app)
    principal = Principal(subject='local-demo', session_id=app.session_state['workflow_session_input'], groups=['san-demo'])
    with ControlledWorkflow(library, library/'workflow', backend=FixtureBackend()) as flow:
        request = flow.view(run_id, principal)['request']
    assert request['question'] == confirmed
    assert not any(request[provider] for provider in ('cloud_text', 'cloud_vision', 'cloud_ocr'))


@pytest.mark.parametrize('seconds',[120,180,300])
def test_ui_time_profile_is_persisted_for_the_new_request(workflow_app,seconds):
    app, library, _ = workflow_app
    select=next(s for s in app.selectbox if s.label=='Budget de traitement automatique')
    assert select.value==120
    select.set_value(seconds).run()
    next(b for b in app.button if b.label=='Lancer la demande contrôlée').click().run()
    run_id=finish_job(app)
    principal=Principal(subject='local-demo',session_id=app.session_state['workflow_session_input'],groups=['san-demo'])
    with ControlledWorkflow(library,library/'workflow',backend=FixtureBackend()) as flow:
        state=flow.view(run_id,principal)
        assert state['limits']['seconds']==seconds
        assert state['response']['status']=='answered'
    assert any(f'/ {seconds} s' in c.value for c in app.caption)


def test_timeout_message_tells_user_how_to_start_a_longer_new_request(workflow_app):
    app, _, settings = workflow_app
    settings['backend'] = FixtureBackend(failure='deadline_exceeded')
    app.text_area[0].set_value('Quelles vérifications faire pour AL-01 ?').run()
    next(b for b in app.button if b.label=='Lancer la demande contrôlée').click().run()
    finish_job(app)
    assert any('Local Qwen - 180 secondes' in info.value and 'nouvelle demande' in info.value for info in app.info)
    assert any('Interrompue' in frame.value['État'].values for frame in app.dataframe if 'État' in frame.value)


def test_ui_shows_active_model_stage_and_keeps_interrupted_timing(workflow_app):
    app, library, settings = workflow_app
    drafting, allow_review, reviewing = Event(), Event(), Event()

    class PausedModel(FixtureBackend):
        def run(self, stage, state, deadline, cancelled, event):
            if stage != 'answer':
                return super().run(stage, state, deadline, cancelled, event)
            event({'event': 'stage', 'stage': 'generation', 'status': 'running'})
            drafting.set()
            if not allow_review.wait(timeout=5):
                raise WorkerFailure('deadline_exceeded')
            event({'event': 'stage', 'stage': 'generation', 'status': 'completed'})
            event({'event': 'stage', 'stage': 'review', 'status': 'running'})
            reviewing.set()
            while time.monotonic() < deadline:
                if cancelled():
                    raise WorkerFailure('cancelled')
                time.sleep(.02)
            raise WorkerFailure('deadline_exceeded')

    settings['backend'] = PausedModel()
    app.text_area[0].set_value('Quelles vérifications faire pour AL-01 ?').run()
    next(b for b in app.button if b.label == 'Lancer la demande contrôlée').click().run()
    try:
        assert drafting.wait(timeout=5)
        app.run()
        assert any('En cours · Rédaction de la réponse' in item.value for item in app.info)
        allow_review.set()
        assert reviewing.wait(timeout=5)
        app.run()
        assert any('En cours · Vérification des sources' in item.value for item in app.info)
        next(b for b in app.button if b.label == 'Annuler la demande').click().run()
        run_id = finish_job(app)
        assert not any('En cours ·' in item.value for item in app.info)
        assert any('Interrompue' in frame.value['État'].values for frame in app.dataframe if 'État' in frame.value)
        principal = Principal(subject='local-demo', session_id=app.session_state['workflow_session_input'], groups=['san-demo'])
        with ControlledWorkflow(library, library / 'workflow', backend=FixtureBackend()) as flow:
            state = flow.view(run_id, principal)
        assert state['error'] == 'cancelled' and state['progress']['active'] is None
        assert state['progress']['steps'][-1]['stage'] == 'review'
    finally:
        allow_review.set()
        if app.session_state.get('workflow_cancel_event'):
            app.session_state['workflow_cancel_event'].set()


def test_ui_shows_exact_ticket_and_requires_explicit_approval(workflow_app):
    app, library, settings = workflow_app
    settings['backend'] = RealMCPBackend(library)
    app.text_area[0].set_value('Prépare un brouillon de maintenance pour AL-01').run()
    next(b for b in app.button if b.label == 'Lancer la demande contrôlée').click().run()
    finish_job(app)
    assert any('Brouillon de ticket de maintenance' in item.value for item in app.subheader)
    assert any('Constats documentaires' in item.value for item in app.markdown)
    assert not app.success
    next(b for b in app.button if b.label == 'Approuver et créer le ticket fictif').click().run()
    finish_job(app)
    assert any('Ticket fictif créé' in item.value for item in app.success)


def test_ui_can_cancel_then_confirm_ticket_closure(workflow_app, monkeypatch):
    app, library, settings = workflow_app
    database = library / 'isolated-closure.sqlite3'
    monkeypatch.setenv('MAINTIDOC_MAINTENANCE_DB', str(database))
    settings['backend'] = RealMCPBackend(library)
    next(b for b in app.button if b.label == 'Voir les tickets ouverts et clôturés').click().run()
    finish_job(app)
    assert [tab.label for tab in app.tabs] == ['Tickets ouverts (1)', 'Tickets clôturés (0)']
    assert any('TKT-DEMO-001' in item.value for item in app.text)

    next(f for f in app.text_input if f.label == 'Motif de clôture').set_value('Contrôle terminé.')
    next(b for b in app.button if b.label == 'Annuler la clôture').click().run()
    with MaintenanceStore(database) as store:
        assert store.db.execute("SELECT status FROM records WHERE record_id='TKT-DEMO-001'").fetchone()[0] == 'open'
        assert not store.db.execute('SELECT 1 FROM ticket_closure_approvals').fetchone()
        assert not store.db.execute("SELECT 1 FROM audit_events WHERE event='ticket_closed'").fetchone()

    next(f for f in app.text_input if f.label == 'Motif de clôture').set_value('Contrôle terminé.')
    next(b for b in app.button if b.label == 'Confirmer la clôture').click().run()
    assert not app.exception
    assert any('Ticket fictif clôturé · TKT-DEMO-001' in item.value for item in app.success)
    assert [tab.label for tab in app.tabs] == ['Tickets ouverts (0)', 'Tickets clôturés (1)']
    assert any(item.value == 'Clôturé par : local-demo' for item in app.text)
    assert any(item.value == 'Motif : Contrôle terminé.' for item in app.text)

    app.text_area[0].set_value('Consulte les tickets clôturés.').run()
    next(b for b in app.button if b.label == 'Lancer la demande contrôlée').click().run()
    finish_job(app)
    assert [tab.label for tab in app.tabs] == ['Tickets clôturés (1)']
    assert any(item.value == 'TKT-DEMO-001' for item in app.text)
    assert any(item.value == 'Motif : Contrôle terminé.' for item in app.text)
