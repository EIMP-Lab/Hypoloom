# Implementation verification

English · [简体中文](implementation-verification.zh-CN.md)

## Reusing the Host sample

For LOCAL measurements, read the fixed answers and raw examples together. A small set can appear under `reading_view.measurement_examples` within the existing input budget. The original source and its page index remain available. Recompute each expected score from its raw example. Vary the raw readings and check that the parser responds to valid declines, ties and missing data as specified. Never require live observations to recreate a known passing example.

For staged measurements, both inspection and review receive `dynamic_workflow.measurement_arithmetic` from the accepted declaration. Compare each reading first, average replicates within each unit, then combine unit scores. For `WORST`, use the minimum when maximizing and the maximum when minimizing. This projection omits metric names, acceptance thresholds and research goals.

For Profile checks with a required public call, use an independent reference for `assert_close`. Passing the same variable, a clone or identical constant tensors alone leaves the behavior untested. Masking both copies of the same prediction with the same indices still compares it to itself. For `finite_losses`, evaluate a nonempty labeled batch. Dynamic single-file drafts give early feedback on these direct patterns, including inside a simple `main()` called immediately after its definition. Indirect calls still need runtime checks. The reviewer must inspect where each value came from.

Since ACI 50, if the author supplies `entrypoint_smoke`, declare `formal_entrypoint` once as a required assertion. The Host runs it before the probe. Calling `check('formal_entrypoint')` again duplicates the check. The Host returns detectable duplicate calls for correction before allocating a Process. A duplicate discovered at runtime counts as a verifier error. An actual sample failure still goes to the author.

Use `from hypoloom_probe import sample_output` in the probe. After the sample passes, `sample_output(name)` returns the Path of a declared file from this execution. Under separate check IDs, inspect the contents and exercise the real parser or scoring path. For expensive training, expose a tiny permitted batch through the same training and checkpoint functions. Reuse its outputs within the probe. The author receives up to four blocking coverage gaps in compact feedback. Missing evidence still prevents approval.

For a dynamic review, look for `argv` and `entrypoint_smoke` together in the reading view. The Host uses spare space after the existing checks, examples and repair material. It can also show the author's `implementation_description`. Use the original verification context if the preview is absent. Verify the description against the submitted code.

Choose a file name from `entrypoint_smoke.outputs`. For JSON, read the file with `json.loads(sample_output(name).read_text())` and check the fields the writer actually emits. For an instrumented replay, `observe_sample` exposes a directory in `sample.output`. Use `sample.output / name` for files from that replay. Capture live inputs from `call.arguments` when an assertion needs the scoring model or batch. A caught exception cannot establish that a required public call returned successfully.

If every direct call to a required function supplies only `**{}`, the draft check points out that no inputs were supplied. Use the arguments observed at the actual call site. Omit the unpacking for a function that takes no arguments.

Keep every required check. Trace the sample and formal code for each arm. For training, observe each fit and its training and validation losses. Where the Profile permits frozen inference, verify the frozen weights and zero fits, reload the checkpoint and independently check predictions and public losses on nonempty labeled batches. A missing fit alone cannot establish frozen inference.

Check whether the model performs top-k selection and which dimension it selects. A history retriever can keep four earlier events and still produce a score for every class. Verify the selected events and the full classification output. When the model masks prediction classes, exercise multiple supervised targets outside the selected classes in validation and, for trained arms, in training. Verify the actual reduced losses. Report a missing required mechanism as a defect. If only a missing observation prevents a decision and probe repairs are exhausted, record the coverage gap and return `inconclusive`.

Use the complete fixed examples in `smoke/` and `work/cases/` to check the parser. A command sample can produce just one cell of a larger experiment. Verify the observed cell against the sample requirements. Keep the other cells absent. Check that the formal writer produces the complete input expected by the parser.

When repairing a probe, match each reported gap to a change in the checks. If a check relies on a flag from the author, capture the actual inputs and outputs and calculate the expected behavior independently. Apply the corrected check across the required cases.

## Checking the formal command and its control

