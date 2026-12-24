# GPU readiness, recovery and runtime observations

English · [简体中文](runtime-recovery.zh-CN.md)

Existing runs keep their pinned runtime. Updating the checkout leaves retained
runs and their GPU services unchanged.

## Offline cancellation

If an interrupted Host leaves an `ACTIVE` run, check the controller, process
groups and pool leases separately. A stopped subscription run with ACI 51 and
lifecycle v13 can use reviewed offline cancellation when its original launch
selected subscription authentication explicitly without per-provider overrides.
The controller checks the exact revision, original interpreter and bundle,
released leases and absent processes. A paused run, open human decision or
unfinished experiment blocks this operation.

The operator must approve ending that run. The isolated worker starts no
model or GPU work. It uses the original Host to record `CANCEL`, close abandoned
Agent attempts as `LOST`, preserve session evidence and finish as `CANCELLED`.
An interrupted transcript may be missing. The Host records that absence.
No final report or goal verdict is generated. Verify the audit and cleanup
before starting another round. For a lost reply, reuse the reviewed run ID
and original revision. [Pool maintenance](initialization.md) offers this choice
separately from ordinary cancellation.

New Hosts recheck the shared evaluator directory against the frozen request
when reopening an Agent workspace. Undeclared files, links or changed sources
block reuse. Older frozen Hosts retain their original checks. During offline
cancellation the archive can preserve their interrupted session without using
its inputs for new work.

## Status during slow scheduling

New Hosts answer `STATUS` from the latest published Host observation through a
separate socket I/O thread. The response keeps its original `run_revision` and
adds `status_snapshot` with observation time, age in seconds and a `stale` flag.
A responsive socket alone does not prove that scheduling is progressing.
Web/TUI use observations older than five seconds only as freshness information;
their state display falls back to the read-only database view. Existing frozen
Hosts keep their earlier transport behavior.

Cancel, pause and other control operations still run serially on the Host owner
thread and validate the supplied revision. They may wait for a slow operation.
A full command queue returns `host_busy`; retry with the same request identity.
If a response is lost, use the existing replay behavior rather than creating a
second operation. Updating source does not update a retained runtime bundle.

## Task retries and source preparation

New measurement declarations explicitly select strict or inclusive success
comparisons. Adjudication checks the exact terminal outcomes and permitted
references during native Stop, while the invocation can still correct its output.
The same Host validator remains authoritative at final admission. Error feedback
names the chain, accepted outcome, expected status and submitted status. Existing
correction and task retry limits still apply; no verdict is rewritten automatically.
An exhausted adjudication task remains final-failed. Updating the checkout, API
recovery or ordinary resume does not reopen it or migrate a retained run.

Agent retry allowances belong to one logical task (`command_id`), not an expert's
entire run. `max_retries: 2` permits the initial model attempt plus two retries;
`max_infrastructure_retries` independently bounds infrastructure failures for that
task. A task that completes within its allowance does not reduce the next task's
allowance. Historical failure counts and costs remain available for accounting.
An HTTP/tool response or an execution handoff is not completion of the whole
logical task; query-plan corrections still have their existing finite allowance.

Web/TUI distinguish **Retry limit reached for this task** from **Failure is not
automatically retryable**. A final failure does not imply the whole run stopped.
API recovery does not reopen a finalized task. Inspect its exact failure stage:
workspace preparation can fail before any model request has started.

New workspaces fetch only the pinned Git commit and its reachable history into
an independent private repository. Unrelated branches and unreachable objects
are not copied. Source working trees remain untouched; finite Git timeouts still
apply. Fix the preparation cause before considering another research attempt.

## Device failure and execution allowances

For a failed GPU Process, ACI 30+ captures bounded kernel Xid evidence when it can
match the granted device, owned process identity and execution time. Missing
permissions, incomplete logs and unknown ownership remain explicit limitations.
An attributed Xid 38 pauses that execution node through the existing GPU resource
recovery flow; other nodes and collection can continue. Xid 43 or a CUDA error
message alone does not receive this classification. This correlation does not
prove a defective physical card or imply that other cards are immune.

