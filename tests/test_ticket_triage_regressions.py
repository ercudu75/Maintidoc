"""Regression cases discovered in the MCP audit, using isolated SQLite and real MCP."""

import pytest

from maintidoc.maintenance_contracts import TicketDraft
from maintidoc.maintenance_store import MaintenanceStore
from maintidoc.workflow import WorkflowAccessError
from maintidoc.workflow_contracts import ClarificationReply
from test_maintenance import actor, decide, manager
from test_ticket_triage import NEW_PROBLEM, OPEN_TICKET, counts
from test_workflow import request


def test_correcting_an_alarm_retriages_without_repeating_clarification(tmp_path):
    principal = actor()
    with manager(tmp_path) as flow:
        pending = flow.start(request(question='Prépare un ticket pour AL-99'), principal)
        assert pending['execution'] == 'waiting_for_clarification'
        corrected = flow.resume(pending['run_id'], principal, ClarificationReply(
            details='Le code affiché est AL-02.',
        ))
    assert corrected['ticket_triage']['status'] == 'duplicate_open'
    assert corrected['ticket_triage']['ticket']['record_id'] == OPEN_TICKET
    assert counts(tmp_path / 'maintenance.sqlite3') == (1, 0)


def test_corrected_new_alarm_keeps_budget_for_approval(tmp_path):
    principal = actor()
    with manager(tmp_path) as flow:
        waiting = flow.start(request(question='Prépare un ticket pour AL-99'), principal)
        ready = flow.resume(waiting['run_id'], principal, ClarificationReply(alarm_code='AL-01'))
        assert ready['execution'] == 'waiting_for_approval' and ready['mcp_calls'] == 2
        draft = TicketDraft.model_validate(ready['ticket_draft'])
        assert draft.issue.value == 'al-01'
        done = flow.review_ticket(ready['run_id'], principal, decide(draft, 'approve'))
    assert done['ticket_outcome']['status'] == 'created' and done['mcp_calls'] == 3


@pytest.mark.parametrize('description', ['Le code affiché est AL-02.', 'Les codes AL-02 et AL-03 sont mentionnés.'])
def test_report_edit_cannot_approve_a_different_or_ambiguous_alarm(tmp_path, description):
    principal = actor()
    path = tmp_path / 'maintenance.sqlite3'
    with manager(tmp_path) as flow:
        pending = flow.start(request(question=NEW_PROBLEM), principal)
        draft = TicketDraft.model_validate(pending['ticket_draft'])
        edited = flow.review_ticket(pending['run_id'], principal, decide(
            draft, 'edit', title='Signalement de maintenance', description=description,
        ))
        assert edited['execution'] != 'waiting_for_approval'
        with pytest.raises(ValueError):
            flow.review_ticket(pending['run_id'], principal, decide(draft, 'approve'))
    if description == 'Le code affiché est AL-02.':
        assert edited['ticket_triage']['ticket']['record_id'] == OPEN_TICKET
    with MaintenanceStore(path) as store:
        assert store.db.execute('SELECT status FROM drafts WHERE draft_id=?', (draft.draft_id,)).fetchone()[0] == 'rejected'
    assert counts(path) == (1, 1)


def test_possible_duplicate_requires_owned_comparison_then_approval(tmp_path):
    principal = actor()
    path = tmp_path / 'maintenance.sqlite3'
    demand = 'Prépare un ticket pour AL-02 sur le disque B03.'
    with manager(tmp_path) as flow:
        pending = flow.start(request(question=demand), principal)
        assert pending['execution'] == 'waiting_for_ticket_comparison'
        assert pending['ticket_triage']['ticket']['record_id'] == OPEN_TICKET
        assert counts(path) == (1, 0)
        with pytest.raises(WorkflowAccessError):
            flow.confirm_distinct_problem(pending['run_id'], actor(), True)
        assert flow.confirm_distinct_problem(pending['run_id'], principal, False)['execution'] == 'finished'
        pending = flow.start(request(question=demand), principal)
    with manager(tmp_path) as flow:
        ready = flow.confirm_distinct_problem(pending['run_id'], principal, True)
        assert ready['execution'] == 'waiting_for_approval' and counts(path) == (1, 1)
        draft = TicketDraft.model_validate(ready['ticket_draft'])
        assert draft.distinct_from_ticket_id == OPEN_TICKET
        done = flow.review_ticket(ready['run_id'], principal, decide(draft, 'approve'))
    assert done['ticket_outcome']['receipt']['status'] == 'open'
    assert counts(path) == (2, 1)