Since ACI 49, before registering an experiment, the Host reads the Python script selected by the formal command. It rejects clear cases where the script or its `main()` ends in an unconditional exception, including simple scripts that only work with a separate smoke flag. This static check executes no candidate code. Independent verification still examines the actual behavior.

For `DELTA_FROM_BASELINE` and `RELATIVE_DELTA_FROM_BASELINE`, the verifier must supply a required assertion named `paired_control`. Exercise both scoring paths on matched samples and seeds. Check the baseline against an independent reference and use an input that can distinguish the intervention. Put project-specific behavior and edge cases in `goal.yaml` under `implementation_requirements`.

For a custom `VALUE` score that combines paired results, specify the matched comparison under `implementation_requirements.paired_control`. The verifier receives the control instructions while the parser keeps the original `VALUE` protocol. Give other independent requirements their own IDs. For example, observing the inputs to one layer cannot establish how the preceding layer combines its inputs.

If a successful probe missed a required behavior, the reviewer can request `probe_required` while repairs remain and there is no demonstrated candidate blocker. In `coverage.uncovered`, set `condition` to the exact required assertion ID, set `blocking` to true and explain the gap in `reason`. Omit that ID from covered checks. Strengthen the probe source and preserve every check declaration. Each repair requires a new execution and independent review.

During a dynamic review, a missing verifier assertion belongs in `coverage.uncovered`. Reserve blocker findings for demonstrated defects in the submitted implementation. When a repair draft conflicts with a blocker or changes the declared checks, the Host also checks its coverage against the original plan. Correct the reported fields together within the existing attempt limit.

The CPU probe limit is 120 seconds. For GPU probes the Host rounds 1% of the experiment timeout up to whole seconds and limits it to 120–300 seconds. Both limits also respect the experiment timeout. After `TIMED_OUT`, a full probe submission can increase only the timeout up to `max_probe_seconds` using one repair. Resuming an older run keeps its original runtime and Profile. Start a new run to use these checks.

## Reading and repairing an experiment

In ACI 48 the verifier opens the pages listed under `start_here` in the verification input. Inspection starts with the candidate files or repair delta, the admitted command, project requirements and open blockers. Review starts with the admitted check basis and the recorded result for each check. A missing observation stays visible. The input index locates the complete source, probe and logs. `read_verification_report` pages through an accepted report listed in this invocation’s directory. Unresolved blockers on the same delivery remain visible beyond the recent 16 reports.

When adapting a previous probe, read its final review first. The verifier links the two reports when the history for the same base experiment contains both. Review any errors in the earlier probe and run the checks again on the current files. A draft rejection can also name missing fields in findings and distinguish a gap in the probe from a defect in the implementation.

An execution agent can submit its accepted design with `{"candidate_ref":"design"}`. For a repair, use the predecessor’s experiment ID as both `candidate_ref` and `replaces_experiment_id`, and supply changed candidate fields. The Host captures the current implementation and can inherit missing scoring files and fixtures. An edited frozen parser requires a new scientific declaration. A receipt’s `resource_estimate_ref` reuses the estimate for the same workload. The Host includes newer measurements when planning a new submission. After a lost response, `get_submission_receipt` reads the initial key or the named predecessor’s key.

Design retries receive a Host checkpoint with verified checks, artifact identity, the failing check and measured usage across attempts. `methodology.yaml` accepts `budget.design_retry_policy`. The default `shadow` records repeated deterministic failures. Select `enforce` to close a design node after a targeted repair repeats the same failure on the same evidence. Other chains continue and the batch receives the failed check. The observer run summary exposes `research_efficiency` with token categories from attempt diagnostics grouped by role, stage and requested model, metering gaps, and comparable results per hour by evaluation scope. Successful results and clean refutations both count.

### Reducing repeated input and corrections

In ACI 48 tool workspaces, large prior responses carrying files can appear as previews. The original response stays at the listed input path. When every candidate field in a hypothesis proposal matches a single supplied Host fact, the preview points to that fact. Otherwise the proposal keeps its usual rendering. Portable CLI corrections keep the task, latest rejected output and latest feedback.

