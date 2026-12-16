# 为研究阶段选择厂商与登录方式

[English](agent-runtimes.md) · 简体中文 · [安装](../../SETUP.zh-CN.md) · [Profile](../../config/README.zh-CN.md)

v4 专家流程支持 Claude Code、Codex 和 Google Antigravity。原来的 Claude Code 启动命令继续有效。使用下方配置后，可以用一个参数指定全程使用哪家，也可以按阶段分工。外层交互客户端与研究节点的选择彼此独立。

## 1. 准备本地配置

完成[控制环境安装](../../SETUP.zh-CN.md#1-安装控制环境)，在仓库根目录操作。后台运行需要 Linux、bubblewrap、用户命名空间和 user-systemd。准备好 [Profile](../../config/README.zh-CN.md) 的六份 YAML、目标仓库、实验环境、OpenAlex 和预算。只需安装所用的 CLI，选择可以在隔离环境内独立运行的 Linux 二进制文件。依赖外部 Node 环境的脚本可能无法运行。

```bash
mkdir -p .local
cp -n config/agent-runtimes.example.json .local/agent-runtimes.json
```

按[示例](../../config/agent-runtimes.example.json)修改本地 JSON。当 Profile 包含 `agent_runtime` 或命令行指定路由时，程序依次查找显式的 `--agent-config PATH`、`.local/agent-runtimes/<课题名>.json` 和 `.local/agent-runtimes.json`。也可以单独传入配置路径来使用其中的默认值。旧 Profile 省略路径和全部路由参数时沿用原有流程。

| 参数值 | API 模式的 Host 环境变量 | 订阅模式使用的官方登录和默认文件 |
| --- | --- | --- |
| `claude` | `ANTHROPIC_API_KEY`，可选 `ANTHROPIC_BASE_URL` | [Claude Code](https://code.claude.com/docs/en/authentication) 的 `claude auth login`，`~/.claude/.credentials.json` |
| `codex` | `OPENAI_API_KEY` | [Codex](https://developers.openai.com/codex/auth/) 的 `codex login`，选择 ChatGPT，`~/.codex/auth.json` |
| `antigravity` | `GEMINI_API_KEY` | [Antigravity](https://antigravity.google/docs/install/) 的 `agy login`，`~/.gemini/antigravity-cli/antigravity-oauth-token` |

- 在 `models` 中用确切模型 ID 作唯一键，填写 CLI 绝对路径。Antigravity 可用 `selectors` 将 `default` 和各档 effort 映射到本机 CLI 的模型显示名。提供映射后，缺少所用档位会阻止启动。按实际模型调整 `context_tokens`。
- 在 `providers` 中为各家设置 `auth`、`api_model` 和 `subscription_model`。模型必须属于对应的适配器。Claude 兼容网关可用 `ANTHROPIC_AUTH_TOKEN` 加 `ANTHROPIC_BASE_URL`，同时设置时 API Key 优先。网关模型与官方账号可用的模型可能不同，请分别填写。选用网关时，`claude` 指 Claude Code 客户端，数据会发给配置的网关。
- Codex 和 Antigravity 的 API 模式需要用十进制字符串填写 `usd_per_million` 的未缓存输入、缓存输入、输出三项美元费率。订阅模式无需费率。Claude API 沿用原有计量。
- 通过本机密钥管理方式为 Host 提供 API 密钥。订阅模式请在本机先用官方 CLI 登录。可用 `login_file` 指定另一处官方登录文件绝对路径。文件须归当前用户所有、仅本人可访问，且不能是符号链接。仅存储在系统密钥环中的登录暂不支持。不要把密钥、登录文件内容或令牌放在 JSON、命令行、聊天或 Git 中。

### 可选的订阅代理

将[示例](../../config/network.example.yaml)复制到项目私有的 `.local/network.yaml`，填写交互终端使用的 HTTP CONNECT 端口。最小示例如下。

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

只接受 `127.0.0.1` 或 `[::1]` 上带明确端口、无凭证的 HTTP 地址。设置 `url: auto` 后优先读取终端的 HTTPS 代理变量，缺失时再查看 HTTP 代理变量。大小写变量须一致。地址缺失、冲突或不合规会阻止启动。托管启动器只将校验后的本机地址交给 Host。

**订阅代理选择顺序**

1. JSON 注册表里的 `providers.<provider>.subscription_proxy_url` 明确指定地址时优先使用，配套的 `subscription_proxy_mode` 默认为 `"domain"`。将地址改为 `"inherit"` 并移除模式字段，可要求共享文件必须存在。
2. 共享 YAML 中，厂商可配置 `inherit`、`direct` 或 `{url: "http://127.0.0.1:7895", mode: ip}`。覆盖项中省略的字段继承共享值。
3. 其他订阅默认继承共享配置。未配置文件和显式地址时直连。`enabled: false` 关闭共享 Agent 代理。可用 `--network-config PATH` 另选 Agent 网络文件，托管启动命令会传递此路径。修改配置后重新预检，并使用新运行 ID。

Host 检查厂商白名单、443 端口和本机 DNS 返回的全部地址，发现非公网地址就拒绝请求。官方 CLI 校验 TLS。`domain` 模式发送 `CONNECT <域名>:443`，使代理可沿用终端的域名分流规则。最终地址由代理解析，可能与本机 DNS 结果不同，请使用可信代理。`ip` 模式向代理发送 Host 验证过的公网 IP。Agent 隧道失败时不会切换模式或改用直连。

**其他流量**

- `api: [codex, antigravity, claude]` 可让注册表中相应厂商的 API 调用使用共享代理。仅列出需要的厂商。经代理的 API 要求 HTTPS、443 端口和域名模式。各厂商的网关目标和凭证保持独立。未使用注册表的传统 Claude 启动方式维持原路由。
- 在私有 `methodology.yaml` 设 `literature.proxy_url: inherit`，或在 `notify.yaml` 顶层设 `proxy_url: inherit`，即可复用项目已启用的 `.local/network.yaml` 中的地址。文献检索保留独立的域名策略和 IP 校验，通知保留自己的重试规则。两处仍支持单独填写地址。

**如何验证**

`inspect`、启动预览和 `profile-check` 对选中的 Agent 代理端口去重后进行 TCP 检查，`--offline` 也会执行。检查不发送 HTTP 请求或凭据。在 `effective_configuration.models.network` 核对模式、来源和端口，`matches_interactive` 仅表示地址是否匹配终端。TUI 和 Web 显示每次调用使用的模式。实际访问权限由官方 CLI 调用时确认。

- `subscription_proxy_unavailable` 或 `api_proxy_unavailable` 表示本机端口不可达。请核对错误中指明的配置来源。
- `subscription_proxy_tunnel_failed` 表示 CONNECT 失败。请核对代理对目标类型的支持及上游连通性。AGY 订阅登录检查期间的故障按下文退避，其余调用沿用基础设施重试上限。
- `models.subscription.codex` 显示所选模型是否在本机 CLI 缓存中，以及执行文件是否与 PATH 一致。缓存可能过期或缺失，`not_listed` 仅作提醒。请使用当前 CLI 和已登录账号可用的模型。明确不支持的模型会停止当前节点重试，网络故障和限流仍可有限重试。

### Codex 工作区工具

Codex 订阅和 API 模式都会在 `inspect`、启动预览和 Host 启动时离线检查选定的 CLI。`effective_configuration.models.codex_tools` 按模型列出已在隔离沙箱中成功启动的辅助程序。检查期间不加载登录凭据、网络连接或研究文件。旧版单文件 CLI 的列表可能为空。

如果安装包提供 `codex-code-mode-host` 和 `codex-exec-server`，请将它们保留在 Codex 主程序真实路径所在的目录。框架将这两个文件只读挂载到 CLI 沙箱。缺少必需组件或确认工具启动失败时，会报告 `codex_tool_runtime_unavailable`。请恢复完整安装，重新执行 `inspect` 并新建运行。旧任务沿用创建时的运行时副本，恢复旧任务无法应用沙箱修复。

Codex 订阅客户端异常退出时，Host 会记录退出码、最后识别到的 CLI 阶段和是否有标准错误输出。这些字段不保存客户端原文。仅凭一次回合失败无法判定额度耗尽或登录失败。

当订阅回合中断（`turn_failed`），或确认出现临时网络、服务、代理隧道错误时，Host 会暂停本次运行中各任务的新 Codex 订阅调用。并发失败算一轮，依次等待 60、120、240、480 秒，之后每次等待 900 秒。每次只放行一个待处理任务试跑，该订阅通路调用成功后恢复调度。此类等待保留节点重试次数，运行预算和已确认的订阅额度限制仍然有效。AGY 登录和 API 调用按各自的规则恢复。

新运行（ACI 51）启用基础设施重试时，原因未明的 Codex 回合失败达到尝试上限后，
Host 最多再放行 3 次单任务尝试，依次等待 15、30、60 分钟。每次使用真实待办任务，
可能消耗订阅额度，不额外发送测试提示词。仍未恢复时转为等待人工处理。旧运行和禁用重试
的运行达到原上限后直接等待人工处理。检查访问和代理后，可在 TUI 按 **p** 并选择
**Try current API** 请求重试。明确的额度、登录和权限错误仍按各自规则处理。
其他原因未明的退出仍按单个任务退避。

### 订阅额度窗口

- Host 通过 [AGY 官方用量命令](https://antigravity.google/docs/cli/commands/usage/) `agy usage --json` 和 [Codex App Server](https://developers.openai.com/codex/app-server/) 的 `account/rateLimits/read` 查询额度，沿用配置的客户端、隔离登录和订阅代理。查询不发送模型提示词。同一 Host 的 Agent 和观察界面按供应商共享查询。通常每 60 秒刷新，模型调用限流或窗口到期时复查，查询失败会退避。
- AGY 按模型组共享额度，多个 Gemini 模型可能消耗同一窗口。Codex 按返回的窗口长度标注，可能只有周额度。Claude Code 仅采集原生限流事件中明确标注窗口和使用率的数据，具体取决于客户端与会话。Host 无法在后台主动查询 Claude 额度，也不会自动解除 Claude 额度暂停。
- TUI 和 Web 显示剩余比例，上下文和任务 token 用量单独统计。查询失败、重置时间已过或读数超过两分钟时，显示未知。Web 趋势图保留私有诊断中各窗口最近 180 次采样，调度器不会依据历史曲线决定是否恢复。
- 所选模型组的窗口确认耗尽后暂停新任务并冻结研究计时，已启动的调用和实验可以收尾。模型生成时出现 429，会保留当前节点及输入，最终报告同样适用。冷却 30 秒后先放行一个待处理请求，再次受限则等待 60 秒。连续三轮受限且未确认额度耗尽时需人工核对。登录检查沿用下方独立的恢复策略。
- Telegram 开启 `error` 通知后，可收到剩余 10% 时的预警、暂停和恢复通知。一个窗口恢复后，其他窗口仍可能受限。默认按 **s** 或用 `/autoresearch resume` 核对并恢复。新运行检查时显式传入 `--quota-auto-resume` 可允许自动解除已确认的 AGY 或 Codex 额度暂停。Host 将复查额度、进行中的任务、凭据、代理和资源。不会自动切换供应商或改用 API。

### Antigravity 订阅调用失败

新启动的 Host 会单独处理 `agy login --status` 的失败。监控中的 `scope=antigravity_login` 只暂停新的 AGY 订阅调用。Codex、其他服务和已启动的实验可继续工作。

- 登录检查超时、临时限流、网络或服务故障以及 CONNECT 隧道失败时，等待 60、120、240、480、900 秒，此后每 15 分钟再试。并发失败合并成一轮。每轮先放行一个待办任务，成功后再恢复其余 AGY 调用。
- 无法判断原因时显示 `subscription_login_unavailable`。达到 `max_infrastructure_retries` 允许的重试次数后转入 `waiting_operator`。明确需要重新登录时显示 `subscription_login_required` 并直接等待人工处理。检查本地代理和官方 CLI 登录状态，恢复访问后在 TUI 按 `p` 请求重试。
- 等待期间保留任务输入，登录失败不耗尽节点的重试次数。运行及阶段时限、用量预算和最终报告的重试上限仍然有效。已订阅 `error` 的 Telegram 会收到等待、恢复和节点停止重试提醒。已记录最终失败的旧节点不会因更新代码或请求服务重试而重开。

登录、配额和模型列表查询成功后，服务商仍可能拒绝推理请求。请在监控界面查看失败调用的诊断。Hypoloom 在沙箱内解析最终结果和长度受限的 CLI 错误输出，只保留已识别的类别、数字状态码、重试建议和固定说明。仅凭退出码无法判定地区限制。

- 遇到 `subscription_region_unsupported`，请核对服务商支持的地区，或为新任务选择可用的服务商。若紧接着要用同一订阅模型生成最终报告，Host 会在本地记录原因，跳过该次调用。另行指定的其他报告模型仍可执行。
- 遇到 `subscription_model_unavailable`，请用 `agy models` 核对模型标识。遇到 `subscription_access_denied` 或 `subscription_quota_exhausted`，请用 `agy login --status` 和 `agy usage` 核对权限和配额。确定性错误会停止当前节点的自动重试。临时限流、网络或服务故障保留有限次数的重试。

若任务失败且未能生成通过验证的最终报告，可查看 `<state-root>/<run-id>/projection/FAILURE_REPORT.md`，也可导出研究视图。故障摘要列出近期失败记录，保留原有科研结论。

## 2. 在个人 Profile 中保存分工

在 `profiles/local/<课题名>/methodology.yaml` 顶层添加以下可选字段，与 `runtime` 同级。这个例子让 Claude 使用 API 做独立检验，另外两家用订阅。未指定厂商的阶段沿用 `experts.yaml` 的模型或本地配置的 `default_model` 所属厂商。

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

- **只改一家**。把 `provider` 改成 `codex`，所有阶段和独立检验就会一起切换。保存的阶段分工仍在文件里，切回 `mixed` 即可恢复。命令行可用 `--stage-provider` 临时增加例外。
- **切换认证**。每一项按命令行、个人 Profile、本地 JSON、框架默认值的顺序选取。同一层内每家单独的设置优先于全局设置。例如 `--auth-mode subscription` 会覆盖上例的 `claude.auth`，再加 `--provider-auth claude=api` 可以保留 Claude 的 API 模式。
- **切换模型**。`providers.<厂商>.model` 指定该厂商的主模型。两种登录方式使用不同模型时，可分别指定 `api_model` 和 `subscription_model`，优先于同层的 `model`。每个模型 ID 都要在本地 JSON 中注册并归属该厂商。混合模式下，`verifier: claude` 沿用 Claude 主模型。上例的展开写法可为检验单独指定已注册的 API 模型，切换订阅时继承该厂商的订阅主模型。
- **只改一个阶段**。任何阶段都可在 `stage_providers` 下填写 `provider`，再按需添加 `model`、`api_model`、`subscription_model`。程序先选该阶段当前认证方式的模型，再选阶段 `model`，最后选厂商主模型。认证方式仍按厂商统一设置。临时指定 `--stage-provider verifier=codex` 会整体替换保存的检验配置。
- **检查生效值**。配置好后直接运行下方的 `inspect_topic`，无需附加参数。检查 `effective_configuration.models.selection` 中的厂商、模型、认证和阶段。审阅后更改 `agent_runtime` 需重新预检。程序会拒绝在这里填写密钥、登录文件、CLI 路径或价格。

## 3. 临时选择厂商并预检

下面的例子用 Codex 订阅处理全部阶段，包括独立检验。将 `my-topic` 换为实际课题名。示例使用 CPU 并关闭机构浏览器。

```bash
export HYPOLOOM_RUNTIME_FAMILY=hypoloom
PYTHON="$PWD/.conda/envs/hypoloom/bin/python"
inspect_topic() {
  "$PYTHON" -B -m hypoloom.bootstrap inspect my-topic \
    --cpu-only --institutional-browser-mode off --ui-language zh-CN --offline "$@"
}
inspect_topic --provider codex --auth-mode subscription
```

下列命令各自独立。第一条全程使用 Claude 的配置默认值。第二条让 Codex 用订阅编写代码，让 Antigravity 用 API 检验，其余阶段用 Claude API。第三条沿用 Profile 分工，只有 Codex 使用订阅。

```bash
inspect_topic --provider claude
inspect_topic --provider claude --auth-mode api \
  --stage-provider inner_loop.code=codex --provider-auth codex=subscription \
  --stage-provider verifier=antigravity
inspect_topic --provider mixed --auth-mode api --provider-auth codex=subscription
```

| 选择 | 生效规则 |
| --- | --- |
| `--provider claude\|codex\|antigravity` | 全部角色和检验使用这一家的所选模型。忽略配置文件里的阶段分工，仅检查选中的厂商和显式例外。保留专家的 effort。 |
| `--stage-provider 阶段=厂商` | 可重复，给本次运行添加明确例外。同一阶段重复设置报错。 |
| `--provider mixed` | 按 `experts.yaml` 的专家与阶段模型选择适配器，再应用配置中的 `stage_providers` 和命令行例外。会检查已注册的全部厂商。订阅模式默认使用该厂商的订阅主模型，允许单独指定阶段模型。 |
| `--auth-mode api\|subscription` | 设置本次所选厂商的默认认证方式。省略时沿用 Profile 和本地配置，未配置时为 API。 |
| `--provider-auth 厂商=方式` | 可重复，优先于全局认证选项。一个厂商在同一次运行中只用一种认证方式。 |

Profile 中的 `provider` 优先于 JSON 的 `default_provider`。示例设为 `codex`，旧配置缺省为 `mixed`。希望为多个课题提供共同的默认分工时，可在 JSON 中设置 `default_provider` 为 `mixed`，并填写例如 `"stage_providers": {"literature_review": "antigravity", "inner_loop.code": "codex"}`。混合模式下需要指定独立检验模型时，优先在 `agent_runtime.stage_providers.verifier` 设置。未配置这一阶段时，仍支持 `experts.yaml` 的 `verifier.model`。可临时使用 `--verifier-model`。未指定模型的普通阶段使用 `default_model`。

可选阶段包括 `grounding`、`literature_review`（`.query_plan`、`.main`）、`hypothesis_proposal`（`.forward`、`.backward`、`.synthesis`）、`inner_loop.code`、`inner_loop.run`、`inner_loop.analysis`、`verifier`、`hypothesis_update`、`cycle_report`、`self_evolve`、`observer`、`debate`、`leader`、`adjudicate`、`graph_evolve`、`debate_judge` 和 `final_report`。更细的子阶段优先。也可以在 `experts.yaml` 的顶层 `stage_models` 中为普通阶段直接填写模型 ID。旧 Profile 的 `grounding.model` 与 `verifier.model` 继续生效，显式阶段分工优先。命令行选择只影响新运行的内存配置。

## 4. 审阅与启动

检查 `status`、`blockers`、`effective_configuration.models.selection`、`overrides`、预算、路径、数据授权与资源。订阅预检检查本地登录文件和已配置的本机代理端口。实际调用时由官方 CLI 检查账号。登录、权限、剩余额度和模型可用性仍需由服务商确认。`--offline` 只跳过版本检查，Claude API 路径可能查询模型元数据。

达到 `ready_for_review` 后，使用返回的 `launch_argv` 参数数组预览。确认启动后才追加 `--start`。受管启动中的 `--auth-transport environment` 表示 Host 接收环境变量的方式，订阅客户端不会获得 API 密钥。变更分工请使用新的运行 ID。监控和停止方法见[使用指南](../../USAGE.zh-CN.md)。也可以通过 [Codex 技能](https://developers.openai.com/codex/skills/)或 [Antigravity 技能](https://antigravity.google/docs/skills/)调用 `autoresearch` 和 `autoresearch-monitor`。

## 隔离与计费

- API 模式由 Host 中继请求。Codex 和 Antigravity 从完整流式响应统计用量，按配置费率估算金额。定价分档、折扣和附加费请核对厂商账单。
- 订阅模式只把该家的登录文件只读挂载给官方 CLI。客户端通过限定域名的 HTTPS 隧道访问服务，研究命令在独立沙箱执行，使用限定的 MCP 工具。不会自动切换厂商或改用 API。登录过期、需要写回刷新信息或域名变化时可能失败，请在沙箱外用官方 CLI 更新登录。
- 订阅模式只统计 token 和轮数。Host 按 CLI 调用限制并发，以终态用量检查 token 预算。Codex 以 MCP 调用次数加一估算轮数。订阅调用不占用 API 美元预算。混合运行的费用统计仅覆盖 API 调用。月费、自动加购和超额计费请在服务商账户中核对。
- Antigravity 使用 [CLI 最终结果](https://antigravity.google/docs/cli/headless/)中的用量。缓存读取和思考 token 可能已计入总量，系统保留原始计数，避免重复累加。缓存读取数超过输入数时，只要总量与输入、输出一致，结果仍可通过计量校验。
- 缺失或无法核对的终态用量会标记为 `invalid_subscription_usage`。监控显示可用的数值字段，保留本次 token 预留，停止自动重试该节点。登录检查失败时，请检查官方 CLI 登录状态和网络连接。
- Host 仍负责实验调度、输出校验、工作区与重试。Codex、Antigravity 及订阅模式每次尝试开启新会话。保留研究上下文与工件，订阅客户端只归档整理后的用量和最终输出。

## 离线测试

```bash
"$PYTHON" -B -m pytest -q tests/test_provider_modes.py tests/test_agent_runtimes.py tests/test_bootstrap_gpu_defaults.py
HYPOLOOM_TEST_AGENT_BINARIES=1 "$PYTHON" -B -m pytest -q tests/test_agent_runtimes.py
```

订阅测试使用虚构登录与模拟客户端。第二条命令还会运行已安装的 Codex 和 Antigravity，用回环测试服务验证 API 流程。两者都不会验证真实订阅权益。
