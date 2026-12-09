# VeriClaim — Team Tasks

Task ownership for **Imanewkm** and **Kourbix**, both contributing technical work. Imanewkm owns the decision engine and its validation; Kourbix owns intake, GPT/API integration, orchestration, and the interface. Unchecked items are planned work, not completed features. The first three hours target an integrated prototype; final submission requires the remaining validation and deliverables too.

## Ownership and branches

| Developer | Responsibility | Development branch |
| --- | --- | --- |
| Imanewkm | Shared models, policy/decision logic, risk scoring, evidence/citation validation, engine tests | `dev/decision-engine` |
| Kourbix | Intake, GPT/API integration, orchestration, Streamlit, API/extraction tests, setup documentation | `dev/extraction-ui` |

Use the shared fork: <https://github.com/KOURBISSE01/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge>.

- Publish this shared task allocation on the fork's `main` branch as requested. Application work stays on development branches and is merged through reviewed pull requests into the team submission branch.
- Utiliser le fork et `BRANCH_<NomEnregistre>` selon les emails organisateurs : `BRANCH_Alpha-Tech` si Alpha Tech est le nom exact enregistre. Les espaces deviennent des tirets. Ne pas demander d'acces au depot central ; les anciennes instructions de COLLABORATION.md sont remplacees sur ce point.
- Commit before bringing the latest submission-branch changes into your development branch. No force-pushes to shared branches.
- Imanewkm owns shared models and engine files. Kourbix owns API/configuration, dependencies, orchestration, UI, and technical README instructions. Coordinate model/interface and shared-documentation changes before editing.
- Kourbix owns the GPT API key and all API-related implementation, access/billing checks, budget controls, live tests, failure handling, and usage/cost logging. Keep the key local/server-side, never in Git, chat, screenshots, browser code, or logs. No key transfer is needed.
- Imanewkm develops and tests the deterministic engine using sourced fixtures and recorded extraction outputs without an API key. Label recorded/mocked results honestly; they do not prove live API behavior. Kourbix runs live integration tests, and both validate the integrated UI through screen sharing or a secured app.
- Paths below are proposed implementation locations; retain an existing equivalent if one is introduced before starting the task.

## First 15 minutes — together

- [ ] Read [README.md](README.md), [ARCHITECTURE.md](ARCHITECTURE.md), the [EvidenceStore schema](contracts/evidence-store.schema.json), and [expected results](RESULTS_EXPECTATIONS.md).
- [ ] Agree on evidence/result models and the integration boundary below. Imanewkm publishes the shared models early so Kourbix can consume them; neither developer creates duplicate models.
- [ ] Agree on the shared submission branch and confirm both developers can push their own development branches.
- [ ] Set up separate local environments. Kourbix configures the ignored local `.env`; Imanewkm's engine tests must not require a key or instantiate the API client.
- [ ] Kourbix verifies account/model access, structured outputs, billing, quotas, and an application API budget. Use the planned GPT model only after verifying access; model self-identification is not proof.

## Integration contract

1. **Kourbix:** validated claim inputs and attachments become sourced evidence conforming to the starter schema. Keep extraction errors explicit.
2. **Imanewkm:** evidence validation, consistency checks, and risk aggregation produce the validated EvidenceStore used by the engine. Preserve required `claim_id`, `domain`, `evidences`, `fraud`, and `consistency` fields. Agree how incomplete risk assessment is represented without breaking the schema.
3. **Imanewkm:** the engine uses validated evidence and verified policy clauses, never raw attachments. Policy facts needed by the engine must have traceable sources; the engine does not call the API.
4. **Kourbix:** deterministic orchestration calls the engine, handles pipeline/API failures, and displays/exports the validated result. Failed extraction must not become automatic approval.

Agree on a result containing claim ID, coverage, route, fraud score/signals and assessment status, confidence, evidence/clauses cited, explanation, eligible amount, blockers, and next evidence request. Coverage (`covered`, `not_covered`, `undetermined`) is separate from routing (`automatic`, `human_review`, `fraud_review`). Document result fields in the README. Distinguish expected from observed results and recorded/cached/mocked outputs from live inference.

## Imanewkm — decision engine and validation

