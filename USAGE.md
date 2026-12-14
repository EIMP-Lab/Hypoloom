# Usage: running, monitoring and stopping

English · [简体中文](USAGE.zh-CN.md)

For new ACI-25 runs, see [context and memory](docs/guides/context-management.md):
current input estimate, last measured request and cumulative usage are separate. Capacity
recovery reconstructs a short session; API waits use the existing connection
controls. Exhausted nodes show their failure and cannot be reopened by API retry.

First-time configuration is in [SETUP](SETUP.md). At the repository root, enter
`$autoresearch init` in Codex CLI or `/autoresearch init` in Claude Code or
Antigravity CLI. Append a topic name to skip Profile selection. Choose resources
and literature access, then review models, sign-in methods, paths, budgets and
notification recipients. Choose `Prepare only` to finish the preview or
`Start now` to launch the run. The default Run ID is
`<profile>-<YYYYMMDDHHMM>` and the Request ID is that identity plus
`-create-1`; every command targets an explicit state root and Run ID.

## Start and status

For Claude Code, Codex or Google Antigravity, follow the
[runtime guide](docs/guides/agent-runtimes.md) to prepare a registry and a v4
Profile. This CPU-only example inspects the saved `agent_runtime` settings for
`my-topic` from the repository root.

```bash
HYPOLOOM_RUNTIME_FAMILY=hypoloom python -B -m hypoloom.bootstrap inspect my-topic \
  --cpu-only --institutional-browser-mode off --offline
```

Review the providers, sign-in modes and verifier in `effective_configuration.models`.
Once the status is `ready_for_review`, preview the returned `launch_argv` command.
Append `--start` only when ready to start the reviewed run.

Managed start uses `.claude/skills/autoresearch/scripts/manage_host.py` with
user-systemd. It first verifies a read-only STATUS of the fresh root and
`control.sock`, then sends the explicit create request. If a reply is lost,
query and reconcile the original Request ID; never recreate a run with a new
ID. Existing runs are read-only objects; repairing the worktree does not
modify the runtime code a run preserved.

Replace the paths and IDs in these examples with the actual reviewed values:

```bash
hypoloom status --state-root /absolute/state/run --run-id RUN_ID
hypoloom monitor --state-root /absolute/state/run --run-id RUN_ID
hypoloom monitor --state-root /absolute/state/run --run-id RUN_ID --json
hypoloom oracle --state-root /absolute/state/run --run-id RUN_ID
```

`status` queries the Host; `oracle` is an offline read-only audit. A state
file may retain a historical ACTIVE record; that alone does not prove the
Host is still running. Diagnose from durable state, Host service state and
process checks together.

In the original Claude Code API workflow, environment auth uses the approved
`ANTHROPIC_API_KEY`.
Only an explicitly selected existing eligible settings file uses
`--claude-settings`, and that file must be mode-0600. An `apiKeyHelper`
cannot pass qualification, and interactive `/login` OAuth does not mean an
isolated session works; do not switch to `--bare` on your own. The Host's six
invocation budgets come from
`create_run_payload.research_contract.budget.agent_invocation`, including
`token_enforcement_mode`; there is no independently tunable second budget
source.

## TUI, Web and human decisions

In Claude Code or Antigravity CLI, open this repository and select
`/autoresearch-monitor` from slash-command completion. It finds existing runs even
after CC restarts. Restart the CC session after updating if the new entry has
not loaded yet. The original `/autoresearch monitor` entry remains supported.

```text
/autoresearch-monitor
/autoresearch-monitor RUN_ID
/autoresearch-monitor RUN_ID --state-root /absolute/state/run
```

In Antigravity CLI, use `/skills reload` if the shortcut is missing. To bypass the
model, type `!` in an empty prompt to enter Bash mode, then run this from the
repository root with the exact run ID.

```bash
./.conda/envs/hypoloom/bin/python -B -m hypoloom.monitor_launch --open RUN_ID --no-web
```

