"""Session-scoped background jobs and cancellation for the controlled graph."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
from uuid import uuid4, UUID
import streamlit as st
from .config import DATA_ROOT
from .contracts import QuestionRequest
from .maintenance_client import call_maintenance
from .maintenance_contracts import TicketDraft, TicketReview
from .maintenance_store import MaintenanceError, MaintenanceStore
from .workflow import ControlledWorkflow, ERROR_TEXT, WorkflowAccessError
from .workflow_backend import ProcessBackend
from .workflow_contracts import Principal, ClarificationReply, WorkflowLimits
from .progress_ui import show_stage_progress
from .voice_ui import render_spoken_answer

TIME_PROFILES = {120: 'Standard - 120 secondes',
                 180: 'Local Qwen - 180 secondes',
                 300: 'Long - 300 secondes'}


@st.cache_resource
def executor():
    # One heavy request at a time on the 16 GB machine, across browser sessions.
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix='maintidoc-workflow')


def _maintenance_path():
    return Path(os.environ.get('MAINTIDOC_MAINTENANCE_DB', str(DATA_ROOT / 'maintenance-demo.sqlite3')))


def _open_workflow(**options):
    return ControlledWorkflow(DATA_ROOT, DATA_ROOT / 'workflow', maintenance_path=_maintenance_path(), **options)


def _run(request, principal, run_id, reply=None, cancel_event=None, limits=None, *,
         review=None, recurrence=None, distinct_problem=None, cloud_keys=None):
    from .auth_boundary import authenticated_user
    authenticated_user(principal)
    options = {'backend': ProcessBackend(DATA_ROOT, cloud_keys=cloud_keys)} if cloud_keys else {}
    with _open_workflow(limits=limits, cancel_check=cancel_event.is_set if cancel_event else None, **options) as flow:
        if review:
            return flow.review_ticket(run_id, principal, review)
        if recurrence is not None:
            return flow.confirm_recurrence(run_id, principal, recurrence)
        if distinct_problem is not None:
            return flow.confirm_distinct_problem(run_id, principal, distinct_problem)
        return flow.resume(run_id, principal, reply) if reply else flow.start(request, principal, run_id=run_id)


def render_workflow(request, fingerprint, groups, *, cloud_keys=None, offline_demo=False):
    from .auth_boundary import CURRENT_PRINCIPAL, authenticated_user
    from .identity import IdentityError
    principal = CURRENT_PRINCIPAL.get()
    auth_session = st.session_state.get('auth_session')
    if not offline_demo:
        try:
            if (principal is None or principal.session_id != auth_session
                    or sorted(principal.groups) != sorted(groups) or not authenticated_user(principal)):
                raise IdentityError('Connexion requise.')
        except IdentityError:
            st.error('Connexion requise.')
            return
    elif os.environ.get('MAINTIDOC_IDENTITY_DB'):
        st.error('Connexion requise.')
        return
    st.subheader('Orchestration contrôlée')
    user = authenticated_user(principal) if principal else None
    requester = not user or user['role'] == 'user'
    st.caption('Posez une question sur le manuel ou signalez un problème pour préparer votre ticket.'
               if requester else 'Consultez le manuel et les tickets accessibles à votre rôle.')
    active_future = st.session_state.get('workflow_future')
    budget_seconds = st.selectbox('Budget de traitement automatique', options=list(TIME_PROFILES),
        format_func=TIME_PROFILES.__getitem__, key='workflow_budget_seconds',
        disabled=bool(active_future and not active_future.done()))
    # The longest route can try Gemini and local vision before the six text attempts.
    model_calls = 6
    if request.cloud_text and request.vision_model:
        model_calls = 8 if request.cloud_vision and request.photo else 7
    st.caption(f'{budget_seconds} secondes pour les nouvelles demandes, au plus {model_calls} appels modèle et 3 appels MCP. L’attente humaine est exclue.')
    st.caption('Le profil Local Qwen laisse 180 secondes pour la recherche et la revue de la réponse. Une reprise conserve le budget initial de sa demande.')
    with st.expander('Reprendre une demande'):
        if offline_demo:
            if 'workflow_session' not in st.session_state:
                st.session_state['workflow_session'] = str(uuid4())
            token = st.text_input('Code de session locale',value=st.session_state['workflow_session'],key='workflow_session_input',max_chars=36)
        else:
            token = auth_session
            st.caption('Une demande peut être reprise tant que sa session de connexion est valide.')
        recovery_id = st.text_input('ID de demande à reprendre', key='workflow_recovery_id',max_chars=36)
        active_future = st.session_state.get('workflow_future')
        recover = st.button('Charger cette demande', disabled=bool(active_future and not active_future.done()))
    if offline_demo:
        try:
            token = str(UUID(token))
        except ValueError:
            st.warning('Le code de session doit être un UUID valide.')
            return
        principal = Principal(subject='local-demo', session_id=token, groups=groups)
    previous = st.session_state.get('workflow_identity')
    identity = (fingerprint, token)
    if previous and previous != identity:
        st.session_state.pop('workflow_cancel_notice', None)
        if st.session_state.get('workflow_cancel_event'): st.session_state['workflow_cancel_event'].set()
        old_id = st.session_state.get('workflow_run_id')
        old_token = previous[1]
        if old_id:
            try:
                with _open_workflow() as flow:
                    flow.cancel(old_id, Principal(subject=principal.subject, session_id=old_token, groups=principal.groups))
            except WorkflowAccessError:
                pass
        future = st.session_state.pop('workflow_future', None)
        if future: future.cancel()
        st.session_state.pop('workflow_run_id', None)
    st.session_state['workflow_identity'] = identity
    if recover:
        try:
            with _open_workflow() as flow: flow.view(recovery_id, principal)
            st.session_state['workflow_run_id'] = recovery_id
            st.session_state.pop('workflow_future', None)
        except (ValueError, OSError):
            st.error('Demande introuvable ou inaccessible.')
    future = st.session_state.get('workflow_future')
    busy = future is not None and not future.done()
    with st.container(horizontal=True):
        launch = st.button('Lancer la demande contrôlée', type='primary', disabled=busy)
        show_tickets = st.button('Voir les tickets ouverts et clôturés', disabled=busy)
    if launch or show_tickets:
        st.session_state.pop('workflow_cancel_notice', None)
        old_id = st.session_state.get('workflow_run_id')
        if old_id:
            try:
                with _open_workflow() as flow: flow.cancel(old_id, principal)
            except WorkflowAccessError: pass
        run_id = str(uuid4())
        st.session_state['workflow_run_id'] = run_id
        cancel_event = threading.Event()
        st.session_state['workflow_cancel_event'] = cancel_event
        selected_request = request
        if show_tickets:
            selected_request = QuestionRequest(question='Consulte les tickets ouverts et clôturés.',
                                               equipment=request.equipment, groups=groups,
                                               document_ids=request.document_ids)
        st.session_state['workflow_future'] = executor().submit(_run, selected_request, principal, run_id,
            cancel_event=cancel_event, limits=WorkflowLimits(seconds=budget_seconds, model_calls=model_calls),
            cloud_keys=cloud_keys)
        st.session_state['workflow_refresh_done'] = None
        st.rerun()
    _progress(principal, cloud_keys)


@st.fragment(run_every='1s')
def _progress(principal, cloud_keys=None):
    from .auth_boundary import authenticated_user
    from .identity import IdentityError
    try:
        authenticated_user(principal)
    except IdentityError:
        st.rerun()
        return
    run_id = st.session_state.get('workflow_run_id')
    if not run_id:
        if st.session_state.get('workflow_cancel_notice'):
            st.info(st.session_state['workflow_cancel_notice'])
        return
    st.code(run_id, language=None)
    future = st.session_state.get('workflow_future')
    busy = future is not None and not future.done()
    cancel_event = st.session_state.get('workflow_cancel_event')
    cancelling = bool(busy and cancel_event and cancel_event.is_set())
    cancel_label = 'Annuler la demande' if busy else 'Réinitialiser cette demande'
    if st.button(cancel_label, key='workflow_cancel', disabled=cancelling):
        if cancel_event: cancel_event.set()
        queued = bool(future and future.cancel())
        if not queued:
            try:
                with _open_workflow() as flow: flow.cancel(run_id, principal)
            except WorkflowAccessError: pass
            if busy:
                st.rerun()
        st.session_state.pop('workflow_run_id', None)
        st.session_state.pop('workflow_future', None)
        if queued:
            st.session_state['workflow_cancel_notice'] = 'Demande annulée avant le début du traitement.'
        st.rerun()
    try:
        with _open_workflow() as flow:
            state = flow.view(run_id, principal)
    except WorkflowAccessError:
        st.session_state.pop('voice_playback', None)
        st.info('Initialisation ou demande expirée/inaccessible.')
        return
    if future and future.done():
        try: future.result()
        except Exception as exc:
            st.error(f'Traitement interrompu : {type(exc).__name__}')
            return
        if st.session_state.get('workflow_refresh_done') != run_id:
            st.session_state['workflow_refresh_done'] = run_id
            st.rerun()
    recorded_budget = state.get('limits', {}).get('seconds', 60)
    st.caption(f"État : {state.get('execution')} · appels modèle : {state.get('calls',0)} · "
               f"appels MCP : {state.get('mcp_calls',0)} · travail : {state.get('elapsed',0):.1f} / {recorded_budget:g} s")
    progress = state.get('progress', {})
    if busy or progress.get('active'):
        show_stage_progress(progress)
    _render_result(state, principal, busy, cancelling, progress, recorded_budget, cloud_keys)
    if not busy and progress.get('steps'):
        with st.expander('Temps de traitement'):
            show_stage_progress(progress)
    _render_diagnostics(state)


def _render_diagnostics(state):
    if state.get('trace'):
        with st.expander('Trace technique'):
            st.dataframe(state['trace'], hide_index=True)
    versions = state.get('versions', {}).get('answer', {})
    vision_attempts = versions.get('vision_attempts', [])
    if not vision_attempts and (helper := versions.get('vision_helper')):
        vision_attempts = [{'stage': 'vision', 'provider': 'Ollama', 'model': helper, 'outcome': 'completed'}]
    attempts = [*vision_attempts, *versions.get('model_attempts', [])]
    if attempts:
        with st.expander('Modèles utilisés'):
            labels = {'vision': 'Analyse de l’image', 'generation': 'Rédaction', 'review': 'Vérification'}
            outcomes = {'completed': 'Terminé', 'http_429': 'Quota atteint (HTTP 429)'}
            st.table([{'Étape': labels[row['stage']], 'Service': row['provider'], 'Modèle': row['model'],
                       'Résultat': outcomes.get(row['outcome'], row['outcome'])}
                      for row in attempts])
    if versions.get('photo_ocr') == 'tesseract':
        st.caption('Lecture du code affiché · Tesseract local')
    elif versions.get('photo_ocr') == 'ocr_space_engine2':
        st.caption('Lecture du code affiché · OCR.space Engine 2 après Tesseract')
    elif outcome := versions.get('ocr_space_outcome'):
        labels = {
            'completed': 'Lecture insuffisante pour confirmer le code',
            'http_429': 'Quota atteint (HTTP 429)',
            'missing_key': 'Clé API manquante',
            'image_too_large': 'Image au-delà de la taille acceptée',
        }
        st.caption(f'OCR.space Engine 2 · {labels.get(outcome, "Service indisponible")}')


def _render_result(state, principal, busy, cancelling, progress, recorded_budget, cloud_keys):
    run_id = state['run_id']
    if cancelling:
        st.info('Annulation en cours…')
    elif busy and not progress.get('active'):
        st.info('Traitement en cours…')
    response = state.get('response', {})
    draft = state.get('maintenance_draft')
    if draft:
        st.subheader('Brouillon de ticket de maintenance')
        st.caption('Brouillon local. Historique et tickets ouverts indisponibles.')
        st.text(draft['title'])
        with st.expander('Contexte signalé'):
            st.text(draft['reported_context'])
    if response:
        with st.container(border=True):
            st.subheader('Réponse')
            st.write(response.get('answer', ''))
            if not busy and state.get('execution') in {'finished', 'waiting_for_approval'} and not state.get('error'):
                render_spoken_answer(response, DATA_ROOT)
        if response.get('status') == 'needs_clarification' and state.get('execution') == 'finished':
            st.info(response.get('clarification_question') or 'Précisez la demande.')
        if response.get('observations'):
            with st.expander('Observations de l’image'):
                for observation in response['observations']:
                    st.text(observation)
        if state.get('error'): st.warning(state['error'])
        if state.get('error') == 'deadline_exceeded':
            if recorded_budget < 180:
                st.info('Le délai de cette demande est épuisé. Choisissez Local Qwen - 180 secondes ci-dessus, puis cliquez sur Lancer la demande contrôlée pour créer une nouvelle demande.')
            elif recorded_budget < 300:
                st.info('Le délai de cette demande est épuisé. Vous pouvez choisir Long - 300 secondes pour une nouvelle demande. Consultez la trace pour identifier l’étape lente.')
            else:
                st.info('Le délai de cette demande est épuisé. Consultez la trace pour identifier l’étape lente avant de créer une nouvelle demande.')
    if response.get('status') == 'answered' and (response.get('citations') or state.get('result')):
        with st.expander('Sources de la réponse'):
            for citation in response.get('citations', []):
                st.caption(f"{citation['document_id']} · page {citation['page']} · révision {citation['revision']}")
            for evidence in state.get('result', {}).get('evidence', []):
                figure = f"{evidence['figure_id']} · " if evidence.get('figure_id') else ''
                st.caption(f"{figure}{evidence['id']} · page {evidence['page']}")
                st.text(evidence['content'])
            if checks := state.get('result', {}).get('support_checks'):
                st.caption('Preuves retenues par l’agent vérificateur')
                st.json(checks, expanded=False)
    if (report := state.get('verification')) and report['issues_found']:
        with st.expander('Motif du blocage'):
            for issue in report['issues_found']:
                index = issue['claim_index']
                prefix = f'Affirmation {index + 1} · ' if index is not None else ''
                st.text(prefix + issue['reason'])
    _maintenance_panel(state, principal, busy)
    if state.get('execution') == 'waiting_for_clarification':
        clarification = response.get('clarification_question') or 'Précisez le contexte.'
        st.info(clarification)
        with st.form('workflow_clarification'):
            equipment = st.text_input('Modèle confirmé pour la reprise', value=state['request'].get('equipment') or '')
            alarm_code = st.text_input('Code d’alarme corrigé (ex. AL-02)', max_chars=5) if state.get('intent') == 'ticket_draft' else ''
            details = st.text_input('Précisions (code, contexte, révision)', max_chars=600,
                                    key=f'clarification_{run_id}_{state.get("rounds")}')
            resume = st.form_submit_button('Reprendre après clarification', disabled=busy)
        if resume:
            try:
                reply = ClarificationReply(equipment=equipment.strip() or None, details=details,
                                           alarm_code=alarm_code.strip().upper() or None)
                if not reply.equipment and not reply.details.strip() and not reply.alarm_code:
                    st.warning('Fournir une précision.')
                else:
                    cancel_event = threading.Event()
                    st.session_state['workflow_cancel_event'] = cancel_event
                    st.session_state['workflow_future'] = executor().submit(
                        _run, None, principal, run_id, reply, cancel_event, cloud_keys=cloud_keys,
                    )
                    st.session_state['workflow_refresh_done'] = None
                    st.rerun()
            except ValueError as exc: st.warning(str(exc))
    if state.get('execution') in {'finished','failed','cancelled'}:
        from .protected_ui import document_download_check, private_download
        scope = state.get('scope') or state.get('bundle',{}).get('scope')
        check = document_download_check(DATA_ROOT, state['request'].get('document_ids'), scope) if scope else None
        private_download('Télécharger le résultat et la trace',
            json.dumps({k: state.get(k) for k in ('run_id','execution','response','maintenance_draft',
                                                  'maintenance_records','ticket_draft','ticket_outcome','ticket_triage',
                                                  'verification','trace','progress','versions','error','elapsed','calls','mcp_calls','limits')},
                       ensure_ascii=False, indent=2),'maintidoc-resultat.json','application/json',
                         identity_path=DATA_ROOT/'identity.sqlite3',check=check)


def _render_ticket_closure(run_id, principal, records):
    """A dedicated user action, separate from the completed consultation."""
    tickets = {item['record_id']: item for item in records}
    with st.form(f'close-ticket-{run_id}', clear_on_submit=True, enter_to_submit=False):
        selected = st.selectbox('Ticket à clôturer', list(tickets),
                                format_func=lambda record_id: f"{record_id} · {tickets[record_id]['title']}")
        reason = st.text_input('Motif de clôture', max_chars=500)
        confirm = st.form_submit_button('Confirmer la clôture')
        st.form_submit_button('Annuler la clôture')
    if not confirm:
        return
    path, request_id = _maintenance_path(), str(uuid4())
    try:
        with MaintenanceStore(path) as store:
            approval_ref = store.approve_ticket_closure(
                principal, request_id, tickets[selected]['equipment_id'], selected, reason,
            )
        result = call_maintenance(
            path, principal, request_id, 'close_ticket',
            {'record_id': selected, 'approval_ref': approval_ref}, time.monotonic() + 8,
        )
    except MaintenanceError as exc:
        messages = {
            'closure_reason_required': 'Indiquez le motif de clôture.',
            'ticket_not_found': 'Ce ticket n’est plus disponible. Relancez la consultation.',
            'ticket_already_closed': 'Ce ticket est déjà clôturé. Relancez la consultation.',
            'closure_approval_required': 'La confirmation ne correspond pas à ce ticket.',
            'approval_expired': 'La confirmation a expiré. Relancez la consultation.',
        }
        if exc.code in {'mcp_timeout', 'mcp_unavailable', 'mcp_invalid_response'}:
            st.warning('Clôture non confirmée. Relancez la consultation des tickets ouverts avant de réessayer.')
        else:
            st.warning(messages.get(exc.code) or ERROR_TEXT.get(exc.code, 'La clôture a été refusée.'))
        return
    except (OSError, sqlite3.Error):
        st.warning('La base de maintenance est indisponible.')
        return
    closure = st.session_state['ticket_closure_view']
    closure['receipts'] = {**closure['receipts'], selected: result['receipt']}
    st.session_state['ticket_closure_view'] = closure
    st.rerun()


def _format_maintenance_date(value):
    try:
        date = datetime.fromisoformat(value)
        if date.tzinfo is not None:
            date = date.astimezone(timezone.utc)
            return date.strftime('%d/%m/%Y à %H:%M UTC')
    except (TypeError, ValueError):
        pass
    return value


def _ticket_description(description):
    context, heading, findings = description.partition('\n\nConstats documentaires\n\n')
    if not heading:
        st.text(description)
        return
    findings, _, related = findings.partition('\n\nDossiers de maintenance à examiner\n\n')
    for label, content in (('Demande initiale', context), ('Constats documentaires', findings),
                           ('Dossiers de maintenance à examiner', related)):
        if content:
            st.markdown(f'**{label}**')
            st.text(content)


def _maintenance_card(item, *, show_equipment=True):
    status = item['status']
    is_ticket = item['kind'] == 'ticket'
    with st.container(border=True):
        if is_ticket:
            label, color = ('Clôturé', 'gray') if status == 'closed' else ('Ouvert', 'green')
            st.badge(label, color=color)
        st.text(item['title'])
        st.text(item['record_id'])
        date = _format_maintenance_date(item['timestamp'])
        st.caption(f"{item['equipment_id']} · {date}" if show_equipment else date)
        if status == 'closed':
            if closure := item.get('closure'):
                st.caption(f"Clôturé le {_format_maintenance_date(closure['closed_at'])}")
                st.text(f"Clôturé par : {closure['closed_by']}")
                st.text(f"Motif : {closure['reason']}")
            else:
                st.caption('Les informations de clôture ne sont pas disponibles pour ce ticket.')
        if item['description']:
            with st.expander(f"Détails · {item['record_id']}"):
                _ticket_description(item['description'])
        if item.get('related_ticket_id'):
            st.caption(f"Ticket précédent · {item['related_ticket_id']}")


def _maintenance_panel(state, principal, busy):
    """Show records as data and send decisions only from explicit UI buttons."""
    from .auth_boundary import authenticated_user
    user = authenticated_user(principal)
    requester = not user or user['role'] == 'user'
    records = state.get('maintenance_records') or {}
    run_id = state['run_id']
    triage = state.get('ticket_triage') or {}
    if ticket := triage.get('ticket'):
        _maintenance_card(ticket)
    pending = state.get('execution')
    if pending in {'waiting_for_recurrence', 'waiting_for_ticket_comparison'}:
        if not requester:
            st.warning(ERROR_TEXT['ticket_creation_forbidden'])
            return
        st.info(state['response']['clarification_question'])
        yes, no = st.columns(2)
        comparison = pending == 'waiting_for_ticket_comparison'
        confirm = yes.button('Confirmer un problème distinct' if comparison else 'Confirmer la récidive',
                             key=f'recur-{run_id}', disabled=busy)
        dismiss = no.button('Consulter le ticket existant' if comparison else 'Terminer sans ticket',
                            key=f'dismiss-{run_id}', disabled=busy)
        if confirm or dismiss:
            cancel_event = threading.Event()
            st.session_state['workflow_cancel_event'] = cancel_event
            st.session_state['workflow_future'] = executor().submit(
                _run, None, principal, run_id, cancel_event=cancel_event,
                **({'distinct_problem': confirm} if comparison else {'recurrence': confirm}),
            )
            st.session_state['workflow_refresh_done'] = None
            st.rerun()
    closure = st.session_state.get('ticket_closure_view')
    identity = (run_id, principal.subject, principal.session_id, tuple(sorted(principal.groups)),
                state.get('versions', {}).get('maintenance_store'))
    if not closure or closure['identity'] != identity:
        closure = {'identity': identity, 'receipts': {}}
        st.session_state['ticket_closure_view'] = closure
    if records:
        for receipt in closure['receipts'].values():
            st.success(f"Ticket fictif clôturé · {receipt['record_id']}")
        names = {'get_equipment_history': 'Historique de maintenance', 'get_open_tickets': 'Tickets ouverts',
                 'get_closed_tickets': 'Tickets clôturés'}
        st.subheader('Dossiers de maintenance')
        pages = {op: list(page['records']) for op, page in records.items()}
        if 'get_open_tickets' in pages:
            recent = [
                {**item, 'status': 'closed',
                 'closure': {key: receipt[key] for key in ('closed_at', 'closed_by', 'reason')}}
                for item in pages['get_open_tickets']
                if (receipt := closure['receipts'].get(item['record_id']))
            ]
            pages['get_open_tickets'] = [item for item in pages['get_open_tickets']
                                         if item['record_id'] not in closure['receipts']]
            if recent:
                recent_ids = {item['record_id'] for item in recent}
                pages['get_closed_tickets'] = recent + [
                    item for item in pages.get('get_closed_tickets', []) if item['record_id'] not in recent_ids
                ]
        tabs = st.tabs([f'{names[op]} ({len(items)})' for op, items in pages.items()])
        for (operation, visible), tab in zip(pages.items(), tabs, strict=True):
            with tab:
                if not visible:
                    st.info('Aucun enregistrement pour cet équipement.')
                if records.get(operation, {}).get('next_offset') is not None:
                    st.caption('Première page de résultats.')
                for item in visible:
                    _maintenance_card(item)
                if (operation == 'get_open_tickets' and visible and not busy
                        and (not user or user['role'] in {'technician','supervisor'})
                        and state.get('execution') == 'finished' and not state.get('ticket_draft')):
                    with st.expander('Clôturer un ticket'):
                        _render_ticket_closure(run_id, principal, visible)

    outcome = state.get('ticket_outcome') or {}
    status = outcome.get('status')
    if status == 'created':
        st.success(f"Ticket fictif créé · {outcome['receipt']['record_id']}")
    elif status == 'rejected':
        st.info('Brouillon refusé.')
        if outcome.get('reason'):
            st.text(outcome['reason'])
    elif status == 'duplicate_open':
        st.info(ERROR_TEXT['duplicate_open'])
    elif status in {'expired', 'failed'}:
        st.warning(ERROR_TEXT.get(outcome.get('error'), 'Le ticket n’a pas pu être créé.'))
    elif status == 'unknown':
        st.warning('Le service n’a pas confirmé le résultat. Vérifiez le reçu enregistré avant de poursuivre.')
        if st.button('Vérifier le résultat enregistré', key=f"reconcile-{state['run_id']}"):
            try:
                with _open_workflow() as flow:
                    receipt = flow.reconcile_ticket(state['run_id'], principal)
                st.info(f"Ticket retrouvé · {receipt['record_id']}" if receipt else 'Aucun reçu confirmé pour cette opération.')
            except (ValueError, OSError):
                st.warning('Reçu inaccessible pour cette session.')

    if state.get('execution') != 'waiting_for_approval':
        return
    if not requester:
        st.warning(ERROR_TEXT['ticket_creation_forbidden'])
        return
    draft = TicketDraft.model_validate(state['ticket_draft'])
    st.subheader('Brouillon de ticket de maintenance')
    st.caption(f'Équipement {draft.equipment_id} · révision {draft.revision} · service fictif')
    if draft.issue:
        issue_label = f'Code {draft.issue.value.upper()}' if draft.issue.kind == 'alarm' else f'Symptôme {draft.issue.value}'
        if draft.issue.component:
            issue_label += f' · composant {draft.issue.component.upper()}'
        st.caption(issue_label)
    st.text(draft.title)
    _ticket_description(draft.description)
    if draft.related_ticket_id:
        st.caption(f"Récidive liée au ticket {draft.related_ticket_id}")
    if draft.uncertainties:
        with st.expander('Limites et observations'):
            st.text('\n'.join(draft.uncertainties))
    key = f'{draft.draft_id}-{draft.revision}'
    choice = None
    if st.button('Approuver et créer le ticket fictif', type='primary', key=f'approve-{key}', disabled=busy):
        choice = TicketReview(decision='approve', revision=draft.revision, digest=draft.digest())
    with st.form(f'reject-{key}', enter_to_submit=False):
        reason = st.text_input('Motif du refus', max_chars=500)
        reject = st.form_submit_button('Refuser le brouillon', disabled=busy)
    if reject:
        try:
            choice = TicketReview(decision='reject', revision=draft.revision, digest=draft.digest(), reason=reason)
        except ValueError:
            st.warning('Indiquez le motif du refus.')
    with st.expander('Modifier le brouillon'):
        with st.form(f'edit-{key}'):
            title = st.text_input('Titre du ticket', value=draft.title, max_chars=160)
            description = st.text_area('Description du ticket', value=draft.description, max_chars=5000)
            edit = st.form_submit_button('Enregistrer la nouvelle version', disabled=busy)
        if edit:
            try:
                choice = TicketReview(decision='edit', revision=draft.revision, digest=draft.digest(),
                                      title=title.strip(), description=description.strip())
            except ValueError:
                st.warning('Saisissez un titre et une description pour enregistrer la modification.')
    if choice:
        cancel_event = threading.Event()
        st.session_state['workflow_cancel_event'] = cancel_event
        st.session_state['workflow_future'] = executor().submit(
            _run, None, principal, state['run_id'], cancel_event=cancel_event, review=choice)
        st.session_state['workflow_refresh_done'] = None
        st.rerun()
