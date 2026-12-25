# Phase 1 — Persistent document storage and ingestion

Status: implemented and locally verified on 5 November 2026. See [implementation guide](../docs/phase-01-storage.md) and [validation evidence](../docs/reports/phase-01-validation.json). The brief below records the assigned scope.

Project references: [overview](../docs/project-overview.md), [seven-phase roadmap](../docs/roadmap-7-phases.md), and original project brief. The brief is source material; follow the current user assignment and record any agreed changes to its proposed scope.

## Purpose in plain language

Give MaintiDoc a reliable document library. Importing a manual should preserve its text, tables, pictures, and exact source locations. That library must survive application restarts and handle revised manuals without mixing old and new content.

Example: import the SAN-LAB 2000 manual, restart the application, and search the same indexed material without extracting and embedding the entire PDF again.

## Instructions for the assigned AI agent

Implement this phase when explicitly assigned it. Read the actual checkout and applicable repository instructions before editing. Reuse working prototype logic where useful; avoid a wholesale rewrite. Complete the tasks and verification below, document decisions and remaining limitations, then stop before Phase 2. If a prerequisite is missing, resolve what is within scope and report the specific remaining dependency rather than declaring the phase complete.

Use the existing uv environment, Python 3.12, `pyproject.toml`, and `uv.lock`. Add dependencies with uv and run commands through uv. Consult the selected libraries' current official documentation when implementing their integrations. Add only dependencies needed for this phase. Keep project documentation in `docs`; these seven assignment briefs live in `phases`.

## Starting state and prerequisites

- `app.py` contains Streamlit UI, PDF extraction, in-memory LlamaIndex retrieval, CLIP image vectors, RRF, and Ollama generation in one file.
- The notebook is a teaching reference. Do not treat its unsaved execution results as evidence of a working application.
- The existing environment passed package imports and a nine-page PDF read check. No full model inference was validated during setup.
- All source PDFs and PNGs were moved into `docs`. The app and notebook still refer to the manual at the root; repair these references as part of this phase's implementation.
- The local machine is Apple Silicon with 16 GB RAM. The app's 36 GB label and configured `qwen3.8:27b` are inherited assumptions, not verified deployment choices. Generation model selection belongs to Phase 2.
- The only supplied maintenance corpus is the fictional [SAN manual](../docs/Manuel_Maintenance_SAN_Projet_Integrateur.pdf). The project brief and architecture PNGs are project documentation, not equipment evidence. Never index every file in `docs` indiscriminately.

## Implementation tasks

1. **Extract reusable application services.** Separate configuration, document ingestion, metadata, embedding, and storage operations from Streamlit rendering. Use a small `src/maintidoc/` package or an equivalent documented layout, and configure uv packaging/imports accordingly. Keep the UI as an adapter to the same services used by tests and ingestion commands.
2. **Create an explicit corpus manifest.** List authorized source files, document IDs, equipment families, revision labels, and permitted groups. Start with the supplied manual. The brief's eventual 30–50 documents across two equipment families is a corpus expansion goal, not material currently available. Create clearly labeled synthetic fixtures only for tests.
3. **Define the records before indexing.** Use the identity and metadata contract below. Preserve original files and source hashes. Distinguish a logical document revision from an extraction/index build so a parser change can produce a new build without pretending the source document changed.
4. **Make extraction inspectable.** Extract text, structured table cells with headers, and original embedded images. Preserve page and bounding boxes where available. Capture extraction failures and counts instead of silently discarding failures. Do not label every image a technical figure or assume every PDF diagram is an embedded image. Flag scans or vector-only diagrams for Phase 2 handling.
5. **Choose and implement one persistent vector backend.** The roadmap allows Qdrant or PostgreSQL with pgvector. Record the selected option, local start/stop method, persistence location, and reason. Do not build both. Keep text and image vector spaces separate; record encoder name, revision, dimensions, and normalization. Similarity scores from distinct encoders are not interchangeable.
6. **Choose metadata and original-file storage explicitly.** Document how document revisions, assets, and index builds are related. Local files plus durable metadata are acceptable for the initial local prototype if paths are portable and a future PostgreSQL/MinIO transition is described. A process-local dictionary is insufficient. Do not introduce extra services solely to match a diagram.
7. **Implement the document lifecycle.** Support ingestion, inventory, reindex, update, deactivate/delete from retrieval, and reopen after restart. Reimporting identical content must be idempotent: it must not create duplicates. Stage new builds and publish them only after required writes succeed. Queries must see a consistent active revision, not a mixture produced by a failed update. Define rollback and cleanup behavior.
8. **Connect persistent retrieval to the current UI.** Allow selection of an indexed document and show its source/version. Invalidate cached retrieval results when the document, index build, or request changes. Retain the original files in `docs`; put generated artifacts in a documented runtime location excluded from version control.

## Shared data contract handed to later phases

| Record | Required information |
|---|---|
| Document | Stable document ID, source filename, SHA-256, revision, equipment family, allowed groups, active/inactive status |
| Extracted element | Document ID and revision, element ID, one-based PDF page, type, extracted content or original asset reference; optional verified figure label and bounding box |
| Table | Original rows/cells, header association, readable text representation, source element identity |
| Index build | Build ID, extraction/chunking configuration, encoder names/revisions/dimensions, source versions, build status |
| Search hit | Full element identity, index build, modality, rank, score type, score, source location |

An evidence identity must include document and version as well as page and element. `P05-TEXT` alone collides across manuals. Page fusion must similarly use document + revision + page. Access-group metadata and a retrieval filter interface must exist now; full authenticated identity arrives in Phase 5. Until then, any demonstration identity must be explicitly local and trusted.

## Deliverables

- Reusable ingestion/storage services and one persistent backend, integrated with the prototype.
- Corpus manifest, metadata schema, index lifecycle, and runtime configuration.
- Meaningful tests using temporary storage and small fixtures, plus a real-manual ingestion check.
- `docs/phase-01-storage.md` explaining the selected backend, commands, generated files, update/recovery behavior, and observed limitations. Do not include secrets or model weights in Git.

## Acceptance checks

- [x] The nine-page manual opens from `docs`, and extraction preserves source locations. Inspect the five intended diagrams and at least two tables against the original pages; report any missing or ambiguous extraction.
- [x] Text and visual vectors are persisted with the correct encoder metadata. A clean process can reopen the index and retrieve evidence without rebuilding it.
- [x] Reingesting the same source creates no duplicate active records.
- [x] A staged update that fails leaves the previous usable revision active; a successful update produces only the intended active revision in normal searches.
- [x] A synthetic second document with the same page numbers does not collide with the first document's IDs or page fusion.
- [x] Deactivated material disappears from normal retrieval, and changing groups invalidates affected cached results.
- [x] A failed extraction, unavailable database, or incompatible embedding dimension produces an actionable error.

## Scope boundary and handoff

Do not add OCR, a new reranker, agent orchestration, authentication UI, MCP, or ticket creation in this phase. Maintain the necessary metadata and filter boundaries so those features can be added later.

In the completion report, give the actual commands run, tests and observed results, model/index versions, changed paths, and unresolved issues. [Phase 2](02-retrieval-and-evidence.md) depends on these stable records and persistent search interfaces.
