# Development memory index

- [Alternative screening tests](../../tests/test_dynamic_replanning.py)
  cover budget boundaries, peer context and timeout attribution.
  [CPU stage progression](../../tests/runtime/test_stage_progress.py)
  exercises a refuted screen through a different family and GOAL.
  [Submission checks](../../tests/test_staged_execution.py) cover pair
  expansion and loader branches. [Adjudication tests](../../tests/test_measurement_adjudication.py)
  cover large reference domains. [Native correction](../../tests/runtime/test_native_adjudication_g3.py)
  and [portable CLI tests](../../tests/test_agent_runtimes.py) exercise
  the installed clients against local providers.

- [Screening and confirmation recovery](../../tests/runtime/test_stage_progress.py)
  exercises explicit readiness, repeated prelaunch blocks and formal closure.
  [Expert recovery](../../tests/runtime/test_dynamic_workflow.py) checks
  the retained source and counter reset after a formal experiment.
  [Measurement events](../../tests/runtime/test_best_result_events.py)
  cover probe attribution and equal LOCAL scores across parser groups.

- [Prelaunch repair and stage identity](../../tests/test_staged_execution.py)
  covers repeated LOCAL inputs, probe bindings, declared dependencies and
  launch attribution. [Bound GOAL runtime tests](../../tests/test_goal_preflight.py)
  cover venv admission and CUDA command shape. Use the
  [CPU Host runs](../../tests/runtime/test_stage_progress.py) for real staged
  execution, review reuse after a verification block and audit replay.

- [Dev trial admission](../../tests/test_dev_trial.py) covers the default
  and operator-selected weekly minimum, quota changes since preview and
  the final check before starting a new run.

- [Shared-card sampling](../../tests/runtime/test_gpu_attribution.py) and
  [cold capacity waits](../../tests/runtime/test_shared_gpu_native_g4.py)
  cover peer churn, loss of ownership evidence and private pool cleanup.

- [Goal previews and review corrections](../../tests/test_token_efficiency.py)
  cover prompt limits, full resubmission and exact edits. Check
  [probe draft feedback](../../tests/test_behavioral_verification.py) for
  shared entrypoint ownership, required public inputs and the evidence
  needed for trained and frozen arms.

- [LOCAL scoring coverage](../guides/dynamic-workflow.md) and
  [Host proposal checks](../../tests/runtime/test_stage_progress.py).
  [Shared pool submission tests](../../tests/runtime/test_shared_gpu_mcp.py)
  check the effect of resource estimates on blocked revisions.
  Review the split used by the full command independently of its sample.
  Check the required units before design, then inspect the raw negative case.

- [Grounding threshold examples](../guides/shared-evaluation.md) use the
  [existing smoke runner](../../tests/runtime/test_grounding_parser_smoke.py).
  Check request propagation and retries in the [Host fixture](../../tests/runtime/test_grounding_runtime_selection.py).

- [Startup control requests](../../tests/runtime/test_host_services_lifecycle.py)
  cover a delayed listener and an incomplete frame. [Grounding smoke
  diagnostics](../../tests/runtime/test_grounding_parser_smoke.py) identify
  the first differing field and the fixture that exceeds the shared limit.

- [NVML lifetime and process identity checks](../../tests/runtime/test_gpu_attribution.py).
  The [sampling lifecycle tests](../../tests/runtime/test_gpu_sampling_lifecycle.py)
  cover terminal windows and earlier incomplete samples.

- [Process binding before provider release](../../tests/runtime/test_full_cc_host_g3.py).
  [Startup timeouts and retries](../../tests/runtime/test_phase8_parallel_host.py)
  and [session closure](../../tests/runtime/test_agent_sessions.py) cover the
  failed start, missing transcript and partial archive paths.

