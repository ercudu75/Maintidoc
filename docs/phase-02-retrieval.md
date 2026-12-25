# Phase 2 — Hybrid retrieval and evidence-backed answers

Implementation guide; see the final validation section and linked execution records for observed results. Scope is Phase 2 only.

**Deployment update, 6 November 2026:** start `docker compose up -d --wait qdrant` before the app or notebooks. The shared `Store` now uses the Docker server by default; existing vector libraries have been migrated. See the [Docker guide](qdrant-docker.md).

## What changed

The maintained Streamlit application now accepts a French question, optional confirmed equipment, and an optional PNG/JPEG/WebP photograph. It uses the same Phase 1 persistent library, with lexical, semantic and visual candidate branches. It offers optional reranking of textual evidence and builds a bounded source bundle before generation. A strict response schema links factual claims to exact source identities, and a second model pass checks their support. Both checks can reject an answer. Reranking is available as an experimental option and is disabled by default because its initial measured source/page coverage regressed. A model review is fallible; it is not an expert approval.

The default answer and review model is **qwen3:4b**. It receives text and tables. **maintidoc-qwen3-vl:2b** is the optional project vision helper, reusing the installed qwen3-vl:2b weights. The original vision tag uses Ollama's `qwen3-vl-thinking` renderer/parser, which ignored `think=False` in local testing and exhausted output tokens without final content. `config/Modelfile.vision` selects the instruct renderer/parser for the project alias.

## Code responsibilities

| Module | Responsibility |
|---|---|
| `contracts.py` | Typed requests, photo limits, strict answers, citations, claims and support reviews |
| `ocr.py` | Local Tesseract word/line extraction and source coordinates; explicit language provisioning |
| `extraction.py` | Native/OCR extraction, rendered vector-page evidence and header-preserving table chunks |
| `lexical.py` | BM25, exact codes, table-row context and question-catalog identification |
| `ranking.py` | Pinned multilingual CLIP text encoder and baseline multilingual cross-encoder |
| `retrieval.py` | Scoped branches, rank fusion, reranking, deduplicated evidence and stale-request rejection |
| `answering.py` | Capability routing, strict generation, source/claim checks, support review and typed failure |
| `ui.py` | French question/photo interface, source previews, clarification and inspectable rankings |
| `storage.py` | Existing persistent library plus authorized record/build interfaces |

`service.search()` retains the original Phase 1 retrieval path. The [Phase 1 notebook](../notebooks/01-stockage-documentaire.ipynb) explains storage, while the separate [Phase 2 notebook](../notebooks/02-recherche-et-reponses-sourcees.ipynb) explains OCR, retrieval and answers. Each initializes its own kernel state; Phase 2 prepares or reuses the persistent teaching index without requiring Phase 1 notebook execution. Run the notebooks sequentially because they share that teaching library. Phase 2 artifacts go under `data/notebook_explanations/phase-02/`. The maintained UI and the default CLI `search` use the enhanced Phase 2 path. `--legacy` deliberately selects the original retrieval path for comparison. No graph/workflow engine, MCP service, tickets, authentication, or reranker training was added.

## Evidence freshness: unchanged reimports and changes during inference

Retrieved evidence is bound to a request fingerprint and a source/access scope. These checks remain active. The original setter incremented `policy_version` even when `ingest()` reused the same build with the same groups. An otherwise harmless reimport from another kernel could therefore invalidate an answer in progress. `set_groups()` now advances that version only when the canonical group list actually changes. Real updates, revocations, and a revoke-then-restore sequence still invalidate old evidence.

`StaleEvidenceError` distinguishes `request_changed`, `source_scope_changed`, and `evidence_not_active`. `answer_request()` checks freshness around model calls and returns an error such as `stale_evidence:source_scope_changed` with no generated claims, citations, excerpts or support checks. Its error handler no longer raises the same exception again. Phase 3 maps this result to `stale_sources`; it does not retry a revoked request as a model failure.

The notebook checks freshness before answering and refreshes the authorized bundle if needed. If a real change occurs during generation, it discards the answer and displays retry instructions. It does not loop through additional model calls. After upgrading the code, restart the open notebook kernels, reload the updated notebook and use **Restart Kernel and Run All**. Changing a question/model/photo requires rebuilding its request and evidence, rather than reusing arbitrary old variables.

Regression checks live in `tests/test_evidence_freshness.py`; the full test result for this fix is saved in [evidence-freshness-fix-tests.xml](reports/evidence-freshness-fix-tests.xml). The traceback alone cannot identify which other process changed a particular past run; the unchanged-reimport invalidation was reproduced independently before being fixed.

## Models and resource choices

