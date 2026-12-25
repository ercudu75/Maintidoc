# Phase 3 — Controlled agent orchestration

Status: implemented locally on 19 November 2026, with a measured 60-second performance limitation. Depends on [Phase 2](02-retrieval-and-evidence.md). See the [implementation guide](../docs/phase-03-workflow.md), [dedicated notebook](../notebooks/03-orchestration-controlee.ipynb) and [combined report](../docs/reports/maintidoc-phases-01-02-03-approche-et-outils.pdf). The assignment below is retained as the implementation brief; it does not imply later-phase capabilities are delivered.

Project references: [overview](../docs/project-overview.md), [seven-phase roadmap](../docs/roadmap-7-phases.md), and original project brief. The brief is source material; follow the current user assignment and record any agreed changes to its proposed scope.

## Purpose in plain language

Give the assistant an explicit process for deciding what to do next. It should know when to search, when to ask a question, when it has enough evidence to answer, and when to stop. Here “agent” means a controlled workflow that can choose among approved operations; it does not mean autonomous equipment maintenance or multiple AI agents.

Example: a blurry panel photo leads to a clarification request. After the user supplies the model and alarm code, the workflow resumes with the correct equipment context and searches again.

## Instructions for the assigned AI agent

Read the implemented Phase 1 and Phase 2 interfaces and tests. Reuse their retrieval and generation services. Introduce LangGraph for explicit state and transitions; use LangChain adapters where useful without replacing working LlamaIndex retrieval merely for framework consistency. Manage dependencies with uv and verify API usage in current official documentation. Implement this phase only, document the workflow and evidence of each tested branch, then stop.

Preserve the 16 GB local operating constraints. No workflow may execute shell commands or equipment actions based on generated text.

## Prerequisites

- A working, independently callable Phase 2 request-to-answer service, including typed failures and citation validation.
- Versioned prompts and request/evidence IDs.
- Measured inference limits and explicit trusted local user context. Full authentication is delivered in Phase 5, so this interim system remains a local demonstration.

## Workflow to implement

Use named nodes and inspectable transitions rather than one unrestricted prompt:

1. Validate the request and trusted access context.
2. Identify intent, equipment context, and usable visual observations.
3. If essential context is missing, persist the pending request and ask a specific clarification question.
4. Retrieve permitted source evidence using Phase 2 services.
5. Assess evidence sufficiency and contradictions. Route to clarification or insufficient evidence when appropriate.
6. Generate an answer from the retained evidence.
7. Validate response structure, citation identity, and available claim-support checks.
8. Return the validated answer, a clarification, an evidence limitation, or a typed failure.

Reserve explicit extension points for history lookup, ticket drafting, and human approval, but do not implement MCP calls or ticket creation here. Requests for those capabilities should report their current unavailability accurately.

## State and response contracts

| State field | Purpose |
|---|---|
| Request and conversation IDs | Associate steps, retries, and user replies with the right request |
| Trusted principal context | Identify the permitted user/groups; never derive authority from model output |
| Question and image references | Preserve original input and bounded temporary assets |
| Equipment context | Record confirmed identity separately from model guesses |
| Evidence bundle and versions | Bind generated claims to the retrieved corpus/index snapshot |
| Clarification state | Store what information is needed and where the workflow should resume |
| Counters/deadline | Enforce model-call, retry, and processing-time budgets |
| Response and errors | Preserve the validated output or typed failure |
| Trace metadata | Record node transitions, durations, and version IDs without raw sensitive content by default |

Keep workflow execution state separate from the user-facing answer status. For example, `waiting_for_clarification` is an execution state, while `needs_clarification` describes the response. A user reply must be attached to the right request and authorized session, not the most recently active global conversation.

## Implementation tasks

1. **Define the graph and typed state.** Draw its transitions in documentation and encode allowed terminal states. Make the routing policy testable with deterministic fixtures. Treat model intent labels as suggestions subject to code-level validation.
2. **Implement clarification and resume.** Save checkpoints in a durable store appropriate to the local app. Preserve state through process restarts, revalidate access and source freshness when resuming, and expire temporary images/checkpoints according to a documented policy. A user clarification is new context, not permission to bypass access rules.
3. **Enforce budgets.** Use the project brief's initial limits of six model calls and 60 seconds of automatic work per request, excluding human waiting. Expose configuration and measure feasibility on this Mac. Enforce one request-level deadline across nodes, count retries, bound image/context sizes, and cancel work that exceeds limits. Do not merely document a budget or silently extend it after a slow call.
4. **Handle failures explicitly.** Distinguish invalid input, inaccessible source, no evidence, model unavailable, malformed output, citation failure, deadline exceeded, and cancellation. Retry only transient failures with bounded attempts. Do not turn a database/model failure into a factual answer.
5. **Version prompts and schemas.** Keep answer, visual interpretation, and evidence-check prompts in files. Validate model output before using it to select a transition. Record the effective prompt/model/index/reranker versions for each run.
6. **Integrate the UI.** Show useful progress, clarification questions, and final evidence. Prevent duplicate submissions and stale responses. Provide cancel/reset behavior that clears or terminates the correct request without affecting another session.
7. **Prepare tool boundaries.** Define typed requests for future history and ticket operations, plus explicit approval states to be completed in Phase 4. No generic arbitrary-function execution surface should be exposed to the model.

## Deliverables

- LangGraph workflow, typed state, durable checkpointing, bounded retry/deadline behavior, and UI integration.
- Versioned prompt files and workflow-focused tests using deterministic model/retrieval doubles where appropriate.
- At least one real end-to-end run using the Phase 2 model, in addition to fixture-driven branch tests.
- `docs/phase-03-workflow.md` with graph, state schema, failure behavior, limits, resume procedure, and example traces.

## Acceptance checks

- [x] Demonstrate a direct answer, missing-equipment clarification, insufficient evidence, contradiction, invalid model output, and unavailable model.
- [x] A clarification can resume after restart without losing its original request or using another user's state.
- [x] Repeated validation failures cannot create an infinite loop; deadlines and call budgets end the request predictably.
- [x] Cancellation and a changed question cannot expose a stale answer as the new result.
- [x] All returned factual answers still use Phase 2 evidence/citation checks.
- [x] Workflow traces identify transitions and versions without logging raw photos, secrets, or full prompts by default.
- [x] Tool-request placeholders cannot perform external writes or equipment operations.

## Scope boundary and handoff

This phase adds orchestration, not independent agent teams, MCP servers, ticket creation, or full authentication. Hand [Phase 4](04-mcp-and-human-approved-tickets.md) a checkpointable workflow with typed extension points and defined interruption/resume behavior. Report what was actually executed and any unmet acceptance checks.