Inside tmux this opens a TUI window. If it reports `@7`, use
`tmux select-window -t @7` to switch to it. On Linux, if agy omits `TMUX`,
the launcher checks which pane on the default tmux server started the command.
It opens a window only when the parent processes identify a single session.
If you see `tmux_access_denied`, retry from a terminal with access to tmux.
If you get only a command, run it in an interactive terminal.
Finished runs remain viewable after the Host exits.

With no arguments it reads immediate `state/*/state.sqlite` stores. One valid
match from a complete scan can be selected automatically; multiple matches
require your choice. Use an explicit state root for external stores or duplicate
run IDs. The list shows durable state, not Host liveness. An unreadable store or
incomplete scan is reported rather than silently choosing another run.

Add `--json` to print the observer snapshot or `--no-web` to disable the
TUI's Web listener.
Init also returns a reusable CC entry and complete terminal command after a
confirmed Start now. Nothing starts the monitor automatically. Completion
covers the skill name, not dynamic run IDs or gray prompt suggestions; no CC
history/settings or separate active-run registry is modified.

Both TUI and Web start in English. Use **CN** (TUI) or **中文** (Web) in the toolbar
to switch to Chinese, then **EN** (TUI) or **English** (Web) to switch back. The TUI
choice lasts for the current monitor session. Web remembers an explicit choice in browser
storage for that address; if storage is unavailable, it lasts only for the page.
Language changes update interface labels and guidance while preserving filters,
drafts and research state. Research prose, logs, identifiers and commands retain
their original contents. Each viewer chooses its own language independently.
Web expert stage badges retain abbreviations such as LIT, HYP, DES and RUN in both languages.
The top-right run summary shows elapsed wall time (including waits) and observed
token usage (`≥`, with K/M/B/T abbreviations). Durations of at least 24 hours use
days and hours, for example `1d 1h`. Tokens include reported usage and
observed unsettled calls, exclude reservations, and cover the whole run regardless
of filters. Hover for the breakdown. Missing data shows `—`; stale observations
retain the last values, and elapsed time stops at the run's recorded end.
TUI shows reported tokens and observed unsettled tokens separately; add these
to compare with the Web header at the same observation time. `≥` denotes known
usage as a lower bound, not an estimate with a known error margin: missing usage
cannot be inferred, so `≈` would be misleading. Budget bars include reservations
and are not consumption counters.

- **q / Leave monitor**: leaves the current monitor window; the background
  Host and tasks continue.
- **s / Pause or resume** lets you review a reversible hold on this run or continue it.
- **x / End run**: opens an explicit cancellation confirmation; wait for task
  cleanup, the final report and the managed Host exit.
- **? / Help**: a brief introduction to the window and the reliability
  metrics.
- **b / Report Issue**: preview and export a support bundle.
- **h**: view and answer pending Grounding human questions.
- **p / API recovery**: view provider waiting, retry the current connection or
  select another compatible API using a private connection file.
- **g / GPU resource recheck**: after repairing the bound pool, recheck
  Host-observed resource blocks. See [runtime recovery](docs/guides/runtime-recovery.md).
- **G / Select GPUs**: add, remove or replace GPUs during a run; active jobs
  finish on their original devices. See [GPU resources](docs/guides/gpu-resource-planning.md).

- **l / Literature retry**: retry OpenAlex after repair; this is separate from model API recovery.
- **n / Telegram retry**: inspect and retry managed delivery using its current proxy;
  this does not reload proxy settings. See [notifications](docs/guides/notifications.md)
  for proxy setup, access checks and explicit test messages.

Web / local access sits in its own connection-information area. Start the
Web observer:

```bash
hypoloom web --state-root /absolute/state/run --run-id RUN_ID
```

TUI Web, standalone Web and the Profile dashboard default to port `0`: the
OS assigns a free port when each listener starts, allowing multiple instances
on one server. Find the actual URL and SSH command in the TUI's
**Web / local access** panel, or the URL in the standalone/Host startup log.
The port and token may change after restart; use the new address.
For a fixed port, use `monitor --web-port 18080`, `web --port 18081`, or
`notify.yaml.sinks.dashboard.port`. An occupied fixed port reports a conflict
without switching ports; the TUI remains usable. `monitor --no-web` disables
only that TUI's Web listener.

