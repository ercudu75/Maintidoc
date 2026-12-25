"""End-to-end triage with isolated SQLite and a real MCP subprocess."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from maintidoc.maintenance_contracts import TicketDraft
from maintidoc.maintenance_store import MaintenanceStore
from test_maintenance import EQUIPMENT, actor, decide, manager, mcp
from test_workflow import request


OPEN_TICKET = 'TKT-DEMO-001'
NEW_PROBLEM = 'Prépare un ticket pour le code AL-03 sur le disque B77.'


def counts(path: Path):
    with MaintenanceStore(path) as store:
        tickets = store.db.execute("SELECT count(*) FROM records WHERE kind='ticket'").fetchone()[0]
        drafts = store.db.execute('SELECT count(*) FROM drafts').fetchone()[0]
        return tickets, drafts


def test_open_ticket_is_returned_before_documentary_work(tmp_path):
    path = tmp_path / 'maintenance.sqlite3'
    with manager(tmp_path) as flow:
        result = flow.start(request(question='Prépare un ticket pour AL-02'), actor())
    triage = result.get('ticket_triage') or {}
    assert triage.get('status') == 'duplicate_open'
    assert triage['ticket']['record_id'] == OPEN_TICKET
    assert 'consulter' in result['response']['answer'].lower()
    assert result['calls'] == 0 and result['mcp_calls'] == 1
    assert counts(path) == (1, 0)
    print(f'Doublon ouvert : {triage["ticket"]["record_id"]}, aucun brouillon.')


def test_closed_ticket_waits_for_explicit_recurrence_then_links_new_ticket(tmp_path):
    path = tmp_path / 'maintenance.sqlite3'
    principal, close_request = actor(), str(uuid4())
    reason = 'Contrôle terminé, voyant revenu à la normale.'
    with MaintenanceStore(path) as store:
        approval = store.approve_ticket_closure(principal, close_request, EQUIPMENT, OPEN_TICKET, reason)
    mcp(path, principal, close_request, 'close_ticket', record_id=OPEN_TICKET, approval_ref=approval)
    with manager(tmp_path) as flow:
        demand = request(question='Prépare un ticket pour AL-02')
        pending = flow.start(demand, principal)
        assert pending['execution'] == 'waiting_for_recurrence'
        assert pending['ticket_triage']['ticket']['closure']['reason'] == reason
        assert 'revenu' in pending['response']['clarification_question']
        assert counts(path) == (1, 0)
        finished = flow.confirm_recurrence(pending['run_id'], principal, False)
        assert finished['execution'] == 'finished' and counts(path) == (1, 0)
        pending = flow.start(demand, principal)
    with manager(tmp_path) as flow:
        draft_state = flow.confirm_recurrence(pending['run_id'], principal, True)
        draft = TicketDraft.model_validate(draft_state['ticket_draft'])
        assert draft.related_ticket_id == OPEN_TICKET
        assert draft_state['execution'] == 'waiting_for_approval' and counts(path) == (1, 1)
        opened = flow.review_ticket(pending['run_id'], principal, decide(draft, 'approve'))
    assert opened['ticket_outcome']['receipt']['related_ticket_id'] == OPEN_TICKET
    assert counts(path) == (2, 1)
    print(f'Récidive : motif « {reason} », brouillon lié à {draft.related_ticket_id}.')


def test_precise_new_problem_opens_only_after_human_approval(tmp_path):
    path = tmp_path / 'maintenance.sqlite3'
    principal = actor()
    with manager(tmp_path) as flow:
        pending = flow.start(request(question=NEW_PROBLEM), principal)
        assert pending['execution'] == 'waiting_for_approval'
        assert (pending.get('ticket_triage') or {}).get('status') == 'new'
        assert counts(path) == (1, 1)
        draft = TicketDraft.model_validate(pending['ticket_draft'])
        approved = flow.review_ticket(pending['run_id'], principal, decide(draft, 'approve'))
    assert approved['ticket_outcome']['receipt']['status'] == 'open'
    assert counts(path) == (2, 1)
    print('Problème inédit : brouillon, puis ouverture après approbation humaine.')


def test_incomplete_report_asks_for_alarm_without_writing_a_draft(tmp_path):
    path = tmp_path / 'maintenance.sqlite3'
    with manager(tmp_path) as flow:
        result = flow.start(request(question='Prépare un ticket pour ce problème.'), actor())
    assert result['execution'] == 'waiting_for_clarification'
    assert 'code' in result['response']['clarification_question'].lower()
    assert result['calls'] == result['mcp_calls'] == 0
    assert counts(path) == (1, 0)
    print('Informations manquantes : clarification, aucun brouillon.')


def test_precise_symptom_without_an_alarm_is_recorded_as_reported(tmp_path):
    with manager(tmp_path) as flow:
        result = flow.start(request(question='Je signale un problème. Symptôme : ventilateur bruyant.'), actor())
    assert result['execution'] == 'waiting_for_approval'
    assert result['calls'] == 0
    draft = TicketDraft.model_validate(result['ticket_draft'])
    assert draft.issue.kind == 'symptom'
    assert 'ventilateur bruyant' in draft.description
    assert not draft.citations


def test_rejection_persists_human_reason_and_creates_no_ticket(tmp_path):
    path = tmp_path / 'maintenance.sqlite3'
    principal = actor()
    reason = 'Le technicien a confirmé que le signalement est sans suite.'
    with manager(tmp_path) as flow:
        pending = flow.start(request(question=NEW_PROBLEM), principal)
        draft = TicketDraft.model_validate(pending['ticket_draft'])
        rejected = flow.review_ticket(pending['run_id'], principal, decide(draft, 'reject', reason=reason))
    assert rejected['execution'] == 'finished'
    assert rejected['ticket_outcome']['status'] == 'rejected'
    with MaintenanceStore(path) as store:
        row = store.db.execute('SELECT status, rejection_reason FROM drafts WHERE draft_id=?',
                               (draft.draft_id,)).fetchone()
        assert tuple(row) == ('rejected', reason)
    assert counts(path) == (1, 1)
    print(f'Refus : motif conservé « {reason} », aucun nouveau ticket.')


def test_simultaneous_approvals_for_same_problem_open_only_one_ticket(tmp_path):
    path = tmp_path / 'maintenance.sqlite3'
    principals = [actor(), actor()]
    with manager(tmp_path) as flow:
        pending = [flow.start(request(question=NEW_PROBLEM), p) for p in principals]

    def approve(pair):
        state, principal = pair
        with manager(tmp_path) as flow:
            draft = TicketDraft.model_validate(state['ticket_draft'])
            return flow.review_ticket(state['run_id'], principal, decide(draft, 'approve'))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(approve, zip(pending, principals, strict=True)))
    assert sorted(row['ticket_outcome']['status'] for row in results) == ['created', 'duplicate_open']
    assert counts(path) == (2, 2)
