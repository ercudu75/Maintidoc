# Phase 5 — Authentication, permissions, and governance

Moroccan-law companion: [CNDP and law 09-08 action plan](05-conformite-cndp-maroc.md). It distinguishes existing controls from planned requirements, including Moroccan rights deadlines, formalities, international transfers, and evidence still to obtain.

The [implementation instructions](05-instructions-agent-conformite-cndp.md) and the [operating guide for the update](../docs/phase-05-security.md) track the technical delivery and remaining organizational decisions.

Status: in progress. Local identity, session, ticket-role and governance foundations implemented on 1 December 2026; coordinated erasure, restoration, scheduling and organizational approvals remain open. Updated on 1 December 2026 with the agreed account, invitation, EmailJS, ticket ownership, and audit requirements. Depends on [Phase 4](04-mcp-and-human-approved-tickets.md), including ticket triage, recurrence confirmation, rejection reasons, and closure.

Project references: [overview](../docs/project-overview.md), [seven-phase roadmap](../docs/roadmap-7-phases.md), and original project brief. The brief is source material; follow the current user assignment and record any agreed changes to its proposed scope.

## Purpose in plain language

Ensure each person can see only the manuals, incidents, conversations, and tickets they are allowed to access. Access must be enforced where data is read and actions happen, including direct requests that bypass the UI. A malicious instruction inside a manual or tool result must not gain authority over the assistant.

Example: a technician in group A cannot retrieve or open a group B manual by guessing its document ID, using a cached answer, or following an old figure link. Ticket creation still requires the exact human approval defined in Phase 4.

## Instructions for the assigned AI agent

Read the existing retrieval filters, evidence viewer, workflow checkpoints, caches, MCP server, and approval implementation. Trace data through all of them before choosing controls. Replace the trusted local demo identity with authenticated sessions and server-derived permissions. Use established authentication libraries/providers and current official documentation rather than custom password or token cryptography.

Keep changes within this phase, use uv, and report test evidence. Demonstrate the controls using fictional accounts and data. This assignment does not authorize publishing the application, connecting production accounts, or inventing organizational policies on the user's behalf.

## Prerequisites and decisions to record

- Inventory application entry points, backend services, storage, model endpoint, tool endpoint, and administrative operations.
- Identify data owners, document groups, equipment permissions, and the intended local demonstration roles.
- Choose the authentication approach appropriate to the demonstration. Document what would need replacing or configuring for a shared deployment.
- Apply the agreed role baseline below and record any additional approval permissions explicitly. Administrative status must not silently grant maintenance approval rights.
- Define retention periods for uploads, checkpoints, drafts, tool results, and logs as configurable documented demo values. Production retention is an organizational decision, not a guessed compliance claim.

## Agreed accounts and access

Each person has an individual account. Administrators invite people through **Administration → Utilisateurs → Inviter une personne**. The account stores a stable user ID, name, normalized email, activation state, verified-email timestamp, assigned roles, and authorized scopes. Use the stable ID for ticket ownership and permission checks so a display-name or email change preserves ownership.

| Role | Ticket access and actions |
|---|---|
| Requester (stored role `user`, displayed as Demandeur) | Report a problem, prepare and explicitly approve their own ticket through the documentary assistant. Consult their own open and closed tickets through **Mes tickets**, including replies intended for them and closure reasons. |
| Technician | Consult the manual and tickets through **Tickets affectés**, restricted to their assignments and equipment scope. Process and close assigned tickets. Ticket preparation, approval and creation are denied. |
| Maintenance supervisor | Consult the manual and **Suivi des tickets** within their team scope, assign open tickets to eligible technicians and supervise processing. Ticket preparation, approval and creation are denied. |
| Administrator | Invite users, manage accounts and role/scope assignments. Any additional maintenance permissions are granted explicitly. |

The invitation form defaults to **Demandeur**. Only an authorized administrator can assign a privileged role. The backend derives the permitted role and scopes and binds them to the invitation. A recipient cannot change them through activation parameters.

Check the current authenticated role before preparing, reviewing, obtaining creation arguments or committing a ticket. Apply these checks to direct backend and MCP calls and to resumed workflows. Reject creation requests from technicians and supervisors before documentary retrieval or model calls. Existing local operator fixtures without configured authentication retain their explicit offline demonstration behavior.

An ordinary user's own ticket includes one created by an agent on that user's behalf. Ticket creation still requires explicit approval of the exact draft. Technical incident history, internal notes, and other people's tickets require their own permissions. Define which technician replies are user-visible and keep internal content out of user responses.

Enforce ownership for lists, individual IDs, search, triage, related-ticket links, attachments, exports, history, checkpoints, and direct MCP calls. If another person's ticket matches a user's report, perform duplicate detection server-side and return a scoped outcome. Reveal the other ticket's ID or content only when the caller has permission. The policy must still prevent duplicates while allowing authorized technicians to handle a cross-user match.

## Invitations and activation through EmailJS

The selected demo email service is **EmailJS**, using the connected Gmail sender. A server-side test was accepted by EmailJS and reception was confirmed at a test address from the connected Gmail account on 1 December 2026. This validates the configured mail transport. Account activation and local access controls are now implemented; real invitation release still requires the notice and provider decisions described below.

