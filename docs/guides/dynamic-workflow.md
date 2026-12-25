# Dynamic research workflow on dev

English · [简体中文](dynamic-workflow.zh-CN.md)

Enable this option for a new v4 run in a separate dev checkout and state directory. Keep the runtime files unchanged during the test. The Host checks the runtime version before dispatch. Existing runs retain the code and settings they started with.

## Start with a small budget

Add this section to the top level of the local Profile's `methodology.yaml`. A complete screening, confirmation and shared evaluation path requires at least three formal slots in both the run and expert budgets. Other experts, additional confirmations and failures after launch can consume further slots. The Host keeps the configured limits.

```yaml
dynamic_workflow:
  max_submissions: 6
  max_consecutive_blocks: 3
```

Only `max_submissions` is required. Allow headroom for revisions if you want to use all formal slots. Both template examples allow 192 submissions for 96 formal slots. The default block threshold of 6 accommodates two execution nodes with the template's two repairs per node. The smaller trial above uses 3 to make stopping easy to observe.

| Event | Host behavior |
| --- | --- |
| Initial submission or replacement accepted | Count one submission and reserve a run and expert slot. Replaying a receipt costs no additional slot. |
| Draft discarded before preregistration or implementation verification blocks launch | Release the reservation and retain the submission and diagnostics. |
| Insufficient time after waiting, skipped before formal launch | Release the reservation and retain the submission. Monitors count the skip separately. Telegram sends no experiment failure alert for this skip. |
| Formal execution ends | Charge the slot, including a failed execution. Other terminal states without proof of release also count. |
| An expert reaches `max_consecutive_blocks` | Only `changes_required` with a documented implementation defect advances the streak. An inconclusive review leaves the streak unchanged. A formal completion resets it. The affected expert stops submitting, while others can continue. |
| Submission limit reached | Stop new submissions across the run. The existing per-node repair, device recovery, token, time and concurrency limits still apply. |

The TUI and Web dashboard split blocked submissions into changes required and insufficient evidence. Both consume a submission and release the formal reservation. An inconclusive review by itself cannot trigger the expert's Telegram streak alert. Changing only the description or method name cannot resubmit the same blocked implementation.

The Host also checks the effect of a revised resource estimate. If everything else stays the same, the estimate must change the planned resources, such as reserved memory or GPU sharing. Rewording an estimate or adding one that resolves to the previous plan leaves the submission count unchanged.

An `EXECUTION_FAILURE` outcome alone leaves the launch status unknown. In result analysis, check `--current-process`. When `synthetic_before_spawn` is true, report the block and its `failure_class`. That attempt ended before the formal process started. Count verification probes separately. Carry that distinction into the next hypothesis update.

For the final report, use `run_outcome.fact_counts.ExperimentPreregistered` for the run-wide registration count. A submission refused for lack of time appears in `submission_time_limits` and adds no registration. A registered experiment blocked by verification still counts as registered. Five registrations and zero formal launches can both be correct.

### Replan before an expert stops

With at least two confirmed defects in the current streak, the Host prompts the expert to replan if every submission in the cycle stopped at verification and budget remains. An inconclusive review leaves the streak intact. Isolate the defect using the independent review. Choose `REVISE_NEXT_CYCLE` for a viable repair or a different mechanism. Start a new chain for a different mechanism and explain its relation to the prior hypothesis. Selected results take priority as described below.

For a direct revision by the same expert on the same component and method family, design can read the blocked parent's source pages within the input limit. The verifier compares revisions and checks the current submission independently. Changing cycles alone cannot resubmit an unchanged blocked implementation. Switching mechanisms preserves the expert's streak. The configured limit still stops submissions.

### Decide whether to try another mechanism

In a shared run with `require_staged_goal`, an independent expert with a single route can receive `review_alternative` after a refuted screening. It also applies when two successive cycles of the same family stop at verification, the current stage is screening, and one or two further confirmed defects would stop the expert. An implementation block leaves the scientific question open.

The Host checks the planning window and requires room for at least three experiments and submissions. Existing stage transitions, required input families and directed rounds take priority. Choose `REVISE_NEXT_CYCLE` to try a different mechanism. Its next synthesis must start at `SCREENING` with a different `method_family_id`. If none is feasible, use `TERMINATE_LINEAGE` with `no_viable_alternative` and explain the limitation. Existing limits and verification requirements still apply.

For a fresh proposal, `peer_screenings` can show up to three other experts' measured LOCAL comparisons from this run. Check the treatment, control, units and seeds. Explain the uncertainty an intentional replication would resolve. These excerpts confer no promotion or evidence credit. Simultaneous proposals may have no completed comparisons to see.

### Check a draft before paying for full training

