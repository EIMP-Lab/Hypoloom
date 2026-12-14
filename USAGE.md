# Running, monitoring and stopping

English · [简体中文](USAGE.zh-CN.md)

Complete [Setup](SETUP.md) first. Run the shell commands below in the control
environment, replacing `/absolute/state/run` and `RUN_ID` with the values returned
by initialization.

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

At the repository root, enter `$autoresearch init` in Codex CLI or
`/autoresearch init` in Claude Code or Antigravity CLI. Append a topic name
to skip Profile selection. Choose resources and literature access, then review the
models, sign-in methods, paths, budgets and notification recipients. Choose
**Prepare only** to finish the preview or **Start now** to launch the run.

Managed start uses `manage_host.py` and user-systemd. The helper checks
`control.sock` readiness before submitting the reviewed request. Each new run
uses a fresh state directory. If a reply is lost, check the original request
and run status before taking further action; do not create a duplicate run.

```bash
hypoloom status --state-root /absolute/state/run --run-id RUN_ID
hypoloom oracle --state-root /absolute/state/run --run-id RUN_ID
```

`status` queries the Host. `oracle` audits the recorded results and lifecycle
without changing research state. A stored `ACTIVE` status alone does not prove
that the Host is alive; check current Host and process observations as well.

## TUI, Web and human decisions

In Claude Code or Antigravity CLI, use this shortcut to select an existing run:

```text
/autoresearch-monitor
```

For an external state directory, specify it explicitly:

```text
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
Finished runs remain viewable after the Host exits. For ambiguous IDs, add
`--state-root` with the exact absolute path.
You can also start an observer directly.

```bash
hypoloom monitor --state-root /absolute/state/run --run-id RUN_ID
hypoloom web --state-root /absolute/state/run --run-id RUN_ID
```

Use `monitor --json` for a JSON snapshot or `monitor --no-web` to disable that
TUI's Web listener. Initialization returns reusable commands but does not open
the observer automatically.

| TUI action | Effect |
| --- | --- |
| **q / Leave monitor** | Close the observer; research continues. |
| **s / Pause or resume** | Review a reversible hold on this run or continue it. |
| **x / End run** | Confirm cancellation and wait for cleanup and the final-report attempt. |
| **h** | Read and answer pending Grounding questions. |
| **p / API recovery** | Inspect provider waits, retry or select a compatible connection. |
| **g / GPU resource recheck** | Recheck resource blocks after repairing the bound GPU pool. |
| **G / Select GPUs** | Add, remove or replace GPUs during a run; active jobs finish on their original devices. |
| **l / Literature retry** | Retry OpenAlex after resolving its access problem. |
| **n / Telegram retry** | Retry notification delivery with the current settings. |
| **b / Report Issue** | Preview and export a support bundle. |
| **? / Help** | View interface help and metric definitions. |

Use **CN / EN** in TUI or **中文 / English** in Web to change the interface language.
Research text, logs and identifiers retain their original language. The TUI
selection lasts for that session; Web remembers it in browser storage when available.

### Browser access

Web listens on loopback and selects a free port by default. Copy the current URL
and SSH command from **Web / local access** or the standalone startup log. Ports
and tokens can change after restart. Fixed ports are optional: use
`monitor --web-port 18080`, `web --port 18081`, or the Profile dashboard's `port`.
An occupied fixed port reports a conflict.

A Web listener opened by TUI stops when that TUI closes; the research Host continues.
Reopen the monitor for the same run to obtain a new URL. Ordinary share links are
read-only. Keep bearer tokens private.

`WAITING_HUMAN` requires a real user answer. `web --allow-human-answers` creates an
operator link for those answers; do not publish it. API recovery, GPU recheck and GPU selection
need a separate operator grant: TUI **p → Browser**, or `web --allow-provider-control`.
Human-answer permission alone does not authorize provider changes.

## Read research progress

The expert cards show current stages, hypotheses, experiments and research
coordination. **Expert details** separates proposal arguments, reading assistants
and experiment work; **Details & history** provides recorded evidence. See
[reading and proposals](docs/guides/reading-and-proposals.md).

In **Hypothesis lineage**, parent links describe revisions and pruning links
record control decisions. Pruning is not scientific refutation. In **Metric trends**,
GOAL measurements use the common acceptance criteria; LOCAL results retain their
own screening definitions. Missing measurements remain unknown. Scores from
different LOCAL experiments cannot be combined to satisfy a GOAL candidate.

For common acceptance, set `evaluation: grounding` in `goal.yaml` before starting.
One complete GOAL candidate must pass all accepted requirements. Without common
acceptance, the default shared goal can finish on an accepted SUPPORTED result.
After goal completion, the Host stops new research, cleans up work and prepares
the final report.

A completed Process is not automatically an accepted scientific result.
Likewise, `COMPLETED` does not by itself mean the goal was achieved. Review the
goal verdict, measurements and final report, including failures and missing evidence.
GPU authorization alone does not prove an experiment used a GPU.

### Usage and activity

Web and TUI distinguish reported tokens, observed unsettled usage and reservations.
The Web header's `≥` marks a known lower bound; missing usage is not zero.
Reservations contribute to budget limits but are not consumed tokens. Current
context usage and cumulative run usage are separate; see
[context and memory](docs/guides/context-management.md).

**Run trends** shows recorded concurrency and request rates. The **Time window**
navigator below the charts displays the full-run RPM overview. Drag either edge
to resize the interval, or drag its middle to move the window. Both charts and
local start/end inputs update together. Touch and arrow keys are supported;
Shift moves ten buckets, and **View entire run** resets the window. Presets and
precise date inputs with **Apply interval** remain available. The page shows the
timezone, recorded resolution and actual displayed range; complete overlapping
buckets are retained. Invalid intervals leave the previous view intact, and
empty ranges show a message. Hover or touch a chart to inspect a point, or use
arrow keys while it is focused. Trend refresh preserves the interval, inspected time
and unfinished input edits. Fixed metric cells prevent movement when RPM digits
or unknown states change. Reload the page to load these frontend updates.
Solid occupancy
lines show bucket-end counts; dashed lines show peaks. Request rates include
retries. Missing observations remain gaps, and historical activity does not
establish current process liveness. **Tokens by stage** shows usage and diagnostic
subsets; overlapping subsets should not be added together.

## GPU scheduling

GPU use requires approved UUIDs, a compatible runtime and matching Profile
permissions. Shared scheduling also requires a pool binding. Its members, live
capacity, reserve and workload estimates determine admission; an expert is not
permanently assigned to one card.

Initialization reviews any managed pool creation or maintenance before **Start now**.
**Prepare only** does not operate services. External pools are explicitly selected
and are not taken over. Changing Profile values does not change existing runs.
See [GPU resources](docs/guides/gpu-resource-planning.md) and
[runtime recovery](docs/guides/runtime-recovery.md).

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

Prefer **x / End run** in TUI. For the CLI, read the current revision with `status`,
then submit a uniquely identified request:

```bash
hypoloom cancel --state-root /absolute/state/run --run-id RUN_ID \
  --request-id RUN_ID-cancel-1 --expected-revision REVISION