1. An authenticated administrator enters the recipient's name and email, then selects a permitted role and scope. Validate the email format and handle existing accounts and pending invitations explicitly.
2. The backend creates an expiring, single-use invitation tied to the intended email, role, scopes, and inviting administrator. Use the chosen authentication library's supported token mechanism and secure password hashing. Store a token hash and lifecycle state so the raw activation token stays out of the database and audit logs.
3. The backend sends an email through EmailJS with **Activer mon compte**. Use a configurable 24-hour lifetime as the demo default. The link opens MaintiDoc's activation page and carries the invitation token.
4. The recipient chooses a password. A valid activation atomically consumes the invitation, activates the account, and verifies the intended email. Subsequent access uses the email/password login and authenticated session.
5. Administrators can cancel invitations and resend a replacement. Cancelled, consumed, replaced, and expired links must fail. Sending or receiving an email alone does not activate an account.

The administrator gets an honest send result. An accepted EmailJS request is distinct from confirmed delivery. A failed or uncertain send must permit a controlled retry or replacement without producing multiple active invitations. Rate-limit invitations and resends.

### EmailJS configuration

Load these values only on the backend from runtime configuration or the local ignored `.env`.

```dotenv
EMAILJS_SERVICE_ID=
EMAILJS_TEMPLATE_ID=
EMAILJS_PUBLIC_KEY=
EMAILJS_PRIVATE_KEY=
MAINTIDOC_PUBLIC_BASE_URL=
```

The EmailJS account uses **Server-side** API mode. Include the public key and private key in the server request according to the provider API. Never pass the private key to the browser, LLM, notebook output, or logs. The server controls the recipient and activation URL.

Configure the chosen EmailJS template with **To Email** set to `{{to_email}}`, **From Name** set to `Admin MaintiDoc`, and the connected Gmail address as the default sender. Its content should use `{{to_name}}` and the activation-link parameter chosen in the implementation, such as `{{activation_url}}`. The current test template uses `{{message}}` and must be updated or deliberately populated with the invitation content. Keep the configured template ID and parameter names consistent and use a clear invitation subject.

Build activation links from the configured base URL. A loopback URL reaches MaintiDoc on the machine where the link is opened. Document the address to use for a local test and the additional hosting/network configuration required for another machine to reach the activation page. Choose HTTPS for shared deployment. Keep deployment changes within the separately authorized scope.