Inspect the device and driver before using the existing operator resource recheck.
Recheck confirms availability, not long-term hardware health. The framework does
not reset devices or automatically retry a confirmed device fault. After recheck,
replacement experiments have a separate finite allowance using
`budget.max_infrastructure_retries`, counted per execution node independently of
Agent infrastructure retries. Ordinary replacements use `inner_loop.repair_attempts`.
Total experiment, wall-clock, cost and invocation limits still apply.

`list_my_experiments` and `wait_experiment` expose `execution_budget`, including
used/remaining allowances and whether recheck is required. Web/TUI show device
recoveries separately. An initial submission plus two ordinary repairs is three
experiments. A research round comprises literature, hypotheses,
design/execution/analysis, adjudication, update, report and evolution; scientific
iterations and repairs remain inside their cycle. For ACI 31 and later, expert
inputs report the current round without a round ceiling or remaining-round count.
Continuation still requires an eligible lineage and available run budgets; goal
acceptance, lineage termination and operator cancellation remain stop conditions.
Earlier admitted runs retain their original round limits.

## Web observation freshness

The **Run trends** dialog has its own bounded history read. It prioritizes recent
activity and retains parsed metadata in a bounded observer memory cache. When
history is still loading, the dialog says so and continues after one second;
completed reads refresh every minute. Opening the dialog again does not discard
that progress. Missing capture remains unknown, not zero traffic. Closed captures
are revalidated at least once a minute; active captures are checked on each read.
Restarting the observer discards only this disposable cache, not the source logs.

**Requests per minute** uses timestamps from the API relay, including retries.
For AGY, Codex and Claude Code subscriptions, the CLI can issue several model
requests without exposing each request time. **Subscription Agent starts per
minute** counts each process-bound Agent attempt once at its recorded start,
including retries and attempts that fail a login check. The live header counts
network admissions in a rolling 60-second window, so its values can differ.
For a mixed run, switch between API RPM and subscription starts in the chart.
The exported `subscription_starts` and `subscription_starts_per_minute` fields
keep the count and rate separate from API requests.

The Web observer reads its last complete observation while the next one is
prepared in the background. **Preparing snapshot** means the first read is still
in progress. **Connected · updating** means the connection works and a replacement
is being prepared. **Data …s old** reports the age of the data, even when HTTP
requests succeed. **Refresh failed** preserves the previous observation while
the server retries. **Poll timeout** describes the browser request, not an
experiment deadline or proof that the Host has stopped.

The browser polls every three seconds after each response, allows eight seconds
per request, and marks data older than 15 seconds as stale. Hidden tabs pause
polling. Returning to the tab requests an update. History and selected details
load independently, so a slow detail does not stop status polling.

The shared background reader allows up to ten seconds for the resident Host's
STATUS reply. HTTP polling remains nonblocking while it waits. The shorter
three-second synchronous probe can expire during a busy Host tick, leaving
expert activity unconfirmed and RPM unavailable even though model calls continue.
The background allowance does not make an old or incompatible reply live: the
existing snapshot matching, data-age checks and timeout backoff still apply.
Longer Host stalls can therefore still show unconfirmed activity.

Ordinary refreshes reuse validated invocation-evidence summaries while a separate
background reader loads missing history. Tool counts and required-action coverage
may initially be unknown, then fill in on later refreshes. Changed captures
invalidate their old summaries; unknown evidence is never treated as zero tools
or a missed action. Selecting an Attempt still reads its detail directly.
This reduces historical log work on the refresh path; full row aggregation and
Host tick delays can still affect large or busy runs.

