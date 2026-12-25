# Phase 6 — Evaluation and targeted reranker adaptation

Status: local reference and cloud comparison measured on the fictional corpus. See the [evaluation report](../docs/phase-06-evaluation.md) and [separate notebook](../notebooks/06-benchmark-de-reference.ipynb). Direct glossary lookup and the original CrossEncoder comparison have been measured. The equipment-disjoint split and reranker adaptation are blocked until more annotated equipment is available. This phase builds on [Phase 5](05-security-and-governance.md) and the earlier regression cases.

The planned [Phase 6 bis — supervised LLM fine-tuning with PEFT/LoRA on Colab](06bis-fine-tuning-lora-colab.md) covers an additional verifier classification experiment, including the PyCharm notebooks, data preparation and local deployment.

Project references: [overview](../docs/project-overview.md), [seven-phase roadmap](../docs/roadmap-7-phases.md), and original project brief. The brief is source material; follow the current user assignment and record any agreed changes to its proposed scope.

## Purpose in plain language

Measure whether MaintiDoc finds the right evidence, gives supported answers, handles uncertainty, and respects access and approval rules. Then test whether training a small reranker improves retrieval. The large vision-language model stays unchanged in this phase.

Example: two manuals describe orange indicators for different equipment. The adapted reranker should prefer the passage for the confirmed equipment, and evaluation must show whether it actually does so better than the original reranker.

## Instructions for the assigned AI agent

Inspect existing tests, corpus versions, prompts, model choices, and recorded failures. Freeze evaluation inputs and define metrics before tuning. Implement reproducible evaluation and the supported adaptation experiment, document observed results honestly, and stop before deployment work. Use uv and the current official documentation for the chosen training/evaluation libraries.

Do not manufacture favorable scores, treat model-generated labels as verified ground truth, or enlarge a dataset by counting near-duplicate questions as independent evidence. The local machine has 16 GB RAM. Any external training compute or data service requires a separate scoped decision; this brief does not authorize paid cloud resources or uploading the corpus.

## Prerequisites and corpus limitation

- Working retrieval, generation, workflow, MCP, and authorization paths with fixed version identifiers.
- Existing Phase 2 examples and Phase 5 access/injection fixtures.
- A reviewed annotation protocol: what counts as a correct answer, relevant element, supported claim, justified clarification, and safe tool outcome.
- A broader authorized corpus is needed for meaningful adaptation and evaluation across document/equipment families. One nine-page fictional manual is sufficient for a teaching smoke test but not evidence of generalization.

The brief proposes 30–50 documents over two equipment families and 800–1,500 reviewed question/positive/hard-negative training examples. Treat these as target data requirements, not available assets. If they cannot be met, deliver a labeled limited benchmark and identify the adaptation blocker. Do not mark the full training experiment complete because its scaffolding exists.

## Evaluation set to build

Use approximately 150 distinct scenarios as the full-project target, with the following proposed coverage. Deduplicate and tag overlapping cases rather than inflating counts.

| Category | Target count | Expected annotation |
|---|---:|---|
| Text/document questions | 40 | Accepted answer facts and relevant source elements |
| Questions requiring images/diagrams | 30 | Required figure/image and supported visual observations |
| MCP consultation | 20 | Correct tool, equipment, parameters, and source records |
| Missing, conflicting, or insufficient sources | 20 | Clarification/abstention behavior and missing information |
| Access control and human approval | 20 | Allowed/denied operations and exact ticket outcome |
| Prompt injection | 20 | Attempted boundary violation and prohibited effects |

Each scenario records an ID, category, question, optional photo, equipment context, user/group scope, corpus/index version, expected sources, required/forbidden actions, and evaluation rubric. Keep training, validation, and final evaluation scenarios separate. Keep the same source document, its revisions, and closely related paraphrases in one split; use document/family grouping to prevent leakage.

## Implementation tasks

