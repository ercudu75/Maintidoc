"""Connect the controlled worker to its fixed local MCP subprocess."""
import asyncio
import os
from pathlib import Path
import sys
import time
from typing import get_args

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

from .config import PROJECT_ROOT
from .maintenance_contracts import MaintenanceTool, RecordPage, TicketClosureResult, TicketResult, TicketTriageResult
from .maintenance_store import MaintenanceError

TOOLS = frozenset(get_args(MaintenanceTool))
WRITE_RESPONSES = {'create_ticket': TicketResult, 'close_ticket': TicketClosureResult}
RESPONSES = {**WRITE_RESPONSES, 'triage_tickets': TicketTriageResult}


def maintenance_session(path: Path, principal, request_id, deadline):
    return Client(StdioServerParameters(
        command=sys.executable, args=['-m', 'maintidoc.maintenance_server'], cwd=PROJECT_ROOT,
        env={'PYTHONPATH': str(PROJECT_ROOT / 'src'),
             'MAINTIDOC_MCP_DATABASE': str(path.resolve()),
             'MAINTIDOC_MCP_PRINCIPAL': principal.model_dump_json(),
             'MAINTIDOC_MCP_REQUEST': request_id,
             'MAINTIDOC_MCP_DEADLINE': str(deadline),
             **({'MAINTIDOC_IDENTITY_DB': os.environ['MAINTIDOC_IDENTITY_DB']}
                if os.environ.get('MAINTIDOC_IDENTITY_DB') else {})},
    ))


def call_maintenance(path, principal, request_id, operation, arguments, deadline):
    """Execute one bounded tool call and validate its structured response."""
    if operation not in TOOLS:
        raise MaintenanceError('mcp_invalid_operation')
    end = min(deadline, time.monotonic() + 8)
    if end <= time.monotonic():
        raise MaintenanceError('mcp_timeout')

    async def exchange():
        async with asyncio.timeout_at(asyncio.get_running_loop().time() + (end - time.monotonic())):
            async with maintenance_session(path, principal, request_id, end) as client:
                return await client.call_tool(operation, arguments)

    try:
        result = asyncio.run(exchange())
    except TimeoutError as exc:
        raise MaintenanceError('mcp_timeout') from exc
    except Exception as exc:
        raise MaintenanceError('mcp_timeout' if time.monotonic() >= end else 'mcp_unavailable') from exc
    if result.is_error or result.result_type != 'complete':
        raise MaintenanceError('mcp_invalid_response')
    schema = RESPONSES.get(operation, RecordPage)
    try:
        value = schema.model_validate(result.structured_content)
    except ValueError as exc:
        raise MaintenanceError('mcp_invalid_response') from exc
    if value.error:
        raise MaintenanceError(value.error)
    if operation in WRITE_RESPONSES and value.receipt is None:
        raise MaintenanceError('mcp_invalid_response')
    if operation == 'close_ticket' and value.receipt.record_id != arguments['record_id']:
        raise MaintenanceError('mcp_invalid_response')
    return value.model_dump()