After a failed probe, the verifier can submit a local source edit when the review still permits a repair. For example, the `probe` field in `submit_review` can contain the following object.

```json
{"edits":[{"path":"verification/probe.py","old":"import json","new":"import json\nimport math"}]}
```

For a dynamic repair, `probe_required` includes the actual change in this submission.
Read the complete source in `reading_view.current_probe_files` when it fits.
Otherwise follow `probe_plan` to the file pages. Keep `resolved_refs` and the
other report fields alongside `probe`. For a replacement script use
`probe.source` on its own to inherit the checks, command and timeout.

Each replacement must match exactly once in the current probe. The Host applies up to 64 edits in order, preserves the checks, command and timeout, and validates the expanded plan. Changes to the timeout or file list require a complete probe. The Host reruns the checks and requests independent review of the new evidence.

If `submit_review` returns an amendment number, the verifier can send `{"amend_rejection":1,"summary":"Corrected summary"}` with the returned number and changed top-level fields. This works only for the latest rejection in that invocation. Normal validation, the correction limit and the final Stop check still apply.

Keep a valid `probe` by omitting it from the amendment. When switching to a verdict
that requires no probe, explicitly send `"probe": null`. An empty source replaces
the previous code and fails validation. For dynamic reviews, give each Profile check
its own row in `coverage.covered`. Describe the observation there and list missing
evidence in `coverage.uncovered`. Once the Host rules out a further probe,
the dynamic review uses the captured evidence. Its tool accepts only an omitted
or null `probe`. A gap can still require an inconclusive verdict.

When space permits, the final review shows both complete streams from the current
probe in `current_probe_logs`. The raw observation remains in `probe_evidence`.
Before reporting a count mismatch, recalculate it from the active code and
compare with the observed values. A printed count alone cannot establish a match.

The TUI and web monitor separate inspection and review. They show reported tokens, over-target calls, failures before model dispatch and reservations for both open and unmetered closed calls. A confirmed subscription login failure consumes zero model tokens. An ambiguous client exit retains its reservation. See [budget settings](../../config/README.md) for optional stage targets.

## Repairing repeated blocks

For new runs (ACI 51) with a bound target, the Host records a default
`PYTHONPATH` with the submitted checkout's `src` directory and root in the
execution contract. Verification, the formal command and inheriting child
processes use these same paths. Preserve this environment when spawning a
child. Checkouts with a colon in their path require explicit import handling.
The entrypoint check flags a direct `print(json.dumps(value, flush=True))`.
Pass `flush=True` to `print` instead.

After three blocked submissions in the recent review history for the same
expert and component, the author receives a compact repair hint with recent
gaps. The verifier receives troubleshooting hints for missing modules, file
paths and CPU/GPU device mismatches. All original checks and budgets apply.
An inconclusive review alone cannot authorize replacing an experiment.

## Project-specific engineering requirements

Starting with ACI 45, a v4 Profile can give the independent verifier explicit requirements in `goal.yaml`. Each ID uses 1–64 ASCII letters, digits, underscores or hyphens. The Host reserves `formal_entrypoint` for the command sample.

```yaml
implementation_requirements:
  artifact_reload: Exercise the submitted producer and load its artifact with the project's public reader. Compare outputs on the same small input.
```

Choose requirements that apply to every submission and describe the expected behavior when an existing artifact can be reused. Authors receive the requirements at admission. The verifier receives the same IDs and text, declares a required assertion for each ID, and cites its successful execution in review coverage. A failed or unexercised requirement prevents a passing verdict.

If every submission must call the same Python reader, specify its public module and function.
The text form above remains valid for other checks. The following example binds only `artifact_reload`.

```yaml
implementation_requirements:
  artifact_reload:
    description: Reload a saved model and compare its predictions on the same batch.
    public_call: project.reader.load_model
```

The verifier imports the module, calls the exported function through the current check
and independently compares its output with an observation made before saving.

