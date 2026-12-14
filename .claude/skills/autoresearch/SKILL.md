---
name: autoresearch
description: Bootstrap local Hypoloom paths or operate the independent Workflow Host. Routes /autoresearch to provider selection and init, read-only component-profile admission, exact run creation, status, monitor, explicitly authorized notifications, retained module debugging, oracle, cancellation, backup, or offline restore. Never falls back to the retained legacy runtime.
argument-hint: "[init|pause|resume|monitor|status|oracle|cancel] [run-id]"
---

# /autoresearch — bounded Hypoloom operations

Use this skill only for the independent `hypoloom` runtime. The user
invokes `/autoresearch <subcommand> [args]`. If the subcommand or an exact
target is missing, show the supported operations and stop, except that `init`,
`monitor`, `pause` and `resume` use the read-only choosers below. Never infer a run from a legacy active pointer. `init` orchestrates the selected runtimes. Other subcommands use the Hypoloom CLI.

## Routed runtimes

For Codex, Google Antigravity, subscriptions, per-stage routing or a model registry,
follow the [shared interactive init](../../../.agents/skills/autoresearch/SKILL.md#interactive-init).
Use Claude Code's native question tool throughout, independent of the research provider.
Preserve explicit routing choices, the review below and the separate launch decision.

## Runtime boundary

For Grounding questions and shared acceptance, read the [runtime boundaries](references/init-details.md#grounding-and-shared-acceptance).
User answers and scientific acceptance remain separate from launch authorization.

Check inherited `HYPOLOOM_RUNTIME_FAMILY` before every invocation. An absent value is allowed for every operation.
A nonempty value other than exactly `hypoloom` stops every operation, including init. Never override a conflict.
Set `HYPOLOOM_RUNTIME_FAMILY=hypoloom` in the environment of every Python helper, independent check and CLI child.
Pass the qualified control Python and explicit Profile and state roots wherever needed.
Complete init in the same Claude interaction. Do not force a relaunch to export variables.

Use the project interpreter and the private Profile root.

```bash
CONTROL_PYTHON="$REPOSITORY/.conda/envs/hypoloom/bin/python"
PROFILES_ROOT="$REPOSITORY/profiles/local"
STATE_ROOT="$REPOSITORY/state/$RUN_ID"
test -x "$CONTROL_PYTHON"
PYTHONDONTWRITEBYTECODE=1 HYPOLOOM_RUNTIME_FAMILY=hypoloom \
"$CONTROL_PYTHON" -c \
  'import sqlite3; assert sqlite3.sqlite_version_info >= (3, 51, 3)'
```

Never fall back to another runtime or an old research repository. An unsupported
profile is a stopped Hypoloom admission. No legacy runtime bridge is provided.

Only forward `--quota-auto-resume` on explicit opt-in for this run and show it in review.
It covers confirmed quota holds only. For status and resume report the affected model group,
windows and reset times when known. A 429 alone does not identify a depleted window.

## Bootstrap init — aggregate checks, one reviewed launch

`/autoresearch init` has no corresponding `hypoloom.cli init` subcommand.
Use the deterministic bootstrap interface below. Do not rediscover its checks
with grep, hand-written Python, repeated shell probes or source inspection.
Read [Initialization reference](references/init-details.md) only for a specific
compatibility blocker, custom source or new Profile authoring.

Inspection performs **zero writes**. Explicit institutional preparation may create
its temporary connection and control directory; research launch remains separate.
No Host, Agent, service, scope, or run exists because of inspection. Do not contact a model
provider, install dependencies, send notifications, or change existing Profiles,
research runs, credentials or project settings. Preserve an inherited nonempty
runtime-family conflict; never override it. Every Python invocation uses
`PYTHONDONTWRITEBYTECODE=1 HYPOLOOM_RUNTIME_FAMILY=hypoloom`.

### 1. Inspect once

Resolve the repository with Git, then use its qualified control Python:

```bash
PYTHONDONTWRITEBYTECODE=1 HYPOLOOM_RUNTIME_FAMILY=hypoloom \
"$CONTROL_PYTHON" -B -m hypoloom.bootstrap inspect \
  --repository "$REPOSITORY"
```

Without an explicit Profile, ask the generated Profile question first, even for a single topic.
Inspect resolves its registry and sign-in method after selection. Preserve explicit choices without asking again.
For unrouted Claude runs, ask the generated base-model question unless the user supplied `--claude-model`.
Never supply a settings default as a user answer. Choosing a model leaves settings and credentials intact.

Use `--allow-gpu` only when selected. Default to all usable pool members without per-card questions.
The Profile sets initial selection unless overridden by `--gpu-device-uuid`. CPU-only and nonpooled modes
require explicit choices. External pools require the socket, namespace and server UID without fallback.

Inspect returns checks, blockers, timings and `launch_argv` when ready. Never print populated Profiles,
settings, tokens or raw environments. `--offline` skips the advisory version reminder.
Report classifier timeouts separately from helper timings. On repeated admission timeout, keep choices
and report the unavailable approval service. Never disguise commands, disable Hooks, expand permissions or loop.

### 2. Fill only missing choices and review

**Program-owned questions and answers.** Pass `--ui-language zh-CN` for a Chinese interaction,
otherwise `--ui-language en`. Call the built-in AskUserQuestion directly with `interaction.questions` unchanged;
do not regroup, translate, rename or extend it. ToolSearch searches deferred tools only;
no match does not make a built-in unavailable. Do not replace the question UI with prose.
If direct dispatch fails, report that error and preserve the current choices for correction.
Save the original returned `answers` object to a private `.local/` JSON file using Write;
run `interaction.answer_argv` unchanged, replacing only `<answers.json>` with that path.
The program returns the next questions/commands. Never fill unanswered fields, drop choices, split publishers or reconstruct argv.
If the user cancels, stop. Partial/stale/invalid answers cannot start anything; show the error
and use the same generated questions for correction. `configuration_required` identifies missing
configuration outside the displayed questions; use the documented configuration entry, not source rediscovery.

Publishers use fixed groups of three plus an empty-group option. All may be selected; the program handles iteration and the eight-tab bound.
Placement, Profile selection and recommendations never imply a publisher answer. Already explicit
CLI choices are retained and not asked again. Do not bypass inspect or treat an answer file as launch approval.
Unselected institutional routes stay disabled; public retrieval is independent. For unattended stability, use
`--institutional-prepare-failure-mode public_only`; see [details](references/init-details.md).

Re-inspect with the same identity. Run returned `init_session_argv` unchanged in the background;
it owns client preparation, policy merging, final review and explicit launch. Otherwise use
`institutional_preparation_argv` with `--agent-session`. Relay `instructions_argv` output verbatim.
Use `status_argv` for current `reply_argv`; append the exact offered reply with `--text`,
and `--sample` only for sample verification. Never use background stdin.
Connection checks advance automatically; retries never extend deadlines. Arm one generated `watch_argv`
after connection instructions/platform replies; never overlap observers or infer answers.
At `status.state=awaiting_launch`, preparation is complete. With `launch_review`, relay current instructions
and immediately ask fixed Start now / Prepare only choices (plus retry if offered). Do not write a scratch reader,
reread notification files, merge modes, re-inspect or compose a second review. Submit the user's exact `reply_argv --text`;
the program launches only after Start now. Do not also run `launch --start`. Read background `bootstrap_result`;
`launching` is processing, not a question. Rejected/expired replies authorize neither a separate launch nor a new identity.
Without `launch_review`, read `summary` and enter the legacy separate review path.
Never wait for process exit before asking; the review retains the connection at most 600 seconds.
On an offered retry, execute `remaining_preparation_argv` unchanged: same-root `preparation retry`,
preserving identity/results. Prepare only/cancel must execute returned `finish_argv`; expiry never starts research.
Explicit finish/skip during preparation releases scope directly; read its final background result.
Only explicit preparation opens the browser; it authorizes no Host/run, Profile writes or model calls. SSO/MFA stays in the browser.
Show `preparation_summary`: no sample means not_checked; sample_verified proves only paper readability, not login/subscription.
Report public PDF, browser PDF or HTML accurately.
Fixed-sample challenges fail and advance; never require per-paper solving or call HTML a PDF.
Only for the separate preparation path, merge `provider_modes` by platform, replacing old values; re-inspect and review without replaying
completed/skipped preparation. Missing access never blocks research. Review auto/public_only/disabled
and finite 120-second acquisition / 600-second manual defaults. TUI observes; optional manual controls use authorized Web.

For enabled institutional browser modes, read the [connection lifecycle details](references/init-details.md#connection-lifecycle)
before relaying setup instructions. Preserve program-generated identities and authorization.

Ask only about returned missing fields or requested changes; group related choices. Show proposed model/auth as defaults,
not inherited from interactive `/model`; explain actual Profile model/effort overrides in `effective_configuration`.

Preserve the run ID/state root/request ID from `identity` on every inspection; never
recapture a timestamp to bypass conflicts. Final review shows full pool membership
and the Profile's initial subset; generated argv pins both. TUI G adjusts the run subset.
Discovery never operates a pool, starts a run or bypasses device/pool permissions.

Adoption keeps the existing local Profile untouched. For a new Profile use
`bootstrap prepare --template ... --set ... --summary` and the existing six-file
format. Public templates contain no secrets. The user fills credentials locally.
Never put them in `--set`, arguments or chat. Read the detailed authoring
reference for this branch; do not migrate a retained Profile or run.

**Shared pool.** GPU init defaults to `--managed-pool`, selecting the project's canonical
`.local/gpu-pools/shared/control.sock`. A compatible pool is reused even when
its members exceed this run's subset. Busy devices are a capacity wait.
A missing/outdated pool can be prepared in init; a subset pool needs maintenance.
Report added devices and dependency blocks without cancelling work. Review the exact
`--pool-action` (create/reuse/restore/upgrade/reconfigure), full
`--pool-device-uuid` membership and `--pool-reserve-mib` returned by inspection.
Upgrades preserve existing configuration; membership changes require explicit
reconfiguration. Paused, CPU, Grounding and API-waiting runs remain dependencies.
Unknown ownership blocks automatic replacement. External pools are only checked
and reused. Different private pools must not coordinate the same shared device
set independently. The canonical managed pool requires repository-local state
roots; external roots use an explicitly configured external pool.

Before pool reconfiguration, retirement or retained-run cancellation, read
[Pool dependency handling](references/init-details.md#pool-dependency-handling).
Use only the generated questions and reviewed scope; inspection and Prepare only
never cancel runs or change pool state. Preserve existing authorization when
rechecking pending cleanup. Never bypass ownership or frozen-bundle boundaries.

Distinguish `start_ready` from `prepare_available`: a safe creation/upgrade plan
can offer Start now before the service is ready. For blockers, keep this init
open: recheck, revise affected choices, Prepare only or cancel. Preserve prior
answers and do not ask the user to start the whole conversation again.
`pool_configuration_unknown` means the service configuration could not be read;
show its `detail` when present. It is not an activity/dependency verdict. Historical
binding counts alone do not establish active dependencies. Recheck with the returned
`interaction.inspect_argv`, preserving a selected `reconfigure` and its reserve.
Do not restart the pool-choice questions unless the operator asks to revise that
choice, and do not describe repeated identical failures as progress.
Process configuration diagnostics refer to the managed pool service's MainPID,
not unrelated GPU compute processes. Do not tell the user to stop other users'
processes or wait for them based on this error. Use ordinary Unicode question
text without carriage returns or terminal control sequences; pass generated
`interaction.questions` unchanged instead of rewriting them.

Use the session's program-rendered review when available; otherwise use one final `AskUserQuestion` for the concrete effective configuration,
bootstrap writes, pool operation and research launch:

Display `gpu.concurrency` with the GPU/pool review: max_active_processes is a
whole-run Process cap, including CPU work. A cap below authorized GPU count can
limit independent single-GPU experiments even when the pool has capacity. Suggest
reviewing that Profile value, without automatically changing it; pool queueing
does not raise the cap or guarantee sufficient memory.

- **Prepare only** — only reviewed Profile/settings preparation; no pool
  creation, stop or upgrade, no Host, state root, run or provider call.
- **Start now** when all prerequisites either pass or have the
  displayed executable managed-pool plan. Execute only the reviewed actions.
- **Change settings** to revise choices and review again, or **Cancel** to stop.

Rejection/cancellation before execution makes zero bootstrap writes; release preparation via `finish_argv`.
After an authorized operation has partly executed, report actual changes;
never claim it made no writes. Existing settings stay byte-for-byte unchanged.

### 3. Execute the generated arguments

For a new Profile, first perform the reviewed `bootstrap prepare --write`, then
inspect the written Profile without `--template` or `--set`. An actual mismatch
requires review. For adoption, there is no preparation write.

For an active `init_session_argv` session, use its live fixed replies and read
`bootstrap_result`; never execute an additional launch command. The following
direct launch steps apply only when there is no active program-owned session.
Use the returned `launch_argv` values without reconstructing Host commands.
They are an argv array, not executable shell text; if invoking through Bash,
quote each argument normally. Never write a scratch launcher, manifest, receipt
or second configuration file. Do not use eval or substitute secret values.
Only after Start now approval append `--start` to that exact bootstrap launch.
Do not separately start a GPU service or Host.

Bootstrap rechecks admission, performs the reviewed pool action, verifies the
service, starts the managed Host, rechecks the Profile and creates the run with
its stable request ID. The Host repeats pool verification under admission
coordination. Report the returned status and phase timings. `started` is the
only successful research-start result; preparation alone is not a research run.
After `started`, always include the returned `monitor.cc_command` and complete
`monitor.terminal_command`. These are optional observer entry points; do not
launch a monitor automatically. Explain that `/autoresearch-monitor` can find
existing runs again after CC restarts. Do not promise gray input suggestions.

A preparation failure stays in this init and uses returned `next_actions`.
A healthy shared pool is retained if the subsequent Host launch fails.
`creation_uncertain` requires the existing STATUS reconciliation; never invent
another request ID or automatically rerun `--start` against an existing root.
Existing managed cleanup applies only to effects this launch owns.

For normal existing Profiles, follow the [interaction budget](references/init-details.md#interaction-budget).

## Supported routing

For `/autoresearch pause` and `/autoresearch resume`, with or without a run ID, use
the [shared interactive review](../../../.agents/skills/autoresearch/SKILL.md#pause-and-resume).
Explicit participant flags use the scoped controls in the operations reference.

For `monitor`, including a missing run ID or state root, read the focused [monitor shortcut](../autoresearch-monitor/SKILL.md)
and use its existing read-only discovery/launcher flow. `/autoresearch monitor` remains supported.

For other non-init operations, read [Operations reference](references/operations.md)
before routing the exact user request. It defines status, monitoring, controls, notifications,
retained debugging, cancellation and backup boundaries. Never infer an existing run or mutate one merely because init is being performed.