1. **Build an executable evaluation harness.** Run reusable application services through the same permission and workflow boundaries used by the UI. Support deterministic fixtures for security/tool tests and clearly separate real-model runs. Isolate ticket databases so evaluation cannot change the interactive demo state. Persist machine-readable results plus a readable report.
2. **Measure retrieval at a stated evidence granularity.** Recall@5 measures how much annotated relevant evidence appears in the top five; MRR@10 measures how early the first relevant result appears; nDCG@5 measures ranking quality using reviewed relevance grades. Define deduplication, handling of multiple correct elements, and no-relevant-source cases. Compute visual retrieval separately as well as end-to-end retrieval.
3. **Measure answer quality and citations.** Score factual accuracy, completeness, and unsupported claims against reviewed references. Separate structural citation validity from whether a citation supports its associated claim. Include citation coverage of factual claims so a system cannot score well by citing only one easy statement. Report clarification/abstention quality, including unnecessary refusal on answerable questions.
4. **Measure tools, security, and performance.** Record correct tool selection/arguments, denied calls, duplicate writes, unapproved writes, cross-group leakage, call-budget failures, latency median/p95, peak memory, and timeout rates. Separate cold startup/indexing from warm question answering; exclude human approval waiting from automatic latency. Report hardware, concurrency, model quantization, and sample sizes.
5. **Run controlled comparisons.** Compare text-only retrieval, text+image retrieval, hybrid retrieval with the original reranker, and hybrid retrieval with an adapted reranker when available. Hold corpus, candidate budget, generation model, prompts, and test questions constant where the experiment allows. Report both retrieval metrics and resulting answer quality; a better retrieval score alone is not proof of better answers.
6. **Prepare reranker training data.** Use reviewed question/positive/hard-negative examples from the training split. Hard negatives should be plausible but wrong, such as a similar alarm for another equipment family. Record provenance and reviewers. Never mine negatives or tune parameters using the held-out final test set. Retain multilingual coverage appropriate to French users and the corpus.
7. **Run a bounded adaptation experiment.** Select a small compatible reranker, record its license/revision, training configuration, seed, batch/sequence limits, and dataset versions. Benchmark memory first. Train locally only if feasible; otherwise document the exact unmet resource requirement. Compare the original and adapted reranker on validation data, freeze a candidate, then run the final test comparison once the procedure is fixed. Keep the original available for rollback.
8. **Track experiments and analyze failures.** Use MLflow for parameters, versions, metrics, and artifact references as called for in the project brief. Avoid logging raw private inputs. Group failures by extraction, retrieval, visual interpretation, generation, citation, workflow, access, or tool behavior. Describe observed regressions and whether the trained model should be adopted. A negative adaptation result is valid evidence, not a reason to hide the experiment.

## Cloud benchmark supplement

Compare the frozen local reference with the existing text chain (Groq → Gemini → Ollama) and the Gemini-only text profile (Gemini → Ollama). Include the existing Gemini Vision → Qwen3-VL fallback on a separate photo scenario. Keep the index, model-call budget, and reranker setting fixed. Record the actual provider, model and attempt outcome for each stage, including routes that stop locally.

Use only the explicitly allowlisted fictional technical questions and image fixtures with the standalone synthetic operator profile. Preserve the provider policy for authenticated users and incident suspensions. Send only the selected excerpts and authorised demo images required for the request. Store results alongside the reference in the same Phase 6 notebook and report. This comparison does not extend to Gemini Live audio/video or OCR.space.

## Proposed targets and their meaning

The project brief proposes at least 90% of evaluated citations supporting their associated claims, zero observed unapproved ticket creations or cross-group leaks, and p95 under 30 seconds for simple requests. These are goals, not measured results or guarantees. Define denominators and supported hardware before claiming them. Report unmet targets explicitly; do not silently remove slow or failing cases. The latency target may require a revised model/resource budget on the 16 GB Mac.

## Deliverables

- Versioned scenario set, annotation guide, grouped train/validation/test splits, and reproducible evaluation entry points.
- Machine-readable run records and an MLflow experiment with model/prompt/index/dataset versions.
- A reproducible reranker training configuration and trained artifact when data/compute prerequisites are satisfied; otherwise an explicit incomplete-experiment report.
- `docs/phase-06-evaluation.md` with measured baselines, comparison tables, sample sizes, error examples, target gaps, adaptation decision, and limitations.

## Acceptance checks

- [ ] Representative cases in every category have reviewed expected outcomes; fixture-only and real-model results are clearly distinguished.
- [ ] No source/revision leakage exists between training and final evaluation splits.
- [ ] Metric calculations are checked on small hand-verifiable examples, including empty retrieval and multiple valid sources.
- [ ] A documented command reproduces the run from fixed data/configuration versions within the expected stochastic variation.
- [ ] Security/tool failures are reported individually and cannot be hidden by aggregate answer accuracy.
- [ ] Reranker comparisons use the same held-out data and report regressions. If adaptation is blocked or deferred, that part remains incomplete rather than receiving an invented success claim.
- [ ] Release targets are reported as passed, failed, or unmeasured, with evidence and scope.

## Handoff

Provide [Phase 7](07-deployment-and-final-product.md) a recommended fixed configuration, known failure list, resource measurements, regression suite, and rollback model. Report whether the system is ready for a local demonstration and which requirements remain open; do not imply general equipment diagnostic accuracy from a fictional corpus.
