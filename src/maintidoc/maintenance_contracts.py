"""Shared records for the local maintenance service and the explicit review UI."""
from hashlib import sha256
import json
import re
from typing import Literal
from pydantic import Field, model_validator

from .contracts import Citation, StrictRecord
from .lexical import normalize, tokens
from .photo_alarm import ALARM_CODE


MaintenanceTool = Literal['get_equipment_history', 'get_open_tickets', 'get_closed_tickets', 'triage_tickets',
                          'create_ticket', 'close_ticket']
MAX_RECORDS = 8
COMPONENT = re.compile(r'\b(?:b\d{2}|hba[ -]?\d+|vol-[a-z0-9]+(?:-[a-z0-9]+)*)\b')
SYMPTOM = re.compile(r'\bsymptome\s*:\s*([^\n.!?]+)')


class TicketIssue(StrictRecord):
    kind: Literal['alarm', 'symptom']
    value: str = Field(min_length=3, max_length=160)
    component: str | None = Field(default=None, max_length=64)

    def overlaps(self, other):
        return (self.kind, self.value) == (other.kind, other.value) and (
            self.component == other.component or not self.component or not other.component
        )

    @staticmethod
    def has_markers(report):
        text = normalize(report)
        return bool(ALARM_CODE.search(text) or COMPONENT.search(text) or SYMPTOM.search(text))

    @classmethod
    def from_report(cls, report: str, *, observed_alarm: str | None = None):
        text = normalize(report)
        codes = set(ALARM_CODE.findall(text))
        components = {re.sub(r'[- ]', '', value) if value.startswith('hba') else value
                      for value in COMPONENT.findall(text)}
        if len(codes) > 1 or len(components) > 1:
            return None
        component = next(iter(components), None)
        code = observed_alarm or next(iter(codes), None)
        if code and ALARM_CODE.fullmatch(code):
            return cls(kind='alarm', value=code, component=component)
        symptom = SYMPTOM.search(text)
        if symptom:
            value = ' '.join(tokens(symptom[1]))
            if 8 <= len(value) <= 160 and len(value.split()) >= 2:
                return cls(kind='symptom', value=value, component=component)
        return None


class RecordReference(StrictRecord):
    record_id: str
    equipment_id: str
    timestamp: str
    kind: Literal['incident', 'ticket']
    source: Literal['maintenance-demo'] = 'maintenance-demo'


class TicketClosureDetails(StrictRecord):
    closed_at: str
    closed_by: str
    reason: str = Field(min_length=1, max_length=500)


class MaintenanceRecord(RecordReference):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(max_length=5000)
    status: Literal['historical', 'open', 'closed']
    closure: TicketClosureDetails | None = None
    related_ticket_id: str | None = None


class RecordPage(StrictRecord):
    records: list[MaintenanceRecord] = Field(default_factory=list, max_length=MAX_RECORDS)
    next_offset: int | None = None
    error: str | None = None


class TicketTriageResult(StrictRecord):
    ticket: MaintenanceRecord | None = None
    possible_ticket: MaintenanceRecord | None = None
    error: str | None = None


class TicketDraft(StrictRecord):
    draft_id: str
    request_id: str
    revision: int = Field(ge=1)
    equipment_id: str
    created_by: str
    title: str = Field(min_length=3, max_length=160)
    description: str = Field(min_length=3, max_length=5000)
    citations: list[Citation] = Field(max_length=12)
    records: list[RecordReference] = Field(max_length=2 * MAX_RECORDS)
    uncertainties: list[str] = Field(max_length=8)
    issue: TicketIssue | None = None
    related_ticket_id: str | None = Field(default=None, min_length=1, max_length=64)
    distinct_from_ticket_id: str | None = Field(default=None, min_length=1, max_length=64)

    @model_validator(mode='after')
    def related_ticket_requires_issue(self):
        if self.related_ticket_id and not self.issue:
            raise ValueError('Une récidive doit identifier le problème.')
        return self

    def canonical(self) -> str:
        # Keep the digest of drafts saved before triage when the new fields are absent.
        return json.dumps(self.model_dump(mode='json', exclude_none=True), sort_keys=True,
                          ensure_ascii=False, separators=(',', ':'))

    def digest(self) -> str:
        return sha256(self.canonical().encode()).hexdigest()


class TicketReview(StrictRecord):
    decision: Literal['approve', 'edit', 'reject']
    revision: int = Field(ge=1)
    digest: str = Field(pattern=r'^[0-9a-f]{64}$')
    title: str | None = Field(default=None, min_length=3, max_length=160)
    description: str | None = Field(default=None, min_length=3, max_length=5000)
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode='after')
    def edit_fields(self):
        if self.decision == 'edit':
            if not self.title or not self.description or not self.title.strip() or not self.description.strip():
                raise ValueError('Le titre et la description sont requis pour modifier le brouillon.')
        elif self.title is not None or self.description is not None:
            raise ValueError('Validez la version affichée, ou utilisez Modifier.')
        if self.decision == 'reject':
            if not self.reason or not self.reason.strip():
                raise ValueError('Indiquez le motif du refus.')
            self.reason = self.reason.strip()
        elif self.reason is not None:
            raise ValueError('Le motif est réservé au refus du brouillon.')
        return self


class TicketReceipt(RecordReference):
    kind: Literal['ticket'] = 'ticket'
    status: Literal['open'] = 'open'
    related_ticket_id: str | None = None


class TicketResult(StrictRecord):
    receipt: TicketReceipt | None = None
    error: str | None = None


class TicketClosureReceipt(RecordReference):
    kind: Literal['ticket'] = 'ticket'
    status: Literal['closed'] = 'closed'
    closed_at: str
    closed_by: str
    reason: str = Field(min_length=1, max_length=500)


class TicketClosureResult(StrictRecord):
    receipt: TicketClosureReceipt | None = None
    error: str | None = None
