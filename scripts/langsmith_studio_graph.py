"""Vue LangSmith de MaintiDoc : un orchestrateur et ses trois agents.

Chaque agent exécute les vraies étapes du workflow de l'application. Le détail
reste dans une base locale ; LangSmith ne voit que la question, le passage de
relais, la réponse et le ticket. Réservé à la démo locale sur le manuel fictif.
"""
import json
import os
import sqlite3
import time
from typing import TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from maintidoc.config import DATA_ROOT
from maintidoc.contracts import QuestionRequest
from maintidoc.maintenance_contracts import TicketDraft, TicketReview
from maintidoc.progress import StageProgress
from maintidoc.workflow import DOCUMENT_NODES, ControlledWorkflow
from maintidoc.workflow_contracts import Principal, WorkflowLimits

LIBRARY = DATA_ROOT / 'phase2-validation'
DIRECTORY = DATA_ROOT / 'langsmith-studio'
PRINCIPAL = Principal(subject='langsmith-studio', session_id='langsmith-studio-local', groups=['san-demo'])
AGENTS = {'documentary_agent': DOCUMENT_NODES, 'verification_agent': {'verify'},
          'maintenance_agent': {'maintenance_draft', 'maintenance_read', 'create_ticket'}}
# Transitions fixes du workflow ; les autres étapes choisissent leur suite.
FIXED_NEXT = {'wait_for_reply': 'validate', 'wait_for_approval': 'review_ticket',
              'wait_for_recurrence': 'resolve_recurrence', 'maintenance_read': 'finish',
              'create_ticket': 'finish', 'future_tool': 'finish', 'finish': None}


class Input(TypedDict, total=False):
    question: str
    equipment: str
    rerank: bool


class AgentState(Input, total=False):
    status: str
    answer: str
    sources: list[str]
    ticket: dict | None
    agents: list[dict]
    next_step: str | None
    snapshot: str


def owner(step):
    return next((agent for agent, steps in AGENTS.items() if step in steps), 'orchestrator')


