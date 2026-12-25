# Phase 2 — Better retrieval and evidence-backed answers

Status: implemented and locally checked. See the [Phase 2 guide](../docs/phase-02-retrieval.md) and [execution records](../docs/reports/phase-02-smoke.json). Independent human review of reference annotations/semantic judgments remains pending; the small photo helper and measured ranking regressions are documented. Depends on [Phase 1](01-document-storage-and-ingestion.md).

Project references: [overview](../docs/project-overview.md), [seven-phase roadmap](../docs/roadmap-7-phases.md), and original project brief. The brief is source material; follow the current user assignment and record any agreed changes to its proposed scope.

## Purpose in plain language

Help the assistant find the correct explanation and diagram, then answer using that evidence. Add the ability to ask a French question with an optional photograph. If an orange indicator could mean several things, the result should explain the ambiguity and ask for the alarm code instead of inventing a diagnosis.

RAG means searching source material before generating an answer. A reranker is a second scoring step that reorders the retrieved candidates by relevance to the question. OCR extracts text from scanned pages or images.

## Instructions for the assigned AI agent

Inspect the Phase 1 implementation and its completion report before editing. Build on its identity, storage, and filter contracts. Use the existing uv project, verify new library/model integrations against official documentation, and record exact revisions. Implement only this phase, validate the complete retrieval-to-answer path, document results, and stop before orchestration work.

The machine has 16 GB RAM. Do not assume the inherited `qwen3.8:27b` string is an available or suitable model. Keep French user questions and source references intact even if a retrieval adapter uses another language internally.

## Prerequisites

- Durable document, table, image, and index records from Phase 1, including access metadata.
- A small annotated set of questions and expected evidence IDs, created before tuning retrieval.
- A decision about local OCR and a vision-capable model that can be tested within available memory. Record size, license, revision, context limit, and runtime support before adopting it. Application startup must not silently download large models.

## Implementation tasks

1. **Create a single request model.** Accept question text, optional image, optional confirmed equipment ID/family, and trusted request context. Validate image type, decoded dimensions, and size. A user photo is an observation attached to the request, not a new authoritative manual and not automatically a permanent corpus asset.
2. **Improve source extraction.** Add local OCR for pages lacking useful text, while retaining the original page. Store whether text came from native extraction or OCR, plus bounding boxes and quality limitations. Render vector-only diagrams when needed and label rendered page/crop evidence accurately. Preserve table headers and row relationships during chunking. Do not silently replace original figures with generated descriptions.
3. **Implement keyword and semantic retrieval.** Exact alarm codes, WWPNs, and component IDs must remain searchable. Combine a lexical search branch with BGE-M3 or a documented multilingual alternative. Scope every branch to active, permitted documents before candidate selection.
4. **Implement visual retrieval.** Search manual figures using the text query and, when supplied, a photo representation supported by the chosen encoder. Test French-query behavior. If retaining the original English-oriented CLIP setup, implement and expose the internal query adaptation appropriately; users should not have to type a second English query. Record visual descriptions as model observations, not established equipment facts.
5. **Fuse and rerank candidates.** Use RRF or a documented rank-based alternative for different retrieval branches. Group pages by document, revision, and page. Apply a multilingual reranker to textual candidates and explicitly labeled OCR/descriptions; do not pass raw image bytes to a text-only reranker. Preserve both original ranks and final ranks for evaluation.
6. **Construct a bounded evidence bundle.** Select relevant passages, table rows, and original figures rather than the first images on a selected page. Preserve enough surrounding content to interpret a value. Deduplicate overlapping chunks, limit text/image/token budgets, and retain source IDs for every retained item. Do not truncate away the alarm code or table header that supports a claim.
7. **Integrate local vision-language generation.** Benchmark a verified small model via Ollama on this Mac. Start with one request and one image at a time, then adjust from measurements. Confirm the model actually accepts images. Keep a labeled text-only mode for requests without visual evidence; never claim to have analyzed an image that was not processed. Make model choice configurable and remove stale hardware/model labels during implementation.
8. **Validate the answer and its citations.** Use a strict schema with answer, status, citations, uncertainties, and optional clarification question. Check that each citation was provided to the model and resolves to the correct source. Associate factual claims with supporting evidence. Human-reviewed examples are required to evaluate semantic support; a model verifier is a fallible aid, not proof. Reject invalid output or return a clear failure/clarification rather than presenting raw invalid output as a verified answer.
9. **Update the Streamlit interaction.** Show the answer, unresolved questions, exact pages/figures, and a way to inspect original evidence. Display a clear empty-result state. Changing a question, photo, document scope, or index build must invalidate stale answers and retrieved evidence. Bind any generated response to the request that produced it.

## Interfaces and suggested implementation areas

Extend the reusable package with request/response schemas, OCR, lexical retrieval, visual retrieval, fusion/reranking, evidence assembly, generation, and citation validation. Expose a service callable outside Streamlit for Phase 3 and evaluation. Add versioned prompts under `prompts/` rather than scattering prompt text through UI handlers.

The response should contain a request ID; a status such as `answered`, `needs_clarification`, `insufficient_evidence`, or `error`; answer text; citation identities including document revision; uncertainties; and an optional clarification question. Keep internal retrieval scores available for debugging, but never display cosine similarity as a diagnostic confidence percentage. Include corpus/index, model, prompt, and reranker versions in trace metadata.

## Deliverables

- End-to-end question/photo → retrieval → evidence → local answer service and UI.
- OCR/table extraction improvements, lexical and visual retrieval, fusion, and a baseline multilingual reranker.
- An initial benchmark of at least 20 reviewed cases spanning text, diagrams, tables, exact codes, ambiguity, absent evidence, and misleading images. Label any synthetic fixtures.
- `docs/phase-02-retrieval.md` with chosen models, startup/download steps, memory measurements, benchmark results, and limitations.

## Acceptance checks

- [x] A known alarm code retrieves its correct table row and cited source; an orange-light-only request asks for missing context.
- [x] Text-only, image-assisted, and combined retrieval can be compared on the same annotated cases. Report observed results, including regressions.
- [x] At least one scanned-page fixture and one structured-table question are handled with traceable source locations.
- [x] Image evidence actually supplied to generation matches the selected source and displayed citation.
- [x] Unknown equipment, irrelevant images, contradictory material, and absent evidence do not produce unsupported confident answers.
- [x] Invented IDs, wrong pages, malformed output, and stale request results are rejected or clearly identified.
- [x] A real local inference smoke test completes within measured memory limits. If a model cannot run, report the blocked inference check rather than calling the whole phase complete.

## Scope boundary and handoff

No LangGraph workflow, external maintenance tools, tickets, or reranker training yet. Use local baseline models and reusable services. Hand [Phase 3](03-agent-orchestration.md) the request/response schemas, callable retrieval/generation operations, explicit failure categories, and measured resource limits.
