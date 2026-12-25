"""Controlled LangGraph state machine, durable clarification and local ownership.

The graph never delegates authority or arbitrary execution to a model. Expensive
Phase 2 stages run in killable subprocesses; the parent owns deadlines and counts.
"""
from __future__ import annotations
import hashlib
import fcntl
import importlib.metadata
import json
from pathlib import Path
import re
import sqlite3
import time
from uuid import UUID, uuid4

from langgraph.graph import StateGraph, START, END
from langgraph.types import Command, interrupt
from langgraph.checkpoint.sqlite import SqliteSaver
from .agents import DocumentaryAgent, MaintenanceAgent
from .config import PROJECT_ROOT
from .contracts import QuestionRequest, Answer
from .lexical import normalize, tokens
from .maintenance_contracts import TicketDraft, TicketIssue, TicketReview
from .maintenance_store import MaintenanceError, MaintenanceStore
from .observability import workflow_tracing
from .progress import StageProgress, visible_progress
from .photo_alarm import (
    ALARM_CODE, displayed_alarm_reply, equipment_key, needs_displayed_alarm_code, photo_alarm_intent,
    alarm_action_lookup, text_alarm_lookup, ticket_alarm_lookup,
)
from .procedure import procedure_subject
from .glossary import glossary_term
from .verification import EvidenceReview, EvidenceVerificationAgent
from .workflow_backend import ProcessBackend
from .workflow_contracts import Principal, WorkflowLimits, ClarificationReply, FutureToolRequest, WorkflowState
from .workflow_worker import WorkerFailure

ERROR_TEXT = {
    'deadline_exceeded': 'La limite de travail automatique est atteinte. Aucun diagnostic non vérifié n’est affiché.',
    'model_call_budget': 'Le nombre maximal d’appels au modèle est atteint.',
    'cancelled': 'Demande annulée.',
    'model_unavailable': 'Le modèle Ollama demandé est indisponible.',
    'search_models_missing': 'Les modèles de recherche sont absents de cet ordinateur. Lancez uv run maintidoc provision --phase2.',
    'transient_model_error': 'Le service modèle reste indisponible après la tentative autorisée.',
    'malformed_output': 'La sortie du modèle ne respecte pas le format attendu.',
    'citation_failure': 'La réponse n’a pas passé les contrôles des sources et affirmations.',
    'storage_unavailable': 'La bibliothèque documentaire est indisponible.',
    'stale_sources': 'Les sources ou les droits ont changé. Une nouvelle recherche est nécessaire.',
    'inaccessible_sources': 'Aucune source autorisée accessible pour cette demande.',
    'no_evidence': 'Les sources accessibles ne contiennent pas de preuve suffisante.',
    'clarification_limit': 'La limite de demandes de précision est atteinte. Créez une nouvelle demande avec le contexte complet.',
    'invalid_input': 'Le contexte fourni ne respecte pas le format attendu.',
    'worker_failed': 'Le traitement isolé s’est arrêté sans résultat validé.',
    'mcp_call_budget': 'Le budget d’appels MCP est épuisé pour cette demande.',
    'mcp_timeout': 'Le service de maintenance n’a pas répondu dans le délai prévu.',
    'mcp_unavailable': 'Le service de maintenance local est indisponible.',
    'mcp_invalid_response': 'Le service de maintenance a renvoyé une réponse invalide.',
    'maintenance_storage_unavailable': 'La base de maintenance est indisponible.',
    'maintenance_access_denied': 'Votre session n’est pas autorisée pour cette opération de maintenance.',
    'ticket_creation_forbidden': 'La création et l’approbation des tickets sont réservées au demandeur. Consultez le manuel ou les tickets de votre périmètre.',
    'unknown_equipment': 'Cet identifiant est absent du service de maintenance.',
    'approval_required': 'La création exige l’approbation du brouillon exact.',
    'approval_expired': 'L’approbation ou le brouillon a expiré.',
    'existing_ticket_restricted': 'Un dossier correspondant existe. Contactez le responsable maintenance.',
    'draft_changed': 'Le brouillon a changé. Affichez sa nouvelle version pour la relire.',
    'duplicate_open': 'Un ticket ouvert correspond déjà à ce problème. Consultez les tickets ouverts.',
    'recurrence_changed': 'Un ticket clôturé correspond à ce problème. Relancez le tri avant de créer un ticket.',
    'ticket_comparison_required': 'Un autre ticket pourrait correspondre. Relancez le tri pour le comparer.',
    'draft_issue_changed': 'Le problème a changé. Lancez une nouvelle demande avec le code et le composant corrigés.',
}


DRAFT_TERMS = frozenset({'prepare', 'preparer', 'preparez', 'cree', 'creer', 'creez',
                         'redige', 'rediger', 'redigez', 'ouvre', 'ouvrir', 'ouvrez',
                         'brouillon', 'draft', 'create'})
DOCUMENT_NODES = frozenset({'retrieve', 'assess', 'generate', 'photo_check', 'alarm_lookup', 'procedure_lookup', 'glossary_lookup'})
STAGE_NAMES = {'inspect': 'context', 'retrieve': 'retrieval', 'answer': 'answer_setup',
               'photo_check': 'answer_setup', 'alarm_lookup': 'alarm_lookup', 'procedure_lookup': 'procedure_lookup',
               'glossary_lookup': 'glossary_lookup'}
MAINTENANCE_READS = {
    'equipment_history': ('get_equipment_history',),
    'open_tickets': ('get_open_tickets',),
    'closed_tickets': ('get_closed_tickets',),
    'all_tickets': ('get_open_tickets', 'get_closed_tickets'),
    'maintenance_records': ('get_equipment_history', 'get_open_tickets'),
    'maintenance_closed_records': ('get_equipment_history', 'get_closed_tickets'),
    'maintenance_all_records': ('get_equipment_history', 'get_open_tickets', 'get_closed_tickets'),
    'ticket_draft': ('get_equipment_history',),
}
TICKET_TERMINAL = {'created', 'rejected', 'expired', 'failed', 'unknown'}


class WorkflowAccessError(ValueError):
    """No checkpoint content is returned for an unknown, expired or foreign run."""


class WorkflowBusyError(ValueError):
    pass