When the candidate and the verifier use the same helper to calculate an expected
value, a defect can change both sides of the comparison. Add an optional
`exclude_probe_symbols` list beside `public_call` to identify such helpers.
For example, `exclude_probe_symbols: [project.mix.weights]` keeps the candidate's
weight calculation out of the reference formula. Give one to four distinct
public function paths per check. Keep all required public calls available.

The Host checks every Python file in the probe before launch. It detects direct
imports, ordinary module aliases, attribute access and literal lookups through
`getattr` or `call_public`. The model can still call its own helpers. Dynamic
lookups and indirect dependencies require review. Verify the independent
formula on a case that can distinguish an incorrect result.

An optional `probe_example` next to `public_call` can illustrate a tricky lookup, input capture or control calculation. Use plain text and keep the combined examples within 4,096 UTF-8 bytes per Profile. Describe which implementation the example fits. Keep obligations in `description`. The Host includes the example in the verifier's existing inputs and never runs it. The verifier still inspects the current submission and submits its own checks. Only new observations count toward coverage.

```python
from hypoloom_probe import check
from project import reader

with check("artifact_reload") as c:
    restored = c.call_public(reader, "load_model", path=saved_path)
    c.close(restored.predict(batch), before_save, rtol=1e-6, atol=1e-8)
```

Use the actual parameter names. Pick an inspectable public function that accepts
keyword arguments. The runner requires a successful return and a subsequent assertion
in the same check. A missing attribute, a direct call from the sample, or a call
recorded in a different check leaves the requirement unverified. A missing call in
the probe is a verifier fixture error. An exception raised by the real function
retains its own diagnostic. Reviewers still evaluate the inputs and comparison.
The Host neither imports the named module nor records its arguments or return value.

To check which function the submitted code uses, wrap it where the code looks it up.
When `entry` imports `load` from `reader`, use `with observe_calls(entry, "load") as calls`
around the in-process sample. Each call exposes `arguments` and, on success, `result`.
These retain references. The sample can close an iterator or mutate a model before
review. Use `capture=` to retain an independent value while the resource is open.
For a repeatable loader you can capture one batch, then evaluate `[call.captured]`.
Consuming a single-use iterator during capture could change the sample.
Other imports and subprocesses remain outside this observation. The wrapper is removed
on exit. The verifier still needs the independent `c.call_public` check above.

When the project requires the verifier to observe the actual Python sample,
bind one check to `hypoloom_probe.observe_sample`. Only verifier code imports
this module. The Host runs the author's command first. The helper then replays
that successful command once in a fresh directory under the same probe timeout.

```yaml
implementation_requirements:
  fit_path:
    description: Observe the public fit calls and verify both arms use the expected batch size.
    public_call: hypoloom_probe.observe_sample
```

```python
import hypoloom_probe as hp
from project.training import Trainer

with hp.check("fit_path") as c:
    sample = c.call_public(hp, "observe_sample", cls=Trainer, name="fit")
    c.equal(len(sample.calls), 2)
    for call in sample.calls:
        c.equal(call.arguments["train_loader"].batch_size, 16)
```

Choose the class or module, expected count and settings from the actual
implementation. Check the lookup site and both arms. Zero observed calls can
also mean that the code used a different import or a subprocess. Use
`capture=fn` to retain values before cleanup. Later checks can use
`sample.calls`, `call.captured` and files below `sample.output` until the
probe exits. The author should leave these files in the working directory.

To compare a trained arm's settings, keep its real sample fit. First identify
the bounded construction function that passes that arm's formal settings to
`fit`. Inspect the lookup site. In this example `build_arm` is that project
function and `settings` extracts the same scalar fields from both calls.

```python
with hp.observe_calls(Trainer, "fit", stop_before=True) as calls:
    build_arm(arm)
c.same_config(settings(sample_call.arguments), settings(calls[0].arguments))
```

Use a separate block per arm inside the runtime check. The first bound call
exits the block before the method body runs. It has no `result`, cannot use
`capture`, and cannot satisfy a required public return. A missing call is a
fixture error. Other functions still execute, so keep this block limited to
the verified construction path and leave the formal command to the Host.