class AgentWorkflow(ControlledWorkflow):
    """Regrouper les étapes par agent, sans changer leur code ni leurs contrôles."""

    def _build_graph(self):
        self.db.execute('CREATE TABLE IF NOT EXISTS studio_snapshots '
                        '(id TEXT PRIMARY KEY, created REAL NOT NULL, state TEXT NOT NULL)')
        self.db.execute('DELETE FROM studio_snapshots WHERE created<?', (time.time() - 86400,))
        self.db.commit()
        detailed = super()._build_graph()
        self.steps = {name: node.runnable.func for name, node in detailed.builder.nodes.items()}
        builder = StateGraph(AgentState, input_schema=Input)
        builder.add_node('orchestrator', self._orchestrate, destinations=(*AGENTS, END))
        builder.add_edge(START, 'orchestrator')
        for agent in AGENTS:
            builder.add_node(agent, self._agent(agent))
            builder.add_edge(agent, 'orchestrator')
        return builder.compile(name='maintidoc')

    def _load(self, identifier):
        row = self.db.execute('SELECT state FROM studio_snapshots WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise ValueError('Demande expirée : ouvrir un nouveau fil dans Studio.')
        return json.loads(row[0])

    def _save(self, state):
        # Un instantané par passage de relais, pour que Studio puisse revenir en arrière.
        identifier = uuid4().hex
        with self.db:
            self.db.execute('INSERT INTO studio_snapshots VALUES (?,?,?)',
                            (identifier, time.time(), json.dumps(state, ensure_ascii=False)))
        return identifier

    def _new_request(self, view):
        request = QuestionRequest(question=view['question'], rerank=bool(view.get('rerank')),
                                  equipment=(view.get('equipment') or '').strip() or None,
                                  groups=list(PRINCIPAL.groups))
        run_id = str(uuid4())
        self._save_request(run_id, request, PRINCIPAL, PRINCIPAL.session_id)
        return self._initial_state(run_id, request, PRINCIPAL, None)

    def _step(self, name, state):
        self.run_id, self.principal = state['run_id'], PRINCIPAL
        self.calls, self.retries, self.mcp_calls = state['calls'], state['retries'], state['mcp_calls']
        self.effective_limits = WorkflowLimits(**state['limits'])
        self.started, self.base_elapsed = time.monotonic(), state['elapsed']
        self.deadline = self.started + max(0, self.effective_limits.seconds - state['elapsed'])
        self.progress = StageProgress([], self._save_progress)
        state = self.steps[name](state)
        return state, FIXED_NEXT[name] if name in FIXED_NEXT else state['route']

    def _run_steps(self, agent, step, state):
        """Avancer tant que les étapes appartiennent à cet agent, sauf attente humaine."""
        started, done = time.monotonic(), []
        while step and owner(step) == agent and not (done and step.startswith('wait_')):
            done.append(step)
            state, step = self._step(step, state)
        return state, step, {'agent': agent, 'actions': done, 'seconds': round(time.monotonic() - started, 1)}

    def _summary(self, state, step, entry, history):
        if entry['actions']:
            history = [*history, entry]
        response, draft = state.get('response') or {}, state.get('ticket_draft')
        outcome = state.get('ticket_outcome') or {}
        text = response.get('clarification_question') or response.get('answer', '')
        records = [row for page in (state.get('maintenance_records') or {}).values() for row in page['records']]
        if not text and state.get('maintenance_records'):
            text = '\n'.join(f"{row['record_id']} : {row.get('title') or row.get('summary') or ''}" for row in records) or 'Aucun dossier trouvé.'
        return {'status': state['execution'], 'answer': text,
                'sources': list(dict.fromkeys(f"{c['document_id']}, p. {c['page']}" for c in response.get('citations', []))),
                'ticket': {'title': draft['title'], 'status': outcome.get('status'),
                           'receipt': outcome.get('receipt')} if draft else None,
                'agents': history, 'next_step': step, 'snapshot': self._save(state)}

    def _orchestrate(self, view: AgentState) -> Command:
        step, history = view.get('next_step'), view.get('agents') or []
        state = self._load(view['snapshot']) if step else None
        # Une nouvelle question remplace une demande terminée ou laissée en attente.
        if state is None or view['question'].strip() != state['studio_question']:
            state = {**self._new_request(view), 'studio_question': view['question'].strip()}
            step, history = 'validate', []
        state, step, entry = self._run_steps('orchestrator', step, state)
        return Command(update=self._summary(state, step, entry, history), goto=owner(step) if step else END)

    def _agent(self, name):
        def run(view: AgentState):
            state, step, entry = self._run_steps(name, view['next_step'], self._load(view['snapshot']))
            return self._summary(state, step, entry, view.get('agents') or [])
        return run

    def _wait_for_approval(self, state):
        """La personne lit le brouillon exact, puis répond approve ou reject."""
        draft = TicketDraft.model_validate(state['ticket_draft'])
        reply = interrupt({'message': 'Valider ce ticket ? Répondre "approve" ou "reject".',
                           'title': draft.title, 'description': draft.description})
        decision = reply.get('decision') if isinstance(reply, dict) else str(reply).strip().strip('"')
        review = TicketReview(decision=decision, revision=draft.revision, digest=draft.digest(),
                              reason='Refus dans LangSmith Studio' if decision == 'reject' else None)
        return {**state, 'ticket_review': review.model_dump(), 'execution': 'running'}


def build():
    if os.environ.get('MAINTIDOC_IDENTITY_DB'):
        raise RuntimeError('LangSmith Studio est réservé à la démo locale sans comptes.')
    # Base de tickets propre à la démo : aucun ticket de l'application n'est modifié.
    return AgentWorkflow(LIBRARY, DIRECTORY, maintenance_path=DIRECTORY / 'maintenance.sqlite3',
                         limits=WorkflowLimits(seconds=300))


workflow = build()
graph = workflow.graph