* The sample and independent checks share the probe timeout. If a passing sample used over half a timed-out probe, `sample_timing` gives the duration, the number of unstarted checks and a suggested target of one third of that timeout. Reduce sample examples and steps. Preserve both arms, model settings and formal coverage.
* Python draft and submission checks catch specific paths where a bounded list becomes a loader in the full run or a checkpoint comparison sends an unplaced batch to a GPU model. Iterate the loader and place tensor fields on the model device.
* When the shared parser expands two axes, preserve observed pairs in the writer. Grouping both axes independently by identical reports can create unobserved pairs. Test partially coincident results. These source checks cover specific code patterns. The independent verifier still checks behavior.
* At adjudication, `verdicts.examples[0]` supplies the current chain, hypothesis, status and evidence rows when available. The expert chooses the ranking and explains it. In the final report, `declared_raw_measurements.distinct_outcomes` counts unique canonical results. The included and omitted counters count files.

## Run an authorized dev trial

For a Codex subscription trial, agree on the Profile, model, GPU access,
rounds and quota floor with the operator. Use the same 12-digit batch ID
throughout. From the dev checkout this example checks the first round and
reads the account's quota through the Host's isolated probe.

```bash
./.conda/envs/hypoloom/bin/python -B -m scripts.dev_trial my-topic \
  --model approved-model --batch 202612200900 --round 1 --max-submissions 6
```

For an authorized second Codex subscription model, select `mixed` in the
trial Profile and set `agent_runtime.stage_providers.verifier` to Codex
with its own `subscription_model`. Register both exact IDs. Add
`--verifier-model APPROVED_VERIFIER` to the trial preview and launch.
The option checks the Profile assignment, requires the same Codex quota
group and leaves every other stage on `--model`. Omitting it retains
the single-model trial.

Use `--max-submissions` when the authorization limits submissions. Both
preview and startup reject a missing or higher limit in the admitted Profile.
This option leaves the Profile unchanged. Review its data access and
notifications. Add `--start` only
within the operator's explicit authorization. The helper rechecks all
routes including verification, reuses the existing GPU pool, disables
institutional browsing and leaves quota recovery manual. Ordinary
interactive init still asks for a separate launch decision.

Each batch allows up to three serial rounds of at most two research hours
and three formal experiments each. The default minimum remaining weekly
quota is 30%. If the operator authorizes a different minimum, pass the
same `--min-weekly-remaining PERCENT` on preview and launch. Use a whole
percentage from 0 to 100. Each invocation reports the selected minimum
alongside a fresh reading. The option leaves the Profile unchanged.

A reading below the minimum, a missing or expired weekly reading, or an
empty or expired Codex window blocks startup. Even a zero minimum requires
available quota. Work already in progress can use more quota.

