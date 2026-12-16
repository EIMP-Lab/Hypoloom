# Select providers and sign-in methods by research stage

English · [简体中文](agent-runtimes.zh-CN.md) · [Setup](../../SETUP.md) · [Profiles](../../config/README.md)

A v4 expert loop can use Claude Code, Codex or Google Antigravity throughout. Assign individual stages to other providers when needed. The existing Claude Code launch path stays available. The interactive client and the research nodes can use different services.

## 1. Prepare a registry

Follow [control environment setup](../../SETUP.md#1-install-the-control-environment) and work from the repository root. Managed runs require Linux, bubblewrap, working user namespaces and user-systemd. Prepare the six [Profile files](../../config/README.md), target repository, experiment environment, OpenAlex access and budget. Install standalone Linux CLI binaries for the providers you select. Launchers requiring external Node installations may fail inside the sandbox.

```bash
mkdir -p .local
cp -n config/agent-runtimes.example.json .local/agent-runtimes.json
```

Edit the ignored local copy of the [example](../../config/agent-runtimes.example.json). When a Profile includes `agent_runtime` or routing flags are supplied, lookup starts with an explicit `--agent-config PATH`, then `.local/agent-runtimes/<profile>.json`, then `.local/agent-runtimes.json`. To use registry defaults without other flags, supply the path explicitly. Older Profiles retain their original workflow when both the registry and routing flags are omitted.

| Provider | Host environment for API access | Official sign-in and default local file for subscriptions |
| --- | --- | --- |
| `claude` | `ANTHROPIC_API_KEY`, optional `ANTHROPIC_BASE_URL` | [Claude Code](https://code.claude.com/docs/en/authentication) via `claude auth login`, `~/.claude/.credentials.json` |
| `codex` | `OPENAI_API_KEY` | [Codex](https://developers.openai.com/codex/auth/) via `codex login` with ChatGPT, `~/.codex/auth.json` |
| `antigravity` | `GEMINI_API_KEY` | [Antigravity](https://antigravity.google/docs/install/) via `agy login`, `~/.gemini/antigravity-cli/antigravity-oauth-token` |

- Use exact, unique model IDs under `models` with absolute paths to the executables. Tune `context_tokens` for your account. Antigravity can map `default` and each effort to a CLI display name in `selectors`. If provided, this map must cover every requested effort.
- Choose `auth`, `api_model` and `subscription_model` for each entry under `providers`. Both IDs must belong to that adapter. Claude gateways can take `ANTHROPIC_AUTH_TOKEN` with `ANTHROPIC_BASE_URL`. An API key takes precedence when both are present. With a gateway, `claude` selects the Claude Code client and data goes to the configured gateway. Choose a separate subscription model if the personal account lacks the gateway model.
- For Codex and Antigravity API access, replace the `usd_per_million` placeholders with decimal strings for uncached input, cached input and output. Claude API retains native accounting. Subscription access needs no prices.
- Use your local secret manager for API keys. For subscriptions, sign in with the official CLI first. An optional absolute `login_file` can identify a different official file store. It must be a private regular file owned by the current user. Symlinks and keyring-only accounts are unsupported. Keep keys, tokens and login contents out of the registry, command line, chat and Git.

### Optional local proxy for subscriptions

Copy [the example](../../config/network.example.yaml) to `.local/network.yaml` and set the HTTP CONNECT listener used by your terminal. The file stays local to the project. A minimal example follows.

```yaml
proxy:
  url: http://127.0.0.1:7893
  mode: domain
  providers:
    codex: inherit
    antigravity: inherit
    claude: inherit
  api: []
```

Only credential-free HTTP origins on `127.0.0.1` or `[::1]` with an explicit port are accepted. `url: auto` opts into the terminal's HTTPS proxy variables, then HTTP if HTTPS is absent. Uppercase and lowercase variants must agree. Missing, conflicting or unsafe values stop startup. The managed launcher passes only the validated local origin to the Host.

**Selection order for signed-in clients**

1. An explicit `providers.<provider>.subscription_proxy_url` in the JSON registry takes precedence. Its optional `subscription_proxy_mode` defaults to `"domain"`. Replace the URL with `"inherit"` and remove the mode to require the shared file.
2. In the YAML, each provider may use `inherit`, `direct` or an override such as `{url: "http://127.0.0.1:7895", mode: ip}`. Omitted fields inherit the shared values.
3. Other subscriptions use the shared default. Without a file or an explicit proxy, the route is direct. `enabled: false` disables shared agent routing. Use `--network-config PATH` to select a different agent network file. Managed commands carry the selected path to the Host. Reinspect and use a new run ID after changes.

The Host checks the provider allowlist and every local DNS answer for public addresses on port 443. The official CLI verifies TLS. In `domain` mode, the Host sends `CONNECT <hostname>:443` so the proxy can apply domain rules. Use a trusted proxy because it resolves the final destination and may choose a different IP. In `ip` mode, CONNECT uses a public IP validated by the Host. A failed agent tunnel never switches mode or falls back to direct.

**Other traffic**

- `api: [codex, antigravity, claude]` opts in the named API routes in the agent registry. Add only the providers you need. Proxied API endpoints require HTTPS on port 443 and domain mode. Custom gateway endpoints and API credentials stay with the respective provider. Separate legacy Claude launches keep their original route.
- To share only the endpoint, set `literature.proxy_url: inherit` in private `methodology.yaml` or top-level `proxy_url: inherit` in `notify.yaml`. These settings use the project’s enabled `.local/network.yaml`. Literature retains its own domain policy and IP checks. Notification delivery keeps its independent retries. An explicit URL in either file is still supported.

**Verification**

`inspect`, launch preview and `profile-check` test each distinct selected agent listener, even with `--offline`. This TCP check sends no credentials or HTTP request. In `effective_configuration.models.network`, compare the selected mode, source and port with the terminal. `matches_interactive` checks endpoint equality only. The TUI and Web show the configured mode per attempt. Actual provider access is checked when the official CLI runs.

- `subscription_proxy_unavailable` or `api_proxy_unavailable` indicates an unreachable local listener. Check the source named by the blocker.
- `subscription_proxy_tunnel_failed` indicates a failed CONNECT. Check target support and upstream connectivity. AGY subscription login checks use the backoff below. Other calls retain their infrastructure retry limits.
- `models.subscription.codex` compares selected models with the local CLI cache and the executable on PATH. The cache can be stale or absent. `not_listed` is advisory. Use the current CLI path and a model available to the signed-in account. A confirmed unsupported model stops retries for that node. Network failures and rate limits keep bounded retries.

### Codex workspace tools

For both subscription and API routes, `inspect`, launch preview and Host startup check the selected Codex installation offline. In `effective_configuration.models.codex_tools`, each model lists the helper programs that started in an isolated sandbox with no login, network access or research files. Older standalone binaries may have an empty list.

Keep `codex-code-mode-host` and `codex-exec-server` beside the resolved Codex executable when supplied by your installation. Hypoloom mounts these files read-only in the CLI sandbox. A missing required helper or a confirmed tool startup failure produces `codex_tool_runtime_unavailable`. Restore the full installation, repeat `inspect` and start a new run. An existing run keeps its original runtime bundle. Restarting it cannot apply a sandbox fix.

The Host records the Codex subscription exit code, the last recognized CLI phase and whether stderr was present. These fields exclude raw client text. A failed turn alone does not establish quota exhaustion or a sign-in failure.

For an interrupted subscription turn (`turn_failed`) or a confirmed transient network, service or proxy tunnel error, the Host pauses new Codex subscription calls across tasks in the run. Concurrent failures count as one wave. Recovery waits are 60, 120, 240, 480 and then 900 seconds. One pending task tests recovery. A successful call on this route reopens dispatch. These waits preserve node retries. Run budgets and confirmed subscription limits still apply. AGY sign-in and API calls have separate recovery rules.

For new runs (ACI 51), when unexplained Codex turns reach the infrastructure
attempt limit and retries are enabled, the Host allows up to three more
single-task trials after waits of 15, 30 and 60 minutes. Each trial uses
pending research work and may consume subscription allowance. No synthetic
prompt is sent. After these trials, or immediately at the limit for earlier
runs and runs with retries disabled, the Host waits for operator action.
Check access and the proxy, then press **p** in the TUI and select **Try current API**
to request a trial. Explicit quota, sign-in and permission failures keep their
own handling. Other unclassified exits retain per-task backoff.

### Subscription windows

- The Host queries [AGY usage](https://antigravity.google/docs/cli/commands/usage/) through `agy usage --json` and [Codex App Server](https://developers.openai.com/codex/app-server/) through `account/rateLimits/read`. It uses the configured CLI, isolated login and subscription proxy. These reads do not submit prompts. A Host shares one query per provider across agents and observers. It normally polls every 60 seconds, checks again on a generation limit or at reset, and backs off on failure.
- AGY reports shared model groups. A Gemini window may affect several selectors. Codex labels windows by the returned durations. A single weekly window is valid. For Claude Code, only labelled native rate limit events with utilization can supply readings. Availability varies by CLI and session. The Host cannot poll Claude in the background or automatically resume a Claude quota pause.
- TUI and Web show remaining capacity, separate from context and task token counts. A failed query, an expired reset or a sample older than two minutes displays as unknown. During an outage the last historical measurement remains visible in the Web chart. The last 180 samples per window come from private diagnostics. The scheduler never uses this chart to grant a resume.
- A confirmed empty window for a selected group pauses new work and freezes the research clock. Already admitted work may finish. A generation 429 keeps the original task, including a final report. After 30 seconds one pending call can try again. After another 429 the cooldown is 60 seconds. Three failed rounds require manual review if the service did not confirm an empty window. A sign-in check has its own recovery policy below.
- With Telegram `error` enabled, the Host can notify you at 10% remaining, on a quota pause and on recovery. A restored window does not guarantee all groups are ready. Use `/autoresearch resume` or **s** to review. To allow automatic recovery of confirmed AGY or Codex quota holds, explicitly add `--quota-auto-resume` when inspecting a new run. The Host rechecks capacity, open work, credentials, proxy and resources. No automatic provider switch or API fallback occurs.

### Antigravity subscription errors

New Hosts classify failures of `agy login --status` separately. A wait with `scope=antigravity_login` pauses new AGY subscription calls. Codex, other providers and submitted experiments can continue.

- Login timeouts, temporary rate limits, network or service failures and failed CONNECT tunnels use 60, 120, 240, 480 and 900 second delays, then 15 minutes between retries. Concurrent failures count as one round. Each round admits one pending task to check access before resuming other AGY calls.
- An unclassified failure shows `subscription_login_unavailable`. After the retries allowed by `max_infrastructure_retries`, the Host waits for the operator. A confirmed need to sign in again shows `subscription_login_required` and immediately enters `waiting_operator`. Check the proxy and official CLI login, restore access and press `p` in the TUI to request recovery.
- A service wait preserves task inputs and retry allowances. Run and stage deadlines, usage budgets and final report retry limits still apply. Telegram subscriptions to `error` include waits, recovery and final task failures. Updating the checkout or requesting provider recovery cannot reopen a finalized task.

Login, quota and model-list checks can succeed even when the provider refuses inference. For a failed call, check the monitor's attempt diagnostics. Hypoloom reads the terminal result and a bounded tail of CLI errors in the sandbox. It retains only recognized categories, numeric codes, retry guidance and fixed explanations. The exit code alone cannot identify a regional restriction.

- For `subscription_region_unsupported`, check whether the service supports your location or select an available provider for a new run. If the same subscription model would immediately be used for the final report, the Host records the refusal locally and skips that call. A different report model can still run.
- For `subscription_model_unavailable`, check the exact selector with `agy models`. For `subscription_access_denied` or `subscription_quota_exhausted`, verify access and quota with `agy login --status` and `agy usage`. Permanent errors stop automatic retries for the affected node. Temporary rate limits and network or service failures keep bounded retries.

If the run fails without an accepted final report, look for `<state-root>/<run-id>/projection/FAILURE_REPORT.md` or export the research view. This diagnostic summary lists recent failed attempts and preserves the recorded scientific verdict.

## 2. Save choices in a personal Profile

Add this optional top-level block next to `runtime` in `profiles/local/<profile>/methodology.yaml`. This example uses the Claude API for verification and subscriptions for the other providers. Unassigned stages in mixed mode follow `experts.yaml` or the provider of the registry's `default_model`.

```yaml
agent_runtime:
  provider: mixed
  auth_mode: subscription
  providers:
    claude:
      auth: api
      model: claude-sonnet-4-6
    codex:
      model: gpt-5.4
    antigravity:
      model: gemini-3.1-pro-preview
  stage_providers:
    grounding: antigravity
    literature_review: antigravity
    inner_loop.code: codex
    inner_loop.run: codex
    verifier:
      provider: claude
      api_model: claude-sonnet-4-6
```

- **Choose one provider.** Set `provider` to `codex` to use it for every stage including verification. Saved assignments stay in the file. Restore them with `mixed`. An explicit `--stage-provider` can add a temporary exception.
- **Select sign-in.** Each option follows command-line choices, Profile, local JSON and framework defaults in that order. At the same level, per-provider authentication wins over a global setting. For example, `--auth-mode subscription` overrides the Profile's `claude.auth`. Add `--provider-auth claude=api` to keep the Claude API.
- **Select models.** Set `providers.<provider>.model` for the provider's primary model. To use different models by sign-in method, set `api_model` or `subscription_model`. These take precedence over `model` at the same level. The registry must associate each ID with the selected provider. In mixed mode, `verifier: claude` uses the Claude primary model. The expanded form above pins an API model for verification and inherits the provider’s subscription model when signed in.
- **Customize one stage.** Any entry under `stage_providers` can specify `provider` and optional `model`, `api_model` or `subscription_model`. Resolution starts with the stage’s mode-specific model, then its `model`, then the provider primary. Sign-in remains per provider. A temporary `--stage-provider verifier=codex` replaces the entire saved verifier choice.
- **Review.** Run the `inspect_topic` function below without extra arguments. Check providers, models, authentication and stages in `effective_configuration.models.selection`. Changes to `agent_runtime` after review require fresh inspection. This block rejects credentials, login files, executable paths and prices.

## 3. Override choices and inspect

The following example selects Codex with ChatGPT sign-in for every stage, including verification. Substitute your Profile for `my-topic`. The example uses CPU execution and turns off the institutional browser.

```bash
export HYPOLOOM_RUNTIME_FAMILY=hypoloom
PYTHON="$PWD/.conda/envs/hypoloom/bin/python"
inspect_topic() {
  "$PYTHON" -B -m hypoloom.bootstrap inspect my-topic \
    --cpu-only --institutional-browser-mode off --offline "$@"
}
inspect_topic --provider codex --auth-mode subscription
```

The first alternative below uses Claude throughout. The second uses a Codex subscription for coding and the Antigravity API for verification, with the Claude API handling all other stages. The last follows the Profile assignments with a subscription for Codex only.

```bash
inspect_topic --provider claude
inspect_topic --provider claude --auth-mode api \
  --stage-provider inner_loop.code=codex --provider-auth codex=subscription \
  --stage-provider verifier=antigravity
inspect_topic --provider mixed --auth-mode api --provider-auth codex=subscription
```

| Option | Effect |
| --- | --- |
| `--provider claude\|codex\|antigravity` | Select one model for all roles and verification. Ignore saved stage assignments. Check only the selected provider and explicit exceptions. Keep each role's effort. |
| `--stage-provider STAGE=PROVIDER` | Add a stage exception. Repeat for different stages. Duplicate assignments are rejected. |
| `--provider mixed` | Follow the role and stage models in `experts.yaml`, then registry `stage_providers`, then command-line exceptions. Check all registered providers. Signed-in clients use the subscription primary unless a stage selects its own model. |
| `--auth-mode api\|subscription` | Set a common sign-in method. If omitted, use the Profile and registry, defaulting to API. |
| `--provider-auth PROVIDER=MODE` | Override the common choice for one provider. Repeat for different providers. Each provider uses one mode per run. |

The Profile’s `provider` takes precedence over the registry’s `default_provider`. The example uses `codex`. Older registries default to `mixed`. For shared defaults across Profiles set `default_provider` to `mixed` and add a field such as `"stage_providers": {"literature_review": "antigravity", "inner_loop.code": "codex"}`. In mixed mode, keep the verifier under `agent_runtime.stage_providers.verifier`. Older Profiles can still supply `verifier.model` in `experts.yaml` when there is no stage assignment. Use `--verifier-model` for a temporary override. Other stages without explicit models use `default_model`.

Valid stages include `grounding`, `literature_review` (also `.query_plan`, `.main`), `hypothesis_proposal` (also `.forward`, `.backward`, `.synthesis`), `inner_loop.code`, `inner_loop.run`, `inner_loop.analysis`, `verifier`, `hypothesis_update`, `cycle_report`, `self_evolve`, `observer`, `debate`, `leader`, `adjudicate`, `graph_evolve`, `debate_judge` and `final_report`. A more specific substage takes precedence. You can also set model IDs directly in the top-level `stage_models` map in `experts.yaml`. Legacy `grounding.model` and `verifier.model` are still supported. Explicit stage assignments take precedence. Launch choices only change the new run's in-memory copy.

## 4. Review and launch

Review `status`, `blockers`, `effective_configuration.models.selection`, `overrides`, paths, data permissions, resources and budgets. Subscription inspection checks login file availability and any configured local proxy ports. The official client checks sign-in during actual execution. Only the provider can confirm entitlement, quotas and model access. The `--offline` flag skips version checks. Claude API metadata queries may still run.

When the result is `ready_for_review`, use the returned `launch_argv` array to preview. Append `--start` only after deciding to launch. The managed launcher's `--auth-transport environment` describes how the Host receives variables. Subscription clients receive no API keys. Use a fresh run ID for new assignments. See [Usage](../../USAGE.md) for monitoring and stopping runs. Clients supporting [Codex skills](https://developers.openai.com/codex/skills/) or [Antigravity skills](https://antigravity.google/docs/skills/) can also invoke `autoresearch` and `autoresearch-monitor`.

## Isolation and billing

- The Host relays API calls. Codex and Antigravity API usage comes from complete streams, with costs estimated at configured rates. Reconcile tiered rates, discounts and extras with provider billing.
- A separate sandbox mounts one read-only login file for the signed-in CLI. The client reaches allowlisted domains over HTTPS tunnels and uses scoped MCP tools in a separate workspace sandbox. Failures never trigger a provider or billing-mode switch. Expired logins, refreshes requiring write access and domain changes may interrupt attempts. Refresh your login outside the sandbox.
- Subscription calls track tokens and turns only. The Host limits concurrency per CLI invocation and checks the token budget at completion. Codex turns are approximated as one plus the number of MCP calls. Subscription calls consume no API dollar budget. In mixed runs, cost estimates cover only API calls. Check plan fees, automatic purchases and overages with the provider.
- Antigravity uses the [terminal CLI result](https://antigravity.google/docs/cli/headless/). Cache reads and thinking tokens may overlap the total. Hypoloom retains these counters separately and counts each token once. A cache read count above the input count is accepted when the input and output agree with the total.
- Missing or inconsistent terminal usage produces `invalid_subscription_usage`. The monitor shows the available numeric counters. The Host keeps the token reservation and stops automatic retries for that node. For a failed sign-in check, verify the official CLI login and network connection.
- The Host owns experiment scheduling, output validation, worktrees and retries. Codex, Antigravity and all subscription modes start a fresh client session per attempt. The Host retains research context and artifacts. Signed-in clients archive normalized usage and final output.

## Offline tests

```bash
"$PYTHON" -B -m pytest -q tests/test_provider_modes.py tests/test_agent_runtimes.py tests/test_bootstrap_gpu_defaults.py
HYPOLOOM_TEST_AGENT_BINARIES=1 "$PYTHON" -B -m pytest -q tests/test_agent_runtimes.py
```

Subscription tests use fictional accounts and fixture clients. The second command also exercises installed Codex and Antigravity binaries against loopback API fixtures. Live account entitlements remain unverified.
