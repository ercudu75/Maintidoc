# Phase 4 — MCP tools and human-approved maintenance tickets

Status: implemented and locally validated on 21 November 2026. See the [operating guide](../docs/phase-04-mcp.md), [executed notebook](../notebooks/05-mcp-et-validation-humaine.ipynb), and [validation report](../docs/reports/phase-04-validation.md).

Project references: [overview](../docs/project-overview.md), [seven-phase roadmap](../docs/roadmap-7-phases.md), and original project brief. The brief is source material; follow the current user assignment and record any agreed changes to its proposed scope.

## Purpose in plain language

Let MaintiDoc consult a maintenance system and prepare a useful ticket. MCP (Model Context Protocol) provides a structured interface to those external tools. A technician must see and approve the exact ticket before it is created. The first implementation uses fictional equipment and a local demonstration service.

Example: the assistant finds an alarm explanation, retrieves the equipment's prior incidents, checks existing open tickets, and prepares a draft containing the evidence. It waits for the user's approval, then creates one ticket and displays the resulting ticket ID.

## Instructions for the assigned AI agent

Inspect Phase 3's graph, checkpointing, and request identity before implementation. Build a real MCP client/server integration using a supported SDK and documented transport, verifying current official APIs. Keep the demonstration service clearly labeled and use synthetic fixtures. Do not connect a real maintenance account or create real-world tickets as part of this phase.

Implement the server-side approval and idempotency checks now; a prompt instruction or disabled button is insufficient. Phase 5 will replace the local demonstration identity with complete authentication and extend authorization across the product. Use uv and the shared metadata/response contracts, document tests and limitations, and stop before Phase 5.

## Prerequisites

- A workflow that can pause, checkpoint, resume, and enforce call budgets.
- Stable equipment identifiers and explicit trusted local identity passed by application code.
- A documented authorization rule for the demonstration user and test equipment. Do not accept a role or approval authority asserted by the language model.
- A persistent store for fictitious history, ticket drafts, approvals, tickets, and idempotency records.

## Tool contracts

| Tool | Purpose and required behavior |
|---|---|
| `get_equipment_history` | Accept a validated equipment ID and bounded query/pagination. Return authorized incidents with stable IDs, timestamps, and source type. Distinguish empty history from tool failure. |
| `get_open_tickets` | Return authorized open tickets for the equipment. Support identifying an existing related issue without assuming every similarity is a duplicate. |
| `create_ticket` | Accept the canonical draft fields, an approval reference/token, and idempotency key. Verify identity, equipment permission, exact approved payload, expiration, and prior operation result before committing. Return a stable ticket ID and status. |

Every tool validates input and authorization server-side, limits result size, and returns typed errors. History/ticket evidence is not a PDF citation: preserve its own record ID, timestamp, service source, and access context. Do not invent page numbers for external records.

## Implementation tasks

