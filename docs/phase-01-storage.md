# Phase 1 — persistent document storage

Implemented and locally verified on 5 November 2026. See the [PDF report](reports/phase-01-implementation-report.pdf) and [machine-readable validation evidence](reports/phase-01-validation.json).

**Deployment update, 6 November 2026:** Qdrant now runs in Docker by default. Start it with `docker compose up -d --wait qdrant`. The original PDF describes the earlier embedded profile; follow the [Docker guide](qdrant-docker.md) for the current connection and migration.

## What this phase builds

The original Streamlit application mixed extraction, indexing, retrieval, and presentation. Phase 1 places reusable operations in `src/maintidoc/`, keeps `app.py` as the interface, and adds a command-line entry point. The existing educational notebook now lives in `notebooks/` and locates the source manual under `docs/` from either the notebook directory or project root.

The storage design uses Docker Qdrant for durable vectors, SQLite for document/build metadata, and local files for original PDFs and extracted image assets. Only the vector service is containerized. A future shared deployment still needs a shared metadata service and object storage. Embedded mode remains available for isolated tests.

## Folder responsibilities

| Folder/file | Purpose |
|---|---|
| `src/maintidoc/` | Document extraction, model adapters, storage, and service/CLI code |
| `config/corpus.json` | Approved sources, stable document IDs, revisions, equipment families, and allowed groups |
| `config/model-lock.json` | Model identifiers and resolved revisions used for reproducible embeddings |
| `data/` | Generated local library, indexes, source snapshots, and extraction assets; not source-controlled |
| `tests/` | Isolated fixtures and regression checks |
| `notebooks/` | One documented notebook per phase; Phase 1 outputs go under `data/notebook_explanations/phase-01/` |
| `docs/` | Source PDFs/PNGs and project documentation |
| `docs/reports/` | Final phase reports |

The corpus manifest is an explicit allowlist. Never ingest all of `docs/`: its project brief and architecture images describe the project, not equipment maintenance facts.

## Source version and extraction expectations

The supplied manual contains nine pages. Native inspection finds six embedded images: the cover illustration on page 1 and the five intended figures on pages 2–6. It also finds nine tables: one each on pages 2–6, three on page 7, and one on page 9. Page 8 has no embedded image or detected table.

The cover states revision **1.1**, while the indexing advice on page 9 mentions `revision=1.0`. This is a source inconsistency. Use the cover revision in the manifest and retain the content hash and original file; do not silently rewrite the source or treat the appendix advice as a second actual revision.

## Identity and persistence

Each element carries its document ID, revision, one-based page, local element ID, and type. Build metadata also records source hash, extraction configuration, and encoder descriptors. A document revision represents source content; an index build represents how that content was extracted and embedded.

Text/table embeddings and image embeddings occupy separate vector spaces. Encoder name, resolved revision, dimension, and normalization are part of the index profile. Search must not mix incompatible profiles or compare unlike vector scores as if they were the same measure.

A new build is staged while its files and vectors are written. Only after these writes succeed does SQLite publish its active pointer. Failed or interrupted builds remain inactive. Normal retrieval uses permitted active builds, so an incomplete update cannot replace the last good version. Reimporting identical active content/configuration should reuse the existing build.

Group changes affect the active retrieval scope and invalidate cached results. This is a trusted local filter boundary, not full authentication. The default local application has no production user identity system.

## Operating workflow

The CLI is available through `uv run maintidoc`. The implemented operations are `provision`, `ingest`, `inventory`, `search`, `deactivate`, `groups`, `rollback`, and `cleanup`; run `uv run maintidoc --help` and the selected subcommand's `--help` for its implemented arguments.

1. Run `uv sync --locked` from the project root.
2. Provision embedding models explicitly and record their resolved revisions. Package installation alone does not download model weights.
3. Ingest only the entries in `config/corpus.json` and inspect extraction warnings.
4. Inspect inventory, then search permitted active documents.
5. Start the UI with `uv run streamlit run app.py` when no CLI command owns the same library.
6. To update a source, assign a new source revision in the manifest. To rebuild unchanged content with new extraction/model settings, retain the source revision and create a new index build.
7. Deactivate a document to remove it from normal retrieval. Rollback selects a prior complete build; cleanup removes inactive failed staging artifacts according to the implemented policy.

Docker Qdrant supports multiple clients without an embedded-directory lock. Keep ingestion, cleanup and migration coordinated because metadata and assets remain local. The single-owner lock applies only with `MAINTIDOC_QDRANT_URL=:local:`. Never delete a lock belonging to a running embedded process.

## Resource and failure handling

The development Mac has 16 GB RAM. Keep embedding work on CPU and load text/image models sequentially where practical. Do not assume the old notebook's 36 GB target or `qwen3.8:27b` setting is suitable. Generation model selection and inference validation belong to Phase 2.