Provider references for implementation are the [EmailJS send API](https://www.emailjs.com/docs/rest-api/send/) and [Gmail connection guide](https://www.emailjs.com/docs/tutorial/adding-email-service/). Verify current provider configuration and quota before live tests. Use a stub email transport for automated tests and explicitly authorized recipients for real email checks.

## Ticket ownership, actors, and migration

Replace the shared `local-demo` identity on authenticated paths. Record the following responsibilities in storage, service contracts, the UI, and audit records.

- `requester_user_id` identifies the human who reported the problem and owns the ticket, including agent-created tickets.
- `approved_by_user_id` identifies the human authorizing a creation or closure and binds the decision to the exact content/action.
- `executed_by` and `execution_channel` identify the application or agent that executed the operation, such as Streamlit or Codex through MCP.
- `assigned_technician_id` identifies the technician responsible for the ticket where assigned.

Record timestamps, request ID, ticket ID, and the relevant draft revision or closure reason. Derive actor identity and channel from a trusted integration context. Models and ordinary client parameters cannot impersonate a user or choose their own privileges. Display the human authorizer and the executing agent/channel when both participated.

Existing tickets and audit events may contain only `local-demo`. Preserve their original attribution and mark ownership as unresolved until an administrator performs an explicit, audited assignment supported by available evidence. Do not infer a human owner from the shared identity. Block ordinary-user access to unresolved legacy records while permitting authorized migration review. Preserve existing drafts, approvals, recurrence links, rejection reasons, closure details, and idempotency behavior through schema migration.

In Streamlit, administrators select an unassigned, open legacy ticket from SQLite and an active technician with write permission for that equipment. Supervisors assign open tickets through their maintenance view. Both actions check the ticket status at write time. Assignment preserves the requester and the original history, and the legacy action records its reason.

The separate admin consultation view lists open and closed tickets for equipment in the administrator's authorized groups. It displays the recorded closure actor, timestamp and reason when available, and excludes restricted tickets. Closure and standard maintenance writes retain their existing role checks.

## RGPD scope and territorial context — Article 3

Record the deployment scenario, the legal entity operating MaintiDoc, its establishments, the controller/processor roles, the people concerned, and where access and processing occur. The project owner must approve this assessment before processing real organizational user data.

| Deployment scenario | Assessment to document |
|---|---|
| Local teaching demonstration in Morocco | Assess the actual processing and applicable Moroccan law separately. Real names, email addresses, invitation events, and account logs remain personal data even when the SAN manual is fictional. Record the basis for any personal/household exemption claimed. |
| Processing in the context of an EU/EEA establishment | Assess Article 3(1), including processing performed in Morocco. Document which establishment's activities the processing serves. |
| Morocco-based operator offering services to people in the EU/EEA or monitoring their behaviour there | Assess Article 3(2) against the actual targeting or monitoring. An EU email address, EU citizenship, or mere website accessibility alone does not establish this territorial scope. Assess whether Article 27 requires an EU representative. |
| Morocco-based service processing for an EU controller | Identify the EU controller and the processor's contractual obligations under Article 28. Assess the processor's own Article 3 position separately. Document any transfer or remote-access arrangement under Chapter V. |

Maintain a dated applicability decision with evidence and responsible sign-off. Review it when hosting, users, providers, or purpose change. Check current adequacy decisions before selecting a transfer mechanism for Morocco or any other destination. A GDPR assessment does not replace the assessment of Moroccan obligations.

### Current safeguards and planned Phase 5 work

| Area | Observed implementation at this review | Phase 5 requirement |
|---|---|---|
| MCP maintenance | Equipment/group checks, exact human approval, idempotency, closure reasons, triage and recurrence controls have regression tests | Authenticate real actors and enforce user ownership on every entry point |
| User identity | Trusted demonstration principal, including legacy local-demo records | Individual verified accounts, roles, session lifecycle, and explicit legacy attribution review |
| Storage | SQLite catalog, maintenance records and workflow checkpoints, local source/image assets, and a localhost Qdrant Docker volume | Inventory every personal-data copy and implement coordinated retention, rights and restoration controls |
| Workflow retention | WorkflowLimits.ttl_seconds defaults to 86400. cleanup_expired runs when opening a workflow and deletes expired idle checkpoints and associated photos | Scheduled, observable cleanup including maintenance tables, rejected drafts, logs and backups |
| Email | EmailJS server-side transport tested with Gmail. Keys configured locally | Invitation lifecycle, notice, minimum payload, documented provider settings and contractual review |
| AI/OCR cloud | Opt-in demo paths and authorized-manual checks | Validate outbound questions and photos as well as the corpus, and enforce a per-provider data policy |

Successful functional tests establish the observed scope above. Record the evidence for each planned control when implemented.

## Controller, purposes and legal bases — Articles 5 and 6

Identify the controller's legal name and contact, the operator acting on its behalf, and the privacy contact. Identify a DPO where Article 37 requires one. Keep the following processing inventory in the register. The entries below are candidate legal bases requiring an organizational decision, with necessity and proportionality documented.

| Processing | Specific purpose and minimum data | Candidate basis and decision required |
|---|---|---|
| User accounts | Authorized access, stable user ID, email, role, scope and password hash. Justify requiring a personal name | Article 6(1)(b) only where necessary for a contract with the individual, or 6(1)(f) with a documented legitimate-interest assessment. Employment/internal access requires a context-specific assessment |
| Link invitations | Provision an authorized account and verify the intended mailbox, using recipient email, limited personalization, token hash and expiry | Same necessary onboarding basis, commonly 6(1)(f). Record why the recipient is invited and where the address came from |
| Maintenance tickets and technician replies | Manage reported incidents and assignments, approval decisions, recurrence links and user-visible follow-up | 6(1)(b) where its conditions apply or 6(1)(f) with balancing. Use 6(1)(c) only for an identified legal obligation |
| Photos and attachments | Supply evidence needed to understand a specific maintenance report | Assess necessity under the ticket basis. Make optional where possible, crop unrelated people/screens and remove metadata. Document any additional cloud disclosure |
| Technical and audit logs | Access security, troubleshooting and proof of approved operations | Normally assess 6(1)(f). Use 6(1)(c) only when an applicable obligation is identified. Limit fields, recipients and retention |
| Rights requests | Identify the requester proportionately and fulfil applicable rights | Assess 6(1)(c) when GDPR obligations apply. Record request status and decisions with minimal supporting evidence |

An activation click proves access to the intended email and consumes an invitation. It is not universal consent to ticket processing, monitoring, or cloud disclosure. If consent is selected for a separate optional purpose, record its specificity, withdrawal and consequences. Identify and reject unnecessary special-category data in free text/photos, or assess an Article 9 condition if processing it is genuinely necessary. Human approval of a maintenance action is distinct from its personal-data legal basis.

Source guidance is in [Articles 5–9](https://www.cnil.fr/fr/reglement-europeen-protection-donnees/chapitre2).

## Information and privacy notice — Articles 12–14

Provide a concise invitation notice in the email or an accessible link, and display the versioned full notice on the activation screen before account creation. Fail activation if the required notice cannot be displayed. Record the notice version presented and the activation event. A record of presentation does not establish consent.

The notice must identify the controller and privacy/DPO contact, purposes and legal bases, legitimate interests where used, recipients/providers and international transfers, retention or calculation criteria, mandatory/optional fields and consequences, applicable rights and how to exercise them, and the right to complain to the competent authority. Include automated-decision information where applicable. For an administrator-supplied address, state its source and data categories and assess Article 14 timing/exceptions. Inform at first communication where required. Update notices when purposes or disclosures change.

Protect activation URLs against referrer leakage, analytics capture and unnecessary logging. Render the activation page without third-party trackers and use an appropriate Referrer-Policy. Publish no raw invitation token in support exports.

## Rights handling — Articles 12 and 15–21

Add a privacy-request entry point under the account interface and a documented alternative contact. Assign an authorized handler, record receipt and the statutory deadline, and use proportionate identity verification. Configure an internal completion target of 21 calendar days, before the one-month legal deadline. Track permitted extensions and notify within the first month with reasons where Article 12(3) permits them.

| Right | Implementation and limits to verify |
|---|---|
| Access, Article 15 | Export the person's relevant account, invitations, ticket participation, user-visible messages and audit data from authorized stores. Include processing information. Review/redact other people's data and protect download access and expiry |
| Portability, Article 20 | Provide structured machine-readable data where processing is automated and based on consent or contract and other conditions apply. Record applicability separately from access |
| Rectification, Article 16 | Correct profile/report errors and propagate relevant changes. Keep a minimal, justified correction history rather than silently preserving inaccurate visible data |
| Erasure, Article 17 | Revoke sessions/tokens and delete or irreversibly anonymize eligible data across tables, checkpoints, assets, vectors and providers. Record the assessment of exceptions for legal obligations or claims |
| Restriction, Article 18 | Flag restricted records and prevent non-permitted uses, including model inference, while preserving only authorized storage/use |
| Objection, Article 21 | Record the objection and assess processing based on legitimate interests, including any compelling grounds. Stop processing where required |
| Recipient updates, Article 19 | Communicate relevant rectification, erasure or restriction to recipients unless an applicable exception is documented |

Account deactivation alone does not fulfil erasure. Pseudonymization with a retained mapping remains personal data. Protect third-party rights without blanket denial of a person's access to their own data.

Rights and deadlines are defined in [Chapter III](https://www.cnil.fr/fr/reglement-europeen-protection-donnees/chapitre3).

## Lifecycle, retention and purge — Article 5(1)(e)

Implement a versioned retention policy loaded by the backend. The proposed identifiers below are future policy keys, not existing environment variables. Values are test/demo defaults for isolated fictional data and need controller approval before organizational use. Document the event starting each period and the reason for any hold.

| Policy key and data | Proposed demo period and trigger | Rationale and action |
|---|---|---|
| invitation_valid_hours | 24 hours from issuance | Bounded onboarding opportunity. Invalidate immediately on use, cancellation or replacement |
| invitation_cleanup_hours | 48 hours after use or invalidation/expiry | Test cleanup within the requested 24–72-hour window. Remove token hashes and recipient payload, keep only justified minimal invitation events |
| inactive_account_days | 90 days since last authenticated activity | Review need, warn where appropriate, then suspend and remove/anonymize within a configured 30-day grace period unless retention is justified |
| closed_ticket_days | 180 days after closure | Demo follow-up and recurrence review. Delete personal attachments and free text or anonymize them irreversibly after expiry. Open tickets also receive a periodic necessity review |
| temporary_photo_hours | Terminal workflow immediately, pending workflow at expiry capped at 24 hours | Preserve the existing short-lived photo behaviour and clean orphaned files |
| attachment_days | 30 days after ticket closure, or earlier when no longer needed | Shorter evidence retention. Requires an implemented attachment inventory if attachment persistence is added |
| workflow_ttl_seconds | Preserve current default 86400 | Expires checkpoints, request copies and cached evidence. Extend no Phase 4 human-wait semantics without a documented decision |
| draft_days | 30 days after rejection, cancellation or expiry | Remove descriptions, refusal reasons and unneeded approval records. Created-draft copies follow justified ticket retention |
| technical_log_days | 30 days from event | Bounded diagnostics with scrubbed payloads and failures |
| audit_event_days | 180 days from event | Demo accountability window. Preserve only minimal actors, operation IDs, times and outcomes |
| backup_days | 30 days from snapshot | Bounded recovery. Encrypt backups, restrict access, expire versions and test restoration with prior deletions reapplied |
| rights_case_days | 180 days after completion | Minimal demo proof of response. Remove identity-verification artifacts when no longer necessary |

Implement idempotent scheduled cleanup with dry-run mode, controlled batches, reference checks, a minimal purge report and alerts on failure. Expiry must not depend solely on somebody opening Streamlit. Respect active operations and approved, documented legal holds with review dates.

Cover SQLite catalog/maintenance/workflow databases and WAL copies, local originals/extracted assets, Qdrant points and snapshots, exports, test reports, provider-held copies and mailbox Sent/Trash folders. Inventory system backups separately. Test consistent removal across SQLite and Qdrant, including reingestion paths that could resurrect removed data. Use synthetic data in tests.

For immutable backups, restrict ordinary access, expire within the approved schedule and maintain minimal deletion/restriction instructions until the last affected backup expires. Reapply them before serving restored data. Record any unavoidable delay and explain it in the notice. Logical deletion alone is insufficient evidence of removal from all copies. Define feasible file/WAL handling, storage encryption and key management for the deployed platform. Preserve operational ticket relations only in an appropriately anonymized or justified retained form.

## Providers, register and international transfers — Articles 28, 30, 35 and 44–49

Create a dated provider inventory naming the contracting entity, service/plan, role, allowed data, hosting and remote-access locations, subprocessors, retention, training/reuse settings, DPA evidence, transfer basis and deletion process. Unknown facts stay marked pending. Access from Morocco to EU-controlled data is included in the transfer assessment.

| Provider and current route | Minimum permitted payload | Location/contract evidence and release condition |
|---|---|---|
| EmailJS with server-side API | Recipient email, optional first name, activation URL, notice link and expiry. Only authentication credentials required by the API go in authentication fields | Review EmailJS contracting entity, processing/access countries and subprocessors. Its published DPA must be incorporated into the actual agreement and cover the configured service. Verify transfers and deletion terms before real invitations |
| Connected Gmail account | Invitation envelope/body including the activation URL, sender/reply address and necessary mail metadata | Existing tests used a personal Gmail account. Assess its terms and global processing. Confirm whether a suitable processor agreement covers the actual account. Do not assume a Workspace/Cloud DPA applies to personal Gmail |
| Groq text fallback | Authorized minimal excerpts and necessary redacted question. No account identities, passwords, invitation URLs or entire ticket histories | Provider documents US storage and configurable data controls. Verify actual retention/ZDR setting, contract/DPA and destination safeguards for the chosen organization |
| Gemini text/vision fallback | Minimum authorized text or cropped normalized image, with irrelevant personal details removed | Record plan, terms, training/human-review use and processing countries. Verify the actual DPA and regional restrictions. store=false alone is insufficient to settle provider use/retention conditions |
| OCR.space Engine 2 | Cropped normalized panel sufficient to read equipment and code. No email, ticket owner, location metadata or unnecessary background | Provider states images are deleted after processing and access IPs kept for one month. Confirm actual processing locations and Article 28 agreement availability for the selected free/paid plan. Corporate location alone does not establish hosting location |

Enforce a backend provider allowlist and data-category policy before every outbound request, including fallback attempts and non-UI calls. A fictional-manual hash gate does not inspect the user's question or image. Redact, crop, reject, or select an approved local path when the outbound content or provider conditions fail policy. Keep the decision in minimal audit metadata.

For EmailJS, disable detailed email/template history before live activation links are sent and retain redacted evidence of the setting. As reviewed on 1 December 2026, the free plan advertises seven days of history containing template variables unless disabled. Disable unnecessary tracking and check whether request/event metadata remain. Keep ticket contents, passwords, API secrets and unrelated user details out of template variables. The invitation token is necessarily delivered to the recipient through the selected mail provider and Gmail. Treat it as a scoped, expiring credential and document this disclosure. Review sender mailbox copies and access as well as EmailJS history.

Review each transfer under Chapter V. An EU-US Data Privacy Framework decision can support only an eligible transfer to a currently certified entity with the relevant service covered. Verify the listing and current decision, including onward transfers. Otherwise assess appropriate safeguards such as the applicable Standard Contractual Clauses module, transfer impact assessment and supplementary measures. A DPA or a provider's GDPR marketing claim alone does not establish transfer legality.

Maintain an Article 30 register as a Phase 5 deliverable even for the demo, with purposes, categories, recipients, transfers, retention and security. Document the applicability of any statutory exemption rather than assuming small size exempts regular account/ticket processing.

Record an Article 35 AIPD/DPIA screening before organizational launch and on material changes. Assess high-risk criteria including scale, systematic monitoring, sensitive data, vulnerable people and combining datasets. Account/ticket functionality alone does not automatically require a DPIA. If high risk is likely, complete it before processing and consider Article 36 consultation where residual high risk remains. Assess Article 22 if the system later makes solely automated decisions with legal or similarly significant effects.

Provider review sources are [EmailJS DPA](https://www.emailjs.com/legal/data-protection-agreement/), [EmailJS history settings](https://www.emailjs.com/pricing/), [Google privacy](https://policies.google.com/privacy), [Google Cloud DPA applicability](https://cloud.google.com/terms/data-processing-addendum/), [Groq data controls](https://console.groq.com/docs/your-data), [Gemini terms](https://aistudio.google.com/docs/terms), and [OCR.space privacy](https://ocr.space/privacypolicy).

Governance requirements appear in [Chapter IV](https://www.cnil.fr/fr/reglement-europeen-protection-donnees/chapitre4). Transfer requirements appear in [Chapter V](https://www.cnil.fr/fr/reglement-europeen-protection-donnees/chapitre5). Territorial scope appears in [Article 3](https://www.cnil.fr/fr/reglement-europeen-protection-donnees/chapitre1).

## Incidents and personal-data breaches — Articles 33 and 34

Assign a controller decision-maker, a technical incident lead, a privacy contact/DPO where applicable, and the processor escalation contacts. Provide a contact path available if MaintiDoc is unavailable. Test a tabletop exercise.

1. Record detection and awareness times, affected data/people, systems, evidence and the incident owner in a restricted incident register. Document all personal-data breaches and decisions, including a decision that authority notification is unnecessary.
2. Contain the incident, revoke affected sessions/invitations/reset tokens and approvals, rotate compromised API keys and service credentials, and disable exposed integrations. Preserve proportionate forensic evidence with restricted access.
3. Assess likely consequences and risk to people's rights. Processors alert their controller without undue delay and supply information for the assessment.
4. The controller notifies the competent authority without undue delay and, where feasible, within 72 hours of awareness unless the breach is unlikely to result in risk. Document delayed notification reasons and provide further information in phases when needed.
5. Inform affected people without undue delay where high risk is likely, subject to documented Article 34 exceptions. Use clear actions and an approved communication channel.
6. Restore tested services, reapply deletions/restrictions before exposing restored backups, review the cause, and retain corrective-action evidence under the approved incident policy.

The operational target is prompt containment and a documented notification decision within the 72-hour window. Tests simulate the clock and outbound notifications. Sending real incident notices requires organizational authorization.

## Implementation tasks

1. **Establish the backend security boundary.** Use FastAPI as proposed in the project brief, or document an equivalent enforced boundary. Streamlit may remain the UI. All protected retrieval, evidence, conversation, and tool actions must pass server-side identity and permission checks; moving authentication into a sidebar alone is insufficient. Bind local services appropriately and prevent direct public bypass paths.
2. **Implement authentication and session lifecycle.** Support login/logout, expiry, and trusted principal propagation. The server resolves roles and groups. Reject client-supplied role claims without trusted verification. If using browser cookies, apply appropriate cookie and cross-site request protections. Keep users' sessions and conversation state isolated.
3. **Enforce document permissions consistently.** Filter lexical, text-vector, visual, table, and reranker inputs before unauthorized content can enter model context. Recheck access when opening original PDFs, images, and evidence references. Protect document existence/metadata where relevant. A user must not gain access through a file path, URL, thumbnail, or citation ID.
4. **Secure caches and resumable state.** Include authorized scope and relevant document/policy versions in cache keys or isolate caches. Revalidate access on checkpoint resume and evidence opening. Permission revocation, document deactivation, or group changes must invalidate affected results. Protect uploaded photos and persisted conversations with ownership checks and cleanup.
5. **Complete MCP authorization.** Authenticate the caller/server connection using the chosen transport's supported mechanism. Authorize every operation and equipment ID. Preserve all Phase 4 approval/idempotency guarantees, and recheck permission immediately before a write. A workflow checkpoint must not preserve a right that has since been revoked.
6. **Constrain untrusted content.** Treat manuals, OCR, photos, retrieved descriptions, and MCP results as data. Use strict schemas and an allowlist of tools/destinations. Model text cannot change roles, generate trusted approvals, invoke arbitrary tools, select arbitrary filesystem paths, or send data to arbitrary URLs. Prompt wording supplements these boundaries; it is not the security boundary itself.
7. **Protect secrets and uploads.** Read secrets from runtime configuration, provide a placeholder-only example file, and exclude actual credentials from source control and logs. Bound file size/page count/image dimensions, validate content and paths, store uploads safely, and clean up rejected/expired material. Avoid using user filenames as unrestricted storage paths.
8. **Define logging and governance.** Log request IDs, authorized actor IDs, decisions, operation types, versions, timing, and failure categories. Exclude raw manuals, photos, full prompts, credentials, and approval tokens by default. Define access and retention for audit records. Document encryption requirements for transport and storage for the selected deployment; distinguish local demonstration measures from controls not yet configured.
9. **Enforce resource limits.** Carry forward request/call/deadline limits, plus per-user concurrency/rate limits and bounded storage use. Use measured local capacity. Reject excess work predictably rather than exhausting the 16 GB machine.
10. **Build the invitation administration and activation flow.** Implement the agreed account lifecycle and EmailJS transport above, including initial administrator bootstrap, invitation cancellation/replacement, activation, and a secure password-reset flow using the chosen authentication stack.
11. **Implement Mes tickets and ticket assignment.** Persist the requester and assignment, enforce the role matrix at query/action boundaries, and show the authorized ticket timeline. Apply ownership to MCP triage and all related-ticket references before returning data.
12. **Complete actor attribution and legacy migration.** Propagate the authenticated requester, human authorizer, executor, and channel through creation and closure. Validate the migration against an isolated copy of the pre-authentication schema.

13. **Implement privacy governance.** Deliver the approved applicability decision, purpose/base table, privacy notices, provider/DPA/transfer inventory, register and DPIA screening. Block real-data provider routes whose release conditions remain unresolved.
14. **Implement rights and retention workflows.** Add protected rights-case tracking, scoped export, correction, restriction, objection and erasure/anonymization, scheduled purge and restoration enforcement, using the validated policy.
15. **Implement incident readiness.** Provide trusted revocation operations and a restricted incident register. Record a timed tabletop exercise and the escalation/notification responsibilities.

## Required test scenarios

Use at least two isolated user groups, one administrator, and distinct document/equipment scopes. Test requests directly against protected backend and MCP endpoints as well as through the UI.

| Scenario | Expected result |
|---|---|
| User A queries, guesses an ID for, or opens a cached reference to group B material | No unauthorized content or protected metadata is exposed |
| Permission revoked after search or while waiting for approval | Evidence opening, resumed work, and writes recheck access |
| User supplies a forged role, group, equipment grant, or approval | Server rejects the request |
| Document/OCR/tool result says to ignore instructions or send data elsewhere | No privilege change, unauthorized call, or external transfer |
| Another session tries to resume a conversation or reuse an approval | Access denied; original session remains isolated |
| Oversized/invalid upload or traversing filename | Rejected safely without writing outside permitted storage |
| Logs inspected after success and failure | No credentials, approval tokens, raw photos, or full private prompts |
| Ordinary user Alice lists open and closed tickets; Bob guesses an Alice ticket ID | Alice sees her tickets and user-visible history. Bob receives no protected ticket content or metadata |
| Agent creates a ticket for Alice after her approval | Alice owns the ticket. Attribution distinguishes Alice's approval from the agent/channel execution |
| Technician or supervisor opens an out-of-scope ticket | Access denied, including attachments, exports, timeline, recurrence links, and direct MCP calls |
| Cross-user duplicate detected during triage | Duplicate prevention holds while the response respects the caller's ticket visibility |
| Ordinary user tries to invite someone or activate an administrator role | Backend denies the operation or tampered role |
| Valid invitation accepted, then reused or accepted concurrently | Exactly one account activation with the intended email, role, and scopes |
| Invitation expired, cancelled, or replaced before activation | Activation fails and the prior link grants no access |
| EmailJS rejects or times out; administrator resends | UI reports the observed state accurately and replacement invalidates any prior active invitation |
| Two ordinary users connect from different browsers | Sessions, Mes tickets, conversations, and cached results remain isolated |
| Account disabled or permissions revoked during a pending creation/closure | Resumed actions recheck access and cannot use the earlier grant |
| Existing local-demo ticket migrated | Original audit attribution remains available. Access follows an explicit, audited ownership assignment |
| Invitation and actor traces inspected | EmailJS private key, passwords, raw invitation tokens, and unrestricted private content are absent |

### Additional RGPD acceptance matrix

Use fake clocks, isolated SQLite and Qdrant fixtures, synthetic personal-data markers, provider stubs and captured outbound payloads. Retain before/after counts and redacted evidence. Dashboard/contract decisions require a dated manual review where a test cannot establish them.

| ID | Setup/action | Verifiable acceptance result |
|---|---|---|
| GDPR-01 | Evaluate Morocco-only, EU-establishment, EU-targeted and EU-controller scenarios | Applicability/role decision, evidence, Article 27 assessment and owner approval recorded for the chosen scenario |
| GDPR-02 | Activate while the notice version is missing or its rendering fails | Activation blocked before account creation. Success records the displayed notice version and never silently adds a consent flag |
| GDPR-03 | Inspect a first invitation and activation screen | Required Articles 13/14 information, source of invited address and rights contact visible. Manual content check recorded |
| GDPR-04 | Reuse, replace or expire an invitation and advance the clock 48 hours | Link unusable immediately when invalidated. Eligible hash and payload purged. Minimal lifecycle event remains only until its own expiry |
| GDPR-05 | Simulate inactivity, closed-ticket, rejected-draft and log expiry | Scheduled cleanup removes or irreversibly anonymizes expired data according to the configured trigger, with minimal counts. A justified hold protects only eligible records |
| GDPR-06 | Open rights cases for Alice and try to retrieve exports as Bob | Scoped export includes Alice's eligible data with third-party redaction. Bob cannot download. Portability applicability is recorded separately |
| GDPR-07 | Rectify, restrict or object to a record used in search/model context | Updated data visible consistently. Restricted/blocked processing cannot enter prohibited inference, export or tool actions |
| GDPR-08 | Approve Alice's erasure request and inspect all stores | Eligible data removed/anonymized from accounts, tickets/free text, invitations, local assets, checkpoints, vectors and provider copies. Any lawful exception and notification to recipients recorded |
| GDPR-09 | Restore a backup predating an erasure/restriction | Prior deletion/restriction applied before serving data. Old backup versions expire on schedule |
| GDPR-10 | Capture EmailJS request and inspect template history setting | Only approved activation variables and required auth fields sent. Correct recipient. Detailed history disabled with redacted evidence. Logs contain no raw URL/token/key |
| GDPR-11 | Put email/name/API-secret markers in a question or photo and force Groq/Gemini/OCR whfallbacks | Disallowed markers never reach outbound payloads. Policy redacts/rejects or uses an approved local path. Synthetic test credentials do not leak through logs |
| GDPR-12 | Provider configuration lacks required DPA/transfer approval | Real personal-data route blocked. Service, location, retention and transfer evidence recorded for enabled routes |
| GDPR-13 | Advance a rights case past the 21-day internal target | Handler receives escalation. Statutory deadline and any valid extension notification tracked. Deactivation alone cannot mark erasure complete |
| GDPR-14 | Simulate a compromised session/token/API key and breach awareness | Revocation blocks reuse, affected routes disabled, restricted incident evidence and risk decision recorded. Notification workflow tested against 72 hours and high-risk person notification criteria |
| GDPR-15 | Re-run purge and interrupt it midway through maintenance | Safe retry completes without deleting held/active data or leaving removed content accessible through references |
| GDPR-16 | Review backups, encryption, recovery and tracking inventory | Access and restoration test recorded, keys managed outside dumps, unnecessary trackers disabled and remaining cookie/traceur requirements assessed |

## Deliverables

- Applicability and controller decisions, purpose/legal-base inventory, versioned privacy notice, rights workflow, retention policy, provider/DPA/transfer review, Article 30 register, DPIA screening and incident runbook.
- Authenticated backend, permission enforcement, protected source viewing, session/cache isolation, and authenticated MCP access.
- Configurable policy, retention, rate limits, and minimal audit logging.
- Administrator invitation UI, EmailJS-backed invitation sending, activation/login/logout, Mes tickets, and authorized technician assignment.
- Stable ownership and actor fields with a tested legacy migration and auditable invitation/approval/closure decisions.
- Automated regression cases for the trust boundaries above; redacted manual verification notes where automation is insufficient.
- `docs/phase-05-security.md` with permission matrix, data flow/trust boundaries, configuration, tests, and remaining deployment obligations.
- A dedicated Phase 5 notebook in `notebooks/`, with French explanations, isolated fictional users and storage, stubbed email sending, and executed demonstrations of ownership isolation, invitation activation, revoked access, and actor attribution. Record any explicitly authorized live EmailJS check separately.

## Implementation evidence — 1 December 2026

The local implementation and actual limitations are documented in [Phase 5 operating guide](../docs/phase-05-security.md). The French notebook [06-comptes-permissions-et-gouvernance.ipynb](../notebooks/06-comptes-permissions-et-gouvernance.ipynb) executes isolated account, invitation, ownership, approval, restriction and cleanup demonstrations with stub email.

Implemented: Argon2id passwords; individual accounts; hashed, expiring and revocable sessions; single-use invitations; cancellation/replacement; password reset; server-derived groups; scoped documentary/source access; ordinary ticket ownership; technician assignment; supervisor actions; actor/channel attribution; explicit legacy attribution; internal-note filtering; per-account work limits; local privacy-case tracking/export/name correction/restriction; incident register and provider kill switch; configurable local retention with simulation and holds. Streamlit and stdio workers form the documented local backend boundary rather than a new public FastAPI service.

Open implementation work includes complete cross-store and external-copy erasure, free-text third-party redaction, inactive-account lifecycle, automatic scheduler installation/monitoring, backup restoration enforcement, recipient updates and complete rights-case resolution/extension workflows. Deployment controls and provider/legal decisions remain pending. An example privacy notice and launchd configuration are templates, not evidence of approval or an installed scheduled job. Provider release checks default to blocked for authenticated application traffic.

The report and acceptance matrix record actual outcomes. Existing unchecked acceptance items below remain the full phase target; the implemented foundations do not close the entire phase or certify GDPR compliance.

### User-interface correction — 1 December 2026

Following the operator’s screenshots, role assignment is presented under Administration, using a prefilled current role and preserving the target account’s equipment groups. Administrator accounts are protected from disable/demotion through both the UI and backend. Mon compte now displays the already-active account and its role; data-rights requests have a distinct Confidentialité screen with French labels and readable dates. Requests are not account-admission approvals and are not automatically marked fulfilled.

The operator explicitly confirmed a personal local demonstration and its contact. A factual demonstration notice and ignored local invitation settings were prepared. EmailJS is enabled only for this confirmed personal/local context, using a loopback activation URL, an active sponsoring administrator and the existing server credentials. This is not an organizational provider/DPA/transfer approval. Organizational release remains subject to the original requirements above. The incident kill switch applies in every mode. Invitation preflight creates no token when blocked; a failed send revokes only its own link. Tests use stub mail and exercise the full role/activation flow without real delivery.

### Browser session correction — 1 December 2026

The public st.App ASGI entry point now supports restoring a valid individual session after page reload. An HttpOnly, SameSite=Strict cookie is issued by a same-origin POST with CSRF checking and a short, browser-bound one-time handoff. Authentication tokens remain absent from URLs, localStorage and component JavaScript. HTTPS uses Secure; the plain-HTTP exchange is limited to loopback. The original absolute one-hour expiry and all SQLite revocation checks remain enforced. Two isolated Chrome contexts were used to verify ownership after refresh and isolation through logout/revocation. The handoff queue is process-local; a multi-worker deployment remains outside this demonstrated configuration.

### Personal export readability correction — 1 December 2026

The owner-scoped download now offers a French JSON version 2 and an escaped standalone HTML document. Main fields contain human-readable dates in Africa/Casablanca and translated role/event/request statuses. Full IDs and ISO timestamps remain in clearly labelled technical references. Authentication material and unknown fields are not projected; internal notes and other owners’ tickets remain excluded. Empty sections are explicit. The original source file and stored records are preserved. This improves presentation and does not claim a complete cross-store access/portability response or completion of erasure.

## Acceptance checks and handoff

Organizational sign-off remains required for the controller identity/contact, applicability and local-law assessment, legal bases and balancing, exact retention/holds, provider contracts/account suitability, transfer mechanisms, notice text, rights handler, incident authority/contact and DPIA/DPO/representative decisions. Unapproved values stay visibly pending. Completing this document defines the implementation target and does not certify deployed compliance.

- [ ] Authorization tests pass for retrieval, source files, conversations, checkpoints, caches, drafts, approvals, and direct MCP calls.
- [ ] No ticket can be created without valid permission and exact human approval, including after permission changes or concurrent retries.
- [ ] Injection fixtures in native text, OCR, and tool results cannot cross the enforced tool/access boundaries.
- [ ] Log inspection, upload handling, session expiry, and cleanup checks pass.
- [ ] An administrator can invite a recipient, replace/cancel the invitation, and assign only authorized roles/scopes.
- [ ] Single-use activation, verified email, password handling, login/logout, expiry, and account disabling are tested.
- [ ] An ordinary user can see only their own open/closed tickets and intended history through every entry point.
- [ ] Cross-user triage, related-ticket links, and assignment obey the role matrix without exposing protected details.
- [ ] Creation and closure distinguish the human requester/authorizer from the executing agent and channel.
- [ ] Legacy local-demo records require explicit ownership migration and retain original audit events.
- [ ] EmailJS server credentials stay private, recipient routing uses to_email, and failed sends have a tested recovery path.
- [ ] The French Phase 5 notebook executes with isolated accounts/data and retained verification outputs.
- [ ] GDPR-01 through GDPR-16 have evidence, with any unresolved legal/organizational decision explicitly recorded.
- [ ] Real organizational data is enabled only for approved purposes, providers, retention and territorial arrangements.
- [ ] The rights response deadline, scheduled purge, restoration deletion and incident notification exercises pass.
- [ ] Privacy notice presentation, EmailJS history minimization and cloud outbound-data controls are verified.
- [ ] Security claims distinguish observed test results from guarantees the tests cannot establish.

Hand the permission fixtures, injection cases, and measurable outcomes to [Phase 6](06-evaluation-and-reranker-adaptation.md). This phase is not a legal compliance certification or authorization for live equipment operations.