class ControlledWorkflow:
    """One local request at a time per instance; UI jobs create their own instance."""
    def __init__(self, library: Path, directory: Path, *, backend=None, limits=None, cancel_check=None,
                 maintenance_path: Path | None = None):
        self.library, self.directory = Path(library).resolve(), Path(directory).resolve()
        self.maintenance_path = Path(maintenance_path).resolve() if maintenance_path is not None else None
        self.maintenance_id = hashlib.sha256(str(self.maintenance_path).encode()).hexdigest() if self.maintenance_path else None
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.directory.chmod(0o700)
        self.assets = self.directory / 'photos'
        self.assets.mkdir(exist_ok=True, mode=0o700)
        # Serialize first-time schema/WAL initialization across UI polling and jobs.
        # Normal checkpoints use separate SQLite connections, not this file lock.
        with (self.directory / '.init.lock').open('a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                self.db = sqlite3.connect(self.directory / 'workflow.sqlite3', check_same_thread=False, timeout=10)
                (self.directory / 'workflow.sqlite3').chmod(0o600)
                self.db.row_factory = sqlite3.Row
                self.db.execute('PRAGMA journal_mode=WAL')
                self.db.execute('PRAGMA secure_delete=ON')
                self.db.execute('''CREATE TABLE IF NOT EXISTS workflow_runs (
                    run_id TEXT PRIMARY KEY, subject TEXT NOT NULL, session_id TEXT NOT NULL,
                    expires REAL NOT NULL, busy_until REAL NOT NULL DEFAULT 0,
                    cancelled INTEGER NOT NULL DEFAULT 0, calls INTEGER NOT NULL DEFAULT 0,
                    retries INTEGER NOT NULL DEFAULT 0, stage_progress TEXT NOT NULL DEFAULT '{}')''')
                columns = {column[1] for column in self.db.execute('PRAGMA table_info(workflow_runs)')}
                if 'stage_progress' not in columns:
                    self.db.execute("ALTER TABLE workflow_runs ADD COLUMN stage_progress TEXT NOT NULL DEFAULT '{}'")
                if 'mcp_calls' not in columns:
                    self.db.execute('ALTER TABLE workflow_runs ADD COLUMN mcp_calls INTEGER NOT NULL DEFAULT 0')
                self.db.commit()
                self.checkpoint_db = sqlite3.connect(self.directory / 'workflow.sqlite3', check_same_thread=False, timeout=10)
                self.checkpoint_db.execute('PRAGMA secure_delete=ON')
                self.saver = SqliteSaver(self.checkpoint_db)
                self.saver.setup()
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
        self.backend = backend or ProcessBackend(self.library)
        self.documentary = DocumentaryAgent(self._stage)
        self.verifier = EvidenceVerificationAgent()
        self.maintenance = MaintenanceAgent()
        self.external_cancel = cancel_check or (lambda: False)
        self.limits = limits or WorkflowLimits()
        self.policy = json.loads((PROJECT_ROOT / 'prompts/workflow_policy_v1.json').read_text())
        names = ['workflow_policy_v1.json', 'answer_v2.txt', 'evidence_check_v1.txt', 'photo_assessment_v1.txt']
        self.versions = {'workflow': self.policy['version'],
                         'prompts': {name: hashlib.sha256((PROJECT_ROOT / 'prompts' / name).read_bytes()).hexdigest()
                                     for name in names},
                         'langgraph': importlib.metadata.version('langgraph'),
                         'langchain_core': importlib.metadata.version('langchain-core')}
        if self.maintenance_path:
            self.versions.update(mcp=importlib.metadata.version('mcp'), maintenance_store=self.maintenance_id,
                                 ticket_draft='canonical-ticket-v1')
        self.graph = self._build_graph()
        self.cleanup_expired()

    def __enter__(self): return self
    def __exit__(self, *args): self.close()
    def close(self):
        self.checkpoint_db.close()
        self.db.close()

    @staticmethod
    def _config(run_id):
        return {'configurable': {'thread_id': run_id}, 'recursion_limit': 45}

    def _state_graph(self):
        return StateGraph(WorkflowState)

    def _build_graph(self):
        builder = self._state_graph()
        nodes = {'validate': self._validate, 'intent': self._intent, 'retrieve': self._retrieve,
                 'assess': self._assess, 'generate': self._generate, 'verify': self._verify,
                 'photo_check': self._photo_check, 'alarm_lookup': self._alarm_lookup,
                 'procedure_lookup': self._procedure_lookup, 'glossary_lookup': self._glossary_lookup,
                 'maintenance_draft': self._maintenance_draft,
                 'maintenance_read': self._maintenance_read, 'review_ticket': self._review_ticket,
                 'resolve_recurrence': self._resolve_recurrence,
                 'create_ticket': self._create_ticket,
                 'clarify': self._clarify, 'future_tool': self._future_tool, 'finish': self._finish}
        for name, function in nodes.items():
            builder.add_node(name, self._node(name, function))
        builder.add_node('wait_for_reply', self._wait_for_reply)
        builder.add_node('wait_for_approval', self._wait_for_approval)
        builder.add_node('wait_for_recurrence', self._wait_for_recurrence)
        builder.add_edge(START, 'validate')
        transitions = {'validate': ['intent', 'clarify', 'finish'],
                       'intent': ['retrieve', 'future_tool', 'photo_check', 'alarm_lookup', 'procedure_lookup', 'glossary_lookup',
                                  'maintenance_read', 'maintenance_draft', 'wait_for_recurrence', 'clarify', 'finish'],
                       'photo_check': ['verify', 'finish'],
                       'alarm_lookup': ['verify', 'retrieve', 'clarify', 'finish'],
                       'procedure_lookup': ['verify', 'retrieve', 'clarify', 'finish'],
                       'glossary_lookup': ['verify', 'retrieve', 'clarify', 'finish'],
                       'retrieve': ['assess', 'finish'], 'assess': ['generate', 'clarify', 'finish'],
                       'generate': ['verify', 'clarify', 'finish'],
                       'verify': ['maintenance_draft', 'finish'],
                       'clarify': ['wait_for_reply', 'finish'],
                       'maintenance_draft': ['wait_for_approval', 'wait_for_recurrence', 'clarify', 'finish'],
                       'resolve_recurrence': ['intent', 'maintenance_draft', 'finish'],
                       'review_ticket': ['wait_for_approval', 'create_ticket', 'finish']}
        for name, targets in transitions.items():
            builder.add_conditional_edges(name, lambda s: s['route'], {key: key for key in targets})
        builder.add_edge('wait_for_reply', 'validate')
        builder.add_edge('maintenance_read', 'finish')
        builder.add_edge('wait_for_approval', 'review_ticket')
        builder.add_edge('wait_for_recurrence', 'resolve_recurrence')
        builder.add_edge('create_ticket', 'finish')
        builder.add_edge('future_tool', 'finish')
        builder.add_edge('finish', END)
        return builder.compile(checkpointer=self.saver)

    def _owned(self, run_id, principal):
        from .auth_boundary import authenticated_user, session_binding
        from .identity import IdentityError
        try:
            authenticated_user(principal)
        except IdentityError:
            raise WorkflowAccessError('Session inaccessible.') from None
        try: UUID(run_id)
        except (ValueError, TypeError): raise WorkflowAccessError('Demande introuvable ou inaccessible.') from None
        row = self.db.execute('SELECT * FROM workflow_runs WHERE run_id=?', (run_id,)).fetchone()
        if (not row or row['subject'] != principal.subject or row['session_id'] != session_binding(principal)
                or row['expires'] <= time.time()):
            raise WorkflowAccessError('Demande introuvable, expirée ou inaccessible.')
        return row

    def _cancelled(self):
        if self.external_cancel(): return True
        row = self.db.execute('SELECT cancelled FROM workflow_runs WHERE run_id=?', (self.run_id,)).fetchone()
        return not row or bool(row[0])

    def _check(self):
        from .auth_boundary import authenticated_user
        authenticated_user(self.principal)
        if self._cancelled(): raise WorkerFailure('cancelled')
        if time.monotonic() >= self.deadline: raise WorkerFailure('deadline_exceeded')

    def _error(self, state, code, *, status='error'):
        message = ERROR_TEXT.get(code, ERROR_TEXT['worker_failed'])
        if code == 'deadline_exceeded':
            seconds = state['limits']['seconds']
            message = (f'Le budget de {seconds:g} secondes de travail automatique est épuisé avant la validation complète de la réponse. '
                       'Aucune réponse partielle n’est présentée comme vérifiée.')
        value = {**state, 'route': 'finish', 'error': code,
                'execution': 'cancelled' if code == 'cancelled' else 'failed',
                'response': Answer(request_id=state['request']['request_id'], status=status,
                    answer=message, uncertainties=[code]).model_dump(),
                'result': {}, 'bundle': {}, 'maintenance_draft': None, 'verification': None}
        if code in {'stale_sources', 'inaccessible_sources', 'maintenance_access_denied', 'storage_unavailable'}:
            value.update(maintenance_records={}, ticket_draft=None, ticket_outcome=None, ticket_triage=None)
        elif code in {'approval_expired', 'draft_changed', 'approval_required'} and state.get('ticket_draft'):
            value['ticket_outcome'] = {'status': 'expired' if code == 'approval_expired' else 'failed', 'error': code}
        return value

    def _node(self, name, function):
        def execute(state):
            started = time.monotonic()
            try:
                if name != 'finish' or (state.get('ticket_outcome') or {}).get('status') not in TICKET_TERMINAL:
                    self._check()
                updated = function(dict(state))
                # The commit or an unknown transport outcome is already authoritative.
                if name not in {'create_ticket', 'finish'}:
                    self._check()
            except (WorkerFailure, MaintenanceError) as exc:
                updated = self._error(state, exc.code)
            except sqlite3.Error:
                code = 'maintenance_storage_unavailable' if self.maintenance_path and name in {
                    'maintenance_draft', 'maintenance_read', 'review_ticket', 'create_ticket'} else 'worker_failed'
                updated = self._error(state, code)
            except Exception:
                updated = self._error(state, 'worker_failed')
            elapsed = self.base_elapsed + time.monotonic() - self.started
            updated.update(elapsed=elapsed, calls=self.calls, retries=self.retries, mcp_calls=self.mcp_calls)
            agent = 'orchestrator'
            if name in DOCUMENT_NODES:
                agent = 'documentary'
            elif name == 'verify':
                agent = 'verifier'
            elif name in {'maintenance_draft', 'maintenance_read', 'create_ticket'}:
                agent = 'maintenance'
            updated['trace'] = state.get('trace', []) + [{'node': name, 'agent': agent,
                'duration_seconds': round(time.monotonic() - started, 4),
                'elapsed_seconds': round(elapsed, 4), 'model_calls': self.calls, 'mcp_calls': self.mcp_calls,
                'execution': updated['execution'], 'error': updated.get('error'),
                'workflow_version': self.versions['workflow']}]
            return updated
        return execute

    def _event(self, message):
        if message['event'] == 'stage':
            self.progress.event(message.get('stage'), message.get('status'))
        elif message['event'] == 'model_call':
            if self.calls >= self.effective_limits.model_calls:
                raise WorkerFailure('model_call_budget')
            self.calls += 1
            self.retries += int(message.get('retry', False))
            with self.db:
                self.db.execute('UPDATE workflow_runs SET calls=?,retries=? WHERE run_id=?',
                                (self.calls, self.retries, self.run_id))

    def _stage(self, stage, state, *, progress_stage=None):
        state.update(calls=self.calls, retries=self.retries, evidence_policy=self.policy['evidence_policy'],
                     generation_policy=self.policy['generation_policy'])
        self.progress.event(progress_stage or STAGE_NAMES[stage], 'running')
        try:
            from .auth_boundary import authenticated_user
            authenticated_user(self.principal)
            worker_state = {**state, 'authenticated_principal': self.principal.model_dump()}
            value = self.backend.run(stage, worker_state, self.deadline, self._cancelled, self._event)
            self._check()
        except BaseException:
            self.progress.finish('interrupted')
            raise
        self.progress.finish('completed')
        return value

    def _save_progress(self, snapshot):
        snapshot = {**snapshot, 'work_started': self.started, 'previous_work': self.base_elapsed}
        with self.db:
            self.db.execute('UPDATE workflow_runs SET stage_progress=? WHERE run_id=?',
                            (json.dumps(snapshot), self.run_id))

    def _validate(self, state):
        request = QuestionRequest.model_validate(state['request'])
        if sorted(request.groups) != sorted(self.principal.groups):
            return self._error(state, 'invalid_input')
        if self._request_intent(state) == 'ticket_draft':
            try:
                MaintenanceStore.authorize_ticket_requester(self.principal)
            except MaintenanceError as exc:
                return self._error(state, exc.code)
        if self.maintenance_path and self._request_intent(state) in MAINTENANCE_READS.keys() - {'ticket_draft'}:
            if not request.equipment:
                return self._need_context(state, 'Quel est l’identifiant confirmé de l’équipement ?')
            state.update(route='intent', execution='running', error=None)
            return state
        context = self._stage('inspect', state)
        state['scope'] = context['scope']
        if not context['accessible']:
            return self._error(state, 'inaccessible_sources', status='insufficient_evidence')
        if not request.equipment or not context['equipment_known']:
            return self._need_context(state, 'Quel est le modèle exact de l’équipement ? Utilisez le champ équipement confirmé.')
        state.update(route='intent', execution='running', error=None)
        return state

    def _need_context(self, state, question):
        state.update(route='clarify', clarification=question)
        return state

    def is_document_question(self, request: QuestionRequest):
        return self._request_intent({'request': request.model_dump()}) == 'document_question'

    def _request_intent(self, state):
        text = normalize(state['request']['question'])
        words = set(tokens(text))
        mentions_ticket = bool(words & {'ticket', 'tickets'})
        requests_draft = {'brouillon', 'maintenance'} <= words or (mentions_ticket and bool(words & DRAFT_TERMS))
        reports_fault = bool(words & {'signale', 'signaler'}) and bool(
            words & {'alarme', 'incident', 'panne', 'probleme', 'symptome'}
        )
        if 'intervention automatique' in text:
            return 'automatic_intervention'
        mentions_history = bool(words.intersection(self.policy['unavailable_history_terms']))
        if requests_draft or reports_fault:
            return 'ticket_draft'
        if mentions_ticket and self.maintenance_path:
            open_requested = bool(words & {'ouvert', 'ouverts', 'open'})
            closed_requested = bool(words & {'ferme', 'fermes', 'cloture', 'clotures', 'resolu', 'resolus', 'closed'})
            if closed_requested:
                if mentions_history:
                    return 'maintenance_all_records' if open_requested else 'maintenance_closed_records'
                return 'all_tickets' if open_requested else 'closed_tickets'
        if mentions_history and mentions_ticket and self.maintenance_path:
            return 'maintenance_records'
        if mentions_ticket:
            if self.maintenance_path and words & {'approuver', 'approbation', 'validation'} and not words & {'ouvert', 'ouverts'}:
                return 'document_question'
            if self.maintenance_path and not open_requested:
                return 'all_tickets'
            return 'open_tickets'
        return 'equipment_history' if mentions_history else 'document_question'

    def _intent(self, state):
        state['intent'] = self._request_intent(state)
        if state['intent'] not in {'document_question', 'ticket_draft'}:
            state['route'] = ('maintenance_read' if self.maintenance_path and state['intent'] in MAINTENANCE_READS
                              else 'future_tool')
            return state
        question = state['request']['question']
        if (self.maintenance_path and state['intent'] == 'ticket_draft'
                and state.get('photo_ref') and photo_alarm_intent(question)):
            state['route'] = 'photo_check'
            return state
        if self.maintenance_path and state['intent'] == 'ticket_draft' and ticket_alarm_lookup(question):
            state['route'] = 'alarm_lookup'
            return state
        if self.maintenance_path and state['intent'] == 'ticket_draft':
            issue = TicketIssue.from_report(question)
            if issue is None:
                return self._clarify_ticket_issue(state)
            if issue.model_dump() != state.get('ticket_issue') and self._triage_ticket(state, issue):
                return state
            if issue.kind == 'symptom':
                state.update(route='maintenance_draft', response=Answer(
                    request_id=state['request']['request_id'], status='insufficient_evidence',
                    answer='Le symptôme signalé est prêt à être relu par un technicien.',
                ).model_dump())
                return state
        if state['intent'] == 'document_question':
            if state.get('photo_ref'):
                if photo_alarm_intent(question):
                    state['route'] = 'photo_check'
                    return state
            elif text_alarm_lookup(question) or alarm_action_lookup(question):
                state['route'] = 'alarm_lookup'
                return state
            elif procedure_subject(question):
                state['route'] = 'procedure_lookup'
                return state
            elif glossary_term(question):
                state['route'] = 'glossary_lookup'
                return state
        if needs_displayed_alarm_code(question):
            return self._need_context(state, 'Quel code d’alarme est affiché ? La couleur orange seule ne suffit pas.')
        state['route'] = 'retrieve'
        return state

    def _photo_check(self, state):
        return self._document_lookup(state, 'photo_check',
                                     include_figure=bool(self.maintenance_path and state['intent'] == 'ticket_draft'))

    def _alarm_lookup(self, state):
        return self._document_lookup(state, 'alarm_lookup')

    def _procedure_lookup(self, state):
        return self._document_lookup(state, 'procedure_lookup')

    def _glossary_lookup(self, state):
        return self._document_lookup(state, 'glossary_lookup')

    def _document_lookup(self, state, stage, *, include_figure=False):
        payload = self._stage(stage, {**state, 'include_figure': include_figure})
        if payload['scope'] != state['scope']:
            return self._error(state, 'stale_sources')
        result = payload['result']
        if result is None:
            state['route'] = 'retrieve'
            return state
        answer = Answer.model_validate(result['answer'])
        if answer.status == 'needs_clarification':
            if stage != 'photo_check':
                state['error'] = answer.uncertainties[0]
                return self._need_context(state, answer.clarification_question)
            # A new image requires a new request. An interrupt can only change text.
            state.update(response=answer.model_dump(), route='finish',
                         versions={**state['versions'], 'answer': result.get('versions', {})})
        else:
            state.update(result=result, bundle={'scope': payload['scope'], 'evidence': result['evidence']}, route='verify')
        return state

    def _retrieve(self, state):
        state['bundle'] = self.documentary.retrieve(state)
        state['versions'] = {**state['versions'], 'retrieval': state['bundle'].get('versions', {})}
        state['route'] = 'assess'
        return state

    def _assess(self, state):
        bundle = state['bundle']
        reason = bundle.get('reason')
        if reason == 'no_accessible_sources':
            return self._error(state, 'inaccessible_sources', status='insufficient_evidence')
        if reason in {'unknown_code', 'unknown_equipment', 'conflicting_sources'}:
            questions = {'unknown_code': 'Le code est absent du corpus. Pouvez-vous vérifier le code et le modèle ?',
                         'unknown_equipment': 'Pouvez-vous confirmer le modèle exact de l’équipement ?',
                         'conflicting_sources': 'Les sources se contredisent. Quelle révision du manuel fait autorité ?'}
            state['error'] = reason
            return self._need_context(state, questions[reason])
        if reason or not any(e['type'] != 'image' for e in bundle.get('evidence', [])):
            return self._error(state, 'no_evidence', status='insufficient_evidence')
        if bundle['scope'] != state['scope']:
            return self._error(state, 'stale_sources')
        state['route'] = 'generate'
        return state

    def _generate(self, state):
        state['result'] = self.documentary.generate(state)
        state['versions']['answer'] = state['result'].get('versions', {})
        try:
            answer = Answer.model_validate(state['result']['answer'])
        except Exception:
            return self._error(state, 'malformed_output')
        if answer.status == 'needs_clarification':
            return self._need_context(state, answer.clarification_question or 'Pouvez-vous préciser le contexte ?')
        if answer.status != 'answered' and not state['result'].get('verification'):
            return self._error(state, 'no_evidence', status='insufficient_evidence')
        state['route'] = 'verify'
        return state

    def _verify(self, state):
        result = state['result']
        answer = Answer.model_validate(result['answer'])
        if answer.status == 'error' and result.get('verification'):
            report = EvidenceReview.model_validate(result['verification'])
        else:
            report = self.verifier.audit(answer, result['evidence'], result.get('support_checks'),
                                         state['request']['request_id'])
        if report.verdict != 'APPROVED' or answer.status != 'answered':
            return {**self._error(state, 'citation_failure'), 'verification': report.model_dump()}
        if self._stage('inspect', state)['scope'] != state['bundle']['scope']:
            return self._error(state, 'stale_sources')
        next_node = 'maintenance_draft' if state['intent'] == 'ticket_draft' else 'finish'
        response = answer.model_dump()
        response['answer'] = ' '.join(claim.text for claim in answer.claims)
        state.update(response=response, error=None, route=next_node, verification=report.model_dump())
        state['versions']['answer'] = result.get('versions', {})
        return state

    def _maintenance_draft(self, state):
        request = QuestionRequest.model_validate(state['request'])
        answer = Answer.model_validate(state['response'])
        if not self.maintenance_path:
            state.update(maintenance_draft=self.maintenance.prepare_draft(request, answer).model_dump(), route='finish')
            return state
        if not state.get('ticket_issue'):
            observed_alarm = state.get('versions', {}).get('answer', {}).get('alarm_code')
            issue = TicketIssue.from_report(request.question, observed_alarm=observed_alarm)
            if issue is None:
                return self._clarify_ticket_issue(state)
            if self._triage_ticket(state, issue):
                return state
        with MaintenanceStore(self.maintenance_path) as store:
            equipment = store.authorize(self.principal, request.equipment, write=True)
        state = self._maintenance_read(state)
        triage = state['ticket_triage']
        related_ticket_id = triage['ticket']['record_id'] if triage['status'] == 'recurrence_confirmed' else None
        distinct_from = triage['ticket']['record_id'] if triage['status'] == 'distinct_confirmed' else None
        draft = self.maintenance.prepare_ticket(request, answer, state['maintenance_records'],
                                                draft_id=state['run_id'], equipment_id=equipment,
                                                subject=self.principal.subject,
                                                issue=TicketIssue.model_validate(state['ticket_issue']),
                                                related_ticket_id=related_ticket_id,
                                                distinct_from_ticket_id=distinct_from)
        self._check()
        with MaintenanceStore(self.maintenance_path) as store:
            try:
                store.save_draft(self.principal, draft, state['scope'], self._owned(self.run_id, self.principal)['expires'])
            except MaintenanceError as exc:
                if exc.code != 'duplicate_open':
                    raise
                return self._show_current_duplicate(state, store)
        state.update(ticket_draft=draft.model_dump(), ticket_outcome={'status': 'awaiting_approval'},
                     execution='waiting_for_approval', route='wait_for_approval')
        return state

    def _clarify_ticket_issue(self, state):
        return self._need_context(
            state, 'Quel est le code d’alarme affiché ? Sans code, indiquez « Symptôme : » suivi du problème précis.'
        )

    def _triage_ticket(self, state, issue):
        """Look up an exact issue and pause on a previously closed match."""
        result = self._mcp(state, 'triage_tickets',
                           {'equipment_id': state['request']['equipment'], 'issue': issue.model_dump()})
        state['ticket_issue'] = issue.model_dump()
        ticket = result['ticket']
        if possible := result.get('possible_ticket'):
            state.update(ticket_triage={'status': 'possible_match', 'ticket': possible},
                         execution='waiting_for_ticket_comparison', route='wait_for_recurrence',
                         response=Answer(request_id=state['request']['request_id'], status='needs_clarification',
                             answer=f"Le ticket {possible['record_id']} pourrait correspondre à ce problème.",
                             clarification_question='S’agit-il d’un problème distinct du ticket affiché ?'
                         ).model_dump())
            return True
        if ticket is None:
            state['ticket_triage'] = {'status': 'new'}
            return False
        identifier = ticket['record_id']
        if ticket['status'] == 'open':
            self._show_duplicate(state, ticket)
        else:
            state.update(ticket_triage={'status': 'awaiting_recurrence', 'ticket': ticket},
                         execution='waiting_for_recurrence', route='wait_for_recurrence',
                         response=Answer(request_id=state['request']['request_id'], status='needs_clarification',
                             answer=f'Le ticket {identifier} est déjà clôturé.',
                             clarification_question='Le problème est-il revenu ?'
                         ).model_dump())
        return True

    @staticmethod
    def _show_duplicate(state, ticket):
        identifier = ticket['record_id']
        state.update(ticket_triage={'status': 'duplicate_open', 'ticket': ticket}, route='finish',
                     response=Answer(request_id=state['request']['request_id'], status='insufficient_evidence',
                         answer=f'Le ticket {identifier} est déjà ouvert pour ce problème. Vous pouvez le consulter.'
                     ).model_dump())
        return state

    def _show_current_duplicate(self, state, store):
        # Locate the ticket that appeared between triage and the attempted write.
        issue = TicketIssue.model_validate(state['ticket_issue'])
        match = store.triage_tickets(self.principal, state['request']['equipment'], issue, state['run_id']).ticket
        if match and match.status == 'open':
            return self._show_duplicate(state, match.model_dump())
        return self._error(state, 'recurrence_changed')

    def _wait_for_recurrence(self, state):
        ticket = state['ticket_triage']['ticket']
        comparison = state['execution'] == 'waiting_for_ticket_comparison'
        decision = interrupt({'kind': 'ticket_comparison' if comparison else 'ticket_recurrence',
                              'record_id': ticket['record_id']})
        return {**state, 'recurrence_confirmed': decision is True, 'execution': 'running'}

    def _resolve_recurrence(self, state):
        if not self._ticket_scope_current(state):
            return self._error(state, 'stale_sources')
        with MaintenanceStore(self.maintenance_path) as store:
            store.authorize(self.principal, state['request']['equipment'], write=state['recurrence_confirmed'])
        comparison = state['ticket_triage']['status'] == 'possible_match'
        if state['recurrence_confirmed']:
            state['ticket_triage']['status'] = 'distinct_confirmed' if comparison else 'recurrence_confirmed'
            if state.get('result', {}).get('answer'):
                state.update(response=state['result']['answer'], route='maintenance_draft')
            else:
                state.update(response={}, route='intent')
        else:
            state['ticket_triage']['status'] = 'resolved_without_ticket'
            state.update(route='finish', response=Answer(
                request_id=state['request']['request_id'], status='insufficient_evidence',
                answer='Le ticket existant reste disponible à la consultation.' if comparison
                       else 'Le dossier clôturé reste disponible à la consultation.'
            ).model_dump())
        return state

    def _mcp(self, state, operation, arguments):
        self._check()
        writing = operation == 'create_ticket'
        limit = self.effective_limits.mcp_calls - int(not writing and state['intent'] == 'ticket_draft')
        if self.mcp_calls >= limit:
            raise WorkerFailure('mcp_call_budget')
        self.mcp_calls += 1
        with self.db:
            self.db.execute('UPDATE workflow_runs SET mcp_calls=? WHERE run_id=?', (self.mcp_calls, self.run_id))
        job = {'database': str(self.maintenance_path), 'principal': self.principal.model_dump(),
               'operation': operation, 'arguments': arguments}
        return self._stage('mcp', {**state, 'mcp_job': job}, progress_stage='mcp_write' if writing else 'mcp_read')

    def _maintenance_read(self, state):
        equipment = state['request']['equipment']
        records = {}
        operations = MAINTENANCE_READS[state['intent']]
        from .auth_boundary import authenticated_user
        user = authenticated_user(self.principal)
        if state['intent']=='ticket_draft' and user and user['role'] in {'user','technician'}:
            operations = [operation for operation in operations if operation!='get_equipment_history']
        for operation in operations:
            records[operation] = self._mcp(state, operation, {'equipment_id': equipment})
        state.update(maintenance_records=records, route='finish', error=None)
        return state

    def _wait_for_approval(self, state):
        draft = TicketDraft.model_validate(state['ticket_draft'])
        decision = interrupt({'kind': 'ticket_review', 'draft_id': draft.draft_id,
                              'revision': draft.revision, 'digest': draft.digest()})
        return {**state, 'ticket_review': TicketReview.model_validate(decision).model_dump(),
                'execution': 'running'}

    def _review_ticket(self, state):
        if not self._ticket_scope_current(state):
            return self._error(state, 'stale_sources')
        decision = TicketReview.model_validate(state['ticket_review'])
        with MaintenanceStore(self.maintenance_path) as store:
            try:
                draft = store.review(self.principal, state['run_id'], decision, state['scope'])
            except MaintenanceError as exc:
                if exc.code != 'draft_issue_changed':
                    raise
                draft = TicketDraft.model_validate(state['ticket_draft'])
                issue = store.edited_issue(draft, decision)
                match = store.triage_tickets(self.principal, draft.equipment_id, issue, state['run_id']).ticket if issue else None
                store.revoke_draft(self.principal, draft.draft_id)
                state.update(ticket_draft=None, ticket_review=None, ticket_outcome=None)
                if match and match.status == 'open':
                    return self._show_duplicate(state, match.model_dump())
                return self._error(state, exc.code)
        state.update(ticket_draft=draft.model_dump(), ticket_review=None)
        if decision.decision == 'edit':
            state.update(ticket_outcome={'status': 'awaiting_approval'},
                         execution='waiting_for_approval', route='wait_for_approval')
        elif decision.decision == 'reject':
            state.update(ticket_outcome={'status': 'rejected', 'reason': decision.reason}, route='finish')
        else:
            state.update(ticket_outcome={'status': 'approved'}, route='create_ticket')
        return state

    def _create_ticket(self, state):
        if not self._ticket_scope_current(state):
            return self._error(state, 'stale_sources')
        with MaintenanceStore(self.maintenance_path) as store:
            arguments = store.creation_arguments(self.principal, state['run_id'])
        try:
            value = self._mcp(state, 'create_ticket', arguments)
        except WorkerFailure as exc:
            if exc.code == 'duplicate_open':
                state['ticket_outcome'] = {'status': 'duplicate_open'}
                with MaintenanceStore(self.maintenance_path) as store:
                    return self._show_current_duplicate(state, store)
            if exc.code in {'mcp_timeout', 'mcp_unavailable', 'mcp_invalid_response',
                            'deadline_exceeded', 'worker_failed', 'cancelled'}:
                # A transport failure can happen after SQLite has committed.
                state['ticket_outcome'] = {'status': 'unknown', 'error': exc.code}
                return state
            state['ticket_outcome'] = {'status': 'expired' if exc.code == 'approval_expired' else 'failed',
                                       'error': exc.code}
            return state
        state['ticket_outcome'] = {'status': 'created', 'receipt': value['receipt']}
        return state

    def _ticket_scope_current(self, state):
        return (sorted(state['request']['groups']) == sorted(self.principal.groups)
                and self._stage('inspect', state)['scope'] == state['scope'])

    def _clarify(self, state):
        if state['rounds'] >= state['limits']['clarification_rounds']:
            return self._error(state, 'clarification_limit')
        state.update(rounds=state['rounds'] + 1, execution='waiting_for_clarification', route='wait_for_reply',
                     response=Answer(request_id=state['request']['request_id'], status='needs_clarification',
                        answer='Une précision est nécessaire avant de poursuivre.',
                        clarification_question=state['clarification']).model_dump())
        return state

    def _wait_for_reply(self, state):
        reply = interrupt({'run_id': state['run_id'], 'question': state['clarification'],
                           'allowed_fields': ['equipment', 'details']})
        reply = ClarificationReply.model_validate(reply)
        original = state.get('original_question', state['request']['question'])
        current_question = state['request']['question']
        details = reply.details.strip()
        if reply.equipment and equipment_key(reply.equipment) != equipment_key(state['request'].get('equipment')):
            state.update(ticket_issue=None, ticket_triage=None)
        if self.maintenance_path and (state.get('intent') == 'ticket_draft' or self._request_intent(state) == 'ticket_draft'):
            reported_codes = set(ALARM_CODE.findall(normalize(details)))
            code = reply.alarm_code or (next(iter(reported_codes)) if len(reported_codes) == 1 else None)
            if code:
                corrected = code.upper()
                if ticket_alarm_lookup(current_question) and (not details or reported_codes == {code.lower()}):
                    current_question = re.sub(ALARM_CODE.pattern, corrected, current_question, flags=re.IGNORECASE)
                    # A bare correction is already represented by the replaced code.
                    if not details or re.fullmatch(r"(?:le code (?:affiche )?est )?al-\d{2}[.!]?", normalize(details)):
                        details = ''
                else:
                    current_question = re.sub(ALARM_CODE.pattern, '', current_question, flags=re.IGNORECASE)
                    if not reported_codes or reply.alarm_code:
                        details = re.sub(ALARM_CODE.pattern, '', details, flags=re.IGNORECASE)
                        details = f'{corrected} {details}'.strip()
                state.update(ticket_issue=None, ticket_triage=None)
        elif (state.get('intent') == 'document_question' and not state.get('photo_ref')
              and needs_displayed_alarm_code(original) and (displayed_code := displayed_alarm_reply(details))):
            # Answer the confirmed code from its manual row. The original hypothesis stays in the trace state.
            current_question = f'Que signifie le code {displayed_code} ?'
            details = ''
        question = current_question + ('\nPrécision utilisateur : ' + details if details else '')
        data = {**state['request'], 'question': question, 'groups': self.principal.groups,
                'equipment': reply.equipment or state['request'].get('equipment')}
        request = QuestionRequest.model_validate(data)
        from .auth_boundary import session_binding
        return {**state, 'original_question': original, 'request': request.model_dump(),
                'principal': {**self.principal.model_dump(), 'session_id': session_binding(self.principal)}, 'execution': 'running',
                'bundle': {}, 'result': {}, 'response': {}, 'error': None, 'scope': '', 'verification': None}

    def _future_tool(self, state):
        state['tool_request'] = FutureToolRequest(operation=state['intent'], equipment=state['request']['equipment']).model_dump()
        message = {
            'equipment_history': 'La consultation de l’historique de maintenance sera disponible après la connexion du service MCP.',
            'open_tickets': 'La consultation des tickets ouverts sera disponible après la connexion du service MCP.',
        }.get(state['intent'], 'Les interventions automatiques sont indisponibles.')
        state['response'] = Answer(request_id=state['request']['request_id'], status='insufficient_evidence',
            answer=message,
            uncertainties=['tool_unavailable_phase_3']).model_dump()
        return state

    def _finish(self, state):
        if state['execution'] not in {'failed', 'cancelled'}: state['execution'] = 'finished'
        return state

    def _invoke(self, run_id, principal, input_value, elapsed, *, ticket_review=None, ticket_confirmation=None):
        self.run_id, self.principal = run_id, principal
        state = self.graph.get_state(self._config(run_id)).values
        self.effective_limits = WorkflowLimits(**state['limits']) if state else self.limits
        self.started, self.base_elapsed = time.monotonic(), elapsed
        self.deadline = self.started + max(0, self.effective_limits.seconds - elapsed)
        row = self._owned(run_id, principal)
        self.calls, self.retries, self.mcp_calls = row['calls'], row['retries'], row['mcp_calls']
        with self.db:
            now = time.time()
            cursor = self.db.execute('UPDATE workflow_runs SET busy_until=? WHERE run_id=? AND expires>? AND busy_until<=?',
                (now + max(0, self.effective_limits.seconds - elapsed) + 5, run_id, now, now))
            if cursor.rowcount != 1: raise WorkflowBusyError('Cette demande est déjà en cours.')
        self.progress = StageProgress(json.loads(row['stage_progress']).get('steps', []), self._save_progress)
        from .auth_boundary import authenticated_user
        acquired = False
        try:
            user = authenticated_user(principal)
            if user:
                import os
                from .identity import IdentityStore
                with IdentityStore(os.environ['MAINTIDOC_IDENTITY_DB']) as identities:
                    identities.acquire_work(principal.session_id,run_id)
                acquired = True
            if (ticket_confirmation
                    and self.graph.get_state(self._config(run_id)).values.get('execution') != ticket_confirmation):
                raise WorkflowBusyError('Cette demande a déjà quitté l’étape de confirmation.')
            if ticket_review is not None:
                current = self.graph.get_state(self._config(run_id)).values
                if current.get('execution') != 'waiting_for_approval':
                    raise WorkflowBusyError('Cette demande a déjà quitté l’étape de validation.')
                self._assert_reviewed_revision(current, ticket_review)
            with workflow_tracing() as callbacks:
                self.graph.invoke(input_value, {**self._config(run_id), 'callbacks': callbacks,
                                                'run_name': 'maintidoc-workflow'})
        finally:
            if acquired:
                with IdentityStore(os.environ['MAINTIDOC_IDENTITY_DB']) as identities:
                    identities.release_work(user['id'],run_id)
            with self.db: self.db.execute('UPDATE workflow_runs SET busy_until=0 WHERE run_id=?', (run_id,))
        state = self.graph.get_state(self._config(run_id)).values
        if state.get('execution') not in {'waiting_for_clarification', 'waiting_for_recurrence', 'waiting_for_ticket_comparison'}:
            self._delete_photo(run_id)
        return self._view(run_id, principal, check_scope=False)

    def start(self, request: QuestionRequest, principal: Principal, *, run_id=None):
        """Create a new owned run. Invalid objects fail before any worker/model call."""
        request = QuestionRequest.model_validate(request)
        principal = Principal.model_validate(principal)
        from .auth_boundary import authenticated_user, session_binding
        authenticated_user(principal)
        run_id = str(UUID(run_id)) if run_id else str(uuid4())
        request = request.model_copy(update={'groups': list(principal.groups)})
        if principal.subject.startswith('user:'):
            import os
            from .identity import IdentityStore
            # Serialize publishing a new run with revocation/erasure of its account.
            with IdentityStore(os.environ['MAINTIDOC_IDENTITY_DB']) as identities, identities.transaction():
                authenticated_user(principal, identities=identities)
                photo_ref = self._save_request(run_id, request, principal, session_binding(principal))
        else:
            photo_ref = self._save_request(run_id, request, principal, session_binding(principal))
        state = self._initial_state(run_id, request, principal, photo_ref)
        return self._invoke(run_id, principal, state, 0.)

    def _initial_state(self, run_id, request, principal, photo_ref):
        from .auth_boundary import session_binding
        return {'run_id': run_id, 'request': request.model_dump(), 'principal': {**principal.model_dump(), 'session_id': session_binding(principal)},
                 'photo_ref': photo_ref, 'original_question': request.question,
                 'limits': self.limits.model_dump(), 'execution': 'running', 'route': 'intent',
                 'scope': '', 'bundle': {}, 'result': {}, 'response': {}, 'error': None,
                 'rounds': 0, 'calls': 0, 'mcp_calls': 0, 'retries': 0, 'elapsed': 0., 'trace': [],
                 'versions': self.versions, 'tool_request': None}

    def _save_request(self, run_id, request, principal, session_id):
        with self.db:
            try:
                self.db.execute('INSERT INTO workflow_runs(run_id,subject,session_id,expires) VALUES (?,?,?,?)',
                    (run_id, principal.subject, session_id, time.time() + self.limits.ttl_seconds))
            except sqlite3.IntegrityError:
                raise WorkflowBusyError('Identifiant déjà utilisé : soumettre une nouvelle demande explicitement.') from None
        photo_ref = None
        if request.photo:
            path = self.assets / f'{run_id}.png'
            with path.open('xb') as stream: stream.write(request.photo)
            path.chmod(0o600)
            photo_ref = str(path)
        return photo_ref

    def resume(self, run_id, principal: Principal, reply: ClarificationReply):
        row = self._owned(run_id, principal)
        if row['cancelled']: raise WorkflowAccessError('Demande annulée : impossible de la reprendre.')
        snapshot = self.graph.get_state(self._config(run_id))
        if not snapshot.next or snapshot.values.get('execution') != 'waiting_for_clarification':
            raise ValueError('Cette demande n’attend pas de clarification.')
        reply = ClarificationReply.model_validate(reply)
        if not reply.equipment and not reply.details.strip() and not reply.alarm_code:
            raise ValueError('Fournir une précision.')
        original = snapshot.values['request']['question']
        if len(original) + len(reply.details) + 25 > 2000: raise ValueError('Précision trop longue pour cette question.')
        if snapshot.values['versions']['prompts']['workflow_policy_v1.json'] != self.versions['prompts']['workflow_policy_v1.json']:
            raise ValueError('La politique a changé : créer une nouvelle demande.')
        return self._invoke(run_id, principal, Command(resume=reply.model_dump()), snapshot.values['elapsed'])

    def cancel(self, run_id, principal):
        row = self._owned(run_id, principal)
        with self.db: self.db.execute('UPDATE workflow_runs SET cancelled=1 WHERE run_id=?', (run_id,))
        if self.maintenance_path:
            state = self.graph.get_state(self._config(run_id)).values
            if state.get('ticket_draft') and state['versions'].get('maintenance_store') == self.maintenance_id:
                with MaintenanceStore(self.maintenance_path) as store:
                    store.revoke_draft(principal, run_id)
        if row['busy_until'] <= time.time(): self._delete_photo(run_id)

    def review_ticket(self, run_id, principal: Principal, decision: TicketReview):
        row = self._owned(run_id, principal)
        snapshot = self.graph.get_state(self._config(run_id))
        state = snapshot.values
        if row['cancelled'] or not self.maintenance_path or state.get('versions', {}).get('maintenance_store') != self.maintenance_id:
            raise WorkflowAccessError('Ce brouillon est inaccessible.')
        if not snapshot.next or state.get('execution') != 'waiting_for_approval':
            raise ValueError('Cette demande n’attend pas de décision.')
        decision = TicketReview.model_validate(decision)
        self._assert_reviewed_revision(state, decision)
        return self._invoke(run_id, principal, Command(resume=decision.model_dump()), state['elapsed'],
                            ticket_review=decision)

    def confirm_recurrence(self, run_id, principal: Principal, confirmed: bool):
        return self._confirm_ticket_choice(run_id, principal, confirmed, 'waiting_for_recurrence')

    def confirm_distinct_problem(self, run_id, principal: Principal, confirmed: bool):
        return self._confirm_ticket_choice(run_id, principal, confirmed, 'waiting_for_ticket_comparison')

    def _confirm_ticket_choice(self, run_id, principal, confirmed, expected_state):
        row = self._owned(run_id, principal)
        snapshot = self.graph.get_state(self._config(run_id))
        state = snapshot.values
        if (row['cancelled'] or not self.maintenance_path
                or state.get('versions', {}).get('maintenance_store') != self.maintenance_id):
            raise WorkflowAccessError('Ce dossier est inaccessible.')
        if not snapshot.next or state.get('execution') != expected_state or type(confirmed) is not bool:
            raise ValueError('Une confirmation explicite du dossier affiché est requise.')
        return self._invoke(run_id, principal, Command(resume=confirmed), state['elapsed'],
                            ticket_confirmation=expected_state)

    @staticmethod
    def _assert_reviewed_revision(state, decision):
        draft = TicketDraft.model_validate(state['ticket_draft'])
        if (decision.revision, decision.digest) != (draft.revision, draft.digest()):
            raise ValueError('Cette version du brouillon a changé. Relisez la version affichée.')

    def reconcile_ticket(self, run_id, principal):
        self._owned(run_id, principal)
        state = self.graph.get_state(self._config(run_id)).values
        if (not self.maintenance_path or not state.get('ticket_draft')
                or state['versions'].get('maintenance_store') != self.maintenance_id
                or self.backend.current_scope(state, principal) != state['scope']):
            raise WorkflowAccessError('Le résultat du ticket est inaccessible.')
        with MaintenanceStore(self.maintenance_path) as store:
            receipt = store.reconcile(principal, run_id)
        return receipt.model_dump() if receipt else None

    def view(self, run_id, principal):
        return self._view(run_id, principal, check_scope=True)

    def _view(self, run_id, principal, *, check_scope):
        row = self._owned(run_id, principal)
        state = dict(self.graph.get_state(self._config(run_id)).values)
        if not state: return {'run_id': run_id, 'execution': 'starting', 'trace': []}
        if row['cancelled']: state = self._error(state, 'cancelled')
        if state.get('execution') == 'running' and row['busy_until'] <= time.time():
            state = self._error(state, 'worker_failed')
        running = state.get('execution') == 'running' and row['busy_until'] > time.time()
        snapshot = json.loads(row['stage_progress'])
        state['progress'] = visible_progress(snapshot, running)
        if running:
            state['calls'] = row['calls']
            state['mcp_calls'] = row['mcp_calls']
            if state['progress']['active'] and 'work_started' in snapshot:
                measured = snapshot['previous_work'] + max(0., time.monotonic() - snapshot['work_started'])
                state['elapsed'] = min(measured, state['limits']['seconds'])
        if check_scope and state.get('response', {}).get('status') == 'answered':
            try:
                if self.backend.current_scope(state, principal) != state['bundle']['scope']:
                    state = self._error(state, 'stale_sources')
            except Exception:
                state = self._error(state, 'storage_unavailable')
        if check_scope and (state.get('maintenance_records') or state.get('ticket_draft') or state.get('ticket_triage')):
            try:
                if not self.maintenance_path or state['versions'].get('maintenance_store') != self.maintenance_id:
                    raise MaintenanceError('maintenance_access_denied')
                with MaintenanceStore(self.maintenance_path) as store:
                    if state.get('ticket_draft') or state.get('ticket_triage'):
                        store.authorize_ticket_requester(principal)
                    store.authorize(principal, state['request']['equipment'], write=bool(state.get('ticket_draft')))
            except MaintenanceError as exc:
                state = self._error(state, exc.code)
            except (OSError, sqlite3.Error):
                state = self._error(state, 'maintenance_access_denied')
        state.pop('principal', None)
        state.pop('photo_ref', None)
        state.pop('ticket_review', None)
        if state.get('execution') not in {'finished', 'waiting_for_approval'}:
            state['bundle'], state['result'] = {}, {}
            state['maintenance_draft'] = None
        return state

    def _delete_photo(self, run_id):
        (self.assets / f'{run_id}.png').unlink(missing_ok=True)

    def cleanup_expired(self):
        rows = self.db.execute('SELECT run_id FROM workflow_runs WHERE expires<=? AND busy_until<=?',
                               (time.time(), time.time())).fetchall()
        for row in rows:
            self.saver.delete_thread(row[0])
            self._delete_photo(row[0])
            with self.db: self.db.execute('DELETE FROM workflow_runs WHERE run_id=?', (row[0],))
        return len(rows)

    def erase_subject(self, subject):
        """Cancel a revoked user's runs and remove inactive checkpoints and photos."""
        with self.db:
            self.db.execute('UPDATE workflow_runs SET cancelled=1,expires=0 WHERE subject=?', (subject,))
        rows = self.db.execute('SELECT run_id,busy_until FROM workflow_runs WHERE subject=?',
                               (subject,)).fetchall()
        removed = busy = 0
        for row in rows:
            if row['busy_until'] > time.time():
                busy += 1
                continue
            self.saver.delete_thread(row['run_id'])
            self._delete_photo(row['run_id'])
            with self.db:
                self.db.execute('DELETE FROM workflow_runs WHERE run_id=? AND subject=?',
                                (row['run_id'], subject))
            removed += 1
        return removed, busy