New Hosts also reuse unchanged committed STATUS summaries and verified runtime
file identities. Traffic, cooldown expiry and process activity remain live. The
first query after a write and changed-file verification still require full work;
large summaries and other Host operations can still take time. These Host changes
apply to newly created runs using the updated runtime. Reopening a monitor does
not replace an existing run's frozen Host, and cross-version migration is unsupported.

Backend observer fixes require reopening the monitor to load the updated Python
code; reloading the browser only reloads Web assets. Reopen the monitor for the
same state root and run ID and use its new startup URL. Leaving the monitor with
`q` does not stop the Host or its experiments. Do not resume or migrate a run to
update its observer.

## Scientific iterations and execution repairs

Expert cards separate initial experiments, scientific iterations and execution
repairs in the latest accepted cycle. Parallel hypotheses and successful scientific
iterations do not increase another execution node's repair count. Expert details
show each chain/iteration's recorded repairs, its admitted repair allowance,
experiment identities and recorded outcome or validation code.

An allowance-used observation requires both the scoped count and a recorded
repairable failure. Reaching the count while an experiment is pending is not a
failure; successful or cleanly refuted execution clears the repair warning while
retaining its history. Older iterations and stopped runs label warnings historical.
Counts do not establish scientific convergence or identify a model-related cause.

Batch runs use their recorded version, execution-node identities and frozen Profile
budget. Legacy single-chain runs retain their original cycle thresholds; missing
batch identity is unknown, not a zero count or a guessed legacy chain. These are
observer corrections: Host admission, repair limits and scientific acceptance do
not change. A newer independent observer can read supported retained records;
reopen it to load the correction. The frozen run bundle is not replaced.

## Completion and final-report evidence

In new runs (ACI 51), an explicit operator cancellation closes pending work
and ends in `CANCELLED` without starting a model call for a final report.
When no report was already accepted, the local research view and monitor
export include `CANCELLATION.md` with recorded counts and evidence references.
This summary creates no scientific verdict. Earlier runs keep their original
stop protocol. Successful completion and integrity failures retain their report
requirements. Use pause if you plan to resume later.

Query planning shows the actual publication-year windows so a single search
can cover historical and recent terminology. All requested strata remain
mandatory.

Web shows recorded final node failures separately from durable run state. Expand
the list for owner, stage, chain, time, reason and Attempt details. These nodes
have exhausted automatic recovery; unrelated work may continue. Check Host
liveness, dispatch errors and Process observations to assess the whole run.
Failures remain visible after completion, and TUI uses the same node count.

New runs keep bounded diagnostic log excerpts valid UTF-8, including progress
bars cut at the byte limit; non-text log bytes appear as replacement characters.
Original logs remain available unchanged. This prevents a log excerpt from
blocking an otherwise valid analysis request before the model is called.

Complete responses must be one JSON object as ordinary final text. Let the native
Stop hook validate that message; calling its internal socket manually does not
finish the response. A connection closed before a complete request is recorded
without disabling later validation. A changed invalid completion revokes prior
acceptance and can be corrected within the same configured limit and deadline.
The Host requires the actual final message to match the accepted text; it never
substitutes an earlier candidate or removes surrounding prose. Invalid session
identity, malformed complete transport frames and validator failures remain fatal.
These changes apply to new runs and do not rewrite historical red error records.

Local parser `value` and optional `baseline` must be finite scalar numbers;
per-dataset detail belongs in raw artifacts. Invalid fields are named as
`result.value` or `result.baseline`. Native Stop rejections survive into retry
inputs without a secondary missing-source error replacing the cause. VALUE
comparison may omit baseline; other declared comparisons still require it.

Implementation completion checks the actual sources and cumulative Git patch
before the native Agent exits. Oversized output is returned to that same call
for correction within the configured Stop limit. The invocation's output-byte
budget includes the candidate and Base64-encoded files: tracked and untracked
changes both count, and a captured source also appears in its patch. Reduce the
actual files when this feedback appears. The final response still undergoes full
validation, including usage and diagnostics that become available only at exit;
leave space for that metadata. Updating the checkout does not change old runs.

