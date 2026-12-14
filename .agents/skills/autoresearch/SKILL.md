---
name: autoresearch
description: Interactively configure and run a Hypoloom research topic from this repository using Codex, Google Antigravity or Claude Code. Use for init, pause, resume, runtime review, launch and run operations.
---

# Hypoloom research

Work from the Git root. Follow [the runtime guide](../../../docs/guides/agent-runtimes.md) or its [Chinese version](../../../docs/guides/agent-runtimes.zh-CN.md). Use the user's language. This skill orchestrates the Host. Research decisions and experiment execution stay with Hypoloom.

Check inherited `HYPOLOOM_RUNTIME_FAMILY`. Stop on any nonempty value other than `hypoloom`. For children set it to `hypoloom`. Use the qualified control Python, normally `.conda/envs/hypoloom/bin/python -B`. Never print secret files, credentials or the raw environment.

- Codex CLI uses `$autoresearch init`. Antigravity CLI and Claude Code use `/autoresearch init`. An optional Profile name follows `init`. In Codex always give the user the `$` form in follow-up instructions.
- For `pause` and `resume`, skip init and follow [Pause and resume](#pause-and-resume). An explicit participant scope such as `--expert` uses the [scoped controls](../../../.claude/skills/autoresearch/references/operations.md).
- For monitoring use the sibling [monitor skill](../autoresearch-monitor/SKILL.md). For other operations follow [Usage](../../../USAGE.md) with the exact run ID and state root. Use the Host CLI for state changes. A status request is read-only.

## Interactive init

### Select a Profile

Run `-m hypoloom.bootstrap paths --offline`, then `-m hypoloom.bootstrap inspect --ui-language zh-CN --offline` for Chinese or use `--ui-language en`. Include only choices explicitly supplied for this init. Without a named topic, ask the generated Profile question first, even with one local topic. Never fill in resource or browser choices from examples, past runs or earlier previews.

Let inspect resolve `methodology.yaml` → `agent_runtime` and the topic registry in `.local/agent-runtimes/` before the shared `.local/agent-runtimes.json`. For an explicit registry pass `--agent-config ABSOLUTE_PATH --auth-transport environment --literature-adapter openalex`. Preserve explicit `--provider`, `--stage-provider`, `--auth-mode` and `--provider-auth` choices. Show the proposed model and sign-in method from `checks.auth` when available. Single-provider selection includes verification. Never switch a subscription to API billing. Use `--quota-auto-resume` only on explicit opt-in for this run.

### Ask each generated page

For `needs_input`, **call the interactive question tool** before continuing.

- In Codex CLI, pass `interaction.request_user_input` directly to `request_user_input_async` when available. Wait for the user's replies, which can arrive separately. A tool acknowledgement, preselection or timeout never answers a question.
- In Claude Code, pass `interaction.questions` unchanged to `AskUserQuestion`. In Antigravity CLI, use its native question tool with the matching format. The single-choice version includes all publisher combinations and the skip option.
- If the client offers a different question interface, adapt only the field names. Keep question text, options and page boundaries. If it has no interactive tool, show the same choices in chat and wait.

**Cancel stops init immediately.** Ignore late replies to the cancelled page. Collect every answer for the current page before submitting it. Save the full array of Codex `question` and `answer` events or the original question-to-answer mapping as private JSON under `.local/` with mode 0600. Run `interaction.answer_argv` as an argument array, replacing only `<answers.json>` with its path. Never evaluate shell text. Repeat for each new page.

Preserve the returned run ID, state root and request ID. Use `interaction.inspect_argv` to recheck blockers. Resolve `interaction.configuration_required` separately. On errors keep the current choices and ask for corrections. Never guess missing answers or proceed past a blocker.

### Review and confirm

Keep existing Profiles read-only. For a new topic follow the [Profile guide](../../../config/README.md), preview with `bootstrap prepare`, use `--write` only for an authorized new destination under `profiles/local/` and inspect the written Profile again.

If institutional preparation is offered, follow the [connection lifecycle](../../../.claude/skills/autoresearch/references/init-details.md#connection-lifecycle). When `init_session_argv` is returned, use its live prompts and launch review exclusively. Submit only the user's explicit reply to that session. Never also run a separate launch. For separate `institutional_preparation_argv`, complete the reviewed preparation and merge its results before reviewing launch.

For an ordinary `ready_for_review` result preview `launch_argv` unchanged. Show the run ID, state root, effective models and sign-in methods including verification, quota recovery (manual by default), budget, compute and pool plan, notifications and access.

**Ask a separate launch question** using `interaction.launch_confirmation` in Codex or an equivalent native menu after review. **Prepare only** leaves the Host, pool and run untouched. For changes re-inspect and review again. Only an explicit **Start now** for this exact preview authorizes appending `--start` to that array once. Configuration replies never authorize launch. Report the actual creation and observation result.

## Pause and resume

Use this flow for the whole run, including `/autoresearch resume RUN_ID` or `/autoresearch pause RUN_ID`. It works in a new interactive session. Do not run `init`, edit state, or change sign-in mode.

1. Run the read-only helper from the Git root with the selected verb. For a supplied ID add `--run-id RUN_ID`. Pass an explicit external root as `--state-root /absolute/path`.

   ```bash
   ./.conda/envs/hypoloom/bin/python -B -m hypoloom.research_control resume
   ```

2. For `needs_selection`, present the run IDs, paths, phases, provider, sign-in mode and pause times in the user's language. Offer cancel and another page via `--offset` when available. Even for one candidate, let the user choose. Repeat the helper with both the chosen ID and absolute root. Never infer the latest run. For `empty` or `blocked`, report warnings or blockers and stop. If a Grounding answer is pending, resolve it separately.
3. For `ready_for_review`, show the exact run, revision, path, recorded outcomes, open attempts, remaining time, token usage or reservations when known, and checks. Explain that work already running may still spend quota. Show any `subscription_quota` windows and quota hold with their observation and local reset times. An empty or stale result is unknown. A generation 429 alone does not establish weekly exhaustion. Manual pauses and unconfirmed limits still need review even when quota auto-resume was enabled. For `mode=legacy`, explicitly label both choices as exploration only. Other model work and the research clock can continue. For `host=offline`, explicitly include restarting the original managed Host in the confirmation.
4. Offer **Pause now** or **Resume now** as appropriate, **Resume and monitor** for resume, and **Cancel**. Only after explicit confirmation, execute the returned `apply_argv` directly as an argument array. Never use shell evaluation. On conflict or rejection re-inspect and ask for fresh review. For an unknown reply reconcile by reusing the identical reviewed arguments and request ID. Never issue an opposite command to resolve uncertainty.
5. After acceptance check `-m hypoloom.cli status` with the same root and ID. Report the observed `research_pause.phase` or the limited exploration hold on an older Host. Only for **Resume and monitor**, follow the [monitor skill](../autoresearch-monitor/SKILL.md) for that exact ID and root. A monitor launch failure never authorizes a second resume.
