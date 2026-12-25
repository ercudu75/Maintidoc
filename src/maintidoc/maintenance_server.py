"""Maintenance operations exposed over the official MCP stdio SDK."""
import os
from pathlib import Path
import sqlite3
from typing import Annotated
from uuid import UUID

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from .maintenance_contracts import (
    MAX_RECORDS, RecordPage, TicketClosureResult, TicketDraft, TicketIssue, TicketResult, TicketTriageResult,
)
from .maintenance_store import MaintenanceError, MaintenanceStore
from .workflow_contracts import Principal

EquipmentId = Annotated[str, Field(min_length=1, max_length=64)]
ReadLimit = Annotated[int, Field(ge=1, le=MAX_RECORDS)]
ReadOffset = Annotated[int, Field(ge=0, le=1000)]


def make_server(path: Path, principal: Principal, request_id: str, deadline: float):
    """Bind a local principal at process launch. No MCP parameter can change it."""
    server = MCPServer('MaintiDoc Maintenance Demo', version='1.0', log_level='WARNING')

    def read(equipment_id, kind, limit, offset, *, closed=False):
        try:
            with MaintenanceStore(path) as store:
                try:
                    return store.list_records(principal, equipment_id, kind, limit, offset, request_id, closed=closed)
                except MaintenanceError as exc:
                    event = 'history_read' if kind == 'incident' else ('closed_tickets_read' if closed else 'tickets_read')
                    store.audit_tool_failure(principal, event, request_id, exc.code)
                    return RecordPage(error=exc.code)
        except sqlite3.Error:
            return RecordPage(error='maintenance_storage_unavailable')

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def triage_tickets(equipment_id: EquipmentId, issue: TicketIssue) -> TicketTriageResult:
        """Find the existing authorized ticket for an exact maintenance issue."""
        try:
            with MaintenanceStore(path) as store:
                try:
                    return store.triage_tickets(principal, equipment_id, issue, request_id)
                except MaintenanceError as exc:
                    store.audit_tool_failure(principal, 'tickets_triaged', request_id, exc.code)
                    return TicketTriageResult(error=exc.code)
        except sqlite3.Error:
            return TicketTriageResult(error='maintenance_storage_unavailable')

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def get_equipment_history(equipment_id: EquipmentId, limit: ReadLimit = MAX_RECORDS,
                              offset: ReadOffset = 0) -> RecordPage:
        """Return authorized fictional maintenance incidents for a single equipment ID."""
        return read(equipment_id, 'incident', limit, offset)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def get_open_tickets(equipment_id: EquipmentId, limit: ReadLimit = MAX_RECORDS,
                         offset: ReadOffset = 0) -> RecordPage:
        """Return authorized open tickets for a single equipment ID."""
        return read(equipment_id, 'ticket', limit, offset)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def get_closed_tickets(equipment_id: EquipmentId, limit: ReadLimit = MAX_RECORDS,
                           offset: ReadOffset = 0) -> RecordPage:
        """Return authorized closed tickets and their recorded closure details."""
        return read(equipment_id, 'ticket', limit, offset, closed=True)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def create_ticket(draft: TicketDraft, approval_ref: UUID, idempotency_key: UUID) -> TicketResult:
        """Create a fictional ticket for the exact draft approved in the trusted UI."""
        try:
            with MaintenanceStore(path) as store:
                try:
                    if draft.request_id != request_id:
                        raise MaintenanceError('draft_changed')
                    receipt = store.create_ticket(principal, draft, str(approval_ref), str(idempotency_key),
                                                  deadline=deadline)
                except MaintenanceError as exc:
                    store.audit_tool_failure(principal, 'ticket_write', request_id, exc.code)
                    return TicketResult(error=exc.code)
            return TicketResult(receipt=receipt)
        except sqlite3.Error:
            return TicketResult(error='maintenance_storage_unavailable')

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def close_ticket(record_id: Annotated[str, Field(min_length=1, max_length=64)],
                     approval_ref: UUID) -> TicketClosureResult:
        """Close a fictional ticket after explicit confirmation in the trusted UI."""
        try:
            with MaintenanceStore(path) as store:
                receipt = store.close_ticket(principal, request_id, record_id, str(approval_ref), deadline=deadline)
            return TicketClosureResult(receipt=receipt)
        except MaintenanceError as exc:
            return TicketClosureResult(error=exc.code)
        except sqlite3.Error:
            return TicketClosureResult(error='maintenance_storage_unavailable')

    return server


def main():
    path = Path(os.environ['MAINTIDOC_MCP_DATABASE'])
    principal = Principal.model_validate_json(os.environ['MAINTIDOC_MCP_PRINCIPAL'])
    deadline = float(os.environ['MAINTIDOC_MCP_DEADLINE'])
    make_server(path, principal, os.environ['MAINTIDOC_MCP_REQUEST'], deadline).run(transport='stdio')


if __name__ == '__main__':
    main()