After the CLI exits, new runs accept identical completion replies caused by same-session
background-task notifications only after identity, current-output validation and
cumulative accounting checks. The final cumulative ledger is charged once.
Changed or unaccounted extra completions remain failures.

Final reports receive Agent attempt status counts and unsuccessful-attempt
references separately from exhausted/nonretryable nodes. Recovered failures and
operator cancellations still belong in the history. Bounded accepted summaries
and declared raw text measurements come from verified publications; the report
index identifies omitted files. Missing GOAL acceptance is not evidence that no
raw test observations exist. LOCAL or failed-work observations cannot become a
new accepted verdict through the report.

Per-outcome Process rows and the response summary use the same
`process_attempt_details` and `process_attempts_by_returncode` inputs. Explicit
return codes, terminal reasons and validation codes are checked against those
records in both the Markdown report and the response summary. A canonical
`EXECUTION_FAILURE` can coexist with a `CANCELLED` Process; it does not establish
`raw_execution_failed` or rc=70. Retained reports are never rewritten to make
them pass a newer audit.

When Grounding retrieval loses required literature strata after a valid query
probe, the Host records the actual pre-model retrieval failure and replans that
exact query within the existing retry limits. It neither invents an Agent call
nor copies earlier model charges. Host restart reconstructs the same decision
from durable Attempts. No existing run is migrated by updating this checkout.


## Initialize GPU research

Refresh device observations on every init and review the exact UUID subset.
A previous selection is a default suggestion, not authorization for another
run. GPU occupancy describes capacity; it does not grant permission.

The standard managed pool lives under the project at
`.local/gpu-pools/shared/control.sock`. It is not a system-wide public pool.
Overlapping runs share the controller, while each run has its own namespace
and an explicitly allowed GPU subset. A compatible pool may contain more GPUs
than the subset selected for a run. Cross-project or multi-user sharing requires
an explicitly configured common service.

Init uses `bootstrap inspect` to separate present readiness from a safe
preparation plan. A missing or incompatible project pool can offer Start now
when its creation or update is reviewable. ACI 28 still requires
`resource_replanning/1` before Grounding or any research Agent. Busy compatible
devices are a capacity wait.

`--managed-pool` connects bootstrap to the managed service helper. Review the
exact `--pool-action` (create, reuse, restore, upgrade or reconfigure), full pool
membership and reserve. The run's UUID subset is separate from pool membership.
A compatible pool is reused without restart; an upgrade preserves its known
configuration and database. A stopped service whose configuration is unknown
requires explicit reconfiguration of those values. Plain `ensure` retains its
create/reuse-only behavior; replacement requires the reviewed action.

Maintenance checks CREATED bindings, terminal run states, controller/process
ownership and every unreleased pool request. CPU work, Grounding, API waits and
paused runs remain dependencies even with no GPU requests. Unknown ownership or
an unreadable database blocks replacement. Short-lived directory coordination
covers maintenance and new Host admission; known controller locks prevent old
roots from resuming during maintenance. These are project-local checks, not a
machine-wide registry. The canonical pool requires new state roots under its
repository's `state/`; external roots and cross-project sharing use explicitly
configured external services. External services are not automatically replaced.

Bootstrap prepares the pool, verifies the live service, then starts the Host
and creates the run. Failures preserve the current init choices and offer
recheck, revised selection, Prepare only or cancellation. There is no silent
nonpooled/CPU fallback. Prepare only performs no pool or Host lifecycle action.

For an exact reviewed `RUN_ID:REVISION`, init can use the original frozen Host
to close a retained run whose Host/process ownership is absent and whose pool
requests are released. Original launch inputs must be available. CANCEL precedes
Attempt recovery; only closure and the original budgeted final report may run.
The stopped pool need not acknowledge already released requests again. Existing
dependency checks still run after closure. Legacy bundles lacking this capability
remain blocked rather than being migrated; see [Initialization](initialization.md).
A healthy pool survives a later Host-start failure. Service history is retained;
there is no automatic database migration or guaranteed binary rollback.
See [initialization](initialization.md) for the compact entry point and timings.