Without `entrypoint_smoke`, supply a bounded development function as
`run=your_callable`. The helper observes that call and stores its return
value in `sample.output`. A separate GOAL preflight still belongs to the
Host. A callable cannot replace a submitted sample.

The Host also records who can act on a failed check. When the author's submitted command sample fails, the author receives its execution evidence. A verifier can repair a faulty paired input on the same captured code. If the revised check repeats the same fixture error, the reviewer can return `inconclusive` or identify an independently evidenced defect in the submitted code. These outcomes keep formal execution pending or closed according to the existing repair policy.

## Independent verification workflow

The Host commissions an independent implementation verifier when an expert submits
captured code. It checks correctness, engineering choices and computational efficiency.
It does not generate hypotheses or judge scientific merit. Checks come from the
current implementation, without a predefined research-method checklist.

In [mixed mode](agent-runtimes.md), set the verifier’s `provider` and `model` in `methodology.yaml` under `agent_runtime.stage_providers.verifier`. Use `api_model` and `subscription_model` to distinguish sign-in methods. Choosing a single provider also selects its model for verification.

Profiles without a verifier stage can still set `verifier.model` and `verifier.effort` in `experts.yaml`. Use `--verifier-model MODEL_ID` for a temporary mixed-mode override. Optional `--verifier-effort` values are `low`, `medium`, `high`, `xhigh` and `max`. Preview shows the effective choices. The verifier works in a separate session and inherits no author's private memory or model overrides.

Inspection produces sourced findings and a small Python probe when appropriate.
The Host executes it against read-only candidate code in the normal sandbox, with
authorized resources and the supplied `max_probe_seconds` limit. A separate session reviews actual
observations before formal execution. Probe records and retry ordinals are separate
from scientific executions. Failed checks and insufficient evidence return through
engineering repair. The author releases Agent capacity using execution handoff while waiting.

GPU-backed probes have their own pool reservations. In new runs, the Host
releases a closed probe's reservation after its process group is confirmed absent;
stopping an experiment or run also withdraws probes queued before launch.
An open probe or unknown process liveness retains its reservation. Existing frozen
Hosts require an explicitly scoped operational cleanup for previously leaked
reservations; updating the checkout or restarting the observer does not clear them.

New probes declare their own checks and use the Host's assertion/timing helper.
The Host records executed assertions, failures, exceptions and missing checks;
printing PASS or returning exit 0 is insufficient. Evidence review includes the
probe source and specifies tested conditions, untested conditions and blocking
gaps. A measurement records a workload's timing, not a universal speed guarantee.
Protocol mistakes are corrected within the same invocation and its original
budget, using `methodology.yaml.output_correction` (the template allows three
failed validations). New runs support bounded probe repair: when evidence review
identifies a probe defect without a demonstrated candidate blocker, the verifier can
submit corrected probe files while retaining every declared check. The Host reruns
them against the same read-only capture, then commissions an independent review.
The model retry allowance limits ordinary repairs to at most two. When both are
available, the dynamic workflow can reserve one additional repair for a new
error confined to the verifier's fixture. A repeated error or a gap after a
successful probe cannot use that last repair. The author's code-repair
submissions remain separate. Exhaustion
remains inconclusive and cannot authorize training. Retained runs keep their frozen rules.

Unchanged captures may reuse recent evidence within the same run. Code, entrypoint,
environment or resource changes require another inspection. There is no universal
vectorization threshold, mandatory baseline equivalence or cross-run pass cache.
A small probe samples behavior; it does not prove complete program correctness.

From ACI 40, `submit_review` accepts the report fields directly, including
verdict, findings, probe, coverage and evidence references. The Host supplies
the task discriminator and effect, and validates the complete response. The tool
describes the fields for the current review phase. ACI 39 accepts the full report as
structured arguments, checks it with the existing validator, and returns precise
field errors within the same correction budget. After successful preparation the
Verifier finishes with `{"review_submitted":true}`; Stop revalidates the prepared
report before Host admission. Preparation alone cannot approve training. Candidate
files remain read-only and probes still run separately. Explanatory text is limited
to 16 KiB in total, with 2048-character summary/finding/coverage fields and
1024-character check purpose/basis fields. Probe source retains its 256 KiB limit.
Older runs keep their frozen protocol; updating the checkout does not change them.