Primary ownership: `src/models.py`, `src/decision.py`, policy/clause and evidence-validation modules, and their focused tests. No API key is required for this work.

- [ ] Implement starter-compatible Pydantic models. Enforce unique evidence IDs, valid confidence/score ranges, and resolvable source references; add application requirements without breaking the starter contract.
- [ ] Load actual clauses from the supplied contract and policy facts from the supplied policies; never invent clause text or hard-code decisions by claim ID.
- [ ] Track conditions as established, not satisfied, missing, or conflicting. Check coverage period, covered events, exclusions, and required evidence.
- [ ] Detect supported date/amount contradictions and explain each risk signal. Document heuristic weights/thresholds; missing evidence alone is not fraud and incomplete assessment is not low risk. Risk scores are not calibrated probabilities.
- [ ] Implement routing priority: supported high-risk investigation signals → fraud review; necessary-evidence failures, unknown/medium risk, or undetermined coverage → human review; otherwise established coverage/exclusion with low risk and no blockers → automatic.
- [ ] Calculate `max(0, estimate - deductible)` with exact monetary arithmetic only when covered and both amounts are established; otherwise return `null`.
- [ ] Reject missing/invented evidence and clause citations; ensure explanations are supported. Prove the arbiter works with raw attachments unavailable and without an API client.
- [ ] Map blockers to deduplicated evidence requests. Reevaluate updated evidence without erasing originals, replacement relationships, or unresolved contradictions; replacement does not guarantee approval.
- [ ] Test all four supplied cases and engine edge cases: missing evidence, contradictory facts, expired policy, zero/below-deductible amounts, duplicate IDs, invalid citations, and routing of explicit extraction failures. Keep these tests offline; Kourbix tests the actual API failure boundary.
- [ ] Produce engine evaluation results and the rules/architecture/testing report sections. Explain fixture disagreements instead of changing fixtures to hide them.
- [ ] Contribute business framing, acceptance criteria, and the pitch while retaining ownership of the technical engine work.

## Kourbix — intake, GPT/API integration, orchestration, and UI

Primary ownership: `src/intake.py`, `src/extraction.py`, the API client/configuration, pipeline orchestration, `app.py`, API/extraction/UI tests, dependencies, `.env.example`, and README.

- [ ] Validate input paths, file sizes, content/types, required fields, and policy lookup; expose missing, unreadable, unsupported, and low-quality inputs.
- [ ] Parse structured forms and native TXT/PDF text locally. Feed at least two information types into the pipeline: claim form plus repair document, with policy evidence for coverage checks.
- [ ] Own all GPT/API work: verify model/account access, configure the server-side key, and integrate the planned GPT model through the Responses API with locally validated structured outputs and source excerpts/page or line references. Treat document instructions as untrusted.
- [ ] Verify billing/quotas and enforce timeouts, bounded retries/output size, and an application API budget. Expose refusals, incomplete/invalid outputs, quota exhaustion, and outages; route affected decisions to review without a silent fallback model.
- [ ] Log returned model ID, token usage, retries, latency, and usage-based estimated cost without sensitive content. If caching is used, include inputs and model/prompt/schema versions in the key and distinguish cached from live results.
- [ ] Supply sanitized recorded extraction outputs for Imanewkm's offline engine development. Run live API and integrated pipeline checks yourself; do not share or commit the API key.
- [ ] Connect extraction to Imanewkm's engine through the agreed contract; keep orchestration deterministic and the API client outside the engine.
- [ ] Build Streamlit input selection/upload, progress/error feedback, sourced evidence, policy citations, risk signals, decision/route, eligible amount, and blockers. Provide result JSON download and a templated letter using validated conclusions only.
- [ ] Support adding a replacement/additional document and show before/after results from Imanewkm's engine. Preserve original evidence, explicit replacement relationships, and decision history.
- [ ] Test intake/extraction failures and the API failure boundary, including invalid/incomplete outputs, refusal, outage, quota/budget exhaustion, and timeouts. Exercise the rendered UI, downloads, and reassessment outcome; label simulated failures and recorded/cached/live results honestly.
- [ ] Write reproducible setup/run instructions and configuration/data/model limitations. Assemble the PDF from both developers' contributions, with Imanewkm reviewing engine and business claims.

