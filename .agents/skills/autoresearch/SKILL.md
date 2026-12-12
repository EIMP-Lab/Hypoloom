---
name: autoresearch
description: Prepare and run a Hypoloom research topic from this repository using Codex, Google Antigravity or Claude Code. Use for topic setup, runtime review, launch and run operations.
---

# Hypoloom research

Work from the Git root. Follow [the runtime guide](../../../docs/guides/agent-runtimes.md) or its [Chinese version](../../../docs/guides/agent-runtimes.zh-CN.md). Use the user's language. This skill orchestrates the Host. Research decisions and experiment execution stay with Hypoloom.

1. Check inherited `HYPOLOOM_RUNTIME_FAMILY`. Stop on any nonempty value other than `hypoloom`. For children set it to `hypoloom`. Use the qualified control Python, normally `.conda/envs/hypoloom/bin/python -B`.
2. For setup, use `-m hypoloom.bootstrap paths --offline` and the [Profile guide](../../../config/README.md). Keep private Profiles under `profiles/local/`. Use `bootstrap prepare` to preview a new topic, adding `--write` only for an authorized new destination. Never print secret files, credentials or the raw environment.
3. For routed runs use `-m hypoloom.bootstrap inspect PROFILE --agent-config ABSOLUTE_PATH --auth-transport environment --literature-adapter openalex --offline`. Honor the topic’s `methodology.yaml` → `agent_runtime` selections. Inspect with no routing flags for the saved choices. Explicit user overrides take priority. Prefer the user's registry, then `.local/agent-runtimes/PROFILE.json`, then `.local/agent-runtimes.json`. Pass through the user's `--provider`, `--stage-provider`, `--auth-mode` and `--provider-auth` choices. A single provider covers verification too. Collect any missing verifier model, resource choice and institutional access settings. Use `--ui-language zh-CN` for Chinese. Address missing inputs and blockers, then repeat inspection. Keep the selected sign-in method per provider. Never switch a failed subscription to API billing.
4. Show the effective model, runtime and authentication assignments, run ID, state root, budget, resources, notifications and access. Use the returned argument array directly, without shell evaluation. Preview with `launch_argv`. For client-side institutional access follow `init_session_argv` and its live prompts. Preserve the **Start now** and **Prepare only** choices. Append `--start` to an ordinary reviewed launch only after explicit start authorization. Report the actual creation and observation result.
5. For monitoring use the sibling [monitor skill](../autoresearch-monitor/SKILL.md). For other operations follow [Usage](../../../USAGE.md) with the exact run ID and state root. Use the Host CLI for state changes. Keep inspection read-only and never infer permission to start, resume or cancel from a status request.