Review results, Host exit, process cleanup and GPU leases after each round.
Reproduce failures, repair the idle checkout and rerun affected tests.
For the next authorized round keep the batch ID and increment `--round`.
Preserve all state directories. By default each preceding round must be
`COMPLETED` with a clean Oracle audit. If the operator explicitly approves
continuation after a reviewed [offline cancellation](runtime-recovery.md#offline-cancellation),
add `--after-retirement RUN_ID:REVISION` to both preview and launch.
Use the immediately preceding run and its revision **before** cancellation.
The helper verifies the accepted request, `CANCELLED` state, released resources
and clean audit. It cannot cancel a run or count an interrupted round as stable.
The helper launches one round per invocation and never schedules the next
one or merges changes.

## Advance from screening to confirmation

For dynamic runs with shared acceptance, the Host reads `measurement.evidence` from the preregistration. These rules apply to staged LOCAL experiments with a canonical `SUCCESS`.

1. Return `COMPLETE` in result analysis to preserve the measured tip for adjudication. The first preregistration freezes the measurement for this hypothesis. `ITERATE` cannot change it.
2. When the judge selects the result, the expert can request `REVISE_NEXT_CYCLE` or stop for scientific reasons. An ordinary next proposal batch includes a follow-up. Directed Leader and Debate rounds retain their own rules.
3. For a validation screen on seeds 0 and 1, a child can declare `CONFIRMATION` on seeds 2, 3 and 4. The Host checks for additional units or replicates. A name change alone cannot prove independence. Check the actual inputs and the frozen recipe.
4. After successful confirmation, propose a child without a local measurement and use `evaluation_scope=GOAL` only when the project's validation prerequisites hold. Further confirmation on fresh observations remains available. Only shared evaluation can certify the goal.

For otherwise equal work, the Host schedules follow-ups to selected results first. Interaction priority, result analysis and round-robin dispatch still apply. This does not reserve future slots. Design can read paged text sources from that expert's selected submission within the input limit. Request compatible published work explicitly via `reuse_experiments`. The verifier can consult the previous test plan and must obtain evidence on the current capture.

### Decide what follows a blocked or successful confirmation

When the only confirmation child of a selected screen is retained and every submission stops at verification before formal launch, the Host traces the original screening result. The repair child must name the blocked parent and preserve its method family and complete `repair_measurement`. Use `screening_experiment_id` to locate compatible published inputs. A blocked experiment has no measured scores. Each repair cycle requires an explicit revision and independent review.

With `require_staged_goal: true`, a selected LOCAL confirmation and available budget, request GOAL or further confirmation with `REVISE_NEXT_CYCLE`. The Host still requires an eligible proposal before testing. If validation disqualifies the method, use `TERMINATE_LINEAGE` with `termination_reason: validation_prerequisites_unmet` and identify the failed criterion and evidence in the summary. New requests at this point reject a generic `scientific_judgment`.

### Confirm a selected screening result

In a timed shared-goal run, an ordinary revision can start at hypothesis
proposal when the selected LOCAL screening result has a measured duration
and the same expert and component completed a literature review in the
immediately preceding cycle. The forward proposal receives that exact review.
The backward proposal checks comparability. Synthesis produces one confirmation
child with additional observations. The Host preserves an already started
review and follows existing Leader and Debate instructions for directed work.

Reuse the selected source pages, settings and controls. Request compatible
published files through `reuse_experiments` when available. Verify the public
checkpoint loader and predictions again on the child. Keep all new seeds,
independent verification and shared evaluation. Prior scores never count as
new confirmation data.

### Leave room for the selected method

Three experts consumed all three places in the December 18 trial. The last
screen succeeded after the other experts had already started planning again.
Ordering ready Agents alone cannot protect a later confirmation. The Host
now delays competing next-cycle proposals in shared dynamic runs. It counts
the outstanding first experiments of existing batches and open proposals,
then leaves up to two places for a screening path or one after confirmation.
These are transient scheduling preferences derived from the existing journal.
They create no reservations, admission rights or additional budget. The
first round, existing batches, retries, directed rounds and closure still
use the usual policy. Refuted or closed routes release the preference. An
unrelated proposal can proceed when there is no eligible route to protect.
Budget at least one place per first-round hypothesis plus two for a single
path to shared evaluation. More confirmations and formal failures cost extra.

With one place left, the Host compares eligible new cycles by evidence stage.
At the same stage it prefers synthesis, then an in-progress proposal, then a
new literature search. Paused experts cannot take that place.

### Preserve a confirmed candidate during engineering repair

A scientific iteration must change the work being measured. For a staged LOCAL
iteration the Host compares the command, captured sources and patch, inputs,
measurement and declared observations with its measured parent. A change to
descriptions, estimates, parser examples or the generated design alone does
not spend another submission. Implement a genuine change or close the
iteration. A new evidence plan belongs in a child hypothesis. This comparison
cannot prove that two different programs are mathematically equivalent.

After a selected LOCAL confirmation, a single GOAL child may stop at independent
verification. If all its submissions stopped before launch, the scheduler holds
space ahead of optional new screenings while adjudication is pending. The
expert must keep the child and explicitly choose `REVISE_NEXT_CYCLE`. One
repair cycle can then reuse the previous review and source, retaining the
blocked parent, method family and shared evaluator. The verifier still checks
the revised implementation. A launched GOAL, a pruned branch or exhausted
allowances cannot use this path. Existing work and operator-directed rounds
retain their priority.

## Local measurements in the final report

The Host appends `stage_register` for staged work. It groups preregistrations
by scope and stage and lists the formal launch status and reason for each.
A recorded process group establishes a start. A synthetic cancellation before
spawn is a prelaunch event. Missing evidence stays unknown. Verifier probes
do not count as formal experiments. Repeating a screen never promotes it.

In the December 18 trial, a paragraph cited the correct outcome ID but
copied another experiment's control and per-seed scores. Both sets of numbers
were valid. Keys, atomic publication and citation checks could not detect a
new mix-up when a model wrote the final prose. A regression test alone
cannot constrain what the next model writes.

For new dynamic reports with staged LOCAL evidence, the Host uses the
existing measurement parser and accepted publication to append the measured
values. Each group identifies its experiment, outcome, method, metric,
comparison and aggregation. A value may itself be a margin. An empty baseline
does not mean zero. Large tables identify omissions. The narrative should
discuss the evidence qualitatively and cite the outcomes. The existing report
validator flags copied score literals for revision. It cannot verify every
natural-language claim about a control or detect every rounded paraphrase.
The audit reproduces the appendix from the original publications. This adds
one rendering path to maintain, without a new record of science. Retire it
when report readers render the same measurements directly. Existing reports
retain their original bytes.

## Leave time to finish

For dynamic runs with `budget.wallclock_hours`, the Host divides the existing time limit into three periods. Recorded pauses stop the clock. All periods use the same deadline across restarts. There is no extra time grant.

| Period | Behavior in a two-hour run |
| --- | --- |
| Research | The first 105 minutes allow new experimental work. The Host limits planning, design and submission deadlines to this period. Replaying an accepted submission still returns its original receipt. |
| Closeout | The next 10 minutes allow admitted experiments, verification, analysis, adjudication and cycle reports to finish. The Host stops opening new cycles and iterations. |
| Final report | The last 5 minutes are reserved for the report. The Host times out unfinished research and can still record an inconclusive result. It can request the report earlier when the evidence is ready. |

Closeout uses 10% of the total, capped at 10 minutes. The final report uses 5%, capped at 5 minutes. Allow for both when choosing the total, especially for long training jobs. These windows protect wall time only. Model availability, token limits, outstanding operator decisions and report validation can still prevent completion. Without a wall limit the Host applies neither reserve.

If provider backoff is still blocking a review at the start of the report window, the Host first waits for open attempts to close. It releases the pending reservation as `insufficient_wall_time` and records expired follow-up tasks locally. The final report still obeys provider backoff. If the provider remains unavailable through the total deadline, the run records the missing report and fails.

### Estimate runtime

In final report inputs, `remaining_process_budget_seconds` is the time
available before the report reserve. `remaining_training_budget_seconds`
deducts the prelaunch allowance. Neither measures elapsed runtime.

For timed dynamic runs, `get_resources` reports `time_budget`. The `submit_seconds` field counts down to the submission deadline and `process_seconds` to the final report reserve. Use a representative timed sample or comparable execution to supply optional `estimated_runtime_seconds` on `submit_experiment`. Include all arms, seeds, datasets and evaluation. The independent timeout ceiling remains `timeout_min`.

Before a confirmation plan is frozen, the Host uses the selected parent's
observed throughput to project how many observations fit in the remaining
training window. Compare `estimated_observation_capacity` with the number
of units times the replicates per unit. After the child declares its plan,
the Host scales the parent's observed Process time by the ratio of observation
counts. Both projections assume similar costs per observation. Consider hardware
changes, extra diagnostics and reusable work when estimating the full job.
The Host checks the submitted estimate against the current training window.

For a comparable confirmation, omitting the estimate uses the parent
projection. A 54.12 second screen with two seeds projects 82 seconds for
three new seeds. If the estimate exceeds twice the projection or falls below
half, explain the workload, timing or device change in `runtime_estimate_basis`.
The factor of two prompts a review. It does not predict a bound on runtime.
Other stages without estimates follow ordinary deadlines.

The Host rejects estimates beyond the available window before charging a
submission. When `list_my_experiments` returns an empty list and
`submission_time_limit`, return a final execution summary without
`waiting_for_experiment_id`. Report the estimate, available time and missing
observations. A submitted experiment still requires a valid handoff or a
terminal result. The Host checks again before launch. If verification or
queueing consumes the margin, it releases the slot, retains the submission
and displays the skip in both monitors. Underestimates can still time out.

### Plan for verification and queue time

In the December 18 evening trial, two verified jobs missed the launch
window by 216 and 34 seconds. A second literature cycle reached design
with under eleven minutes left. Git, identifiers, transactions and atomic
writes preserve the submitted experiment. They cannot preserve wall time
while it waits. Static timeouts and tests cannot predict a live queue.

Timed dynamic runs use the median delay of the last five observed
submissions in this run, from submission to first formal launch or a
pre-launch stop for verification or insufficient time. Exclude pauses, training,
retries of a formal process and withdrawn drafts. With no observations,
the delay estimate is zero. `get_resources.time_budget` shows the delay
as `prelaunch_seconds` and the remaining training window as
`training_seconds`. Compare the full runtime estimate with this smaller
window before submitting. A rejection consumes no submission. After
verification, the Host compares with the actual remaining process window
without subtracting the delay twice. The estimate may miss sudden queue
changes or overstate the cost of a faster implementation.

Before starting an optional new cycle with no selected tip, compare the
remaining submission window with that expert's time to first submission
in the preceding cycle. Keep directed rounds, selected work and proposals
already in flight. The Host and audit use the original transition times,
including recorded pauses. A much faster new idea could be deferred.
These scheduling rules require no new ledger. Revisit them if direct
queue predictions and stage timings replace the historical estimates.

Prefer one representative development unit at screening when the research
contract permits it. Include matched controls and the required replicates.
Use new units for confirmation and retain the complete shared evaluation.
Never shrink a frozen experiment or omit its estimate to fit a deadline.

The TUI and Web expert views separate skips from formal failures and show
the estimated and available seconds for the latest skip. The Telegram briefing
counts skips separately. No immediate failure alert is sent for a time skip.
Existing consumers still receive the original outcome and event type with
`failure_stage=insufficient_wall_time`. A cancelled launch yields no score.

### Continue after a time refusal

If an entire batch reaches execution without a submission, the first execution
request gives a lower bound on the preceding planning time. Use it for the
optional next-cycle check above. Before implementation, `observation_budget`
divides the current training window by the number of declared unit and
replicate pairs. Each pair includes all arms and evaluation. Check the
estimate again before submitting. The ceiling shrinks as design proceeds.

An unselected revision carries the preceding batch's time refusals and
design repairs. The Host checks ownership and structure. The audit checks the
judge's inputs against closed attempts and checks subsequent proposals
against the same observations. An accepted revision still needs its own
parent hypothesis and a description of the change.

### When planning ends during dispatch

The Host checks the previous batch's recorded revision separately from the
time remaining for another cycle. If the deadline passes while dispatching
an optional successor or building its inputs, the Host skips that work and
continues closing the run. Missing revision evidence and an invalid parent
still stop dispatch. The Host checks the budget again before accepting a
new batch. Earlier runs retain their frozen implementation.

### Handle a blocked request

In a timed dynamic run, a typed request error on a fresh batch research node
can occur before the Host opens an Agent attempt. The Host records the
exception once and skips that command for the rest of the Host session.
Independent work can proceed. The TUI and Web page show the affected role
and stage. Check `status.request_errors` for the command and error code, and
`diagnostics/host.jsonl` for the traceback. Shared tasks, retries and launch
failures keep the existing run-wide protections.

If the run is still active with a dispatch fault at the start of the report
window, the Host records `FAIL_INTEGRITY`, cleans up and tries to generate a
report within the remaining budget. The terminal state is `FAILED`. If time
has already expired the missing report is recorded. A research pause still
freezes the budget. This behavior uses the existing Host diagnostics and
stop transitions. A restart uses the pinned runtime and reconstructs work
from the journal. Code changes apply only to new runs.

## Recheck a repair

When the LOCAL contract requires a minimum sample, each submission and
repair supplies `entrypoint_smoke` with nonempty `args` and `outputs` arrays.
Use the real entrypoint arguments and output filenames. The submission tool
marks this field required for those designs. GOAL uses its own preflight.

Inside a verifier check, call `hypoloom_probe.call_public(module, "load_checkpoint", **inputs)`
with the actual named arguments. Inspect the public signature first and keep
cache directories distinct from checkpoint files. Missing exports and binding
errors produce fixture feedback. Errors raised inside the function are
preserved for review. Compare the reloaded predictions on the same input.

The verifier uses a disposable sample from the submitted command. When reviewing a replacement with a declared sample and a usable workspace, it must ask for a fresh probe or identify a concrete defect. The source delta and the previous probe reference help it reuse the test design. A changed implementation must earn its own passing observations.

* A fixture-only error triggers a correction on the same submission while repair attempts remain. An undefined variable raised inside the verifier's own script is a fixture error. The same exception inside candidate code requires separate diagnosis.
* If the initial probe succeeds but leaves a blocking coverage gap, strengthen the existing assertions and rerun once within the repair allowance. Preserve the original checks. A repeated fixture error or an exhausted allowance can end as inconclusive.
* An entrypoint failure alone can have several causes. A verdict requesting code changes must cite a blocker. An unavailable measurement remains unverified.
* Use `python /input/scripts/train.py` for a captured nested Python script. The working directory is `/output`. The Host detects a relative script that would miss the captured file before charging a submission.

For a training check, observe the active trainer and data loader on a small
development batch. When checkpoint recovery matters, exercise the submitted
public reload and prediction functions. PyTorch probes can import
`batch_to_device(batch, device)` from `hypoloom_probe` to move tensors in
ordinary nested dictionaries, tuples and lists to the reloaded model's
device. This preserves label dtypes and non-tensor metadata.

Pass a sample factory and callable selectors to `paired_inputs`. Here `perturb` modifies one copy in place. Default comparison checks nested dictionaries, lists, tuples, tensors and arrays element by element. Also assert the actual model outputs.

```python
from hypoloom_probe import paired_inputs

def perturb(batch):
    batch["audio"][0] = 0

original, variant = paired_inputs(
    lambda: {"text": [1], "mask": [1], "audio": [2]},
    perturb,
    control=lambda b: (b["text"], b["mask"]),
    target=lambda b: b["audio"],
)
```

### Cover the submitted parser before freezing a probe

Put the most important observable behavior on the first line of each
`implementation_requirements` description. If the goal is provided as
a file and the prompt has room, the design and execution agents see those
lines beside the file path. The complete requirements remain in the file.
For example, name the exact public call and the input that must reach it.

In a verifier correction, `amend_rejection` replaces individual top-level
fields. Removing an extra top-level field takes a complete new report
without `amend_rejection`. When editing an existing probe, send only
`edits` inside `probe`. The Host retains its declared checks, command and
timeout. A successful draft check still requires final submission.

If every LOCAL stage must meet several conditions, you can list the
required scoring units in a dynamic Grounding Profile's `goal.yaml`.

```yaml
evaluation: grounding
local_all_of: [primary, retention]
```

A dynamic Grounding Profile that reserves the shared test for a confirmed candidate can set `require_staged_goal: true` in `goal.yaml`. New hypotheses start with SCREENING. Only a selected success can advance to CONFIRMATION. Its successful selected result can lead to a GOAL child. Both local stages require a development command distinct from the measurement parser and the designated GOAL entrypoint. The same script may expose separate local modes. The Host checks declared commands. Independent verification must inspect what those commands actually do. Omit the setting when direct GOAL submissions are appropriate.

Keep `work/measurement-cases.json`, `smoke/` and `work/cases/` separate from both `raw_artifacts` and `parser_files`. They hold known answers and inputs before the experiment starts. Declare the live path once. For a raw output named `scores.json`, supply `smoke/scores.json` and `work/cases/<name>/scores.json`. The parser reads the experiment’s real output. If a hypothesis already froze a conflicting path, correct it in a new proposal. Do not change the parser or the scoring rule for an existing hypothesis.

With `require_staged_goal` enabled, the native author gets feedback on that path while drafting a proposal. The Host also catches a Python script invoked with only `--help` in a LOCAL design or submission, or a sample that adds only `--help`. Supply a working experiment and a bounded sample mode. Help can exit successfully without producing any measurements.

Keep the claim, metric, parser and scoring code on the same development
split. If the shared criterion is `primary_mean_test_accuracy`, a LOCAL
draft named `paired_test_accuracy_gain` prompts a correction before the
hypothesis is frozen. The Host also checks initial and revised LOCAL
submissions before starting a verifier or its sample. If the measurement
is frozen, end the branch and use a fresh validation hypothesis.
The check looks for the complete sequence starting
at the `test` token in a shared criterion name. It cannot determine which
records a program reads. Trace the data loader and score writer both with
and without sample flags. Reject a LOCAL command that scores held-out data
reserved for GOAL, even if its small sample uses validation data.

The Host checks each proposal before registration. Its measurement must
include those exact names in `evidence.units` and use `reduction: WORST`.
Additional units are allowed. The Host averages declared replicates within
each unit before comparing the worst unit to the target. Choose comparable
scores and an explicit operator. If every individual observation must pass,
give it its own unit or include its failure in the declared score. Omit
`local_all_of` for tasks without mandatory units. GOAL still uses the shared
evaluator.

Start with a known passing case and change just the protected input while
the primary condition still holds. Verify both scores independently from
the raw evidence. Required unit names alone cannot prove that a parser
actually uses those inputs.

If a screening decision has a secondary condition, try setting
`dynamic_workflow.required_negative_case: secondary_regression` in
`methodology.yaml`. A parser once raised an exception for a valid decline
on the second dataset. Both existing examples satisfied that condition.
With this option, supply the named case in `measurement-cases.json` and
its raw inputs in `work/cases/secondary_regression/`. Host scoring must
produce a finite result that misses the declared target. Check independently
that the fixture exercises the intended condition. A case name cannot
establish that. Keep malformed inputs in a separate parser check.

When a named variant should isolate a single unit, set
`local_negative_unit: retention` in `goal.yaml` alongside
`local_all_of: [primary, retention]`. The `baseline` case must pass.
In the named variant change only the candidate readings for `retention`.
The Host compares each declared replicate and keeps every control reading
and every other unit fixed. For VALUE scores the raw controls may be
absent from the parser output. The verifier still checks the actual
paired inputs. Omit this option for mixed changes.

For a training task, exercise the actual training and validation losses
on the sample. Finite logits can still produce an infinite reduced loss.
Verify the return format of any public checkpoint loader. A failed unpack
in the verifier's own code may use the existing fixture repair allowance.
A failure inside the loader still requires investigation of the candidate.

In the evening trial an implementation passed all seven declared assertions
but lacked a parser observation. Later repairs could not change the frozen
list. A valid file or a source digest cannot establish parser behavior.
Static tests cannot determine coverage for future generated checks.
The initial dynamic inspection now lists the applicable assertions together
and includes `parser_behavior` for a declared local parser with an entrypoint
sample. Exercise the parser on a representative result and an invalid case.
Reuse the existing check list and coverage validator. This costs one check
where applicable. Remove it if equivalent independent observations become
available at inspection.

An undefined name outside a check can interrupt setup before the first
observation. The runner identifies the raising frame. A verifier file or
a virtual module executed directly by the verifier may qualify for the
existing fixture repair. Candidate source paths, mixed errors and repeated
failures do not earn an extra repair. Rerun all checks on the original
capture, including those that never started.

### Recover a verifier fixture on the same candidate

In the December 18 afternoon trial, all eight submissions stopped before
formal execution. Two final probes failed inside verifier code after the
ordinary repairs. A third route needed a new parser. Repeated review wrappers
and malformed proposal JSON consumed the remaining authoring time.

Git, atomic writes and stored submission IDs establish the source of the
candidate. They cannot fix a newly generated probe or keep a second rendering
of a proposal identical to a valid draft. Tests alone cannot prevent those
future mistakes. Dynamic runs reuse the current probe plan, the recorded
fixture attribution and the existing native output validator.

* When both ordinary repairs are enabled, one final repair is available only
  for a new failure attributed exclusively to the verifier fixture. A repeated
  fixture error, a failed author entrypoint or a failing candidate assertion
  cannot use it. It may cost one probe and another independent review within
  the original time, token and resource limits. It consumes no new experiment
  submission. All required checks must still pass on the same capture.
* A verifier can supply replacement source without copying the frozen check
  definitions. The Host fills omitted plan fields. Conflicting declarations
  remain invalid. For ordinary mapping inputs, `paired_field` derives the
  unchanged controls from every other field and verifies that the target
  changes. The verifier still checks both scoring paths.
* A synthesis Agent can serialize its complete proposal with a JSON library,
  run `python3 /runtime/native_output.py --prepare-proposal /tmp/proposal.json`
  and finish with `{"proposal_submitted":true}`. Preparation uses the existing
  correction budget. Stop revalidates the exact prepared output in that
  invocation. No file or acknowledgement by itself admits a hypothesis.

When every submission in the immediately preceding cycle stopped at
implementation verification, the same expert and component receive the
latest review for each of up to three hypotheses. The next literature review
also gets a short excerpt of the prior reading. Focus new reading on unresolved
questions. A changed parser or measurement requires a new hypothesis. Source
checks, independent verification and directed work keep their usual rules.
No previous result certifies a changed implementation.

These changes add one conditional retry and two input conveniences, with no
new durable authority. Retire the retry when verifier-only errors no longer
consume the last ordinary repair. Retire the shortcuts when model clients
reliably deliver the canonical structures directly.

## Exercise the actual command

### Check the runtime and comparison during design

The native design check looks for direct imports in the declared environment
and project without importing candidate code. Conditional loaders and changes
to search paths still need a real sample. A verifier draft that uses a name
before binding it in a later check receives the source line for correction.
Trace each control and auxiliary label to the actual scoring call. Compare
a complete model with the declared control and label component-only diagnostics
separately. For a frozen GOAL use its public audit interface and the Profile's
own comparison requirements.

With an [independent verifier](implementation-verification.md), add these options under the same section. Use only the first line to require a minimum sample without comparing fields. Providing `runtime_checks` requires both the sample and a LOCAL parser.

```yaml
  require_entrypoint_smoke: true
  runtime_checks:
    artifact: observed.json
    equals:
      training.workers: 0
      "arms.*.initial_steps": 0
```

The author includes `entrypoint_smoke` in `submit_experiment`, for example `{"args":["--sample"],"outputs":["observed.json"]}`, and declares the same path in `measurement.raw_artifacts`. The Host appends sample arguments to the actual command and uses separate processes and output directories for the sample and formal execution. The formal parser only runs if the output passes. GOAL keeps its own [shared evaluation](shared-evaluation.md) and preflight.

When the Profile lists `implementation_requirements`, the design and execution
prompts name the checks. Give the verifier a way to call the shared entrypoint
in-process on a small sample. In the optional top-level `description` of
`submit_experiment`, identify the function, arguments, observable calls and
output paths. Keep these directions current on repair. The verifier must
observe the behavior independently. The Host runs the declared smoke command
in a separate process, so a wrapper installed in the probe cannot observe
calls inside that command.

Use a regular JSON file up to 4 MiB. Specify 1–32 exact scalar comparisons. A star applies to every element of a nonempty array. Missing fields, empty arrays, duplicate keys, symbolic links, type changes and mismatches fail the check. The example expects zero optimizer steps before scoring each arm. Collect these values from the actual objects. The verifier still needs to inspect execution paths, initialization and sample-only branches. Self-reported fields cannot establish internal behavior by themselves. A check after execution cannot recover compute already spent.

### Compare the sample and formal model

Check each Profile requirement separately. In a probe, wrap the small
in-process entrypoint with `with observe_calls(Trainer, "fit") as calls:`
from `hypoloom_probe` for an ordinary Python instance method. Check the
number of calls, then inspect the bound inputs in `call.arguments` and the
returned history in `call.result`. The original method still runs.

For an admitted `python /input/…py` command, `replay_sample()` runs the
captured script again in the probe after the Host sample succeeds. It uses
the same arguments in a fresh working directory. Budget both executions
within the existing probe timeout. Read the new outputs inside the block.
The example assumes one expected fit and a Trainer class already imported
from the same package as the entrypoint.

```python
from hypoloom_probe import check, observe_calls, replay_sample

with observe_calls(Trainer, "fit") as calls, replay_sample() as output:
    with check("public_training") as c:
        c.equal(len(calls), 1, "training calls")
        if calls:
            c.true(bool(calls[0].result.history), "observed training history")
```

Add independent checks for the actual settings, losses and restored
predictions required by the Profile. A replay alone gives no assertion
credit. If the sample closes its data cache on exit, give `observe_calls`
a `capture=fn` callback. The wrapper stores the return value of `fn(call)`
in `call.captured` after the method succeeds and before its caller can
close the cache. Keep only the small batch or measurements needed for
comparison. Avoid advancing the training iterator or changing model state.

Direct top-level check blocks in single-file dynamic drafts get
feedback on undeclared and duplicate IDs and on required checks that
only assert a constant Boolean. Conditional registrations still need
runtime verification. Historical reviews keep their recorded outcomes.

When a requirement names a public loader, use it on the saved sample.
Inside a check, `c.call_public(module, "load_checkpoint", **inputs)` binds
the arguments and returns the original result. A call near the start of
the check leaves a short diagnostic with the callable name and location.
The call alone contributes zero assertions. Compare the restored model's
predictions on the same inputs. Put each Profile check in its own coverage
row and identify any unobserved behavior by check ID. On repair, start
with `current_actions` in the input ending in `--implementation-reviews`.

For paired LOCAL measurements, compare the parser's absolute `value` and
`baseline` with each raw pair. The Host computes the difference before
averaging replicates and reducing units. Use a writable temporary copy
for malformed inputs and preserve the valid negative case.

Use the same model factory for a bounded training sample and a formal
invocation. Reduce the workload through fewer observations or steps. Inspect
both constructed models before a full fit, especially when a new backbone
inherits an older recipe. A verifier can compare settings inside an existing
assertion using `c.same_config(sample, formal)`. Pass two dictionaries with
the same 1–32 scalar fields. A value or type mismatch fails the comparison.
An empty or mismatched set of keys indicates incomplete probe inputs.
Recording the actual settings from each path remains the verifier's job.

### Interpret repeated scores

For staged LOCAL results with at least two replicates, the analysis Agent
receives a `replicate_review` when a unit has identical candidate readings
across all replicates. It also indicates whether the reported baseline
is constant. A baseline can include a preregistered margin. Review the
learning curves, predictions and seeds before extending a conclusion to other
configurations. Rounding and deterministic behavior can also explain equal
values. The predeclared score and verdict stay in force. The report writer
receives up to eight such notices, each listing up to eight units.

## Decide what to do next

Proposal, design and analysis steps can see up to three recent comparable outcomes for the same expert and component, including clean refutations. The verifier can repair the probe on the same capture. Authors receive specific guidance on entrypoint failures, candidate defects, missing observations or branch closure. When graph evolution is enabled, the Host calls the graph manager only after a comparable outcome in that component's current cycle. Starting with the first debate, require at least one new comparable outcome and respect any higher configured threshold and cooldown. The ordinary analysis, cycle report and final verdict still apply.

Include up to four curated references from prior work under the same section. Each field is text of up to 256 characters. Share only information suitable for the project. The Host never scans other runs for private logs, workspaces or memory.

```yaml
  prior_evidence:
    - source: "Earlier run A / experiment 3"
      protocol: "Validation v2, cold start, paired seeds 0 and 1"
      metric: "weighted F1"
      value: "57.0%"
```

Compare splits, seeds, controls and scoring protocols first. Reproduce an unmatched baseline before claiming an improvement. Only current GOAL evaluation can establish the shared goal.

## Trial and rollback

1. Use a dedicated dev Profile. Check the verifier model, budgets and resources in the preview.
2. In a disposable trial, report a wrong value for one sample arm. Expect a block, a released reservation and a retained submission.
3. Check formal scoring with a compliant implementation. Then change only the formal output. Expect no parser and one charged slot.
4. Pause and resume on the same dev version. Compare the TUI, Web and submission receipts. Check that no attempts remain open after completion.

Remove the section for future runs to restore default scheduling. Keep the original checkout for each existing run.

## Engineering rationale

On December 19 a confirmation requested 500 seconds with 345 seconds
available. The Host suggested a summary, then required a terminal submission.
An empty submission list alone cannot distinguish that refusal from an
unfinished agent. The writer retains the refusal only for that live attempt.
The existing completion record carries the timing to the judge and report.
After interruption a new attempt must obtain its own decision. The audit
checks ownership, prior observations and the pause-adjusted clock. These
checks can move into ordinary submission history if it ever records refused
calls. No experimental outcome or submission is manufactured.

A second two-hour trial repeated a successful screen twice. Its last probe misused the pairing helper three times. Another training job ran into the final report reserve. Git and transactions preserve the source and measurements but cannot choose the next hypothesis, check callable arguments or predict remaining runtime after queueing. The Host reuses accepted submissions, adjudications and clock records. The independent audit checks pre-launch releases. No separate stage ledger is needed. Reliable executor estimates could eventually replace author estimates.

A two-hour trial ended with seven blocked submissions and no formal measurements. Three reviews required changes and four lacked evidence. Treating all seven as implementation defects stopped two research branches. The last submission attempt started with about 40 seconds left and the report could no longer start. Submission identity and atomic writes cannot distinguish the cause of a failed check or allocate the remaining time. The scheduler reads the recorded verdict and the existing pause-adjusted clock. The independent audit checks the decision against historical timestamps. This adds no mutable budget records. Revisit the proportional windows when there is enough run history to estimate stage durations reliably.

In one study only one of 30 submissions reached formal execution. The sample and formal code paths also differed in their data loader settings. Git, unique keys and transactions preserve source and ordering but cannot establish that a formal process ran or that both paths used the intended parameters. This implementation queries the existing submission, terminal and process records and uses one field comparison routine in both phases. It adds no writable counters. Its cost is a run-scoped query and one bounded JSON check in each phase. Remove self-reported field checks when trusted runtime instrumentation provides equivalent coverage.