From ACI 41, supply a probe object to `submit_review` for `probe_required`.
For a single script, supply the complete Python text as `probe.source` and set
`probe.argv=["python","verification/probe.py"]`. For multiple files use
`probe.files` to map relative paths under `verification/` to source strings.
Choose one representation and supply both `probe.checks` and a positive
`probe.timeout_seconds` within the current limit. The Host converts a single
source into the file map before full validation. Complete JSON reports still
require `probe.files`.

For `passed`, `changes_required` and `inconclusive`, omit the field. The Host
fills in JSON null and validates the verdict against the evidence. When a review
exhausts its correction allowance or the validator becomes unavailable, the
Host closes that attempt and its process group at its next poll. The existing
attempt budget governs retries. The independent reviewer can read each planned
check's observed status in the evidence overview. A missing result appears as
null. The current probe is available through `probe_plan` and its report
reference. Full observations and earlier distinct plans remain available.

The engineering brief asks authors to trace the actual entrypoint to data loading
and training, adopt compatible supplied optimizations or explain deferrals in the
existing implementation description, and record bounded equivalence/timing evidence.
New Verifier guidance checks reachable calls and configuration using existing
probe checks and coverage. Reading a reference or timing an unused helper does not
demonstrate adoption. Missing optional optimizations are advisory; neither low GPU
utilization nor a microbenchmark establishes whole-training performance.

ACI 37 adds a shorter, version-bound engineering reference for design, execution
and analysis. It covers repeated data reads, byte-bounded raw-feature caches,
worker-safe file handles, gradient-preserving loss implementations and causal
history reuse. The detailed references remain available in the same expert plugin.
A retained plugin without the brief uses its own full reference; current seed
content is never inserted into an older plugin version.

For a justified reference/candidate pair, a verifier can declare a `comparison`
check and call `hypoloom_probe.compare(id, reference, candidate, workload=...,
device="cpu", warmup=2, repeats=5)`. It alternates execution order and records
individual samples, derived medians and their ratio. CUDA comparisons require
`device="cuda", synchronize=torch.cuda.synchronize`. Correctness needs separate
assertions; a measured ratio below one is valid evidence, not an automatic
scientific failure. Changed algorithms need their own invariants when baseline
equivalence is inappropriate. Probe observations are saved atomically before and
after each check, so a killed check remains unfinished and cannot pass.

After an actual successful probe and independent passing review, the Host can
supply `--verified-engineering-memory` to later engineering nodes of the same run,
expert and component. For ACI 38 and later, this read-only input holds at most
four complete records within 64 KiB, selected from the most recent 16 review
commissions. The inline reading budget remains 6 KiB; larger documents are read
through the advertised pages. ACI 37 retains its original 6 KiB storage policy. Each record
names the code digest, capture, probe, review, covered and uncovered conditions,
and actual measurements. Oversized records are omitted whole; new requests
report the omission count even when none fit. The independent
Oracle reconciles these references and timings with the durable records. This
is conditional evidence recall, not model-weight training or a substitute for
checking a new candidate. No memory is produced from an author's claimed pass,
an unfinished Process or an inconclusive review.

New native requests advertise a `reading_view.index_path` beside verification
context, submitted source and engineering memory. Start with that index and its
overview. Source, probe scripts, logs and history are readable as text pages of
at most 12,000 bytes, with original source labels and line offsets. Each field's
pages concatenate exactly. `/inputs/NNNN.txt` still contains the unchanged
authoritative input; views use the same read-only mount and evidence references.
This avoids whole-file Read limits on escaped single-line JSON without removing
checks, rewriting evidence or expanding the verifier's decision authority.