```

An accepted cancellation and an exited Host are separate observations. Wait for
task cleanup and terminal state. A managed Host exits after terminal cleanup;
a manually started resident Host may remain available.

A timeout means the reply is unknown. Reconcile the original Request ID before
retrying; do not submit a second identity. `pause` and `resume` do not stop the
service or migrate a run. For `DISPATCH PAUSED`, inspect the cause: submitted
experiments may still be finishing. Do not edit SQLite to force progress.

## API waiting and recovery

Provider failures appear as a cooldown or an operator wait. Submitted experiments
can continue while model work waits. After resolving the cause, use TUI **p** or:

```bash
hypoloom provider-retry-clear --state-root /absolute/state/run --run-id RUN_ID
```

The original Claude Code API workflow supports `--settings /absolute/private/connection.json`
for switching to a compatible connection. Routed runs keep the selected providers
and sign-in modes. For an expired subscription login, sign in again with the
official CLI before retrying. Check the next actual response to confirm recovery. See [API recovery](docs/guides/provider-recovery.md)
for the private file format, scheduled retries and authorization.

Literature and Telegram retries are separate actions. Notification retries do
not reload proxy settings; see [notifications](docs/guides/notifications.md).

## Report an issue

Preview local diagnostics and the scope of a support export:

```bash
hypoloom debug inspect --state-root /absolute/state/run --run-id RUN_ID
hypoloom debug export --state-root /absolute/state/run --run-id RUN_ID \
  --support-bundle --preview
```

To create an archive after review, replace `--preview` with
`--archive --output /absolute/new-support.zip`. Default exports filter research
text, local paths and free-form errors. `--include-private-data` includes additional
research content and is for an agreed private support channel only.

Inspect the actual archive before sharing. Issue descriptions are included in
public exports, and active-run evidence may change between preview and download.
Exports never upload automatically. Use `--recent-failures` or `--attempt-id` to
narrow details; `report.json` records missing or size-limited material.
See [feedback and diagnostics](CONTRIBUTING.md).

## Backup and same-version restore

`hypoloom backup` creates a consistent snapshot through the Host. `hypoloom restore`
writes into a new, absent directory while preserving the original runtime version.
Private model settings are supplied separately and are not included in the backup.
Use each command's `--help` for its required arguments.

Never overwrite an existing state directory. Updating the repository does not
upgrade an existing run, and cross-version migration is not supported.
