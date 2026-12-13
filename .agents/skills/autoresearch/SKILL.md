---
name: autoresearch
description: Prepare and run a Hypoloom research topic from this repository using Codex, Google Antigravity or Claude Code. Use for init, pause, resume, runtime review, launch and run operations.
---

# Hypoloom research

Work from the Git root. Follow [the runtime guide](../../../docs/guides/agent-runtimes.md) or its [Chinese version](../../../docs/guides/agent-runtimes.zh-CN.md). Use the user's language. This skill orchestrates the Host. Research decisions and experiment execution stay with Hypoloom.

1. Check inherited `HYPOLOOM_RUNTIME_FAMILY`. Stop on any nonempty value other than `hypoloom`. For children set it to `hypoloom`. Use the qualified control Python, normally `.conda/envs/hypoloom/bin/python -B`.
   For `/autoresearch pause` and `/autoresearch resume`, follow [Pause and resume](#pause-and-resume) below and skip setup and launch. An explicit participant scope such as `--expert` uses the [scoped controls](../../../.claude/skills/autoresearch/references/operations.md) instead.
2. For setup, use `-m hypoloom.bootstrap paths --offline` and the [Profile guide](../../../config/README.md). Keep private Profiles under `profiles/local/`. Use `bootstrap prepare` to preview a new topic, adding `--write` only for an authorized new destination. Never print secret files, credentials or the raw environment.
3. For routed runs use `-m hypoloom.bootstrap inspect PROFILE --agent-config ABSOLUTE_PATH --auth-transport environment --literature-adapter openalex --offline`. Honor the topic’s `methodology.yaml` → `agent_runtime` selections. Inspect with no routing flags for the saved choices. Explicit user overrides take priority. Prefer the user's registry, then `.local/agent-runtimes/PROFILE.json`, then `.local/agent-runtimes.json`. Pass through the user's `--provider`, `--stage-provider`, `--auth-mode` and `--provider-auth` choices. A single provider covers verification too. Collect any missing verifier model, resource choice and institutional access settings. Use `--ui-language zh-CN` for Chinese. Address missing inputs and blockers, then repeat inspection. Keep the selected sign-in method per provider. Never switch a failed subscription to API billing. Pass `--quota-auto-resume` to bootstrap only when the user explicitly opts in for the new run. Include that choice in launch review. Manual recovery is the default.
4. Show the effective model, runtime and authentication assignments, run ID, state root, budget, resources, notifications and access. Use the returned argument array directly, without shell evaluation. Preview with `launch_argv`. For client-side institutional access follow `init_session_argv` and its live prompts. Preserve the **Start now** and **Prepare only** choices. Append `--start` to an ordinary reviewed launch only after explicit start authorization. Report the actual creation and observation result.
5. For monitoring use the sibling [monitor skill](../autoresearch-monitor/SKILL.md). For other operations follow [Usage](../../../USAGE.md) with the exact run ID and state root. Use the Host CLI for state changes. Keep inspection read-only and never infer permission to start, resume or cancel from a status request.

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