- [Binding a Profile check to a public call](../guides/implementation-verification.md#project-specific-engineering-requirements).
  [Profile validation](../../tests/test_engineering_checks.py) covers
  optional probe examples and their total byte limit. The
  [independent reference tests](../../tests/test_behavioral_verification.py)
  cover excluded probe symbols in drafts, submitted files and older requests.
  [Profile projection](../../tests/test_engineering_checks.py) and
  [Host repair before formal execution](../../tests/runtime/test_dynamic_workflow.py).
  The [sample observation tests](../../tests/runtime/test_verification_probe.py)
  cover live calls, frozen inference, missing evidence and directory cleanup.

- [Python sample replay and draft diagnostics](../guides/dynamic-workflow.md#compare-the-sample-and-formal-model).
  [Runner tests](../../tests/runtime/test_verification_probe.py) and
  [review tests](../../tests/test_behavioral_verification.py) cover independent
  observations, literal registrations, coverage conflicts and independent
  control instructions for custom scores. Retained reviews keep their original
  requirements.

- [Budget and projection follow-up, December 21](../guides/dynamic-workflow.md#compare-the-sample-and-formal-model).
  [Frozen plugin reads](../../tests/runtime/test_expert_plugin.py),
  [scope reads](../../tests/runtime/test_host_read_reuse.py),
  [publication cadence](../../tests/runtime/test_observer_projection_performance.py),
  [public call observations](../../tests/runtime/test_verification_probe.py)
  and [draft feedback](../../tests/test_behavioral_verification.py).
  [Pooled CUDA verification](../../tests/runtime/test_implementation_verifier_g4.py)
  requires real opt-ins for hardware evidence.

- [Independent observations in bounded samples, December 21](../guides/dynamic-workflow.md#compare-the-sample-and-formal-model).
  [Submission handoff](../../tests/runtime/test_dynamic_workflow.py),
  [tool scope](../../tests/runtime/test_host_tools_server.py) and
  [admitted submission limit](../../tests/test_dev_trial.py).

- [Stopped subscription runs, December 20](../guides/runtime-recovery.md#offline-cancellation).
  [Frozen Host closure](../../tests/runtime/test_init_legacy_closure.py),
  [session inputs](../../tests/runtime/test_agent_sessions.py) and
  [reviewed trial continuation](../../tests/test_dev_trial.py).

- [Dispatch at the planning cutoff, December 20](../guides/dynamic-workflow.md#when-planning-ends-during-dispatch).
  [Both deadline crossings](../../tests/runtime/test_dynamic_recovery.py) and
  [revision evidence](../../tests/runtime/test_unselected_batch_revision_host.py).

- [Bounded dev trials, December 20](../guides/dynamic-workflow.md#run-an-authorized-dev-trial).
  [Batch limits](../../tests/test_dev_trial.py), [launch recheck](../../tests/test_bootstrap_gpu_defaults.py),
  [negative examples](../../tests/runtime/test_dynamic_workflow.py),
  [probe attribution](../../tests/runtime/test_verification_probe.py) and
  [report inputs](../../tests/runtime/test_dynamic_recovery.py).

- [Blocked requests and time-limited revisions, December 19](../guides/dynamic-workflow.md#handle-a-blocked-request).
  [Independent peer and closure](../../tests/runtime/test_stage_progress.py),
  [budget and revision](../../tests/runtime/test_dynamic_recovery.py),
  [batch evidence](../../tests/runtime/test_unselected_batch_oracle.py) and
  [replicated readings](../../tests/runtime/test_report_measurements.py).

- [Confirmation and time-limited execution, December 19](../guides/dynamic-workflow.md#confirm-a-selected-screening-result).
  [CPU promotion](../../tests/runtime/test_stage_progress.py),
  [Native completion](../../tests/runtime/test_dynamic_recovery.py) and
  [required sample inputs](../../tests/runtime/test_host_tools_server.py).

- [Dynamic timing and initial coverage, December 19](../guides/dynamic-workflow.md#plan-for-verification-and-queue-time).
  [Historical decisions and pauses](../../tests/runtime/test_dynamic_timing.py),
  [Host replay and admission](../../tests/runtime/test_dynamic_recovery.py) and
  [probe attribution](../../tests/runtime/test_verification_probe.py).

- [Dynamic verifier and synthesis recovery](../guides/dynamic-workflow.md#recover-a-verifier-fixture-on-the-same-candidate).
  [Submission protocol](../../tests/runtime/test_dynamic_delivery.py),
  [Host replay](../../tests/runtime/test_dynamic_recovery.py) and
  [contention](../../tests/runtime/test_stage_scheduling.py).

- [Dynamic scheduling and final report attribution](../guides/dynamic-workflow.md#local-measurements-in-the-final-report).
  [Contention and release](../../tests/runtime/test_stage_scheduling.py),
  [three-expert CPU run](../../tests/runtime/test_stage_progress.py) and
  [published measurements](../../tests/runtime/test_report_measurements.py).

- [Dynamic stage progression and runtime estimates, December 18](../guides/dynamic-workflow.md#advance-from-screening-to-confirmation).
  [CPU stage progression](../../tests/runtime/test_stage_progress.py) and
  [fixture and time checks](../../tests/runtime/test_dynamic_recovery.py).

- [Dynamic verification recovery and closeout, December 17](../guides/dynamic-workflow.md#leave-time-to-finish).
  The Host uses existing probe results, review verdicts and run timestamps.
  [Focused cases](../../tests/runtime/test_dynamic_recovery.py).

- [Project engineering requirements, local known answers and verifier repair routing, November 22](../design/implementation-and-measurement-checks.md).

- [Authoring progress windows, draft checks and recovery, November 21](../guides/shared-evaluation.md).

- [Draft rejection, outcome collection and entrypoint verification, November 20](../qualification.md#submission-recovery-and-entrypoint-verification-2026-11-20).

- [Verifier completion and evidence inputs, November 19](../design/verifier-completion.md).

- [Stage evidence and compact Verifier reports, November 18](../design/stage-evidence-and-review.md).
  Versioned evidence, configuration-search staging, CPU closure, archived review
  replay and [qualification](../qualification.md#stage-evidence-and-compact-verifier-reports-2026-11-18).

- November 16 private MERC foundation activation: CURRENT records the selected
  fixed-infrastructure/open-model boundary. The existing ERC optimization commit
  is now the private Profile's actual source base, using native protected paths
  and existing review/acceptance. Evidence and guide remain private in the main
  checkout under `.local/profile-updates/MERC-fixed-foundation-20261116/` and
  `.local/research-inputs/MERC-fixed-foundation-20261116/`. Source background:
  [readable engineering inputs](../design/readable-engineering-inputs.md).

- [Structured Verifier output, November 15](../design/structured-verifier-output.md):
  ACI 39 / adapter 96 report preflight through existing native output validation,
  compact completion, bounded narrative, precise field errors and active-path
  optimization adoption checks. Native CC/CPU and captured-report replay preserve
  evidence and ownership boundaries. [Qualification](../qualification.md#structured-verifier-output-and-adoption-checks-2026-11-15).

- [Verifier cards and history navigation, November 15](../qualification.md#verifier-cards-and-history-navigation-2026-11-15):
  actual Textual property-collision crash, bilingual navigation repair, scoped
  RPM animation and recorded model names; operator-authorized old-run shutdown
  remains separate from read-only display changes. Evidence is under
  `.local/qualification/observer-cards-20261115/` and the main checkout's
  `.local/repairs/observer-verifier-20261115/`.

- [Readable engineering inputs, November 15](../design/readable-engineering-inputs.md):
  ACI 38 / adapter 95 lossless input pages, separate memory storage/reading
  budgets, captured-input replay and an isolated ERC optimization revision.
  Existing research remains frozen; private MERC reference inputs apply to
  subsequent runs. G1 reconciliation: 9,013 passes / 245 skips; public checks:
  397 passes / one skip. Evidence is under `.local/qualification/readable-engineering-20261115/`.
  [Qualification and CPU-only limits](../qualification.md#readable-engineering-inputs-and-training-efficiency-2026-11-15).

- [Probe GPU reservation cleanup, November 15](../qualification.md#probe-gpu-reservation-cleanup-2026-11-15):
  closed probe and unopened queue cleanup through existing owner keys, no frozen
  runtime mutation; authorized live recovery and a scoped temporary compatibility
  helper. Twenty new regressions, 158 affected checks and 388 public passes;
  subsequent dev/main commit and push are authorized.

- [Verified engineering recall and probe recovery, November 15](../design/verified-engineering-memory.md):
  ACI 37 / adapter 94 short guidance, bounded paired measurements, same-owner
  evidence inputs, native deadline propagation, compact verification and CC
  window compatibility. Dev/main publication authorized; existing research stays
  unchanged. [Checks and limits](../qualification.md#verified-engineering-recall-and-probe-recovery-2026-11-15).

- [Verifier reliability and efficiency optimization, November 14](../design/implementation-verifier-optimization.md):
  user-approved P0/P1 implementation after Flash/Pro sampling. Native prompt and
  reference consistency,
  real Profile-driven correction tests, requested versus actual model parameters,
  dynamic probe assertions and coverage, and shared per-expert failure attribution.
  ACI 35 / adapter 93 retain lifecycle 13 and legacy report reading. Engineering
  checks pass after seven original G1 failures and 67 affected rechecks, with
  8,997 passes / 163 skips reconciled. Native CPU/CUDA closure, retained-run
  parity, bounded history and 220-file packaging pass; no additional paid calls.
  Preserve the 8 USD unknown-cost reservation. Retained research and private
  Profiles remain read-only.
  [Evidence](../qualification.md#implementation-verifier-reliability-and-efficiency-2026-11-14).

- [Flash author / Pro verifier samples, November 14](../qualification.md#flash-author-and-pro-verifier-samples-2026-11-14):
  eight user-authorized calls; compact Flash code passes independent CPU checks,
  native Pro recognizes an injected defect but fails report admission. Native
  fixture omitted template correction opportunities; do not blame production
  correction. A compact-input experiment closes actual probe/evidence review.
  Native model configuration and probe/report limitations remain; preserve the
  combined 8 USD unknown-cost reservation and original failed samples.

- [Direct CC verifier samples, November 14](../qualification.md#direct-cc-verifier-capability-samples-2026-11-14):
  user-authorized follow-up finds two seeded defects without false blockers on
  two controls, but all four first reports fail semantic admission. Generated
  probes expose additional quality gaps. Direct CC sampling does not qualify
  production correction/evidence review. The 4 USD cohort is fully reserved;
  retain both the previous 504 and new unknown-cost allocations.

- [Code implementation verifier, November 14](../design/dynamic-experiment-verification.md):
  the static execution-check feature is reverted on dev/main. The independent
  verifier checks code, not hypotheses; the draft adds explicit init model choice,
  Grounding-style TUI/Web cards, per-expert findings and delivery, scoped sessions,
  source/authority boundaries, shared observer projections and bounded cost.
  The user subsequently approved implementation and dev/main publication. Existing research and
  Profiles stay unchanged. ACI 34 / adapter 92 / lifecycle 13 are implemented;
  engineering qualification passes, while the provider-504 real-model sample
  remains unqualified with its cost reservation retained.
  [Implementation checks](../qualification.md#independent-implementation-verifier-2026-11-14) /
  [rollback checks](../qualification.md#execution-checks-rollback-2026-11-14).

- [Long-running Host, November 13](../design/long-running-host.md):
  indexed pending execution recovery, phase slices and tool fairness, bounded
  read-cache retention, disposable audit/view workers and canonical provider
  history compaction. Fresh roots only; existing research remains unchanged.
  [Validation](../qualification.md#long-running-host-2026-11-13).

- [Expert roster limit removal, November 10](../design/expert-roster-limit-removal.md):
  nonempty unique rosters without a fixed ceiling, independent capacity/budgets,
  recent-repair compatibility, larger-roster CPU/native closure and dev/main publication.
  [Validation](../qualification.md#expert-roster-limit-removal-2026-11-10).

- [Status query responsiveness, November 10](../design/status-query-responsiveness.md):
  bounded read-only transport, explicit snapshot freshness, sole-writer command
  queue, transaction-invalidated derived history and lightweight phase labels.
  [Validation](../qualification.md#status-query-responsiveness-2026-11-10).

- [Live GPU selection and automatic initialization, November 8](../design/live-gpu-selection.md):
  all-accessible-device managed defaults, independent initial run selection,
  lifecycle v12 selection replay and dispatch audits, pending-request changes,
  active-job drain and TUI/Web/CLI controls. Dev/main publication and bilingual
  README feature updates are authorized; production pools and retained runs are
  unchanged. [Validation](../qualification.md#live-gpu-selection-and-automatic-initialization-2026-11-08).

- [Measurement and adjudication consistency, November 6](../design/measurement-adjudication-consistency.md):
  ACI 33 explicit strict/inclusive local measurement operators, legacy wire
  compatibility, exact terminal-tip references and same-invocation semantic
  correction using existing Host admission. No verdict rewriting, retry-policy
  increase or retained-run migration. Dev/main publication is authorized.
  [Validation](../qualification.md#measurement-and-adjudication-consistency-2026-11-06).

- [Runtime preparation and observation, November 5](../design/runtime-observation-recovery.md):
  per-task retry semantics, pinned reachable Git history, explicit final-failure
  labels, resumable bounded trend inspection and actionable briefing chart health.
  User authorizes dev commit/push and corresponding public main synchronization;
  retained runs remain read-only.
  [Validation](../qualification.md#runtime-preparation-and-observation-2026-11-05).

- [OpenAlex conference types, November 4](../qualification.md#openalex-conference-types-2026-11-04):
  reproduced provider HTTP 400, canonical outgoing conference type and response
  normalization, legacy input compatibility and unchanged Crossref vocabulary.
  Exact original metadata query succeeds. November 5 authorizes dev commit/push
  and corresponding main publication; retained runs stay unchanged.

- [Incremental experiment execution, November 4](../design/incremental-experiment-execution.md):
  ACI 32 staged evidence, explicit read-only publication inputs, completed-unit
  reuse, partial technical repair and source comparisons through analysis.
  No monitor/UI work, private Profile rewrite or retained-run migration.
  [Validation](../qualification.md#incremental-experiment-execution-2026-11-04):
  full G1 plus affected rechecks, final CPU/native closure, retained cohort and
  installed package/bundle checks; original failures remain available.

- [Research-round limit removal, November 4](../design/research-round-limit-removal.md):
  ACI 31 removes the fresh-run ceiling, rejects the removed Profile field,
  preserves progress and independent budgets, and retains historical replay.
  User authorizes dev/main publication; existing research remains read-only.
  [Validation](../qualification.md#research-round-limit-removal-2026-11-04):
  8,683 reconciled passes/242 skips, actual five-round CPU continuation and
  experiment-budget stopping, clean native closure, five unchanged retained
  roots, 206-file packaging and 131 public passes/one CUDA skip.

- [GPU sharing and execution recovery, November 4](../design/gpu-sharing-and-execution-recovery.md):
  ACI 30 budget-based sharing, partial-peak lower bounds, pressure protection,
  owned Xid diagnosis, existing node recheck and separate finite recovery limits.
  User authorizes dev/main publication; retained research stays read-only.
  [Validation](../qualification.md#gpu-sharing-and-execution-recovery-2026-11-04):
  8,657 reconciled passes/242 skips, seven native CPU scenarios, real GPU sharing
  and capacity waiting, five unchanged retained roots and 206-file packaging.

- [Configuration studies, October 31](../design/configuration-studies.md):
  finite validation comparisons, partial search and retry coverage, configuration
  correspondence, task-declared sharing, bound helper/guidance and independent
  plugin byte limits. Profiles and old research remain unchanged; future synthesis
  is deferred. [Validation](../qualification.md#configuration-studies-and-expert-guidance-2026-10-31):
  8,608 reconciled passes/239 skips, native closure, unchanged three-root cohort,
  1,685 artifacts and 204-file packaging parity. Dev/main publication authorized.

- [Framework input and completion repairs, October 30](../design/framework-input-and-completion-repairs-2026-10-30.md):
  bounded UTF-8 diagnostic tails, request-local incomplete transport, ordinary
  correction after prior acceptance and actual CLI/writer/reader integration
  guidance. [Validation](../qualification.md#framework-input-and-completion-repairs-2026-10-30):
  seven reproduced failures, 481 affected checks, two native Host/CPU closures,
  read-only original-log replay and 201-file installation parity. Dev publication
  followed by public main synchronization is authorized; retained runs/plugins
  stay unchanged and full G0–G5 qualification is not renewed.

- [Stable run trends and custom intervals, October 30](../design/issue-report-evidence.md#stable-inspection-and-custom-time-intervals-2026-10-30):
  fixed metric geometry, local start/end filtering of existing buckets and
  retained point/range/draft state. [Validation](../qualification.md#stable-run-trends-and-custom-intervals-2026-10-30):
  three reproduced browser failures, final 18 focused checks passing and
  desktop/mobile visual inspection. Frontend-only, mirrored locally to main;
  page reload loads the change without restarting research or the observer.
  The follow-up replaces point scrubbing with a two-ended, draggable time window
  over a full-run RPM overview. Touch/keyboard/input synchronization, reset,
  fractional boundaries and coarsened refresh pass 21 focused checks. Combined
  dev commit/push and public main sync are authorized with the expert cards below.

- [Expert skill cards and trends, October 30](../design/experiment-methods-and-skill-observation.md#expert-cards-and-version-trends-2026-10-30):
  separate owner capture, calls and timelines; same-context version rates with
  missing-sample gaps, accepted-update markers and retained detail links.
  [Validation](../qualification.md#expert-skill-cards-and-trends-2026-10-30):
  202 regressions, translation invariant and actual retained-payload browser
  replay pass; desktop/mobile inspected. Dev/main publication is now authorized;
  existing research and monitor processes remain unchanged.
  Card-local pagination supersedes the shared-pager visibility follow-up:
  ten records per owner, lazy loading, separate pending/error/page state and
  retained position. Latest 16 focused checks and actual role-page reads pass.

- [Performance guidance delivery, October 30](../design/research-workflow-skill.md#performance-guidance-delivery-and-handoff-2026-10-30):
  direct bound-reference delivery for experiment design, execution and analysis;
  measured/pending/non-applicable handoff in existing notes, effective DataLoader
  configuration, bounded comparisons and existing plugin/context lifecycle.
  [Validation](../qualification.md#performance-guidance-delivery-2026-10-30):
  297 reconciled focused passes, two native CPU closures, 201-file installation
  parity. Dev publication and public main sync authorized; live runs unchanged.

- [CUDA sandbox initialization, October 29](../qualification.md#cuda-sandbox-initialization-repair-2026-10-29):
  minimal NVIDIA module-state mounts, grant-identity/context/allocation checks,
  bounded failure before workload entry, retained-profile audit compatibility,
  three-A100 validation and focused dev regression reconciliation. Publication is
  authorized for dev/main; the user retains manual research restart.

- [Observer closing, report consistency and skill follow-up, October 26–27](../design/run-followup-repairs-2026-10-26.md):
  actual shared-acceptance closing, explicit Process/report consistency and
  lifecycle/version-separated skill evidence. October 27 adds complete bounded
  summaries, native rejection stages, exact ordinary repair predecessors and
  per-version owner-background observations. Private skills, automatic target
  attribution and new preflight interfaces remain outside scope. Final full G1
  plus the TUI timing-fixture repair reconciles 8,574 passes/159 skips, with all
  15 retained audits unchanged and 199 installed runtime files matching source.
  Dev commit/push is authorized.
  [Latest validation](../qualification.md#framework-follow-up-2026-10-27) /
  [earlier phases](../qualification.md#observer-closing-report-consistency-and-skill-follow-up-2026-10-26).

- [Same-init offline legacy closure, October 24](../design/init-pool-dependency-recovery.md#legacy-closure-inside-the-same-init-october-24-follow-up):
  distinct exact authorization, original-bundle administrative closure and
  automatic pool/new-run continuation. No model calls or invented report;
  303 focused runtime passes and clean original Oracles on disposable overlays.
  Publication is authorized for dev and for folding the public counterpart into
  main's existing pool-recovery commit, retaining subsequent changes.
  The publication-only /tmp source reproduction is repaired with a read-only
  package bind; 16 dev and 82 public-overlay checks pass, retaining the failure.
  [Evidence and limits](../qualification.md#same-init-offline-legacy-closure-2026-10-24).

- [Init question-tool dispatch, October 24](../guides/initialization.md):
  call built-in AskUserQuestion directly; an empty deferred-tool search does not
  establish absence. Same-session recovery reuses generated questions. 57 focused
  checks pass; no live-model retry or existing-run change. Original evidence stays
  in CC session `6e50fab7-4230-44d6-a34c-124c3782df26` and
  `.local/autoresearch-init/inspect-01.json`.

- [Qualification completion, October 24](../qualification.md#qualification-completion-2026-10-24):
  **bounded G0–G5 pass** after authorized follow-up; runtime remains `8f8221c`.
  Fresh full G1 plus fixture repairs reconciles 8,524 passes/159 skips; all
  original failures remain. Fresh seven-case G3, new ordinary G4 shared overlap,
  unchanged 14-root G2 and completed G5 evidence close the declared scope.
  CLI total 10.8409512 USD, no new paid calls or retained-run writes. Publication
  is authorized to dev, then the corresponding public validation note on main.

- [Run-local skill outcomes and follow-up, October 24](../design/experiment-methods-and-skill-observation.md#run-local-skill-outcomes-and-follow-up-2026-10-24):
  per-owner bound/called version cohorts, existing reliability metrics, original
  failure/proposal evidence and later diagnostic recurrence. Bounded ordinary
  inputs and reports carry unresolved lessons without a second issue database,
  a new evolution trigger or score-driven version selection. Implemented with
  8,518 reconciled offline passes/159 skips, real native/CPU closure, installed
  package parity and read-only retained-expert replay; original failures remain.
  [Validation](../qualification.md#run-local-skill-outcomes-and-follow-up-2026-10-24).
  Publication scope is dev and corresponding public code/user guides on main.

- [Init pool dependency recovery, October 24](../design/init-pool-dependency-recovery.md):
  exact cancellation review, original frozen Host closure before pool maintenance,
  non-secret launch inputs in CREATED and global concurrency review. Preserves
  live ownership, original budgets, immutable versions and explicit legacy blocks.
  [Validation](../qualification.md#init-pool-dependency-recovery-2026-10-24) records
  351 focused runtime passes, socket-path failures and passing follow-ups, real
  CPU/native CC closure, clean Oracles and read-only retained-run limits.

- [Provider-stream I/O and history performance, October 18](../design/provider-stream-io-and-history-performance-2026-10-18.md):
  implemented bounded asynchronous provider copies, live-observation finalization,
  shared history reads and reference sorting, using existing fields and validators.
  Records silent-stream metadata and cached terminal-state regressions, initial
  full-check failures, real Host/CPU closure and synthetic performance limits.
  [Validation](../qualification.md#provider-stream-io-and-history-performance-2026-10-18)
  also covers reflected-credential redaction and explicit unmet performance targets.
  Full G1 plus focused fixture repairs reconciles 8,468 passes/159 skips, with
  original failures retained; 11 final G3 samples and installed CPU smoke pass.
  No current-run mutation, new retry,
  paid/GPU qualification or main changes. October 19 publication scope is dev only.

- [Recovered interaction evidence, October 17](../design/interaction-evidence-repair-2026-10-17.md):
  a failed execution followed by a successful repair is valid cumulative evidence.
  Production and independent audit readers preserve every binding check and
  require a comparable cited result, without qualifying failures alone.
  [Validation](../qualification.md#recovered-evidence-reader-repair-2026-10-17)
  retains pre-fix failures, real CPU/Observer/publication closure, unchanged
  historical audits, current-run read-only replay and public-package checks.
  Full-check follow-up distinguishes cached native API messages from events and
  aligns README navigation checks with the existing detailed naming guides.
  Existing frozen runs are not upgraded or resumed.

- [Benchmark workspace guidance, October 16](../../profiles/README.md#create-a-local-topic):
  reuse a suitable existing benchmark via runtime.target_repo, with runnable
  baselines and consistent evaluation; paired guidance in README and configuration
  fields. Local checks: `.local/analysis/benchmark-workspace-docs-20261016/`.

- [README terminology and readability, October 16](../../README.md):
  paired English/Chinese explanations and simpler monitoring descriptions; main
  retains one `v0.0.1` root commit, and dev keeps its development history.
  Local checks: `.local/analysis/readme-polish-20261016/`.

- [Dev documentation alignment, October 16](../../CONTRIBUTING.md#documentation-maintenance):
  selectively reuse main's user-facing improvements while preserving development
  history, qualification and runtime boundaries. [Bilingual index](../README.md),
  [configuration fields](../../config/README.md) and
  [Profile development notes](../../profiles/README.md#developer-notes) cover the
  preparation-first flow and compatibility. Evidence is local at
  `.local/analysis/dev-docs-alignment-20261016/`; no new candidate qualification.

- [Qualification repairs, October 16](../design/qualification-repairs-2026-10-16.md):
  bounded Oracle producer/reader fixes, exact current G4 history/session checks,
  reused execution candidate projection and batch-bound adjudication inputs;
  [recheck evidence](../qualification.md#qualification-repairs-and-recheck-2026-10-16)
  preserves two full offline failures and affected-case repairs, clean current G2
  findings except 11 known historical parser differences, completed shared/native
  G4. [Completed bounded qualification](../qualification.md#completed-bounded-qualification-2026-10-16)
  retains local/GPU closure replays and the failed common report; the one approved
  8 USD / 1,200-second common retry passes the whole qualifier in 923.89 seconds,
  with all 12 Attempts successful, clean Oracle and no residue. Existing reviewed
  allocation now reaches the Profile in both fixture entry paths. Complete offline
  coverage plus refresh: 8,404 pass / 159 skips. Current cohort accounts
  11.4783592 USD including the original 2 USD unknown; no further paid retry.
  Old costs, historical findings and run data remain unchanged.

- [Full dev qualification, October 16](../qualification.md#full-dev-qualification-2026-10-16):
  frozen `8579de8`, complete offline selection, ten retained read-only comparisons,
  independent closure counts, reproduced OOM/parser audit disagreements and GPU
  fixture failures. All three bounded paid samples fail; 27 Agents close without
  experiments, accounting is 4.6981888 USD reported + 6 USD unknown reservations.
  Final NO-GO; no full promotion or production repair is claimed.

- [Optional GPU telemetry audit](../design/experiment-methods-and-skill-observation.md#optional-gpu-telemetry-audit-repair-2026-10-16):
  strict optional device fields in the existing Oracle, preserved resource/ownership
  checks and unchanged retained runs. [Validation](../qualification.md#optional-gpu-telemetry-audit-2026-10-16)
  records 44 retained findings resolved by read-only audit, focused counterexamples,
  native CPU closure and the explicit network/restart scope exclusion.

- [Computation efficiency guidance](../design/experiment-methods-and-skill-observation.md#computation-efficiency-guidance-2026-10-13):
  conditional profiling and compute optimization within research-workflow,
  task-specific equivalence and bounded time/memory comparisons; no new skill,
  resource policy or mandatory optimization phase. [Validation](../qualification.md#computation-efficiency-skill-guidance-2026-10-13)
  covers shared seed delivery, retained-version isolation, native CPU closure
  and package parity, without claiming measured training gains.

- [Version-aware execution repair observations](../design/authoring-failures-and-resource-review.md#2026-10-13-version-aware-execution-repair-observations):
  separate initial experiments, scientific iterations and execution repairs using
  accepted node identities and admitted budgets. Web/TUI retain recovered and
  historical evidence without inferring convergence. Legacy thresholds and Host
  controls remain. [Validation](../qualification.md#execution-repair-observations-2026-10-13)
  includes retained-bundle version comparison, read-only replay, browser checks,
  native multichain/repair closure and candidate qualification.

- [Host history and runtime verification cost](../design/run-closure-repairs-2026-10-12.md#host-history-and-runtime-verification-cost-2026-10-13):
  committed STATUS/retry reuse, current-clock/live overlays and disposable verified
  runtime identity, with explicit invalidation and private-setting boundaries.
  [Validation](../qualification.md#host-history-and-runtime-verification-latency-2026-10-13)
  retains cold/warm growth samples, native closure, the synchronized restart
  fixture, full G1/correction reconciliation, modal child-lifecycle repair and
  remaining first-after-write cost. Existing Hosts are not upgraded.

- [History growth and observation latency](../design/run-closure-repairs-2026-10-12.md#history-growth-and-observation-latency):
  cache-only polling, bounded background evidence reads, nested-budget accounting
  and one-pass trace decoding; keeps unknown coverage and freshness truthful.
  [Validation](../qualification.md#historical-evidence-off-the-polling-path-2026-10-12)
  separates the measured display improvement from still-unbounded Host tick work.

- [Busy Host activity observations](../design/run-closure-repairs-2026-10-12.md#web-activity-observation-during-busy-host-work):
  bounded background STATUS allowance, nonblocking HTTP and truthful RPM/activity;
  [validation](../qualification.md#busy-host-activity-observations-2026-10-12)
  retains both recovered live samples and longer Host timeouts. Reopen observers,
  preserving the active research Host and frozen run.

- [Retry reconstruction and shutdown repairs](../design/run-closure-repairs-2026-10-12.md#recovery-and-qualification-follow-up):
  full-prompt resume headroom, rejected Grounding archives, traceback tails,
  late TUI refresh and terminal projection drain; reuses existing validators.
  [Validation](../qualification.md#retry-reconstruction-and-shutdown-repairs-2026-10-12)
  closes the earlier 29-failure backlog with focused native CPU recovery,
  a green full G1, independent residue counts and package parity, preserving
  preceding red results and explicit paid/GPU limits.

- [Research execution and closure repairs](../design/run-closure-repairs-2026-10-12.md):
  retained MERC parser sentinels, shared API cooldown churn, patched imports,
  DESIGN deadlines, resource feedback, report counts and End-run dismissal.
  [Validation](../qualification.md#research-execution-and-closure-repairs-2026-10-12)
  separates historical read-only replay, actual CPU/native closure, package
  checks, full-suite failures and the limits of authoring guidance.

- [Streaming transport limits](../design/agent-output-preflight.md#streaming-transport-and-progress-events-2026-10-11):
  retained GLM progress inflation and cumulative SSE limit, exact count-only
  filtering, independent bounded wire capacity and local terminal diagnostics.
  [Validation](../qualification.md#streaming-transport-limits-2026-10-11) separates
  read-only replay, complete native CPU publication and capped failure closure.
  [PR #7 merge review](../qualification.md#pr-7-merge-review-2026-10-11) records
  shared-provider scope, full-suite baseline failures and final package checks.

- [Pool inspection in the research shell](../design/init-managed-gpu-pool-lifecycle.md#2026-10-10研究-shell-中的配置读取与菜单乱码):
  reproduced cwd permission failure, narrow systemd fallback with live UID/argv
  checks, precise diagnostics and existing-hook question text cleanup.
  [Validation](../qualification.md#pool-inspection-in-the-research-shell-2026-10-10)
  separates read-only production replay, native CPU closure and remaining limits.

- [Managed-pool init review](../design/init-managed-gpu-pool-lifecycle.md#2026-10-10配置差异与已退役运行的历史登记):
  explicit reserve differences, full-pool versus run subset, missing-owner detail,
  per-maintenance retirement assertions and preserved dependency checks/history.
  [Validation](../qualification.md#managed-pool-init-review-2026-10-10) records fixed
  questions, real socket/SQLite/native Host/CPU closure and production read-only limits.

- [Authoring recovery and resource review](../design/authoring-failures-and-resource-review.md):
  bounded DESIGN checks/device-smoke handoff, deadline advice, exact parser-field
  feedback, native rejection preservation, separate node-failure UI and readable
  GPU reserve/pool precedence. [Validation](../qualification.md#authoring-recovery-and-resource-review-2026-10-10)
  records native recovery/CPU closure, browser checks and retained-run boundaries.

- [CC context-window acquisition](../design/context-management-and-recovery.md#cc-窗口获取与隔离运行传递2026-10-10):
  selected settings/environment, automatic working ceilings, bounded model
  metadata, isolated CC propagation and shared UI/relay limits; preserves explicit
  caps, reserves, reader inheritance and retained requests. [Validation](../qualification.md#cc-context-window-acquisition-2026-10-10)
  covers actual CC rules and suffix normalization, Host/reader/CPU closure,
  recovery, bilingual UI, metadata failures and package parity.

- [Latest-measured context capsules](../qualification.md#latest-measured-context-capsules-2026-10-10):
  number/fill share the latest measurement; fixed compaction slot, explicit
  effective-ceiling denominator and separate input allowance. This supersedes
  the historical-value/empty-bar presentation, preserving backend separation.

- [Streaming zero input observation](../design/context-management-and-recovery.md#流式输入用量的临时零值2026-10-10):
  shared context projection keeps incomplete zero unknown, with separate prior
  usage and estimates in Web/TUI. [Validation](../qualification.md#streaming-zero-input-observation-2026-10-10)
  records 333 passing cases, GLM/MiMo replay and unchanged running services.
  [Capsule follow-up](../qualification.md#context-capsule-text-visibility-2026-10-10)
  fixes wrapped/clipped numbers and verifies actual glyph visibility.

- [GPU release replay and Host responsiveness](../design/gpu-capacity-and-resource-replanning.md#9-重复释放与-host-响应延迟2026-10-10):
  existing RELEASED rows skip redundant scheduling; queue progress and ownership
  checks remain. [Validation](../qualification.md#gpu-release-replay-and-host-responsiveness-2026-10-10)
  records the original timeout, bounded Host/socket latency, 236 focused checks
  and unchanged live runs/shared pool; deployment uses existing maintenance rules.

- [DeepSeek and GLM error recovery](../design/context-management-and-recovery.md#2026-10-10deepseek-与-glm-错误覆盖):
  official endpoint/business-code selection, operator-only account restrictions,
  zoned reset times and existing journal/traffic recovery; no extra init questions.
  [Validation](../qualification.md#deepseek-and-glm-error-recovery-2026-10-10)
  records 650 focused/native cases, three CPU closures and fixture timing repair.

- [Local provider rules and scheduled recovery](../design/context-management-and-recovery.md#2026-10-10本地错误规则与一次性定时重试):
  endpoint/response-based rules, no init questions or probes, one Host-owned TUI
  appointment through the existing journal, local times and unchanged budgets.
  [Guide](../guides/provider-recovery.md#local-provider-rules-and-scheduled-retries) /
  [validation](../qualification.md#local-provider-rules-and-scheduled-recovery-2026-10-10).

- [Window quota recovery and local retry times](../design/context-management-and-recovery.md#2026-10-09窗口额度恢复与本地重试时间):
  explicit hourly renewal uses existing transient backoff; ordinary auth/quota
  controls remain. TUI local offsets, actual relay/Host/CPU evidence and baseline
  G1 failures are recorded in [qualification](../qualification.md#window-quota-recovery-and-local-retry-times-2026-10-09).

- [Independent paper reading methods](../design/tool-guided-reading-and-parallel-proposals.md#11-独立阅读的方法与深度2026-10-09):
  shared reading method, task/discipline commissions, screening/targeted/close
  reading and owner synthesis through existing interfaces; new runs only.
  [Guide](../guides/reading-and-proposals.md#reading-method-and-depth) /
  [104 focused/native checks and limits](../qualification.md#independent-paper-reading-methods-2026-10-09).

- [Literature routing and query recovery](../qualification.md#literature-routing-and-query-recovery-2026-10-09):
  opt-in automatic routing, exact direct/proxy overrides, actual route diagnostics,
  bounded expert query repair, explicit init model choice and Grounding semantic
  counterexamples. [Design](../design/institutional-literature-access.md#run-comparison-repairs--2026-10-09)
  / [configuration](../guides/institutional-access.zh-CN.md#检索后备与可选服务器代理).

- [Experiment methods and skill observation](../design/experiment-methods-and-skill-observation.md):
  invocation-file output handoff, current-design performance methods, owner-local
  skill evolution, optional device telemetry and Web usage/evolution projections.
  [User guide](../guides/research-workflow.md#expert-skill-library) /
  [501 focused checks and qualification limits](../qualification.md#experiment-methods-and-expert-skill-library-2026-10-09).

- [Experiment metric and GOAL notifications](../qualification.md#experiment-metric-and-goal-notifications-2026-10-08):
  first measurement versus strict group improvement; scope, values and experiment
  threshold without inferred GOAL success; independent verdict titles and unchanged
  event cursors. [Configuration](../guides/notifications.md#experiment-metrics-and-goal-verdicts--实验指标与-goal-判定).

- [Selected-paper discovery and acquisition observations](../qualification.md#selected-paper-discovery-and-acquisition-observations-2026-10-08):
  historical batch 429 replay, source selection hints and truthful retrieval-route
  metadata; 479 distinct checks, 25 fixed replays and two native Host/reader/CPU
  closures. [Design](../design/institutional-literature-access.md#selected-paper-discovery-after-locator-failure--2026-10-08).

- [Springer Nature institutional entry](../qualification.md#springer-nature-institutional-entry-2026-10-08):
  unified selection and article routes, unchanged institution-finder URL, legacy
  aliases and conflict handling; current eight-entry catalog and focused validation.
  [Design](../design/institutional-access-preparation.md#springer-nature-统一机构入口2026-10-08).

- [Deterministic init and research source boundary](../qualification.md#deterministic-init-and-research-source-boundary-2026-10-08):
  fixed bilingual questions and raw-answer conversion, all-publisher iteration
  under the existing tab limit, read-only research shell source mounts, native
  CPU closure, installation parity and outstanding environment qualification.
  [Design and enforcement justification](../design/institutional-access-preparation.md#确定的-init-交互与研究源码隔离2026-10-08).

- [Grounding completion and recovery](../qualification.md#grounding-completion-and-recovery-2026-10-08):
  scientific/framework test separation, existing schema view, retained authoring
  helpers, recent-work continuation and deadline advice; original/fixed replay,
  environment-limited native qualification and unchanged retained runs.
  [Design](../design/research-workflow-skill.md#grounding-completion-and-recoverable-authoring-2026-10-08).

- [Development run evidence extraction](../qualification.md#development-run-evidence-extraction-2026-10-08):
  reusable private diagnosis/regression evidence remains after the authorized
  deletion of 32 old run roots and their notification roots; completed space
  measurements, preserved failures, unavailable full historical G2 replay, and
  current-candidate qualification gaps.

- [Mixed usage accounting and temporary provider failures](../qualification.md#mixed-usage-accounting-and-temporary-provider-failures-2026-10-08):
  exact model/cost/wire reconciliation, empty SSE context/recovery exclusion,
  existing transient backoff for upstream 5xx; original replay and native CPU
  closure, with explicit final sandbox/qualification limits.
  [Design](../design/context-management-and-recovery.md) and
  [operator guidance](../guides/provider-recovery.md).

- [Telegram templates and twelve-hour briefings](../qualification.md#telegram-templates-and-twelve-hour-briefings-2026-10-07):
  Profile report language, spaced event entries, elapsed footer; scheduled summary
  reuses existing projections/cursor, optional bounded PNG and original retries.
  [Configuration and delivery limits](../guides/notifications.md).

- [Runtime trends and default issue attachments](../qualification.md#runtime-trends-and-default-issue-attachments-2026-10-07):
  read-only interval/request projections, interactive Web charts, automatic
  anonymous JSON/CSV exports, existing relay capture and explicit missing data.
  [Design](../design/issue-report-evidence.md#runtime-trends-2026-10-07).

- [Experiment supply and memory feedback](../qualification.md#experiment-supply-and-memory-feedback-2026-10-07):
  actual batch widths for proposals/managers, retained attributed lower bounds
  without weaker calibration, incremental implementation and scoped reuse.
  [Design](../design/research-workflow-skill.md#experiment-supply-and-memory-feedback-2026-10-07)
  distinguishes tested Host/native closure from unmeasured real-model/GPU gains.

- [Responsive observer polling](../qualification.md#responsive-observer-polling-2026-10-07):
  shared background refresh, truthful cached-data age, conditional/compressed
  replies and independent details; [user guidance](../guides/runtime-recovery.md#web-observation-freshness).

- [PR 5 incomplete scientific coverage](../qualification.md#pr-5-incomplete-scientific-coverage-2026-10-07):
  Profile-owned classification, raw/accepted result distinction, unchanged
  iteration boundary and real Host/CPU closure; [configuration](../guides/research-workflow.md#incomplete-component-comparisons).

- [Concurrency observations and result-first dispatch](../qualification.md#concurrency-observations-and-result-first-dispatch-2026-10-07):
  independent occupancy, actual admission reasons, handoff visibility and
  result-first expert rotation; retained Hosts keep their original runtime.

- [Compact Agent and experiment tile icons](../qualification.md#compact-agent-and-experiment-tile-icons-2026-10-07):
  equal-size robot/clock SVG suffixes, exact RPM tooltips and accessible labels,
  with existing pulse appearance, timing and observation boundaries preserved.

- [Web pulse appearance refinement](../qualification.md#web-pulse-appearance-refinement-2026-10-07):
  user-preferred original size, opacity and halo without scaling; retain the
  accepted RPM frequency curve and browser-owned phase continuity.

- [Web pulse visibility and continuous animation](../qualification.md#web-pulse-visibility-and-continuous-animation-2026-10-07):
  larger lights with synchronized core/halo brightness, a gentler RPM curve,
  browser-owned phase continuity across polls, card redraws and rate changes.

- [Grounding card reliability and faster pulses](../qualification.md#grounding-card-reliability-and-faster-pulses-2026-10-06):
  existing scoped metrics on Web/TUI, Grounding-only evidence filters including
  readers, faster RPM animation with retained main/child hierarchy and stale guards.

- [Model request pacing and automatic recovery](../qualification.md#model-request-pacing-and-automatic-recovery-2026-10-06):
  shared per-run/per-model admission, automatic transient-429 recovery, open-Agent
  response confirmation, coalesced manual retry, local-queue isolation, independent
  Grounding cards and exact child/aggregate Web RPM/pulse semantics.
  [Configuration and limitations](../guides/provider-recovery.md#run-rpm-and-request-concurrency)
  distinguish the run's allocation from account RPM/TPM; retained runs are unchanged.

- [Telegram route visibility and local configuration](../qualification.md#telegram-route-visibility-and-local-configuration-2026-10-06):
  explicit private proxy binding, fixed init notice and observed transport route;
  retained runs keep their binding, live recovery and full G1 have socket limits.

- [Institutional panel route wording](../qualification.md#institutional-panel-route-wording-2026-10-06):
  TUI/Web distinguish institutional selection from public/OA availability;
  bilingual labels and queue scope, no retrieval policy change.

- [Explicit init publisher selection](../qualification.md#explicit-init-publisher-selection-2026-10-06):
  existing missing-choice/argv flow requires interactive publisher selection;
  ACM is offered, recommendations are not answers, no persistent confirmation.
  [Design](../design/institutional-access-preparation.md#init-出版社候选名单必须交互确认2026-10-06).

- [Program-owned init review and launch](../qualification.md#program-owned-init-review-and-launch-2026-10-06):
  prepare/review/explicit Start now over one existing controller; fixed projection,
  no LLM policy merge or notification reader. Real Host/CPU closure passes, while
  full G1 has socket restrictions and physical Windows acceptance is outstanding.
  [Design](../design/institutional-access-preparation.md#程序负责-init-收尾与显式启动2026-10-06).

- [Reused client status-query session](../qualification.md#reused-client-status-query-session-2026-10-06):
  confirmed timeout-driven helper closure; fresh scoped requests over one SSH
  session, no cached liveness, bounded recovery and owned cleanup. Local process
  checks pass; socket restrictions block real SSH/Host/Windows qualification.
  [Design](../design/institutional-access-preparation.md#复用-ssh-状态查询会话2026-10-06).

- [Windows helper exit diagnostics](../qualification.md#windows-helper-exit-diagnostics-2026-10-06):
  private bounded local logs/Status, primary and cleanup causes, review/outage
  distinction, exact preparation-to-CREATE handoff and safe watch stderr.
  [Design](../design/institutional-access-preparation.md#单运行助手退出诊断与交接修复2026-10-06)
  keeps the original single-run authority; first incident attribution and physical
  Windows acceptance remain explicitly unproven.

- [Single-run clients and power-loss cleanup](../design/institutional-access-preparation.md#单运行客户端与断电退出2026-10-05):
  exact existing run/create scope, legacy discovery refusal, in-memory preparation
  retry/handoff, one-shot Windows ownership and bounded offline exit. Operators
  use the updated [Windows guide](../guides/institutional-access.zh-CN.md).
  [Qualification](../qualification.md#single-run-windows-client-lifetime-2026-10-05)
  separates full offline, final deadline correction, real SSH/Chromium and
  installation evidence from pending physical Windows acceptance.

- [Combined GPU, observer and tutorial integration](../qualification.md#gpu-reserve-observer-and-tutorial-integration-2026-10-05):
  current-source integration checks and compact token lower-bound rounding repair.

- [Independent search, optional routing and accounting](../qualification.md#independent-search-optional-routing-and-accounting-2026-10-05):
  bounded Crossref keyword fallback, exact-domain private proxy configuration,
  truthful primary/backup observations, corroborated CC fallback usage and G1
  workstealing. Native reader/CPU/accounting closure and complete-selection
  reconciliation; [configuration](../guides/institutional-access.md).

- [Network deadlines and unattended recovery](../qualification.md#network-deadlines-and-unattended-recovery-2026-10-05):
  disposable DNS/HTTPS workers, cancellation/reaping, retained successful PDFs,
  shared coverage/retrieval cooldown and automatic 15-minute transient recovery.
  Native six-failure/reader/CPU closure and bilingual observer states;
  [operator behavior](../guides/provider-recovery.md#literature-service-recovery).

- [Publisher challenges and Semantic Scholar recovery](../qualification.md#publisher-challenges-and-semantic-scholar-recovery-2026-10-05):
  early challenge closure, preserved direct/fallback reasons, per-locator pacing,
  init/runtime cooldown reuse and optional private S2 credentials. Native
  challenge/429/arXiv/reader/CPU closure; [configuration](../../config/README.md).

- [Literature proxy comparison](../qualification.md#literature-proxy-comparison-2026-10-05):
  distinguish existing Clash DIRECT rules from a real-node comparison; verified
  IEEE OA improvement supports optional per-domain routing, not universal access.
  Full request evidence stays in `.local/analysis/literature-proxy-20261005/`.
  [Endpoint diagnosis](../qualification.md#publisher-challenge-and-semantic-scholar-diagnosis-2026-10-05)
  distinguishes explicit Cloudflare challenges from anonymous S2 API quota;
  identifies dropped headers and init/runtime cooldown differences without
  claiming a publisher-access repair.

- [Telegram server proxy setup](../guides/notifications.md#server-side-clash-proxy--服务器-clash-代理):
  explicit HTTP CONNECT endpoint before init, TLS/access/delivery distinctions,
  and existing-run proxy binding/retry limits. Local network diagnosis remains in
  `.local/analysis/telegram-20261005/` without public credentials or recipient data.

- [Web run summary counters](../qualification.md#web-run-summary-counters-2026-10-05):
  elapsed wall time and observed token totals in the header, using the existing
  all-run summary; reservations excluded, missing/stale values preserved.

- [Workload-relative GPU reserve](../design/gpu-capacity-and-resource-replanning.md#8-按工作负载保留显存2026-10-05):
  optional percentage, fixed-policy compatibility, shared resolver and accepted
  request protection; FIFO and higher pool floors retained. [Guide](../guides/gpu-resource-planning.md#device-reserve)
  and [validation](../qualification.md#workload-relative-gpu-reserve-2026-10-05)
  cover scoped OOM feedback, native Skill evolution and isolated installation.

- [Observer language switch](../qualification.md#observer-language-switch-2026-10-05):
  shared English/Chinese catalog, independent observer preferences, preserved
  data/controls and installed-package checks; compact CN/EN and blue button styling.

- [TUI toolbar alignment](../qualification.md#tui-toolbar-alignment-2026-10-05):
  automatic toolbar height preserves the buttons' centered labels and divider.

- [Publisher selection and English TUI](../design/institutional-access-preparation.md#出版社选择与英文-tui2026-10-05):
  selected modes survive generated launch arguments; other institutional routes
  are disabled, public retrieval stays independent. English read-only TUI and
  disabled Web actions; [validation](../qualification.md#publisher-selection-and-english-tui-2026-10-05).

- [Windows first setup/replacement PC](../guides/institutional-access.md#first-setup-or-a-new-windows-pcaccount)
  / [中文](../guides/institutional-access.zh-CN.md#首次接入或更换-windows-机器账户):
  distinguish password login from BatchMode readiness; user-level keys and agent,
  preserved server authorizations, new-client Setup and return to existing init.

- [PR 4 report and patch instructions](../qualification.md#pr-4-report-and-patch-instructions-2026-10-05):
  current-cycle references and Host-generated patches; integration repairs the
  reviewed Skill's whole-record copy instruction by projecting the existing three
  reference fields, with packaged-example and Host validation.

- [Public PDF timeout recovery](../design/institutional-literature-access.md#public-pdf-timeout-recovery--2026-10-04):
  TASLP arXiv download recovered before code changes; safe network-phase diagnosis
  and one bounded internal PDF retry address the reproduced recovery gap.
  [Qualification](../qualification.md#public-pdf-timeout-recovery-2026-10-04)
  includes live body interruption/recovery/archive and native reader/CPU closure.

- [Same-title arXiv fallback](../design/institutional-literature-access.md#same-title-arxiv-fallback--2026-10-04):
  automatic selected-paper PDF discovery, strict title/author/version matching,
  same-host API pacing and ordinary archive reuse. [Qualification](../qualification.md#same-title-arxiv-fallback-2026-10-04)
  includes a real API/PDF/archive success, unresolved IEEE examples and native
  CC/Host reader/CPU closure; no new init login or configuration.

- [IEEE PDF viewer precedence](../design/institutional-literature-access.md#pdf-viewer-precedence-follow-up--2026-10-04):
  shared-server desktop is not a requirement; intermittent clients leave explicit
  full-text gaps. Readable HTML must not short-circuit an identified PDF viewer.
  [Qualification](../qualification.md#ieee-pdf-viewer-precedence-2026-10-04)
  separates Chromium/archive regressions from unproven current Windows access.

- [Demand-driven institutional acquisition](../design/institutional-literature-access.md#demand-driven-acquisition-and-delivery-repair--2026-10-04):
  selected-source scheduling, strict IEEE viewer discovery, same-run byte reuse,
  bounded single-call delivery and existing-log TUI observations. Native archive,
  Oracle, reader/CPU closure and installation evidence in
  [qualification](../qualification.md#demand-driven-institutional-acquisition-2026-10-04).

- [Read-only institutional TUI](../design/institutional-access-preparation.md#tui-只读机构状态2026-10-04):
  current user direction replaces TUI manual actions with publisher policies and
  brief Host queue observations; no new probes or persistent counters.
  [Guide](../guides/institutional-access.zh-CN.md#运行中怎么用) and
  [qualification](../qualification.md#read-only-institutional-tui-2026-10-04).

- [Unattended stability policy](../design/institutional-access-preparation.md#无人值守优先的失败处理2026-10-04):
  explicit preparation failure policy reuses public-only launch preferences,
  preserves real failures and final review, and avoids repeated retry choices.
  [Fresh-init steps](../guides/institutional-access.zh-CN.md#新-init-实测) and
  [native Host/installation evidence](../qualification.md#unattended-preparation-failure-policy-2026-10-04).

- [Shared acquisition in Host/init](../qualification.md#shared-pdf-acquisition-through-host-and-init-2026-10-04):
  production DOI/PDF path, format/source observations, automatic fixed-sample
  challenge termination and PDF preference over readable HTML. Real Host/CC readers,
  CPU closure, archive/installation checks and live successes/failures establish
  the next fresh-init acceptance step, not universal publisher access.
  [Operator steps](../guides/institutional-access.zh-CN.md#新-init-实测).

- [Standalone acquisition first](../qualification.md#standalone-literature-acquisition-experiment-2026-10-04):
  earlier standalone stage before the now-authorized Host/init integration. Independent
  DOI/query/CDP experiment reuses existing validators; real four-platform results
  distinguish automatic discovery, supplied URLs, PDF and unsupported access.
  [Commands](../guides/institutional-access.md#independent-acquisition-development).

- [Unattended publisher acquisition](../design/institutional-literature-access.md#unattended-publisher-acquisition-review-2026-10-04):
  public search/PDF feasibility, per-paper challenge limits and strict distinction
  between readable text, actual PDF and unattended coverage. Reuses literature's
  DNS bound for GroundingWeb; [real observations](../qualification.md#unattended-publisher-acquisition-review-2026-10-04)
  include IEEE/ACM public copies and mixed Springer responses, not Windows proof.

- [Paper identity result diagnostics](../design/institutional-access-preparation.md#论文身份失败的阶段与结果解释2026-10-04):
  mixed fresh-init results; distinguish paper identity from account authentication,
  expose existing validation stage through safe reasons and fixed final output.
  User requests new-init acceptance rounds, separately from first-install evidence.

- [Late-client init handoff](../design/institutional-access-preparation.md#延迟连接后的-init-提示交接2026-10-04):
  new batch opened IEEE before the user's explicit finish, while CC showed stale
  connection instructions with no observer running. Generated background watch
  spans late attachment and returns at user action/end; cancellation and operation
  deadlines remain authoritative. [Qualification](../qualification.md#late-client-init-handoff-2026-10-04).

- [Publisher entry and PDF challenges](../design/institutional-access-preparation.md#出版社入口与下载验证的区别2026-10-04):
  operator confirms Windows progression; retry3 records IEEE identity_unconfirmed
  and ScienceDirect verification_required. Springer now opens its official
  institution finder through the shared entry resolver, without admitting auth
  pages as literature or replacing library overrides/user tabs.
  [Guide](../guides/institutional-access.zh-CN.md#springer-nature-机构入口与-pdf-人机验证).

- [Windows discovery recovery](../design/institutional-access-preparation.md#windows-发现失败与转发生命周期解耦2026-10-04历史设计):
  reported run_discovery_unavailable reproduces the three-query-failure exit and
  teardown of healthy forwards. Long-lived discovery now backs off, preserves
  independent remote watches, rejects stale creation and reports safe query causes.
  [Qualification](../qualification.md#windows-discovery-recovery-2026-10-04)
  covers real PowerShell/SSH retention, recovery and cleanup; subsequent operator
  confirmation covers Windows page progression, not the original query cause.

- [Sample-stage disconnect diagnostics](../design/institutional-access-preparation.md#样本阶段断连诊断与已登录提示2026-10-04):
  real preparation timed out after opening IEEE; Windows task exited 2 while Edge
  remained usable. Fetch now retains the existing safe CDP/page causes; no repeated
  login or equal outer watch timeout. Subsequent discovery exit evidence is above.
  [Qualification](../qualification.md#sample-stage-disconnect-diagnostics-2026-10-04).

- [Automatic preparation samples](../design/institutional-access-preparation.md#配置完成后的固定全文样本2026-10-04):
  fixed public DOI catalog, automatic checks after manual completion, user overrides,
  bounded failure/retry and sample-only claims. [Sources and operator flow](../guides/institutional-access.zh-CN.md#固定全文样本);
  [qualification](../qualification.md#automatic-preparation-samples-2026-10-04)
  covers native PDF acquisition, cancellation, cleanup and isolated installation.

- [Institutional TUI return](../guides/institutional-access.zh-CN.md): dedicated
  bottom Close button reuses the existing action; Esc and request guard remain.
  Focused and three-terminal-size checks are recorded in CURRENT and
  `.local/qualification/institutional-tui-return-20261004/`.

- [Windows browser port selection](../design/institutional-access-preparation.md#windows-自动调试端口的启动副作用2026-10-04):
  native Edge automated-browser diagnostic; OS-selected nonzero launch port,
  process-based reuse, retained ownership checks and explicit old-window restart.
  [Evidence and limits](../qualification.md#windows-browser-automatic-port-selection-2026-10-04)
  separate local headed Chromium checks from subsequent operator-confirmed
  Windows verification success and still-unverified full-text downloading.

- [Elsevier official article API](../design/institutional-literature-access.md#elsevier-official-article-api-2026-10-04):
  optional private Profile key/Insttoken, bounded full-text retrieval independent
  of browser verification, existing source admission and explicit unverified
  configuration. [Operator steps](../guides/institutional-access.zh-CN.md#elsevier-api)
  include the read-only sample check and entitlement failure handling.

- [Preparation challenge instructions](../design/institutional-access-preparation.md#准备入口的人机验证提示2026-10-03):
  observed Windows port-0 launch and ordinary-browser comparison; isolated headed
  Chrome distinguishes launch/attachment, without establishing the website cause.
  Existing challenge detection now reaches fixed preparation instructions while
  preserving page, deadlines and unverified completion. [Qualification](../qualification.md#preparation-challenge-instructions-2026-10-03)
  records red cases, native dialogue/browser closure and installation checks.

- [Platform browser failure diagnostics](../design/institutional-access-preparation.md#平台阶段的控制连接与页面错误分类2026-10-03):
  retained IEEE completion followed by two timeouts with Edge still open; preserve
  safe connection/page causes through existing queue validation and prevent local
  deadline expiry masking an observed endpoint error. [Qualification](../qualification.md#platform-browser-failure-diagnostics-2026-10-03)
  records 208 passing related tests and controlled native disconnect/recovery;
  the actual Windows persistent failure remains unlocalized.

- [File-based Windows client setup](../design/institutional-access-preparation.md#原始文件接入移除模型转贴程序正文2026-10-03):
  observed CC transcription corrupted valid program output. Original script transfer
  and its interactive Setup replace inline installation source; existing Connect,
  SSH checks, atomic replacement and task ownership remain the execution path.
  [Qualification](../qualification.md#file-based-windows-client-setup-2026-10-03)
  records focused, real SFTP/PowerShell and installed-package checks with Windows limits.

- [Program-owned connection waiting](../design/institutional-access-preparation.md#程序内连接等待与有界观察2026-10-03):
  automatically rechecks a late client within the existing fixed window, serializes
  probes, preserves diagnostics on timeout and generates a read-only 30-second watch.
  CDP failures have safe reason codes; runtime instructions no longer delegate polling
  to CC. [Qualification](../qualification.md#program-owned-institutional-connection-waiting-2026-10-03).
  Evidence: `.local/qualification/institutional-connection-loop-20261003/`.

- [Preparation failure retry and diagnostics](../design/institutional-access-preparation.md#准备失败平台的重试与可见性2026-10-03):
  completed IEEE followed by two acquisition timeouts reproduced an empty retry
  vector. Reuse result rows plus the unvisited tail; preserve completed choices,
  expose existing safe reason codes, and offer retry/continue before launch review.
  Original Windows browser failure remains undetermined; isolated native relay
  progression succeeds. [Qualification](../qualification.md#institutional-preparation-failure-retry-2026-10-03).
  Evidence: `.local/qualification/institutional-preparation-retry-20261003/`.

- [Windows default browser profile permissions](../design/institutional-access-preparation.md#windows-专用目录继承权限准备2026-10-03):
  repair only extra inherited grants on the owned default directory, reuse strict
  ACL validation, and prepare before hidden task startup. [API correction](../qualification.md#windows-acl-api-semantics-correction-2026-10-03)
  supersedes c254d5f's incorrect in-memory inheritance assumption; records native
  partial-write evidence, corrected red/green tests, 106 passes / one skip, targeted
  residual recovery and the unexecuted native Windows regression.

- [Windows task principal names](../design/institutional-access-preparation.md#windows-任务账户名称归一2026-10-03):
  resolve scheduler account names through Windows to the current SID, preserving
  strict task configuration checks. [Qualification](../qualification.md#windows-task-principal-normalization-2026-10-03)
  records the supplied short-name mismatch, red regression, 138 related passes
  and the remaining native Windows verification boundary.

- [Windows script encoding and background windows](../design/institutional-access-preparation.md#windows-下载编码与后台窗口修复2026-10-03):
  byte-preserving SSH transfer and hidden discovery with narrowly compatible
  prior-task updates. [Qualification](../qualification.md#windows-client-byte-transfer-and-hidden-discovery-2026-10-03)
  records CP936/1252 baseline failures, 138 related passes and Windows GUI limits.

- [Windows pasted setup](../design/institutional-access-preparation.md#powershell-粘贴执行边界修复2026-10-03):
  one scoped PowerShell command stops failed downloads before replacement/start;
  actual command-input regression replaces reliance on a surrounding test file.
  [Qualification](../qualification.md#windows-pasted-client-setup-2026-10-03)
  records three red cases and 133 passing related checks, with Windows/SSO limits.

- [Program-generated institutional setup/replies](../design/institutional-access-preparation.md#程序生成接入步骤与固定回复2026-10-02):
  one Windows setup renderer, Connect without CC reentry, fixed reply validation,
  actual waiting deadlines and generated remaining preparation commands. Reuses
  the existing control process and task ownership; no persistent authority.
  [Qualification](../qualification.md#program-generated-institutional-setup-and-replies-2026-10-02)
  records 344 focused passes, installed-package verification and Windows/G1 limits.

- [Init-owned institutional connection and dialogue](../design/institutional-access-preparation.md#init-内完成连接和交互2026-10-02):
  one browser readiness check before platforms, private preparation answers for
  background init, finite waits/cleanup and a Windows terminal Init entry that
  starts client discovery and remote init together. Reuses existing SSH/task
  ownership and control transport; first local entry/authentication remain real
  prerequisites. Existing research runs and browser login profiles stay unchanged.
  [Qualification](../qualification.md#init-owned-institutional-connection-and-dialogue-2026-10-02)
  retains reproductions, real browser/SSH closure, focused/full results and install checks.

- [Issue report evidence completeness](../design/issue-report-evidence.md):
  first-failure retry closure, terminal sources, existing run-wide accounting,
  metadata priority, explicit traversal/inventory omissions and independent
  input/output fidelity. [Qualification](../qualification.md#issue-report-evidence-completeness-2026-10-02)
  records original failures, focused coverage, supplied-index replay, isolated
  Host/CPU closure and installed-package evidence. Original private ZIPs remain
  unchanged; no run migration or new persisted authority.

- [Implementation output feedback](../design/agent-output-preflight.md):
  bwrap70 native Stop reuses actual source/patch capture and canonical byte limits;
  fixes late/opaque size feedback while preserving final validation and budgets.
  [Qualification](../qualification.md#implementation-output-feedback-before-native-exit-2026-10-02)
  records synthetic baseline failures, same-Attempt real-CLI/CPU repair, full/focused
  checks, independent closure and installed-package evidence. Private support
  material remains under the ignored `.local/issue-reports/` directory.

- [Common publisher preparation](../design/institutional-access-preparation.md#常用平台集中准备2026-10-02):
  shared four-platform presentation, three default preparations, ACM public-first,
  complete init commands, custom/skip round-trips and sample-first session reuse.
  [Qualification](../qualification.md#common-publisher-preparation-during-init-2026-10-02)
  records six red/green cases, 257 distinct final focused passes, instruction-size
  repair, installed wheel/bundle verification and current native/socket limits.

- [Explicit institutional choice during init](../design/institutional-access-preparation.md#init-中明确选择机构访问2026-10-02):
  unanswered versus off versus enabled modes, one CLI/question enum, shared validated
  preview, retained choices/identity and legacy direct-command compatibility.
  [Qualification](../qualification.md#explicit-institutional-choice-during-init-2026-10-02)
  records six red failures, 169 final focused passes, installed wheel/CLI/bundle
  checks and socket/read-only fixture limits; no new full-suite/native closure claim.

- [Run-scoped institutional ports and cleanup](../design/institutional-access-preparation.md#运行级自动端口与清理2026-10-02):
  October 2 follow-up implemented; endpoints follow individual runs, close on
  terminal/failure/crash paths and preserve login data. Fixed-port conflicts stay
  local; private credentials require explicit discovery. [Qualification](../qualification.md#run-scoped-institutional-connections-2026-10-02)
  records 6,683 passing identities / 65 skips, 211 final focused checks, 14 native
  closures, unchanged 25-root readers and the installed 172-file wheel. Actual
  Linux OpenSSH/systemd/Chrome are covered; Windows native APIs, visible Linux GUI
  and Docker deployment still require corresponding-machine checks.

- [Init browser-connection startup](../design/institutional-access-preparation.md#init-自动准备浏览器连接2026-10-02):
  October 2 native Linux GUI, remote-client tunnel and server-browser placement;
  implemented session/ownership boundaries, graceful close and required real
  desktop checks. [Qualification](../qualification.md#institutional-connection-startup-2026-10-02)
  records 6,661 passing identities / 65 skips, 113 final focused checks, concurrent
  startup repair, 11 native closures, unchanged 25-root readers and installed wheel.
  See the bilingual institutional guide for commands and Windows key/agent setup;
  Windows native APIs/real SSH, visible Linux GUI and Docker remain unverified.

- [Institutional preparation and bounded recovery design](../design/institutional-access-preparation.md):
  implemented run-independent publisher preparation, browser-owned sessions,
  finite background/manual acquisition, durable skip/mode controls in the
  existing journal, shared DOI fallback and four implementation/qualification
  batches. [Qualification](../qualification.md#institutional-preparation-and-bounded-access-2026-10-01)
  records full/focused identity coverage, eight native closures, 25 retained-store
  comparisons and wheel/CLI checks. [Springer follow-up](../qualification.md#real-springer-subscription-and-paywall-classification-2026-10-01)
  records real login/session reuse, exact-byte archives and the generic paywall
  retry repair with 166 focused passes.
  Current commands and limits are in the institutional guide.

- [Real institutional subscription and IEEE viewer repair](../qualification.md#real-institutional-subscription-and-ieee-viewer-repair-2026-10-01):
  actual Windows Edge/SSH institution login, article/DOI acquisition and valid
  session reuse; article-bound HTML viewer and delayed controls, 118 focused
  passes. [Setup guide](../guides/institutional-access.md) /
  [中文](../guides/institutional-access.zh-CN.md). Private evidence remains in
  `.local/qualification/runtime-literature-20261001/`.

- [Runtime and literature integration](../design/runtime-and-literature-integration.md):
  topic-independent native completion, reporting, query replanning and corrected
  PR #3/#2 merge plan. [Validation](../qualification.md#current-integration--runtime-and-literature-2026-10-01);
  evidence `.local/qualification/runtime-literature-20261001/`.

- [CURRENT](CURRENT.md): compact current decisions and outstanding work.
- [Institutional-access PR regressions](../qualification.md#institutional-access-pr-regressions-2026-10-01):
  notification cooldown-aware native delivery and blocked-I/O tool/cancel checks.
- [Literature recovery and notification health](../qualification.md#current-repair--literature-recovery-and-notification-health-2026-10-01):
  separate pre-model service waiting, operator retry and actual recovery; safe
  managed delivery health and cursor-preserving summaries. [Notification guide](../guides/notifications.md)
  and [recovery guide](../guides/provider-recovery.md) cover explicit actions.
  Evidence: `.local/qualification/service-notifications-20261001/`.
- [Bounded Debate and research efficiency](../qualification.md#current-repair--bounded-debate-and-research-efficiency-2026-09-30):
  ACI 29 short round/retry sessions, original-source and winner binding, existing
  task-specific workflow guidance, separate GOAL/LOCAL/Process observation and
  stage token accounting. Bilingual guides and native environment limitations;
  evidence: `.local/qualification/research-efficiency-20260930/`.

- [Compact LOCAL screening results](../qualification.md#current-repair--compact-local-screening-results-2026-09-29):
  single observations as result cards, comparable repeats as trends, short labels
  with retained full evidence and unchanged GOAL charts. Browser/offline evidence:
  `.local/qualification/local-metric-cards-20260929/`.
- [Literature address failure isolation](../qualification.md#current-repair--isolated-literature-address-rejection-2026-09-29):
  per-paper denial preserves the valid packet, strict network safety and existing
  coverage validation; Web/TUI distinguish exhausted recovery from pending work.
  Evidence: `.local/qualification/literature-isolation-20260929/`.
- [Global task ownership and Grounding sharing](../guides/reading-and-proposals.md#understanding-the-expert-card):
  September 29 Web/TUI observations separate task scope from transport role,
  partition usage without changing budgets, and expose accepted-input delivery.
  Evidence: `.local/qualification/global-task-observation-20260929/`.
- [Expert card and details](../guides/reading-and-proposals.md#understanding-the-expert-card):
  September 29 display simplification, existing drawer/history navigation and
  selected-expert live projection. Node rendering and offline checks pass;
  real browser validation is blocked at Chrome startup by setsockopt EPERM.
  Evidence: `.local/qualification/expert-card-details-20260929/`.
- [Dispatch, context retries and token observation](../qualification.md#current-repair--dispatch-context-retries-and-token-observation-2026-09-29):
  actual admission fairness, retained continuation replay, LOCAL/GOAL charts,
  token usage across observer/report/comparison surfaces and validation limits.
  Evidence: `.local/qualification/dispatch-context-ui-20260929/`.
- [TUI partial-context repair](../qualification.md#current-repair--partial-context-telemetry-in-tui-2026-09-29):
  original Read-counter KeyError, independently available CLI/transcript evidence,
  unknown versus zero counts, and actual Textual/HTTP refresh regression.
  Evidence: `.local/qualification/tui-partial-context-20260929/`.
- [Shared research workflow skill](../design/research-workflow-skill.md) /
  [中文](../design/research-workflow-skill.zh-CN.md): cross-stage methods, existing
  validation reuse, explicit initial Grounding plugin binding, owner-local
  evolution and finite cross-task qualification. [Guide](../guides/research-workflow.md) /
  [中文](../guides/research-workflow.zh-CN.md). No finer timing or automatic
  cross-run import. [Results and limits](../qualification.md#current-development--research-workflow-skill-2026-09-28):
  complete G1 identity coverage, native/CPU closure, three scripted parser domains
  and a finite passing MiMo comparison, without a repeatable savings claim.
  Qualification: `.local/qualification/research-workflow-20260928/`;
  original diagnosis: `.local/analysis/grounding-review-20260928/`.
- [Monitor re-entry](../qualification.md#current-development--monitor-re-entry-2026-09-28):
  completable shortcut, read-only discovery from existing stores, exact observer
  commands after init, ambiguity handling and retained launcher compatibility.
  [Usage](../../USAGE.md#tui-web-and-human-decisions) /
  [中文](../../USAGE.zh-CN.md#tuiweb-与人工决策). 114 focused passes; native CC UI
  remains untested. Evidence: `.local/qualification/monitor-entry-20260928/`.
- [Init-managed GPU pool lifecycle](../design/init-managed-gpu-pool-lifecycle.md):
  implemented same-interaction create/reuse/restore/upgrade/skip flow; scoped service
  actions, bootstrap/Host coordination, dependency and legacy coverage, bounded
  recovery and validation matrix. Section 8 records measured init latency,
  CC auto-mode classifier failures and deterministic/compact orchestration;
  section 9 records focused implementation evidence and native environment limits.
  [Initialization guide](../guides/initialization.md) / [中文](../guides/initialization.zh-CN.md).
  Validation: `.local/qualification/init-lifecycle-20260928/`.
  Private timing metadata: `.local/analysis/init-latency-20260928/`.
- [Runtime readiness and context recovery, September 28](../design/runtime-readiness-and-context-recovery.md):
  ACI 28 / bwrap66 / lifecycle v10 implementation: shared pool preflight,
  conservative managed service reuse, pre-submit technical closure and operator
  recheck, structural usage deltas and bounded progress/compaction/cost evidence.
  [Guide](../guides/runtime-recovery.md) / [中文](../guides/runtime-recovery.zh-CN.md).
  [Results and limits](../qualification.md#current-development--runtime-readiness-and-context-recovery-2026-09-28)
  include the full G1, two resolved failures, independent final CPU closure and
  two finite MiMo quality samples with three real native compactions. Final
  partial-event observation/browser follow-up passes 63 checks; billing and
  repeatable efficiency remain unqualified.
  Qualification evidence: `.local/qualification/runtime-readiness-20260928/`;
  original diagnosis: `.local/analysis/research-progress-20260928-0953/`.
  Existing research runs, Profiles and production pool remain unchanged.
- [GPU capacity feedback and resource replanning, September 27](../design/gpu-capacity-and-resource-replanning.md):
  ACI 27 / bwrap65 implementation: evidence-based 25/15/10% measured margins,
  unchanged OOM growth, capacity explanation, technical closure/handoff repair,
  bounded replacement and conservative same-card sharing. [Guide](../guides/gpu-resource-planning.md)
  / [中文](../guides/gpu-resource-planning.zh-CN.md); [results and limits](../qualification.md#current-development--gpu-capacity-and-resource-replanning-2026-09-27).
  Local read-only evidence: `.local/analysis/research-progress-20260927-1850/`;
  implementation checks: `.local/qualification/gpu-replanning-20260927/`.
  Existing runs, Profiles and shared pool remain unchanged; no paid/CUDA tests
  or cross-version run migration.
- [Tool-guided reading and parallel proposals, September 27](../design/tool-guided-reading-and-parallel-proposals.md):
  implemented D1–D4 in ACI-26 / bwrap64, existing reference/tool reuse,
  fixed proposal branches versus dynamic readers, FORWARD-bound Leader advice,
  branch recovery and derived observation. [Results and limits](../qualification.md#current-development--reading-tools-and-parallel-proposals-2026-09-27)
  distinguish native/CPU closure, retained readers and finite MiMo samples. Original
  read-only evidence stays in `.local/analysis/expert-forks-20260927-010341/`;
  implementation evidence in `.local/qualification/parallel-proposals-20260927/`.
  [Guide](../guides/reading-and-proposals.md) / [中文](../guides/reading-and-proposals.zh-CN.md).
  No retained-run/Profile edits or cross-version migration.
- [User-authorized 3000-second Grounding reevaluation](../qualification.md#current-development--3000-second-grounding-follow-up-2026-09-26):
  retained time-only protocol failure, corrected raw interface and private-driver
  isolation assertion, zero-paid positive/negative controls, successful real
  MiMo baseline and actual post-draft reconstruction with correct CPU outcomes.
  Four roots / 49 Agents / 4 CPU close cleanly; pricing/savings limits stay explicit.
  Evidence: `.local/qualification/grounding-3000s-20260926/` and
  `.local/qualification/grounding-3000s-contract-20260926/`.
- [Measured context and task continuation, September 26](../qualification.md#current-development--measured-context-and-task-continuation-2026-09-26):
  ACI-25 fixes the reported Grounding byte/token regression using existing usage,
  bounded same-task continuity, richer tool/draft handoff and separate current/
  prior observations. [Updated design](../design/context-management-and-recovery.md)
  supersedes the ACI-24 universal reconstruction policy. Original reports and
  history remain read-only; evidence lives in
  `.local/qualification/context-regression-20260926/` and
  `.local/qualification/context-capacity-20260926/`. G1: 6,229 passes / 26 skips;
  final clock-order repair: 137 focused passes. Scripted-provider native/CPU
  recovery passes; the original finite MiMo Grounding arms time out without a
  draft. Later user-authorized real-model quality evidence is in the entry above;
  repeatable cost benefits remain unqualified.
- [Local workspace organization](../guides/local-workspace.md) /
  [中文](../guides/local-workspace.zh-CN.md): ignored current/history browsing
  entries, original canonical evidence paths, private draft archiving and
  Git-based interpretation of the selected baseline. The September 26 local
  organization preserves runs, worktrees, environments and secrets; checks stay
  in `.local/qualification/local-workspace-20260926/`.
- [Integrated dev submission, September 26](../qualification.md#current-development--integrated-dev-submission-2026-09-26):
  complete offline selection plus two resolved fixture/environment failures,
  independent 15-root closure, packaging and installed CLI. User authorizes
  commit/push; evidence: `.local/qualification/dev-submit-20260926/`.
- [Version reminders, September 26](../qualification.md#current-development--version-reminders-2026-09-26):
  advisory init/manual Git comparison, explicit unknown/offline results, bounded
  auth/child cleanup, shared local identity and no checkout/run mutations.
  [Guide](../guides/version-check.md) / [中文](../guides/version-check.zh-CN.md).
  Evidence: `.local/qualification/version-check-20260926/`.
- [Profile-local credentials, September 26](../qualification.md#current-development--profile-local-credentials-2026-09-26):
  literature/notification literals stay in private Profile YAML; admission strips
  values and derives existing file references. One reader, legacy compatibility,
  actual CLI notification and issue-export privacy coverage. [Editing tutorial](../../config/README.md).
  Evidence: `.local/qualification/profile-credentials-20260926/`.
- [Init configuration consistency, September 26](../qualification.md#current-development--init-configuration-consistency-2026-09-26):
  original 12-case audit at `.local/analysis/init-audit-20260926/`; unified budgets,
  effective model/effort sources, early GPU/provider/service checks, explicit
  existing notification credential-file input and preserved Host options.
  [Initialization guide](../guides/initialization.md) / [中文](../guides/initialization.zh-CN.md).
  Full G1 and fixture-only follow-up, independent bootstrap closure and actual
  notification delivery evidence stay in `.local/qualification/init-consistency-20260926/`.
- Context observation/cost follow-up, September 26: existing transcript events,
  exact frozen-input rereads, disjoint failure/recovery charges, visible byte
  estimates/reservations and early closure of unchanged first-request refusal.
  `.local/qualification/context-observability-20260926/` holds tests, read-only
  GLM event samples, the finite real-model protocol and individual trial roots.
  Paid interpretation/rebuild samples are complete, including retained disabled
  retry and timeout failures; final G1 passes 6,092 / 26 skips. Ten native roots
  independently close 318 Agents / 26 CPU Processes, with clean Oracles and no
  residue. [Results and limits](../qualification.md#current-development--context-observations-and-measured-recovery-costs-2026-09-26)
  distinguish CLI estimates, unknown billing and observed quality from closure.
- [Context management and recovery development plan 2026-09-25](../design/context-management-and-recovery.md):
  ACI-24 D1–D5 bounded-input/session/recovery/closure/UI implementation, with separate
  P1 measurement/source feedback. Framework facts plus stage summaries and
  on-demand retrieval; no mandatory native compaction or vector memory service.
  Evidence remains in `.local/analysis/research-progress-20260925-2043/` and
  `.local/analysis/context-management-cross-model-20260925/`: real failure
  replay, request composition, isolated native-CLI controls and seven-run census.
  Core implementation and its full offline validation are complete; observation,
  cost aggregation and scientific recovery quality are tracked in the follow-up.
  Existing runs remain unchanged.
  [Results and limits](../qualification.md#current-development--bounded-context-and-recovery-2026-09-26)
  include 6,078 G1 passes, retained readers and nine independently audited native/CPU paths.
  [User guide](../guides/context-management.md) / [中文](../guides/context-management.zh-CN.md).
  Current evidence: `.local/qualification/context-management-20260925/`.
- [Leader experience-sharing design 2026-09-25](../design/leader-experience-sharing.md):
  implemented in ACI 23 using existing auxiliary tasks, accepted evidence and
  proposal inputs. No peer pauses, extra research rounds or parallel message
  ledger; existing runs remain unchanged. [Validation and limits](../qualification.md#current-development--nonblocking-leader-experience-sharing-2026-09-25)
  include source/consumer counterexamples, restart/stop closure, browser and
  native local-provider/CPU evidence.
- [PR #1 integration 2026-09-24](../qualification.md#current-development--pr-1-patch-binding-and-report-evidence-2026-09-24):
  clean-base submitted-patch checks, actual publishing Attempt ownership,
  device/task-memory evidence, canonical cost accounting and bounded CPU/native
  validation. Original review and counterexamples remain in ignored
  `.local/reviews/pr-1-analysis.md` and adjacent evidence files.
- [Provider recovery repair 2026-09-24](../qualification.md#current-development--provider-availability-and-operator-recovery-2026-09-24):
  shared bounded waiting, observable status/notifications, scoped operator
  connection selection and restart behavior, preserved private-settings pinning,
  recovery concurrency, actual-tip failure closure and independent counterexample;
  focused/browser/reader and native local-API/CPU evidence. Initial setup failures
  and final results remain in `.local/qualification/provider-recovery-20260924/`.
  [Operator tutorial](../guides/provider-recovery.md) covers state meanings,
  TUI/Web/CLI switching, exact-request retry and recovery troubleshooting.
- Provider availability framework review 2026-09-23: local-only
  `.local/analysis/framework-provider-availability-20260923/analysis.md` and
  `observer-handoff-reproduction.json`: existing CD versus missing observation/
  notification delivery, bounded waiting, operator API rotation versus pinned
  settings, exhausted-node closure, scope and validation plan. Analysis only.
- Evening run diagnosis 2026-09-23: local-only
  `.local/analysis/research-progress-20260923-2305/analysis.md` and
  `diagnosis-replay.json` contain raw screening comparisons, retained-bundle
  read-only replay of the post-result design-failure closure gap, double-delta
  measurement evidence and provider failures. User-confirmed weekly API quota
  exhaustion and revised cause/impact boundaries are in `quota-reassessment.md`
  in the same directory. No implementation change.
- Local goal revision 2026-09-23: ignored `profiles/local/MERC-causal/goal.yaml`
  is the authoring source. Local-only analysis and source/result verification:
  `.local/analysis/research-progress-20260923-1647/goal-revision.md` and
  `erc-baselines.json` in that directory. User-confirmed thresholds and
  hyperparameter scope, read-only admission, no retained-run mutation.
- [Lineage relationships and legend 2026-09-23](../qualification.md#current-development--lineage-relationships-and-contextual-legend-2026-09-23):
  parent-only layout, optional pruning overlay, visible grouped legends,
  independent scientific/control marks, separate pruning/ancestry connection
  points and exact revision details.
- [Leader icon repair 2026-09-23](../qualification.md#current-development--leader-status-icon-2026-09-23):
  existing accepted-round projection drives the Web crown across ordinary
  tasks/waits, lifecycle browser coverage, lineage interaction colors and
  checkout-versus-bundle delivery.
- [Observer repair 2026-09-23](../qualification.md#current-development--observer-references-and-native-feedback-2026-09-23):
  fact/entity citation equivalence, shared native/postflight semantics, exact
  retained citations, independent qualification audits, existing LOCAL/GOAL
  screening guidance and read-only original-output replay.
- [Support/Oracle/admission repair 2026-09-23](../qualification.md#current-development--support-evidence-oracle-and-target-admission-2026-09-23):
  exact decimal equivalence, evidenced prestart rejection, chronological support
  selection/direct sources, export fidelity/privacy, early shared target-tree
  validation, report descriptions, measured export cost and focused/native CPU
  recovery evidence. No migration or existing-run mutation.
- [Init/configuration repair 2026-09-22](../qualification.md#current-development--deterministic-init-and-configuration-entry-2026-09-22):
  in-memory template admission, exclusive preparation, derived managed launch,
  private dotenv permission enforcement and visible configuration entry;
  focused, CPU and source-distribution evidence, unchanged local Profile.
- [Execution handoff and session repair 2026-09-22](../qualification.md#current-development--execution-handoff-and-session-repair-2026-09-22):
  ACI-22 Host waiting with normal accounting, tracked directory deletion and
  partial archive closure, corrected GPU reserve attribution, Profile/skill
  boundaries, focused/native CPU evidence and GPU/paid qualification limits.
- [Dynamic Web ports 2026-09-22](../qualification.md#current-development--dynamic-web-ports-2026-09-22):
  OS-assigned listener defaults, Profile/template compatibility, actual-port
  notifications, fixed-port conflict behavior, concurrent ownership and
  cleanup evidence; focused regressions only, no existing-run mutation.
- [Readiness continuation 2026-09-21](../qualification.md#readiness-qualification-continuation-2026-09-21):
  approved 13 USD glm-5.3-flash cohort, GPU reassignment from 2/3 to free 0/1, installed package,
  unchanged ten-run retained cohort, native ACI-21 interaction, complete offline
  coverage and passing CPU/GPU model samples (7.916942 USD total); G4 passes
  after one unchanged recheck (original process-exit attribution failure
  retained), independent closure is clean, and bounded new-topic readiness
  retains explicit scientific-quality/TUI/latency limits.
- [Repair round 2026-09-21](../qualification.md#current-development--responsive-control-and-evidence-directed-research-2026-09-21):
  ACI-21 intermediate-contribution Leader, exact directed parents and separate
  Debate restarts, bounded view preparation and charge caching, End-run error
  retention/diagnostics, final-report Stop validation; focused/native CPU
  evidence, retained-run audit and explicit latency/crash qualification limits.
- [Repair round 2026-09-19](../qualification.md#current-development--prompt-offload-termination-honesty-tick-cost-and-attribution-aware-gpu-pressure-2026-09-19):
  prompt offload (/inputs advertisements), stateless input_too_long
  classification, TERMINATE_LINEAGE honest semantics, history-gated
  worktree retirement, End-Run reconciliation, and attribution-aware GPU
  pressure with renamed payload and 30 s grace — candidate identity,
  replay/timing numbers, G1/G2/G3/G4 evidence, the ③c AGENTS.md
  justification, and the recorded residuals.
- [Documentation](../README.md): current user and technical references.
- [Architecture](../architecture.md): Host ownership and runtime boundaries.
- [Project-local session records](../qualification.md#current-development--project-local-research-runtime-session-records-2026-09-16):
  research-runtime transcripts migrated into ignored `.local/claude/projects/`
  with a compatibility symlink, verified byte-identical; Host state and
  sandboxed agent transcripts were already project-local.
- [Single dotenv credentials file](../qualification.md#current-development--single-dotenv-credentials-file-2026-09-16):
  one ignored dotenv file holding every local credential, Profile-declared
  `credentials_file` paths, env-or-file exclusivity, template and
  operator-skill guidance, and focused/admission evidence.
- [Provider-stream envelope repair](../qualification.md#current-repairs--provider-stream-envelope-tolerance-2026-09-16):
  resume-artifact and trailing-system tolerance in the NDJSON unpacker,
  focused/replay evidence, and the stopped 1513 run's failure census with
  the 3→6 agent-slot concurrency assessment.
- [Selective paper reading](../architecture.md#selective-paper-reading--2026-09-16):
  consolidated connected discovery, exact source/page access, existing memory
  and publication reuse, dynamic Host-managed readers with owner synthesis,
  ordinary invocation/expert/run budgets and staged implementation/validation;
  local ACI-20 implementation and its current qualification limits.
- [Qualification](../qualification.md): G0–G5 commands and validation scope.
- [Approved supplementary qualification](../qualification.md#supplementary-qualification--approved-repair-recheck-2026-09-16):
  compliant G4 amounts/wait/overlap, passing DeepSeek resource and reading
  closures, preserved reader failure/retry, repeated PDF timeout, 55 USD cohort
  accounting, all test cleanup and conditional fresh-topic readiness.
- [Qualification and launch-input repairs](../qualification.md#current-repairs--qualification-boundaries-and-launch-inputs-2026-09-16):
  per-Process G4 allocation, preserved local failure and successful read-only
  replay, strict resource fixture, reading commission/budget limits, gateway
  forwarding, credential mode/model admission, focused/native evidence and
  cleanup; the then-pending retest proposal is resolved by the newer section above.
- [Current post-dispatch qualification](../qualification.md#current-qualification--repaired-dispatch-candidate-2026-09-16):
  current candidate/environment, five retained readers, installed closure,
  G4 per-GPU/per-Process approval discrepancy, original DeepSeek G5 outcomes,
  reading budget overshoot, online PDF timeout, cumulative 50 USD accounting
  and cleanup; no blanket promotion or additional paid/GPU retry.
- [Dispatch and academic-binding repairs](../qualification.md#current-repairs--dispatch-faults-and-academic-binding-2026-09-16):
  repeated argv, fault-owned Agent closure without fake experiment acceptance,
  reader dispatch boundary, independent academic client and complete CC launch
  vector; focused native CPU evidence, retained failures and cleanup scope.
- [Latest paused DeepSeek topic](../qualification.md#latest-observation--paused-deepseek-topic-2026-09-16):
  legal repeated argv rejected during preregistration, global dispatch quarantine,
  blocked polling/unknown costs, uncollected results, actual nonpool binding,
  missing native academic client, parent paper reading and observed compaction;
  September 16 read-only diagnosis, no run mutation or code repair.
- [Retrieval and pool-review repairs](../qualification.md#current-repairs--responsive-retrieval-and-explicit-pool-binding-2026-09-16):
  serialized worker reads with Host-owned completion, cancellation/accounting,
  web deadlines and labeled academic fallback, PDF cooldown, explicit CC pool
  review, retained regression failures, selected Unpaywall DOI/full-text path,
  native/CPU cleanup and bounded online observations.
- [Latest stopped Kimi topic](../qualification.md#latest-observation--stopped-kimi-topic-2026-09-15):
  September 15 evening cancellation/cleanup, actual nonpooled CPU/GPU selection,
  later CC approval correcting the pool inference, waiting Debate, scientific
  negatives, accounting and report contradictions; September 15–16 retrieval
  diagnosis separates network/PDF limits from reproduced Host-thread blocking.
- [Current repairs](../qualification.md#current-repairs--dynamic-resources-and-truthful-observations-2026-09-15):
  truthful elapsed/wait state, dynamic pool regressions, visible actual binding,
  exact reference feedback, existing Oracle repairs and verification limits.
- [Two completed Hypoloom topics](../qualification.md#earlier-synthesis--two-completed-hypoloom-topics-2026-09-15):
  final states/costs/cleanup, parser comparison, reproduced terminal-time bug,
  launch binding, repeated output failures and bounded development priorities.
- [Second Hypoloom GPU wait](../qualification.md#earlier-observation--second-hypoloom-topic-gpu-wait-2026-09-15):
  fixed nonpooled grant, idle alternate GPUs, foreign occupancy and existing
  shared-pool dispatch evidence; September 15 midday read-only diagnosis.
- [Earlier Prometheus/first-Hypoloom comparison](../qualification.md#two-run-comparison-and-evidence-scope):
  September 15 morning observations, generated acceptance counterexamples, repeated
  model/execution failures, actual debate/compaction, spend and next-test limits.
- [Profiles](../../profiles/README.md): public templates and compatibility fixtures.

Historical research records remain outside this repository. Read source code
and the relevant focused tests before extending an assurance mechanism.