The Web server opened by the TUI lives in that TUI process. Leaving or crashing
the TUI closes its Web listener; the independent research Host keeps running.
For an unexpected exit, inspect `<state-root>/diagnostics/host.jsonl` for
`phase: "tui"` exceptions, then reopen the monitor for the same run. After
reopening, obtain the current Web URL and SSH port from **Web / local access**.

By default it listens on loopback only and uses a bearer link. Ordinary share
links are read-only. `--allow-human-answers` explicitly creates an operator
link that can submit human answers; never publish that link. `WAITING_HUMAN`
needs a real user answer; suggested options cannot be submitted
automatically.

API recovery uses a separate operator grant: TUI **p → Browser**, or standalone
Web with `--allow-provider-control`. Human-answer permission alone does not
permit API switching. See [API recovery](docs/guides/provider-recovery.md).
The same operator recovery grant permits GPU resource recheck and GPU selection. API retry and
GPU recheck are separate actions and do not clear each other's wait.


Web/TUI report usage in **tokens**, separating reported usage, reservations and
unknown records. Model-price availability is not a runtime health signal.
The Web **Metric trends** section keeps a waiting message until published GOAL
measurements arrive. LOCAL screening results appear separately, grouped by one
hypothesis and its recorded measurement definition. A single observation uses a
compact result card; two or more comparable observations form a trend. Short
hypothesis descriptions replace long IDs in the display; hover over the description
for the full ID and measurement rule, or a card's value for its original precision.
Published experiment records retain full IDs and values. LOCAL results never
inherit GOAL thresholds or combine different screening baselines. Running
experiments appear as scores only after their outcomes are published.

