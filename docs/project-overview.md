# MaintiDoc SAN — project overview

## Purpose

MaintiDoc aims to help a maintenance technician find and interpret authorized technical documentation for a SAN (storage area network). A user should be able to ask a question, provide a photo when useful, inspect the supporting manual pages and figures, and understand what information is still missing. The proposed larger system can also consult intervention history and prepare a maintenance ticket. Creating a ticket requires explicit human approval.

The project is a **documentary aid**. It does not control equipment, guarantee a diagnosis, or replace authorized technicians and safety procedures.

## Who it serves and an example

The intended users are maintenance technicians and their supervisors. A representative request is: “What does this orange indicator mean?” The assistant should find the relevant alarm table and diagram, cite them, and ask for the alarm code and panel context if the color alone is ambiguous. The supplied SAN-LAB 2000 manual and its equipment, alarms, and incident history are fictional teaching material.

## Original prototype baseline

The project originally contained a single-file Streamlit demonstration and a teaching notebook. They work with the fictional PDF manual and illustrate this path:

1. Extract PDF text, tables, and embedded images with PyMuPDF.
2. Index text and tables with LlamaIndex and BGE-M3 embeddings.
3. Search images with CLIP and combine text and image rankings by page using reciprocal rank fusion (RRF).
4. Send selected excerpts and images to a local Ollama vision-language model for a structured answer.
5. Display retrieved evidence and check whether the answer's citation IDs and pages were among the supplied evidence.

This describes the historical baseline. The maintained phase notebooks now have saved execution outputs; current Phase 2/3 services also perform a fallible semantic support review. Neither the historical prototype nor the current local demonstration is a verified production system.

## Intended product scope

- Search authorized manuals, procedures, tables, diagrams, and photos, including scanned material where OCR is needed.
- Answer in French with inspectable source references; clarify or abstain when evidence is insufficient or contradictory.
- Consult equipment history and open tickets through a controlled MCP service.
- Prepare a ticket draft and create it only after the user reviews and explicitly approves its exact content.
- Apply access controls to retrieval, document opening, and external tool calls.
- Measure retrieval, answer quality, citation support, safety, and performance on a repeatable test set.

## Current implementation status

Phase 1 is implemented: reusable services under `src/maintidoc`, a thin `app.py`, explicit corpus/model configuration, persistent Qdrant vectors with SQLite metadata, document lifecycle operations, and tests. The teaching notebook now lives in `notebooks`. See the [Phase 1 guide](phase-01-storage.md) and [report](reports/phase-01-implementation-report.pdf) for verified behavior.

## Remaining gaps relative to that scope

Phase 2 adds OCR, multilingual hybrid retrieval, optional reranking, photo assistance and strict answer/source checks; see the [Phase 2 guide](phase-02-retrieval.md). Phase 3 now implements a controlled LangGraph workflow, durable clarification, cancellation and budgets; see the [Phase 3 guide](phase-03-workflow.md). The 60-second standard run stopped safely; a separate 180-second laboratory profile produced a sourced answer in about 121 seconds. Full response generation within 60 seconds is not demonstrated on this Mac. Authentication, production permissions, MCP tools, tickets and full deployment remain later work. The supplied corpus is still one fictional manual, with trusted local group filtering. See the [seven-phase roadmap](roadmap-7-phases.md).

## Boundaries

- No automatic hardware operation, failover, zoning change, LUN deletion, or other equipment control.
- A photo or visual similarity score alone is not proof of an alarm or a diagnosis.
- An answer should separate sourced facts, observations, and unresolved uncertainty.
- A valid citation ID is only the first check; source support for the claim must also be evaluated.

## Source references

This overview is based on the project brief, fictional SAN-LAB 2000 manual, existing Streamlit app, and notebook linked from the [documentation index](README.md).
