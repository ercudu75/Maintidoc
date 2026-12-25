# MaintiDoc SAN — seven-phase roadmap

## Starting point

The existing prototype demonstrates PDF extraction, text and image retrieval, page-level RRF fusion, local answer generation, and structural citation checking against one fictional manual. The seven phases below are **planned work** based on the two photographed roadmap slides and the project brief. They should be completed in order, with the completion checks used as gates. No duration or technology choice is assumed to be final yet.

## Phase 1 — Make document storage durable

Implemented and locally verified. See the [Phase 1 report](reports/phase-01-implementation-report.pdf). The sections below retain the original phase goals.

**Goal:** turn the one-manual demonstration into a repeatable, traceable document ingestion system.

**Work:** define the authorized corpus and document lifecycle; preserve document ID, version, page, element/figure ID, equipment type, and access groups; separate text and visual records; choose and configure one persistent vector store (Qdrant or pgvector); support reindexing and document updates without losing provenance.

**Deliverable:** an ingestion and indexing design, corpus inventory, metadata contract, and persistent text/image indexes.

**Done when:** a document can be added, updated, searched, and traced to the correct version and original page; a removed or superseded document no longer appears as current evidence.

## Phase 2 — Improve retrieval and evidence quality

Implemented with local checks. Reranking is optional/off by default following a measured regression; independent human review remains pending. See the [Phase 2 guide](phase-02-retrieval.md).

**Goal:** retrieve the right passages, tables, and figures before asking a model to answer.

**Work:** combine keyword and semantic text search with image search; handle table structure and OCR for scanned pages; add a multilingual reranker; select a bounded evidence set; evaluate whether citations point to sources that actually support the answer, not just IDs that exist.

**Deliverable:** a retrieval pipeline and a small, annotated benchmark of representative SAN questions.

**Done when:** test questions consistently retrieve the expected page or figure, and an answer can be checked against the exact evidence shown to the user. Record failures and ambiguous cases rather than hiding them.

## Phase 3 — Add controlled agent orchestration

Implemented locally on 19 November 2026 with a dedicated [notebook](../notebooks/03-orchestration-controlee.ipynb) and [guide](phase-03-workflow.md). Deadlines, clarification/resume and typed failures are enforced. A full real answer took about 121 seconds in an explicit laboratory profile; the normal 60-second run timed out safely. The original goals below are retained for traceability.

**Goal:** make the assistant's decision path explicit and predictable.

**Work:** define workflow state and transitions for request analysis, search, evidence assessment, answer, and clarification; use LangChain/LangGraph where they simplify that flow; bound retries, model calls, context size, and time; specify behavior when sources conflict or tools fail.

**Deliverable:** a documented workflow with normal, clarification, insufficient-evidence, and failure paths.

**Done when:** each path can be demonstrated, its decisions are traceable, and the assistant stops or asks for clarification instead of inventing an answer when evidence is inadequate.

## Phase 4 — Connect maintenance tools through MCP

The local demo uses the official Python MCP SDK, stdio, and SQLite. See the [operating guide](phase-04-mcp.md), [Phase 4 notebook](../notebooks/05-mcp-et-validation-humaine.ipynb), and [validation report](reports/phase-04-validation.md).

**Goal:** add equipment context and a human-approved ticket workflow.

**Work:** define MCP operations for equipment history, open tickets, and ticket creation; create a ticket draft from cited evidence; show the exact draft for approval; bind approval to that content and user; prevent duplicate creation with an idempotency key; record the action outcome.

**Deliverable:** a demonstration MCP service and end-to-end history → draft → approval → ticket flow.

**Done when:** read operations and the full approval flow work in a test environment, while a rejected, changed, missing, or repeated approval cannot create an unintended ticket. Real-user ticket creation remains gated on Phase 5 security checks.

## Phase 5 — Secure access and governance

**Goal:** enforce who may see sources and perform actions throughout the system.

**Work:** add authentication and roles; filter documents before retrieval and again when opening evidence; verify MCP permissions server-side; protect secrets; minimize logs and personal data; test prompt injection in documents, OCR text, images, and tool results; define retention and audit needs.

**Deliverable:** access-control rules, implemented checks, security tests, and an audit trail for approved actions.

**Done when:** users cannot retrieve another group's documents or create tickets without permission and valid approval; injection attempts do not override system rules or trigger unauthorized actions.

## Phase 6 — Evaluate and improve with evidence

**Goal:** show what the system does well, where it fails, and whether improvements help.

**Work:** build a multi-scenario test set for text questions, diagrams, ambiguous photos, absent or conflicting sources, MCP calls, access controls, and injection attempts; measure Recall@5, nDCG@5, MRR@10, answer accuracy, citation support, refusal quality, latency, and resource use. Compare text-only, multimodal, and reranked retrieval. Fine-tune a small multilingual reranker only if the baseline reveals a measurable gap and suitable reviewed examples are available.

**Deliverable:** a reproducible evaluation report with baseline, comparisons, error analysis, and any reranker adaptation result.

**Done when:** each claimed improvement is supported by held-out results, including negative results; remaining limitations are documented.

## Phase 7 — Package and demonstrate the product

**Goal:** make the approved prototype reproducible and operable for a final demonstration.

**Work:** package services with Docker Compose; finalize the web experience; add monitoring for errors, latency, and resource use; version configuration, prompts, models, and indexes; document setup and recovery; prepare demonstration scenarios and presentation material. MLflow may track experiments if it helps reproducibility. A chat client such as Telegram or Discord is optional and should be chosen only if needed for the final use case.

**Deliverable:** deployable demonstration, operations documentation, evaluation report, and final presentation.

**Done when:** another person can set up the system from the documentation and reproduce the main paths: sourced answer, clarification, history lookup, approved ticket, denied access, and blocked unsafe request.

## Milestones and dependencies

- **After Phase 2:** dependable documentary assistant with evidence a reviewer can inspect.
- **After Phase 3:** predictable workflow for answering and clarification.
- **After Phase 5:** controlled integration with maintenance tools, including approved ticket creation.
- **After Phase 7:** reproducible final demonstration.

Security and evaluation start during earlier phases: Phase 5 and Phase 6 consolidate and test them across the whole workflow. The fictional manual remains a teaching corpus; any real deployment would require authorized documents, validated procedures, and separate operational approval.