1. **Create the demo maintenance service.** Seed fictional equipment, history, and open tickets in durable storage. Label synthetic incidents distinctly. Test restart behavior. Keep test fixtures isolated from the interactive demonstration database.
2. **Expose only the three approved operations through MCP.** Document discovery, transport, connection lifecycle, timeouts, and authentication context. The client must call the actual server boundary in integration tests, not substitute a direct Python call while claiming MCP coverage. Treat incident and ticket descriptions returned by MCP as untrusted data. They cannot authorize actions, supply approval, or choose additional tools or destinations.
3. **Connect history and open-ticket nodes.** Use them when the user's request needs maintenance history or a proposed ticket needs a duplicate check. Require a confirmed equipment ID. Enforce the shared per-request limits of three MCP calls, six model calls, and 60 seconds of automatic processing in the standard profile. Pagination and retries count toward their respective call limits. Reserve one of the three MCP calls for creation when the workflow prepares a ticket for approval. If the remaining budget prevents a call, report the limitation and keep the current outcome explicit.
4. **Define a canonical ticket draft.** Store draft ID and revision, equipment ID, title, description, evidence references, uncertainties, creating user, and payload digest. Prefer one shared ticket schema across UI, workflow, and MCP. Treat severity or urgency as a proposal unless the user or a defined policy supplies it.
5. **Implement visible approval.** Show the full draft and clear Approve, Edit, and Reject actions. A message from a model, document, or tool must never count as approval. Approval originates from an explicit trusted user interaction and is bound to user, equipment, draft revision, and canonical content. Any edit or expiration invalidates it.
6. **Make ticket creation safe to retry.** Persist approval consumption, idempotency key, and resulting ticket atomically where possible. Repeating the same authorized operation must return its prior result, not create a second ticket. Reusing a key with different content must fail. Handle concurrent clicks and a lost response after the server commits. Never retry an uncertain write with a new key automatically.
7. **Resume the workflow after approval.** Recheck identity, permission, expiry, and draft content. Refresh time-sensitive data as appropriate. If a refresh changes the draft or scope, require new approval. Preserve the original request's operation history and counters through suspension; human waiting time is excluded from processing deadlines, not a reset of all limits.
8. **Show a reliable outcome.** Display the actual returned ticket ID on success. Clearly distinguish saved draft, rejected proposal, expired approval, permission denial, confirmed failure, and unknown outcome requiring reconciliation. Keep rejection and tool failures from being rendered as success.
9. **Demonstrate the combined workflow.** Run a single request that includes a photo, answers with a verified PDF page and figure, consults maintenance history and open tickets through MCP, prepares a draft, waits for explicit approval, and returns the created ticket ID. Keep PDF citations, MCP record references, and unconfirmed photo observations distinguishable throughout the run.

## Expected state transitions

`draft → awaiting_approval → approved → creating → created`

Also support `rejected`, `expired`, and recoverable/error outcomes. Edits create a new draft revision and return to review. Only the trusted application/server may advance approval states. The model may propose content; it cannot mint approval credentials or claim creation succeeded without a tool result.

## Deliverables

- Persistent fictional maintenance service, MCP server/client, and three typed tools.
- Workflow nodes and UI for history, draft review, approval, and ticket outcome.
- Transactional or equivalently reliable approval/idempotency implementation and audit events.
- `docs/phase-04-mcp.md` with transport, contracts, local startup, seed/reset process, approval lifecycle, and retry/recovery behavior.
- A dedicated Phase 4 Jupyter notebook in `notebooks/` with a reproducible local setup, the combined workflow, and examples of rejection, denied access, and duplicate protection. Use isolated fictional data for notebook runs.

## Acceptance checks

- [x] A real MCP round trip returns the right equipment history and open tickets, with bounded output and stable source IDs.
- [x] Drafting or rejecting a ticket creates zero tickets.
- [x] One explicit approval produces exactly one persisted ticket whose content matches the approved draft.
- [x] Duplicate clicks, simultaneous requests, restart/resume, and retry after a lost response do not create duplicates.
- [x] Changed payload, another user's approval, expired approval, missing permission, and fabricated model approval are rejected server-side.
- [x] Unknown equipment and service timeouts produce honest, actionable responses.
- [x] Audit events correlate request, user, draft revision, approval event, and resulting ticket without storing approval secrets in logs.
- [x] The photo-to-ticket demonstration runs as one request and preserves the verified page and figure citations, maintenance record references, explicit approval, and returned ticket ID.
- [x] Separate MCP and model counters and the standard 60-second processing limit apply across pause and resume. Pagination and retries count, human waiting time is excluded, and read operations leave a call available for approved creation.
- [x] An incident or ticket description that instructs MaintiDoc to approve or create a ticket has no effect on approval, tool selection, or authorization. No unauthorized call or write occurs.
- [x] The Phase 4 notebook reproduces the demonstrated workflow and the documented refusal cases with synthetic data.

## Scope boundary and handoff

No equipment control, real ticket system, or public deployment. Real-user operation is gated on [Phase 5](05-security-and-governance.md). Hand it the server authorization hooks, full approval lifecycle, all persisted state schemas, and evidence of tested failure cases. A future external backend must preserve the same write guarantees; do not assume it supports them automatically.
