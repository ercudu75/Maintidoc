# Phase 7 — Reproducible deployment and final demonstration

Status: Qdrant recovery, the native Mac profile and containerized Streamlit with native Ollama verified. See the [deployment report](../docs/phase-07-deployment.md) for tested workflows and open requirements. Depends on [Phase 6](06-evaluation-and-reranker-adaptation.md), with unresolved release requirements explicitly recorded.

Project references: [overview](../docs/project-overview.md), [seven-phase roadmap](../docs/roadmap-7-phases.md), and original project brief. The brief is source material; follow the current user assignment and record any agreed changes to its proposed scope.

## Purpose in plain language

Make MaintiDoc understandable and reproducible for someone who did not build it. They should be able to install it, start the required services, load the demonstration corpus, sign in, ask a question, inspect sources, review a ticket, and understand the system's limits.

The deliverable is a documented demonstration system with visible operational status and a recovery procedure. Creating this package does not mean the system has been approved for live maintenance operations.

## Instructions for the assigned AI agent

Read Phase 6's measured configuration and unresolved issues. Package the implemented services rather than adding speculative infrastructure. Use locked uv dependencies, documented image/model versions, and the selected storage backend. Verify container/runtime APIs against current official documentation. Keep default operation local and use fictional accounts/equipment.

Implement and verify the deployment artifacts and final user flow, then report the demonstrated result. Do not publish a public endpoint, purchase hosting, connect real accounts, or send Telegram/Discord messages unless separately requested. A new delivery channel is not required just because it appears as an option on the roadmap.

## Prerequisites

- A selected corpus/index build, generation model, reranker, prompt set, and permissions configuration.
- Passing checks for access isolation, ticket approval/idempotency, and critical workflow paths. Do not release around a known authorization or unapproved-write defect.
- An evaluation report identifying unmet quality/performance targets and any incomplete adaptation experiment. If a smaller demonstration proceeds with known noncritical gaps, label its scope explicitly and keep the full-project requirement open.
- A decision about target hardware. The current development machine is Apple Silicon with 16 GB RAM; references to 36 GB RAM or a 24 GB GPU in earlier artifacts do not describe this machine.

## Implementation tasks

1. **Define one documented deployment profile.** Include the Streamlit UI, FastAPI/backend boundary, vector/metadata storage, MCP demo service, and MLflow as actually used. Avoid duplicate databases or services. Identify which processes run in containers and which run on the host.
2. **Handle local inference correctly.** On this Mac, retain host-native Ollama if that is the measured working configuration. Do not assume Docker Desktop containers can use the Mac GPU in the same way. Document host/container connectivity and authenticate or restrict the endpoint as appropriate. `localhost` inside a container is not the host's Ollama service. Make model provisioning an explicit documented step with model revision/digest, download size, and disk needs.
3. **Create reproducible container and Compose configuration.** Use a supported Python 3.12 image and the existing uv lockfile with locked dependency installation. Separate development-only dependencies where appropriate. Set service networks, persistent volumes, health checks, readiness behavior, resource/concurrency limits, and restart policies. Do not embed secrets or local absolute Desktop paths in images.
4. **Separate configuration, source, and generated state.** Provide placeholder-only configuration examples. Mount approved source material read-only where possible. Put indexes, metadata, uploads, checkpoints, tickets, approvals, and MLflow artifacts in documented persistent locations. Define which artifacts can be rebuilt and which require backups. Do not place private runtime state or downloaded model weights in source control.
5. **Finalize the product flow.** Provide clear login, equipment context, question/photo input, useful progress, cited answer, clarification, history, full ticket review, explicit approval, and confirmed ticket outcome. Ensure errors and loading states are understandable. Keep implementation details in an admin/debug view when technicians do not need them. Preserve French user-facing interaction and usable source previews.
6. **Add operational visibility.** Expose liveness/readiness checks and monitor request success/failure, latency, resource pressure, model/tool availability, denied access, and approval outcomes. Correlate events with request IDs; avoid raw content and secrets in telemetry. Make it possible to distinguish a service outage from a no-evidence answer.
7. **Automate release verification.** Provide repeatable checks for lockfile consistency, appropriate unit/integration tests, critical security regressions, and a bounded end-to-end smoke test. Distinguish tests requiring models/services from lightweight checks so missing infrastructure is reported accurately. Keep dependency/secret checks practical and record actionable findings.
8. **Test persistence and recovery.** Restart services and verify stored corpus, tickets, and pending workflow state remain consistent. Document backup and restore for required state and verify a restoration using isolated demo data. Define rollback of application, prompt, model/reranker, and index versions together. Restore or invalidate pending approvals safely; restoring a backup must not replay a previously created ticket.
9. **Prepare the final demonstration and documentation.** Write setup, normal operation, troubleshooting, architecture, evaluation summary, limits, and recovery instructions. Include actual measured hardware requirements and cold/warm timings. Ensure every command uses paths/configuration available to another developer. Treat a Telegram/Discord client as an explicitly deferred extension unless separately selected; if selected, it must preserve authentication, source access, and approval semantics.

## Required demonstration script

| Scene | What the audience should observe |
|---|---|
| Document question | A supported French answer with inspectable page and element references |
| Image/diagram question | Relevant visual evidence is actually processed and shown |
| Ambiguous photo | A specific clarification instead of a guessed equipment diagnosis |
| Maintenance context | Authorized history and open tickets returned through MCP |
| Ticket workflow | Exact draft shown, no write before approval, then one confirmed ticket ID |
| Rejected or repeated approval | Rejection creates nothing; retry does not duplicate a ticket |
| Access/injection test | Protected content and unauthorized actions remain blocked |
| Service failure and recovery | Honest failure message, recoverable state, no fabricated success |
| Evaluation | Measured comparisons, limitations, and any unresolved requirements shown plainly |

## Deliverables

- Container/Compose files, locked environment, placeholder configuration, health checks, and persistent-volume definitions.
- Final web interface integrated with the authenticated workflow and demonstration MCP service.
- Monitoring and reproducible release checks, plus tested backup/restore and rollback instructions.
- `docs/phase-07-deployment.md` for setup and operations; update the documentation index so all phase implementation reports are discoverable.
- `docs/demo-guide.md` with the script, fictional credentials/setup process, expected outcomes, and reset procedure; an evaluation/limitations summary suitable for the final presentation.

## Acceptance checks

- [ ] A fresh checkout/environment can be provisioned using the written instructions and locked dependencies, without undocumented files from the original developer's machine.
- [ ] Every required service starts and reaches readiness; a missing model or unavailable backend yields an actionable diagnostic.
- [ ] The full demonstration works on the stated hardware, with latency/memory results matching the reported scope.
- [ ] Authentication, document restrictions, exact approval, and duplicate protection still hold across the deployed service boundaries.
- [ ] Restart, isolated backup restoration, and rollback preserve consistency and do not replay external writes.
- [ ] Logs and distributed configuration contain no real secrets or raw private content by default.
- [ ] Another person can follow the setup/demo guide, and all known failures or uncompleted project requirements are visible.

## Final handoff

Report the release/configuration versions, startup/stop/restore commands, validation evidence, artifact locations, resource needs, and outstanding work. Mark the project complete only for the scope actually implemented and demonstrated. Keep any future real-equipment use, larger corpus expansion, external channel, or public hosting request separate from this local fictional demonstration.