An invalid/corrupt source, unavailable database, incompatible vector profile, or failed embedding operation must produce an actionable error. Preserve the prior active build and inspect the failed build record. OCR and vector-only diagram recovery are deferred to Phase 2; record extraction warnings instead of claiming absent elements were understood.

## Validation status

28 automated tests passed, including real local Qdrant persistence, failure recovery, source-revision conflicts, scope changes, encoder-profile validation, extraction and Streamlit inventory behavior. Synthetic encoders isolate lifecycle behavior in these tests; a separate actual BGE-M3/CLIP run ingested the manual and reused the same build on reimport. Five diagrams and two tables were visually compared with the source PDF. Consult the recorded validation evidence for the fresh-process retrieval outcome. Model generation was not tested.

## Future phases

Phase 2 adds lexical/visual retrieval improvements, OCR, reranking, and verified model generation. Phase 3 adds workflow orchestration. Phase 4 adds demonstration maintenance tools and approved tickets. Phase 5 adds authentication and enforced cross-service authorization. None of these should be presented as a Phase 1 capability.

## Exact commands

```bash
uv run maintidoc provision
docker compose up -d --wait qdrant
uv run maintidoc ingest
uv run maintidoc inventory
uv run maintidoc search "Que signifie AL-01 ?" --legacy --visual-query "orange warning LED storage array front panel"
uv run maintidoc ingest --force
uv run maintidoc groups SAN-MAN-001 san-demo
uv run maintidoc deactivate SAN-MAN-001
uv run maintidoc rollback SAN-MAN-001 <build-id>
uv run maintidoc cleanup
uv run streamlit run app.py
```

`--data-dir PATH` is a global CLI option and goes before the subcommand. `MAINTIDOC_ROOT` and `MAINTIDOC_DATA` override the project/data locations. The [Phase 1 notebook](../notebooks/01-stockage-documentaire.ipynb) documents storage; the [Phase 2 notebook](../notebooks/02-recherche-et-reponses-sourcees.ipynb) documents enhanced retrieval and qwen3:8b answers. Each initializes its own kernel state. They share `data/notebook-phase1-2`, separate from the application library, and must run sequentially. Saved notebook executions are separate from the original Phase 1 PDF snapshot.

`cleanup` treats staging builds as abandoned and removes their files/vectors, retaining audit rows. Published historical builds are retained. Stop ingestion/UI before maintenance commands. A current backup must include the Docker Qdrant snapshots/volume and matching local `data/` and `config/`; copying `data/` alone no longer backs up server vectors. See the [Docker backup instructions](qdrant-docker.md). Shared metadata and live-backup orchestration remain future deployment work.

Native extraction stores text per bounded PDF block (141 chunks in this manual), plus nine complete tables. Oversized table text fails with a token-limit diagnostic rather than silent truncation. Visual figure labels are associated only when a page has exactly one embedded image and one explicit figure caption; other images retain no inferred figure label. Original detector rows remain beside normalized native cell text for inspection.

The first real build exposed a filtered Hugging Face snapshot/offline-loader mismatch. Provisioning and loading now use the same file selection, a regression test covers that contract, and the subsequent real ingestion passed. Failed build metadata remains available until explicit cleanup; it never becomes the active index.

## Historical Ollama validation with qwen3:8b

The original validation used the installed `qwen3:8b`. The current default is `qwen3:4b`, documented in the [Phase 2 guide](phase-02-retrieval.md). Both models receive retrieved native text and tables. CLIP image retrieval, RRF page fusion, and image previews remain available. The adapter disables thinking for the bounded JSON-answer path.

This connects the existing PDF → extraction → persistent text/image search → RRF → answer workflow. It does not add OCR, reranking, or photo interpretation. A model with vision would be required for direct visual interpretation. The separate phase notebooks use the maintained services. Select the MaintiDoc SAN (uv Python 3.12) kernel and start Docker Qdrant first. The teaching library has a separate server namespace from the application library.

The original Phase 1 PDF report records the state before this model selection. Subsequent answer-check evidence is recorded separately in `docs/reports/qwen3-8b-smoke.json` when successful.

If Python cannot find `maintidoc` despite an installed editable package, inspect the macOS flags on `.venv/lib/python3.12/site-packages/_editable_impl_maintidoc_san.pth`. Python skips hidden `.pth` files; `chflags nohidden` on that file restores the editable source-path link. This preserves the intentionally hidden `.venv` directory itself.

The end-to-end `qwen3:8b` smoke test succeeded: the assistant answered that AL-01 means a degraded Fibre Channel path and cited page 5 text/table evidence. No image bytes were sent to the model. The full cold retrieval-plus-generation run took 76.19 seconds; this is a functional check, not a latency benchmark.

On this Mac the editable `.pth` hidden flag was reapplied during verification, so the local environment also has a direct `site-packages/maintidoc` symlink to the project's `src/maintidoc`. This keeps the editable package importable across fresh Python processes despite the flag. It is an environment-only workaround inside `.venv`, not a project dependency or a change to the persisted library.