- Text vectors: the existing BGE-M3, 1,024 dimensions, CPU.
- Source images and photo queries: the existing CLIP ViT-B/32 image encoder, 512 dimensions.
- French visual queries: `sentence-transformers/clip-ViT-B-32-multilingual-v1`, aligned to the original CLIP image space. Users no longer supply a separate English search query.
- Reranking: `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, a multilingual baseline, limited to 512-token pairs. Raw scores are ranking values, not probabilities or diagnostic confidence.
- Native scanned-page OCR: installed Tesseract with explicitly downloaded, commit-pinned French/English fast data.
- Answers: qwen3:4b by default. The optional vision profile uses Qwen3-VL 2B Q4_K_M and handles one image at a time (a user photo or one source figure).

`config/model-lock.json`, `config/phase2-model-lock.json`, `config/generation-models.json`, and `data/ocr/tessdata/manifest.json` record model names, commits/digests and language-data hashes. CPU models load sequentially and are released before Ollama. The answer/review calls share a short-lived loaded generator, then unload it. Startup and search do not download models.

Official references: [multilingual CLIP model card](https://huggingface.co/sentence-transformers/clip-ViT-B-32-multilingual-v1), [reranker model card](https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1), [PyMuPDF page APIs](https://pymupdf.readthedocs.io/en/latest/page.html), [Ollama renderer registry](https://github.com/ollama/ollama/blob/main/model/renderers/renderer.go), and [parser registry](https://github.com/ollama/ollama/blob/main/model/parsers/parsers.go).

## Run the implementation

From the project root:

```bash
uv sync --locked
ollama pull qwen3:4b
uv run maintidoc provision --phase2
uv run maintidoc provision --vision
uv run streamlit run app.py
```

Tesseract must be installed locally (`brew install tesseract` on a new Mac). The optional vision provisioning requires the already installed `qwen3-vl:2b` base model; it creates an alias, not another download of its weights. The two added Hugging Face models together require about 1 GB of model weights in the local cache.

After this code update, restart Streamlit so its cached library/model resources use the new classes. Start Docker Qdrant first. The server supports multiple clients; coordinate ingestion and maintenance because metadata/files remain local. Use **Indexer le corpus autorisé** when reindexing is needed. Native Phase 1 records remain readable; scans and long-table improvements take effect when those documents are ingested with the new extraction configuration.

CLI examples, with Streamlit stopped:

```bash
uv run maintidoc search 'Que signifie AL-01 ?' --equipment SAN-LAB-2000
uv run maintidoc search 'Que signifie AL-01 ?' --equipment SAN-LAB-2000 --answer
uv run maintidoc search 'Décrire ce panneau' --photo /absolute/path/photo.png --vision --answer
uv run maintidoc search 'Que signifie AL-01 ?' --legacy
```

Text mode uses the selected answer model. Vision mode adds the project helper for unconfirmed photo observations. When Tesseract can read the top retrieved figure from the authorized manual, the answer model and its reviewer also receive a bounded transcription linked to the original figure. The uploaded photo is never the source of that transcription.

Photo questions that ask to identify or confirm an alarm require a readable `MODELE:` line and a single `CODE AFFICHE:` or `ALARME ACTIVE:` line with an exact code. Tesseract reads those fields. A matching code is explained from one authorized table row for the equipment, with a page citation. Missing or conflicting readings trigger clarification. A readable label is an observation about the submitted image. When the question asks for the meaning of a known code in the manual and requests image colors separately, the table supplies the definition and the optional vision helper supplies the color observations.

Builds with extraction profile `native-ocr-pdf-v3` run Tesseract on identified figures and rendered pages during ingestion. Each transcription is stored alongside its source image in SQLite and follows that image's document, revision, page and build. The original asset and its Qdrant vector are preserved. The report lists how many figures were attempted and transcribed. A figure with no usable text retains an empty transcription, so it does not trigger OCR on every question.

Run the normal ingestion command or **Indexer le corpus autorisé** once to upgrade an older build. Older builds can still use on-demand OCR until reindexed. If Tesseract was unavailable at ingestion, install it and explicitly rebuild with `ingest --force` to attempt the transcriptions again. Uploaded photos remain separate and are interpreted by the visual helper when the user asks for an observation.

A running app held the main database during implementation. Real Phase 2 validation therefore used `data/phase2-validation`, created from the same explicit corpus manifest. To reproduce those isolated checks, stop any process using that validation directory, then run:

```bash
uv run maintidoc --data-dir data/phase2-validation ingest
uv run python scripts/benchmark_phase2.py
uv run python scripts/check_phase2.py
uv run pytest -q
```

## Source and request handling

PDFs are limited to 40 MB/100 pages. Pages with little native text and substantial raster coverage receive local OCR. OCR lines retain one-based page IDs, source boxes, language and OCR confidence (transcription quality, not diagnostic certainty). Original source bytes remain available. Native tables retain original cells and detector rows; long tables split by complete rows with their headers. Oversized single rows fail explicitly instead of losing their code/header silently. Vector-only material becomes labeled full-page rendered evidence, not an invented original figure.

Requests validate image signatures, decoded dimensions, 5 MB input size and 12-megapixel limits. A normalized, bounded copy exists only in request memory. Photos never become authorized manuals or persistent index entries. Image-assisted retrieval uses CLIP's image representation; the optional vision helper produces a bounded classification and visible-color observations, labeled unconfirmed, and asks for clarification when an image is unrelated or unclear. The selected text model writes the final cited answer.

Permission groups, document scope and optional confirmed equipment constrain candidates before lexical/vector ranking. The identity remains a trusted local demo context; full authentication is Phase 5. Exact alarm codes and terms such as WWPN retain table headers and supporting rows. Question catalogs can point to evidence but are not treated as factual answers to their own questions. Cover illustrations are excluded from technical figure candidates.

## Answer and evidence checks

The bounded bundle keeps exact document/revision/build/page/element IDs, deduplicates text, retains relevant table rows and selects ranked figures. Retrieval preserves branch ranks, reranker scores and final ranks for inspection. The request fingerprint includes the question, model, equipment, source scope, and normalized photo hash; changed inputs invalidate both evidence and answer.

Responses carry a request ID, status, answer, citations, factual claims, uncertainty, optional clarification and separately labeled observations. Each claim must cite supplied evidence; wrong IDs/pages/revisions/builds and uncited affirmative responses are rejected. The displayed affirmative answer is constructed from checked claims, so extra uncited model prose cannot slip into the visible answer.

The support review receives only the text spans and original images cited by at least one claim. Each selected span is checked against the individual claim's citations. The full cited table excerpt, including headers, stays available to the reviewer. The server resolves selected spans to literal quotes rather than trusting retyped model quotations. If no span was selected, it labels and includes the full bounded cited context; it does not pretend a narrower supporting quote was selected. Uncertain/contradicted support or invented spans produces a typed error. This automated semantic judgment still needs independent human evaluation. Empty/invalid model output is not displayed as a verified answer.

Explicit guards cover unknown equipment/codes, conflicting meanings for an exact alarm code, an ambiguous orange indicator, absent sources, and a photo sent to a text-only model. These bounded guards do not constitute a complete diagnostic safety policy or a general contradiction detector.

## Validation and interpretation

Execution records are kept under `docs/reports/phase-02-*`. The development set contains 22 scenarios: 20 with source references plus unknown-code/equipment cases. References were written and checked by the implementation agent against the fictional manual; **independent human review is pending**. Separate deterministic tests cover misleading photos, contradictions, access scope, malformed answers and fabricated source spans.

The [cited-source review comparison](reports/phase-02-cited-review-benchmark.json) used the same Qwen3 4B model and retrieval bundle per question. The total time for AL-01 went from 84.27 s to 71.97 s, and AL-02 went from 78.70 s to 64.46 s. For WWPN, the old reviewer selected a span outside the claim's citations and the server rejected the answer. The narrower review returned a supported answer in 62.06 s. Both variants rejected a claim backed only by a heading. These are single runs on the local manual.

Streamlit's manual search displays each stage as it starts and shows completed durations in **Temps par étape**. The controlled workflow also displays the active stage's timer while it runs.

The comparison records semantic-text, multilingual-visual, hybrid without reranking, and hybrid with reranking. Candidate/evidence budgets and modality differences are stated in the JSON. Do not present selected-evidence coverage as an isolated reranker effect: adding visual evidence changes what is retrievable. This is a small development regression set on one manual, not a held-out generalization study.

Observed comparison: expected pages appeared within the first three for 20/20 semantic-text cases, 18/20 hybrid cases without reranking and 17/20 hybrid cases with reranking. Using exact target element IDs, hybrid bundles included a target reference in 20/20 cases without reranking and 19/20 with reranking; multilingual visual search placed the expected figure within its first three for 5/5 figure cases. The page-ranking regression is retained, not hidden. Reranker adaptation and broader evaluation remain Phase 6 work.

Live inference status and peak process/model-memory measurements must be read from the final smoke-check JSON. Process RSS does not capture all unified GPU memory; model allocations are tracked separately. Times include model loading and are functionality measurements, not reliable p95 estimates. OCR/scanned and vector fixtures are synthetic and clearly labeled in tests.

The Text/Vision selector changes the optional helper, not the default answer model. The first baseline reranker is deliberately not enabled by default: use the sidebar checkbox or CLI `--rerank` to reproduce that variant. This decision follows the measured regression rather than assuming an extra model always helps.

## Final local validation

The real text and photo-assisted requests returned sourced answers and passed the automated support review. The negative synthetic photo returned `needs_clarification` after a consistency gate was added: either `relevant_to_san=false` or category `unrelated/unclear` now blocks an answer. The original conflicting helper result and the tested fix are recorded in the smoke JSON. These are three functional scenarios, not proof of general accuracy.

The photo helper intentionally uses bounded categories and color observations rather than arbitrary free-form diagnosis. It does not perform general fine-grained photo transcription. Exact benchmark element IDs and the initial page-ranking regression remain visible in the JSON/report. Independent human review is still required for the annotations and semantic-support judgments.

The [local Qwen model comparison](reports/phase-02-qwen-model-comparison.json) uses the same reindexed manual and evidence checks for all three models. One run per scenario gave 93 s versus 177 s for the 4B and 8B on the text question and 88 s versus 173 s with a demonstration photo. The 1.7B failed the text review and made an unsupported claim in Vision. All three routes asked for clarification on an unrelated image before calling the text model. The 4B was selected as the default based on these functional results. The archived smoke checks above use the earlier 8B. These runs cover one alarm code and two photo fixtures.