## Recover a pre-submit pool failure

If the Host observes an incompatible, inaccessible or unauthorized pool during
resource inspection or GPU submission, it records the affected node and Attempt
in the existing workflow history. A transport outage gets one bounded read-only
recheck. Persistent faults stop that Agent, archive its diagnostics and account
for its invocation as a technical failure. They do not produce an experiment,
scientific result or successful execution node. Native Stop can exit on this
Host-confirmed state without demanding a fabricated submission.

The affected node waits for resource recovery. It cannot bypass the fault by
submitting CPU work or `gpus: 0`. Unrelated nodes and already submitted experiments
retain their existing scheduling. Scientific candidate errors, insufficient
capacity requiring a smaller workload, and normal capacity queues keep their
existing handling. API recovery does not clear a GPU fault.

Repair the same bound service, then choose **Recheck GPU resources** in the Web
operator recovery link, press **g** in the TUI, or run:

```bash
hypoloom resource-recheck --state-root /absolute/state/root --run-id RUN_ID
```

The Host checks capability and allowed UUID membership and requires the faulting
Agent's cleanup to finish. It clears only the observed blocked nodes. Existing
retry, wall-clock and monetary budgets remain in force. A repeated request ID is
idempotent; after an uncertain reply, retry that request rather than creating
another action. Web control requires the existing scoped operator recovery link
(`--allow-provider-control`) and same-origin authentication. Monitoring links
remain read-only. This operation does not change devices, pool binding or API.

`resource_blocked` and `resource_rechecked` are available in the existing product
event stream and notification event selection. Adding either to an external sink
is an explicit configuration choice; existing subscriptions are not expanded.

## Interpret progress, context and costs

STATUS and Web show actual CPU/GPU grants, owned-process liveness, log byte
counts and last-write ages. Durable `OPEN` means unresolved ownership. It is not
a heartbeat. An alive process with silent logs has unknown scientific progress;
absence of output alone does not cause cancellation. Offline views cannot
confirm OS liveness. Support reports retain the available derived observations.

Training scripts should flush meaningful stage, trial/seed, epoch and elapsed-time
messages to stdout/stderr. Use bounded LOCAL screening before full GOAL evaluation
where the admitted methodology permits it. Do not silently reduce frozen trials,
change the parser or lower the goal to make a slow experiment finish.

Context measurement in ACI 28 retains complete provider usage when the only
change is appended text in the last user message (possibly followed by unchanged
CLI system messages), additional text messages, or known cache/text representation
changes. Model, tools, protocol, signed thinking and existing message content
remain exact. The original observation plus conservative new bytes supplies an
estimate; estimates never become measured anchors. Unknown changes retain the
conservative fallback and bounded reconstruction path.

Native compaction starts and completed boundaries are separate observations.
Local context refusals, provider context failures and incomplete forwarded requests
are also reported separately. Zero completed compactions does not prove no attempt
occurred; missing events and failure attribution remain unknown. These counters
are not inferred from a prompt mentioning “summary”.
The Web view separates transcript coverage from start-event coverage. With
`stdout_partial`, starts are only those retained in the log tail; missing earlier
events remain unknown, so starts and total completions cannot simply be subtracted.

Web/TUI usage indicators use tokens throughout: reported usage, failed/recovery
invocations, reservations and unknown usage stay separate. Missing model prices
are not operational alerts. Historical cost evidence and configured financial
limits remain available internally; this does not imply verified savings.

A Host tick counts an Agent dispatch only after admitting its Attempt. Visiting
an execution controller whose owned experiment is still pending does not consume
the tick's dispatch allowance, so ready peer tasks can continue. Idle authorized
GPUs do not by themselves prove a scheduler problem: inspect runnable requests,
actual grants and Process liveness separately.