Native CC engineering nodes also bound each foreground Bash invocation to at
most 60 seconds and the remaining invocation budget, reserving up to 15 seconds
(10% of the original budget) for handoff. The hook changes neither commands nor
existing permission rules. Spawn checks must use an importable file with a main
guard and bounded joins/queue waits. An already captured submission continues
through Host verification even if its author later times out; the Agent timeout
stays recorded, and an unsubmitted draft is never promoted automatically.
Provider thinking defaults are unchanged.

TUI shows a compact **Verifier** card beside Grounding with the model,
current phases and per-expert blocker/advisory counts. Follow-ups of the same finding
are counted once in the current summary. Press **v** for paginated reports, individual
probe checks, coverage and invocation diagnostics. The Web card shows per-expert
deliveries, triggers, reuse, completed first-pass results, blockers and advisories.
Report generation, delivery in an expert task input, response, repair submission and
independently verified resolution are distinct. Delivery does not establish reading
or understanding. Finding resolution requires an explicit prior report/finding reference.
Verifier accounting is global; subject attribution does not bill the work twice.
Use **Verification history** in Web for paginated evidence.
Stale Host observations remain unconfirmed; runs predating verification show unsupported status.

Grounding, Verifier and expert cards have distinct icons and show their recorded
base-model names. Multiple names indicate different invocations; unavailable
names remain `—`. Active status lights breathe with fresh run-scoped RPM while
the Host is confirmed, and stop animating when that observation expires or the
Host is unconfirmed. They are request-rate indicators, not process heartbeats.
Web respects reduced-motion preferences. Display updates can read compatible
retained runs without changing their frozen execution code.

Verification details also separate inconclusive verification and invocation failures from
author code defects, and shows phase time, output corrections, check results,
coverage and available wire/response model observations. An omitted thinking
parameter does not establish disabled reasoning. Delivery evidence reads a
bounded recent window; older unconfirmed deliveries are labelled partial rather
than counted as proven undelivered. Aggregate delivery and first-pass counts
still use the complete verification history.

This applies to new runs. Existing frozen runs are not hot-upgraded or migrated.

## Paired perturbation probes

In ACI 43, call `paired_inputs` inside a probe check to draw one sample and compare two copies. The perturbation edits its copy in place. The selectors identify all inputs that must stay fixed and the region that must change.

```python
from hypoloom_probe import check, paired_inputs

with check("prefix_invariance") as c:
    a, b = paired_inputs(draw_sample, change_suffix,
                         control=lambda row: row["prefix"], target=lambda row: row["suffix"])
    c.equal(candidate(a), candidate(b))
```

A changed control or an unchanged target produces `ERROR`. A failed output assertion produces `FAIL`. For arrays or tensors supply an appropriate `clone` and scalar-valued `equal` function, and select values that support a snapshot, such as detached tensors.

### Compare every trained arm

If a Profile needs both construction paths checked, set the assertion's
`public_call` to `hypoloom_probe.observe_configurations`. The example assumes
a captured sample and two trained arms in a known order.

```python
import hypoloom_probe as hp
with hp.check("public_training") as c:
    sample = c.call_public(hp, "observe_configurations", cls=Trainer, name="fit",
                           build=build_arm, config=settings)
    c.equal(len(sample.configurations), 2)
    c.equal([formal["arm"] for _, formal in sample.configurations], ["control", "candidate"])
```

For each replayed call, `build_arm(call)` selects that arm's real construction
function with the formal settings. The observer stops before the first call to
the same method. `settings(arguments)` extracts the same named scalars from
each side. Include the arm, optimizer, learning rate, device, model dimensions,
loader settings and loss. The check compares each pair and records mismatches
while retaining the sample for later checks. Make a separate assertion after
the call. For a project with no entrypoint sample, supply a bounded `run`
callback as for `observe_sample`.

For permitted frozen inference, omit both callbacks and verify zero calls,
weight identity and scoring independently. Inspect the function selected by
the builder and verify the fields against the actual implementation. The
runner cannot infer which project function or settings establish equivalence.
