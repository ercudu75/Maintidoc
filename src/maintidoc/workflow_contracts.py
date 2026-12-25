"""Public contracts for the local, bounded Phase 3 workflow."""
from typing import Literal, TypedDict
from pydantic import BaseModel, ConfigDict, Field
from .contracts import Citation, Claim, StrictRecord


class Principal(BaseModel):
    """Trusted adapter input. Models and clarification replies never choose groups."""
    model_config = ConfigDict(extra='forbid', frozen=True)
    subject: str = Field(min_length=1, max_length=100)
    session_id: str = Field(min_length=16, max_length=100)
    groups: list[str] = Field(min_length=1, max_length=20)


class WorkflowLimits(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)
    seconds: float = Field(default=120, ge=0.1, le=600)
    model_calls: int = Field(default=6, ge=1, le=8)
    mcp_calls: int = Field(default=3, ge=1, le=3)
    transient_retries: int = Field(default=1, ge=0, le=1)
    clarification_rounds: int = Field(default=3, ge=1, le=3)
    ttl_seconds: int = Field(default=86400, ge=1, le=86400)


class ClarificationReply(BaseModel):
    model_config = ConfigDict(extra='forbid')
    equipment: str | None = Field(default=None, min_length=1, max_length=100)
    details: str = Field(default='', max_length=600)
    alarm_code: str | None = Field(default=None, pattern=r'^[Aa][Ll]-[0-9]{2}$')


class FutureToolRequest(BaseModel):
    """A typed boundary only: no callable, command, URL or approval bypass."""
    model_config = ConfigDict(extra='forbid')
    operation: Literal['equipment_history', 'open_tickets', 'ticket_draft', 'human_approval', 'automatic_intervention']
    equipment: str | None = None
    availability: Literal['unavailable_phase_3'] = 'unavailable_phase_3'


class MaintenanceDraft(StrictRecord):
    """A documentary draft for review, with no operation or approval fields."""

    status: Literal['draft_only'] = 'draft_only'
    request_id: str
    equipment: str = Field(min_length=1, max_length=100)
    title: str
    reported_context: str = Field(min_length=3, max_length=2000)
    findings: list[Claim] = Field(min_length=1, max_length=3)
    citations: list[Citation] = Field(min_length=1, max_length=12)
    maintenance_records: Literal['unavailable'] = 'unavailable'


class WorkflowState(TypedDict, total=False):
    run_id: str
    request: dict
    principal: dict
    photo_ref: str | None
    limits: dict
    execution: str
    route: str
    intent: str
    scope: str
    bundle: dict
    result: dict
    verification: dict | None
    response: dict
    error: str | None
    clarification: str | None
    rounds: int
    calls: int
    mcp_calls: int
    retries: int
    elapsed: float
    trace: list[dict]
    versions: dict
    tool_request: dict | None
    maintenance_draft: dict | None
    maintenance_records: dict
    ticket_draft: dict | None
    ticket_review: dict | None
    ticket_outcome: dict | None
    ticket_issue: dict | None
    ticket_triage: dict | None
    recurrence_confirmed: bool
    original_question: str
    evidence_policy: dict
    generation_policy: dict