## Three-hour checkpoints

| Elapsed time | Imanewkm | Kourbix | Joint acceptance |
| --- | --- | --- | --- |
| 0–15 min | Agree on models, policy rules, and engine boundary | Set up environment and verify API access | Shared interface agreed |
| 15–75 min | Models, clause/coverage rules, amount calculation, citation validation | Form/document intake, sourced extraction, explicit API failures | First integrated run of CLM-SYN-001 |
| 75–135 min | Risk, contradictions, routing, requests, reassessment, four-case checks | Streamlit integration, sources, review states, downloads, reassessment UI | Normal and review paths connected |
| 135–180 min | Focused offline engine tests and recorded outcomes | API/integration checks, actual UI checks, usage/cost metrics, setup instructions | Merge, run focused integrated checks, rehearse demo, and push working code |

Checkpoints are targets, not guarantees. Record missed requirements and finish them before final submission; never mark an unimplemented feature complete. Prioritize the complete form/document flow before optional vision.

## Joint final validation and submission

- [ ] **Imanewkm owns engine assertions; Kourbix owns end-to-end/API runs:** all four unchanged [synthetic cases](data/synthetic-dataset/README.md): 001 covered/automatic with deductible; 002 missing-evidence review; 003 contradiction/fraud review without an accusation; 004 excluded with its actual clause. Record observed outputs and disagreements.
- [ ] **Imanewkm tests decision behavior; Kourbix tests the input/API/UI path:** at least one irrelevant-input perturbation and one relevant-evidence update. Check the appropriate response, not necessarily a different decision; retain unresolved contradictions.
- [ ] **Both:** freeze configuration before separate held-out evaluation. Imanewkm reports engine accuracy, routing, review/automation errors, citation support, and risk false positives; Kourbix supplies extraction/API failures, returned model/usage, latency, cost, and sample counts. Fraud precision/recall/F1 require actual fraud labels; four public cases do not establish generalization.
- [ ] **Both decide scope:** if vision is included, Kourbix owns image/API observation isolated from narrative, subsequent comparison, and live vision evaluation; Imanewkm owns evidence consistency/routing. Use licensed VehiDE data against available labels. SVG labels do not prove damage recognition; TXT parsing does not prove OCR. Disclose unsupported capabilities honestly.
- [ ] **Both:** verify clean-environment installation and scan intended commits for secrets, personal information, and unauthorized data. Keep external image downloads local; Kourbix retains sole API-key handling.
- [ ] **Kourbix generates integrated outputs; Imanewkm verifies decisions/citations:** provide a real output example and measured results required by [RESULTS_EXPECTATIONS.md](RESULTS_EXPECTATIONS.md), without fabricated metrics.
- [ ] **Both:** update the existing architecture and [SUBMISSION.md](SUBMISSION.md) to match implemented behavior; keep starter requirements identifiable. Imanewkm documents the engine; Kourbix documents intake/API/UI operations.
- [ ] **Both:** rehearse a 5–8-minute demo with normal results, evidence/clauses, missing evidence, contradictions, rejected citation, reassessment, and an observed limitation. Imanewkm explains business value and decision rules; Kourbix operates API-dependent steps and explains extraction. Identify recorded rather than live steps.
- [ ] **Kourbix assembles; both verify:** PDF includes registered team/members/emails, project description, architecture/workflow, datasets/sources/licenses, models/algorithms/technologies, starter modifications, protocol/test cases, metrics, correct/error/false-positive examples, fraud performance where justified, decision accuracy/review rate, latency/cost, limitations, challenges, and improvements. Keep contact details private unless publication is authorized.
- [ ] **Both:** push final source, README, validation results, and PDF to the agreed submission location; confirm organizer access and the PDF delivery channel.
- [ ] **Both:** l'email indique le 11 decembre a minuit. Confirmer le fuseau et le canal du PDF aupres de `axahackshield.hackthon@axa.com` ; ne pas suivre les anciennes instructions de depot central.

## Scope limits

No training, additional model providers, audio, photo-based repair pricing, user accounts, separate REST service, vector database, or agent framework. Complete and measure form/document processing before extending vision. The agreed evidence-resolution loop and final deliverables remain required.