Web and TUI give **Grounding Agent** its own card with RPM and cumulative
execution reliability; **Global tasks** contains other run-wide coordination.
Grounding metrics include its query planning and readers. Web metric buttons
open the matching evidence, excluding expert and other global work.
Web **Details & history** shows recorded execution identities,
usage and Grounding input delivery; TUI **d / w** opens diagnostics / Web details.
An accepted result and its delivery to an expert are distinct observations.
Reopen the monitor from updated code; the research Host can keep running. See
[task ownership and sharing](docs/guides/reading-and-proposals.md#understanding-the-expert-card).

## Research loop and completion

For new ACI-26 runs, the Host can run an expert's FORWARD/BACKWARD arguments
concurrently and joins their accepted outputs before SYNTHESIS. Choose **Expert details** on an expert card to distinguish proposal
tasks, hypotheses and reading assistants, including rejected reading calls and
incomplete observation coverage. The overview keeps current work visible; the
details drawer also links to that expert's session history. See
[reading and proposals](docs/guides/reading-and-proposals.md) for tool examples,
capacity/branch limits and retry behavior.

Grounding reads the goal and data and establishes the research constraints.
Experts progress through LITERATURE_REVIEW, HYPOTHESIS_PROPOSAL,
EXPERIMENT_DESIGN_IMPLEMENT, EXPERIMENT_EXECUTION, RESULT_ANALYSIS and
HYPOTHESIS_UPDATE, using Host-owned chain worktrees. Native tools, Bash, MCP
and network access are bounded by per-request permissions. OpenAlex retrieval
and available PDFs form the literature evidence with sources.

The research Observer, Leader, Debate/Judge and the interface Monitor/Web
observer are different responsibilities. Interactions are bounded by
intervals, new-outcome thresholds and context budgets. An execution node may
only finish after the experiments it accepted have genuinely ended and
submitted their results; a dispatch pause or still-queued experiments do not
count as completion.

In new ACI-23 runs, Leader shares evidence-backed advice while peers continue
independent research. It grants no extra experiment, scheduling priority or
hypothesis parent link. The next proposal cycle may adopt, adapt or reject the
advice. Web **Leader & Debate** shows its author, accepted text, source Attempts
and the proposal requests that received it; inclusion does not prove adoption.
The crown indicates active coordination. Older pinned runs retain their original
exclusive-round behavior; this update does not migrate an existing run.

Templates default to a shared goal: an accepted SUPPORTED result can stop the
whole run. For unified cross-expert acceptance, set `evaluation: grounding`
in `goal.yaml`. Then only one GOAL candidate satisfying all common acceptance
rules completes the goal; LOCAL support and partial scores from different
experts cannot be assembled into a success. On success the run enters
STOPPING, cleans up tasks and produces the final report, without continuing
Leader/Debate or further optimization.

The final report distinguishes a completed raw execution from an accepted
scientific result. A retry's accepted result belongs to the Attempt that
published it; earlier lost attempts are not extra successful replications.
GPU device monitoring and permission to use a GPU do not prove this task ran
GPU computations. Task memory observations retain unknown sampling coverage.
Model usage is reported in tokens, separating reported usage, reservations and
unknown records. The frozen summary precedes the first final-report attempt and
therefore excludes the report calls themselves. `reliability-compare` also uses
tokens and tokens per delivered node in its comparison table.

## GPU scheduling

Same-card sharing requires explicitly connecting a GPU pool. The pool's
member UUIDs, the Host allowlist, actual free capacity, reserve, workload
estimates and the run's concurrency budget together determine scheduling; an
expert is never permanently bound to one card. The nonpooled path serializes
by UUID within one state root and does not coordinate other independent
Hosts either.

Init inspects the project endpoint (`.local/gpu-pools/shared/control.sock`) and
reviews the required pool action. Start now can create, reuse, restore or upgrade
a managed pool before the Host starts, subject to dependency and ownership
checks. Changing pool members or reserve is explicit reconfiguration. External
pools must be supplied explicitly and are not taken over. Failure keeps the
current init choices available for recheck or revision. See
[initialization](docs/guides/initialization.md) and
[runtime recovery](docs/guides/runtime-recovery.md).

A pooled Profile can set `budget.min_vram_per_experiment` and
`budget.initial_vram_per_experiment` separately. An initial estimate may only
be lowered after complete, successful and comparable experiment measurements;
the workload floor, OOM feedback and reserve stay in effect. Old runs do not
change budgets automatically with template updates.

## Pause and resume

Press **s** in the TUI and review the action. In Claude Code, Antigravity or
Codex, use the `autoresearch` skill with the same arguments. For example,
in a client with slash commands, enter one of the following.

```text
/autoresearch pause
/autoresearch resume
/autoresearch resume RUN_ID --state-root /absolute/state/run
```

Choose the run, check the path and confirm. **Resume and monitor** also opens
the observer. You can switch sessions or clients without creating a new run.
Use **q** to leave the TUI. **x** requests permanent cancellation.

On current Hosts the research clock and stage retry budgets freeze when the
pause is accepted. **Pausing** means running agents and experiments can still
finish and spend quota. New model tasks, retries and experiment launches wait.
**Research paused** means no attempts remain open. Resume keeps the same run
ID, results, token usage and separate participant holds. If a Grounding question
arrived during the pause, answer it before resuming.

### Subscription quota

The battery shows the account's remaining percentage for each reported model group
and window. The TUI and Web show local reset times. Open **Remaining quota history**
on the Web for recent readings. A question mark means a missing or stale reading.
A provider can omit a window. Task token totals stay separate from subscription usage.

New Hosts pause research when a configured subscription group is exhausted.
An isolated generation limit triggers a new check and a cooldown. Three consecutive
rate-limited rounds can also pause the run without confirming exhaustion.
With Telegram `error` notifications enabled you can receive low quota, pause and
recovery notices. Check the affected group before resuming with **s** or
`/autoresearch resume RUN_ID`. A reset time alone cannot establish recovery.

Manual recovery is the default. To opt in for a new run, include
`--quota-auto-resume` in `/autoresearch init PROFILE` or the bootstrap inspection.
Automatic recovery requires a live Host, a confirmed quota pause, fresh capacity
in the affected window and successful local checks. Manual pauses and unconfirmed
rate limits still need your review. [Provider details](docs/guides/agent-runtimes.md#subscription-windows).

The review checks local credentials, configured proxy listeners, GPU access and
available quota observations. It cannot guarantee remote sign-in or future
GPU availability. If a managed Host is offline, approval can also restart its
verified original bundle under user-systemd. This requires a single paused run,
no open attempts and the original environment. Any failed check keeps the pause.
Use **p** for provider recovery when needed.

An older Host shows **Pause exploration**. Its other model work and time budget
can continue. Reopening the TUI does not upgrade a frozen Host. The existing
`hypoloom pause` and `hypoloom resume` CLI commands control participants.
Add `--expert ROLE` to a skill command with an exact ID for a scoped hold.

## Ending a run

Prefer the TUI's End run. The CLI needs the current revision before
submitting a cancellation:

```bash
hypoloom cancel --state-root /absolute/state/run --run-id RUN_ID \
  --request-id RUN_ID-cancel-1 --expected-revision REVISION
```

A timed-out request means the reply is unknown. Query that same request and
the run state first, keeping the original Request ID; do not resubmit with a
new identity. An accepted cancellation and an exited Host are two separate
observation points. A managed Host uses `--exit-when-terminal` to wait for
the terminal state and side-effect cleanup before exiting; a manually started
resident `serve` can keep waiting for other explicit requests.

`pause`/`resume` are participant controls, not service-exit or cross-version
recovery commands. Under DISPATCH PAUSED, use read-only diagnosis to confirm
the cause; never force state forward by rewriting SQLite. After a run-wide
dispatch exception, the current candidate ends the Agent calls still running
in that run, records them as failed with `dispatch_paused`, and preserves
session and cost observations, avoiding repeated waits that burn model calls.
Submitted experiments still finish through their original execution path;
results not yet collected during the pause are neither declared successful
nor discarded. This is not the same as End run; decide follow-up from the
actual diagnosis. Source repairs only apply to new runs; existing bundles are
not updated automatically, and switching an old run to a new version for
recovery is not supported.

## API waiting and recovery

Provider failures appear in the Web interface and TUI as a cooldown or an
operator wait. Submitted experiments can continue. Consecutive connection
failures do not exhaust individual research nodes. After resolving the cause,
use TUI **p** or run the following command to admit one pending invocation.

```bash
hypoloom provider-retry-clear --state-root /absolute/state/run --run-id RUN_ID
```

The original Claude Code API workflow supports `--settings /absolute/private/connection.json`
to switch connections while keeping the pinned model and original settings.
Routed runs keep the selected providers and sign-in modes. For an expired
subscription login, sign in again with the official CLI before retrying.
Check the next actual response to confirm recovery. See
[API recovery](docs/guides/provider-recovery.md) for the private file format,
Web operator access, scheduled retries and restart behavior.

## Issue reporting and module diagnosis

```bash
hypoloom debug inspect --state-root /absolute/state/run --run-id RUN_ID
hypoloom debug export --state-root /absolute/state/run --run-id RUN_ID \
  --support-bundle --preview
```

After confirming the scope, replace `--preview` with `--archive --output /absolute/new-support.zip`
to export a support bundle. Research text, free-form errors and local paths
are filtered by default; private content requires an explicit
`--include-private-data`. Exports are never uploaded automatically.

In Web, **Run trends** shows experiment/Agent concurrency and total/per-expert
RPM across the run. The **Time window** navigator below the charts shows the
full-run RPM overview. Drag either edge to resize the selected interval, or drag
its middle to move the window; both charts and the local start/end inputs update
together. Handles support touch and arrow keys (Shift moves ten buckets), and
**View entire run** resets the window. Preset ranges and precise start/end inputs
with **Apply interval** remain available. The timezone and displayed recorded
range are shown. Custom intervals retain complete
overlapping buckets at the recorded resolution; zooming does not create finer
observations. Invalid intervals leave the previous view intact, and empty ranges
show an explicit message. Toggle request series and inspect one bucket by hovering
or touching a chart, or use arrow keys while the chart is focused. Refresh preserves
the applied interval and inspected time, without overwriting unfinished input
edits. Metric cells keep their positions as RPM digits and unknown states change.
Solid occupancy lines show bucket-end counts; dashed lines show peaks.
RPM is averaged within each bucket, includes
retries, and leaves gaps for unavailable capture. These recorded intervals do
not establish process liveness. The data comes from server records even while
the browser is closed. Reload the page to load frontend updates. An older
observer without the trends API must be reopened after updating; old runs are
readable where their diagnostic evidence exists.

Run-scoped downloads automatically include `runtime-trends.json` and
`runtime-trends.csv`, regardless of the selected Attempt scope. Public copies
replace expert names with aliases. Package limits and missing capture remain
explicit in `report.json`; no extra checkbox is needed.

`--recent-failures` selects the last three failing commands by failure time,
their retries, the first unrecovered failure's retry chain, recorded final-report
Attempts and goal/outcome/verdict sources. The package distinguishes the
run-wide summary, selected details and supporting sources; missing or trimmed
records are listed explicitly. `--attempt-id` restricts details to that Attempt
and its direct sources. Source availability is separate from exported fidelity:
sanitized or omitted text is not an exact replay fixture. README and report.json
show the observed run state/revision, failure groups and exporter environment;
recorded Attempt versions are separate and may be unknown. Downloads read fresh
evidence and can differ from the preview of an active run.

Scope, private content and size are independent: private export does not mean
all Attempts. Every scope retains compact run-wide terminal fact/artifact
identities and the existing accounting projection, including observed usage,
unknown reservations and cumulative run/role limits. Exact-Attempt selection
keeps other research bodies out. These records do not independently recompute a
scientific result, and successful Process exit is not a scientific verdict.

Critical metadata is collected before large transcripts/provider bodies. Preview
and README expose total, individual-file, file-count, inspection-count and
15-second attachment collection limits; this is not an end-to-end export timeout.
Debug detail space is one quarter of the total byte limit. `not_inspected` means
the remaining scope was not visited, with unknown file counts; `not_applicable`
means the recorded effect never launched. Select an individual Attempt for a
collection cutoff. Use `--max-file-mib` for an oversized individual file, or
`--max-total-mib` / `--max-files` for the corresponding package limit. Missing
historical records cannot be reconstructed by increasing any export limit.

The browser also accepts an optional description. CLI equivalents are
`--issue-actual`, `--issue-expected`, `--issue-steps` and `--issue-occurred-at`
(include a timezone). These fields are included even in public packages; review
them before sharing. Each field accepts at most 2,000 characters.

Before a new run, Profile admission materializes the exact target Git commit in
a disposable directory using the execution validator. Escaping symlinks and
other incompatible trees fail before research starts. `resource_visibility` in
the admission report shows the generic execution mount projection for declared
roots; it does not establish that every required dataset/model is present.

`debug rehearse-chain` runs subsequent modules in a fresh state root; it is
an experimental operation that needs explicit authorization, and the source
run stays read-only. See `hypoloom debug rehearse-chain --help` for
parameters.

## Backup and same-version restore

`backup` takes a consistent snapshot through the Host; `restore` writes
offline into a new root that does not exist yet, preserving the run's
original version boundary. The private model settings needed for recovery are
supplied separately and never enter the backup. Do not interpret a restore as
the current worktree taking over an old run, and never overwrite an existing
state root. See `hypoloom backup --help` and `hypoloom restore --help` for
parameters.

Notification configuration is in [notifications](docs/guides/notifications.md).
Before a new expensive topic run, check the [qualification status and
acceptance rules](docs/qualification.md).

### Reading research progress and tokens

After Grounding accepts the goal criteria, GOAL displays one panel per numeric
criterion even before measurements arrive. Boolean criteria and validity checks
are shown separately per experiment; missing values remain unknown. LOCAL cards
show the declared criterion and its recorded pass/fail meaning. Passing LOCAL
does not establish superiority to a baseline or the shared GOAL verdict.

The expert indicator pulses only when there is durable OPEN work and the Host
responded to this poll. Without confirmed Host contact it is static amber; neither
state proves worker liveness or scientific progress. **Tokens by stage** and
**Expert details** show reported tokens, failed-call and context-recovery subsets,
open observations and reserves. Subsets may overlap; reserves are not consumed
tokens. The TUI evidence panel uses the same stage totals.
