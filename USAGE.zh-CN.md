# 运行、监控与停止 / Usage

[English](USAGE.md) · 简体中文

新建 ACI-25 运行的[上下文与记忆说明](docs/guides/context-management.zh-CN.md)解释了
当前请求估算、上次实测与累计用量的区别。容量恢复重建短会话，API 等待使用既有连接控制；
恢复耗尽的节点显示失败原因，不能通过 API 重试重新打开。

首次配置见 [SETUP](SETUP.zh-CN.md)。在仓库根目录的 Codex CLI 中输入 `$autoresearch init`，
在 Claude Code 或 Antigravity CLI 中输入 `/autoresearch init`。可在指令后附上课题名，跳过 Profile 选择。
按提示选择资源和文献访问方式，核对模型、认证、路径、预算及通知对象。
最后选择 `Prepare only` 结束预览，或 `Start now` 启动研究。默认 Run ID 为 `<profile>-<YYYYMMDDHHMM>`，Request ID
为同一标识加 `-create-1`；所有命令都针对明确的状态目录和 Run ID。

## 启动与状态

使用 Claude Code、Codex 或 Google Antigravity 时，按[多运行时指南](docs/guides/agent-runtimes.zh-CN.md)
准备本地配置和 v4 Profile。以下示例在仓库根目录用 CPU 模式预检 `my-topic` 的
`agent_runtime` 设置，请替换为实际课题名。

```bash
HYPOLOOM_RUNTIME_FAMILY=hypoloom python -B -m hypoloom.bootstrap inspect my-topic \
  --cpu-only --institutional-browser-mode off --ui-language zh-CN --offline
```

在 `effective_configuration.models` 核对厂商、登录方式和独立检验模型。
状态为 `ready_for_review` 后，使用返回的 `launch_argv` 预览。确定要启动时才追加 `--start`。

托管启动由 `.claude/skills/autoresearch/scripts/manage_host.py` 使用 user-systemd
完成。它先验证新根和 `control.sock` 的只读 STATUS，再发送明确的创建请求。
若回复丢失，需要查询并核对原 Request ID；不能用新 ID 重复创建运行。
已有运行属于只读对象，修复工作树不会修改它保存的运行代码。

以下示例中的路径和 ID 必须替换为实际已审阅值：

```bash
hypoloom status --state-root /absolute/state/run --run-id RUN_ID
hypoloom monitor --state-root /absolute/state/run --run-id RUN_ID
hypoloom monitor --state-root /absolute/state/run --run-id RUN_ID --json
hypoloom oracle --state-root /absolute/state/run --run-id RUN_ID
```

`status` 查询 Host；`oracle` 是离线只读审计。状态文件可能保留历史 ACTIVE，不能据此
断言 Host 仍在运行。诊断时结合持久状态、Host 服务状态及进程检查。

在原有 Claude Code API 流程中，environment auth 使用已批准的 `ANTHROPIC_API_KEY`。只有明确选择已有
合格设置文件时才使用 `--claude-settings`，该文件必须为 mode-0600。`apiKeyHelper`
不能通过资格检查，交互式 `/login` OAuth 也不等于隔离会话可用；不要自行切换 `--bare`。
Host 的六项调用预算来自 `create_run_payload.research_contract.budget.agent_invocation`，
包括 `token_enforcement_mode`，不是可独立调整的第二预算来源。

## TUI、Web 与人工决策

在本仓库目录启动 Claude Code 或 Antigravity CLI，从斜杠命令补全中选择
`/autoresearch-monitor`。重开 CC 后也能发现已有运行。更新后若新入口尚未加载，请重启
CC 会话。原来的 `/autoresearch monitor` 仍可使用。

```text
/autoresearch-monitor
/autoresearch-monitor RUN_ID
/autoresearch-monitor RUN_ID --state-root /absolute/state/run
```

Antigravity CLI 中如未显示该指令，可执行 `/skills reload`。也可以在空白输入框按
`!` 进入 Bash 模式，从仓库根目录直接执行以下命令，替换为实际运行 ID。此方式无需调用模型。

```bash
./.conda/envs/hypoloom/bin/python -B -m hypoloom.monitor_launch --open RUN_ID --no-web
```

在 tmux 中，入口会打开新的 TUI 窗口。如果返回窗口编号 `@7`，可用
`tmux select-window -t @7` 切换。在 Linux 上，即使 agy 的命令环境缺少 `TMUX`，
启动器也会通过父进程匹配默认 tmux 服务器上的窗格。只有匹配到唯一会话才会自动开窗。
若提示 `tmux_access_denied`，请在有权访问 tmux 的终端重试。若只返回一条命令，
请在交互终端执行该完整命令。
Host 已退出的运行仍可查看。

无参数时，只读取 `state/*/state.sqlite` 中的直接子目录。完整扫描后只有一个有效
匹配时可自动选中；多个匹配时由你选择。外部状态目录或重复的 run ID 需显式指定
`--state-root`。列表显示持久化状态，不代表 Host 在线；状态库不可读或扫描不完整
时会报告原因，不会静默选择另一个运行。

加 `--json` 可改用已有 JSON observer，加 `--no-web` 可关闭 TUI 的 Web
监听。init 确认 Start now 成功后也会给出可复用的 CC 入口和完整终端命令，不会
自动启动监控。补全支持技能名称，不承诺动态 run ID 或灰色输入建议；不修改
CC 的输入历史、设置，也不维护额外的“当前运行”登记文件。

TUI 与 Web 默认英文。点击工具栏的 **CN**（TUI）或 **中文**（Web）切换中文，
再点击 **EN**（TUI）或 **English**（Web）切回英文。TUI 的选择仅在本次监控会话有效；Web 在浏览器中
按当前地址记住主动选择，存储不可用时仅在当前页面有效。切换更新界面标签与
说明，保留筛选、草稿和研究状态；研究正文、日志、标识与命令保持原文。
各个观察器独立选择语言，不会影响其他用户。
Web 专家卡片的阶段徽章保留 LIT、HYP、DES、RUN 等英文缩写，不随语言切换。
右上角显示本运行累计时长（包含等待，满 24 小时显示为 `1d 1h` 等天/小时格式）
和已观测 token 用量（`≥`，以 K/M/B/T
缩写）。用量包含已报告值及未结算调用已观测值，不含预留额度，不受筛选影响；
悬停可查看分项。数据缺失显示 `—`，断连保留最近值，时长在运行记录结束时停止累计。
TUI 将已报告与未结算已观测 token 分开显示，两者相加后可与同一观测时刻的 Web
顶栏比较。`≥` 表示已知用量下界，缺失部分没有可推断的误差范围，因此不使用 `≈`。
预算条包含预留额度，不能作为消耗量比较。

- **q / Leave monitor**：退出当前监控窗口，后台 Host 和任务继续。
- **s / 暂停或恢复** 可核对并确认暂停当前研究，或从原进度继续。
- **x / End run**：打开明确的取消确认；等待任务清理、最终报告和托管 Host 退出。
- **? / Help**：窗口与可靠性指标简介。
- **b / Report Issue**：预览、导出故障支持包。
- **h**：查看并答复待处理的 Grounding 人工问题。
- **p / API recovery**：查看 API 等待状态、重试当前连接，或通过私有连接文件选择兼容 API。
- **g / GPU resource recheck**：修复绑定的池后，复查 Host 已确认的资源阻断；详见
  [运行恢复](docs/guides/runtime-recovery.zh-CN.md)。
- **G / Select GPUs**：运行中增加、移除或替换 GPU，已启动任务在原卡完成后释放；
  详见 [GPU 资源指南](docs/guides/gpu-resource-planning.zh-CN.md)。

- **l / Literature retry**：修复后重试 OpenAlex，与模型 API 恢复分开。
- **n / Telegram retry**：按当前代理重试托管通知，不重载代理配置；代理设置、认证检查
  和显式测试消息见[通知指南](docs/guides/notifications.zh-CN.md)。

Web / local access 位于独立的连接信息区域。启动 Web observer：

```bash
hypoloom web --state-root /absolute/state/run --run-id RUN_ID
```

TUI Web、独立 Web 和 Profile dashboard 默认使用端口 `0`，由系统在启动监听时
分配空闲端口，支持同一服务器上的多个实例。实际地址与 SSH 命令见 TUI 的
**Web / local access** 面板；独立 Web 和 Host 的启动日志也会输出各自地址。
重启后端口和令牌可能变化，请使用新地址。
需要固定端口时，可指定 `monitor --web-port 18080`、`web --port 18081`，或设置
`notify.yaml.sinks.dashboard.port`。固定端口被占用时会报告冲突，不会自动换端口，
TUI 仍可使用。`monitor --no-web` 仅关闭该 TUI 自己的 Web 监听。

TUI 打开的 Web 服务与该 TUI 属于同一进程。TUI 退出或崩溃会关闭这个 Web 监听，
独立运行的科研 Host 继续工作。遇到意外退出，可检查
`<state-root>/diagnostics/host.jsonl` 中 `phase: "tui"` 的异常，然后重新打开
同一个 run 的监控。重开后从 **Web / local access** 获取当前 Web 地址和 SSH 端口。

默认仅监听 loopback，并使用 bearer 链接。普通分享链接只读。
`--allow-human-answers` 明确创建可提交人工答复的操作者链接；不要公开该链接。
`WAITING_HUMAN` 需要用户真实答复；建议选项不能被自动提交。

API 恢复使用独立操作权限：TUI **p → Browser**，或启动独立 Web 时添加
`--allow-provider-control`。仅有人工回答权限不能切换 API，具体步骤见
[API 状态与恢复](docs/guides/provider-recovery.zh-CN.md)。
同一操作者恢复权限也允许 GPU 资源复查和 GPU 选择；API 重试与 GPU 复查是两个独立操作，
不会互相解除对方的等待。


Web/TUI 统一以 **token** 展示用量，区分已报告、预留与未知记录；模型价格是否
可用不代表运行健康状态。Web 的 **Metric trends** 在正式 GOAL 测量发布前显示
等待说明。LOCAL 筛选结果按假设与已记录的测量定义单独分组：单次观测使用紧凑
结果卡，同组有两个及以上可比较观测时才绘制趋势图。用简短假设说明替代冗长 ID；
悬停说明可查看完整 ID 和测量规则，悬停卡片数值可查看原始精度。已发布实验记录
保留完整 ID 与数值。LOCAL 不套用 GOAL 门槛，也不混合不同筛选基线。
进行中的实验要等结果正式发布后才显示指标。

Web/TUI 使用独立的 **Grounding Agent** 卡片显示 RPM 和累计执行稳定性；
**Global tasks** 显示其他运行级协调任务。Grounding 指标包含其查询规划与阅读助手，
Web 点击指标后只查看对应证据，不混入专家或其他全局任务。
Web **Details & history** 查看实际执行身份、用量和 Grounding 输入提供情况；
TUI **d / w** 打开诊断 / Web 详情。结果已接纳与已提供给专家是不同的观测状态。
重新打开使用新版代码的监控即可，研究 Host 可以继续运行。详见
[任务归属与共享说明](docs/guides/reading-and-proposals.zh-CN.md)。

## 研究闭环与完成标准

新 ACI-26 运行允许 Host 并行执行专家的 FORWARD/BACKWARD，在两侧结果正式
接纳后才进行综合。点击专家卡片的 **Expert details** 查看论证任务、科学假设、
阅读助手、阅读调用拒绝及观测不完整情况；概览保留当前工作，详情另提供该专家
的会话历史入口。工具示例、容量/分支上限与重试行为见
[阅读与论证教程](docs/guides/reading-and-proposals.zh-CN.md)。

Grounding 读取目标和数据，建立研究约束。专家按 LITERATURE_REVIEW、HYPOTHESIS_PROPOSAL、
EXPERIMENT_DESIGN_IMPLEMENT、EXPERIMENT_EXECUTION、RESULT_ANALYSIS、HYPOTHESIS_UPDATE
推进，并使用 Host-owned 链工作树。原生工具、Bash、MCP 与网络访问受每次请求权限约束。
OpenAlex 检索和可用 PDF 组成带来源的文献证据。

研究 Observer、Leader、Debate/Judge 与界面的 Monitor/Web observer 是不同职责。
交互受间隔、新增结果门槛及上下文预算约束。执行节点只有在已接收的实验真正结束并完成
结果提交后才能结束；调度暂停或仍有排队实验不代表完成。

新 ACI-23 运行中，Leader 分享有证据的建议，其他专家独立继续研究；任命不增加实验、
调度优先或父假设关联。后续提案可以采纳、改造或拒绝。Web 的 **Leader & Debate**
展示作者、已接受建议、来源 Attempt，以及实际收到建议的提案请求；输入包含不代表
已经采纳。皇冠表示协调正在进行。旧运行保留固定版本的独占轮次行为，本次更新不迁移
已有运行。

模板默认采用 shared goal：被接受的 SUPPORTED 结果可能触发整个运行停止。
需要统一跨专家验收时，在 `goal.yaml` 设置 `evaluation: grounding`。此时只有一个 GOAL
候选满足全部公共验收规则才能完成目标，LOCAL 支持和不同专家的部分分数不能拼成成功。
成功后进入 STOPPING、清理任务并生成最终报告，不继续 Leader/Debate 或寻优。

最终报告区分已完成的原始执行和已接受的科研结果。重试成功的结果只归属于实际发布
产物的那次 Attempt，之前 LOST 的尝试不算额外的成功重复实验。设备监控和 GPU
使用权限不能证明该任务运行过 GPU 计算；本任务显存观察保留采样未知状态。
模型用量统一使用 token，区分已报告用量、预留和未知记录；该汇总固定于首次最终
报告尝试之前，不包含最终报告调用本身。`reliability-compare` 的对比表也使用 token
及每个成功交付节点的 token 用量。

## GPU 调度

同卡共享需要显式连接 GPU pool。资源池的成员 UUID、Host allowlist、实际可用容量、
reserve、工作负载估算和运行并发预算共同决定调度；专家没有永久绑定一张卡。
非池化路径在同一个状态根内按 UUID 串行化，也不协调其他独立 Host。

init 检查项目端点（`.local/gpu-pools/shared/control.sock`），并审阅具体池操作。
Start now 可以在 Host 启动前创建、复用、恢复或升级托管池，但须通过依赖与所有权检查。
修改全池成员或 reserve 属于明确重配。外部池必须显式提供，不会被自动接管。
失败时保留当前 init 选择，允许重新检查或调整。详见
[初始化](docs/guides/initialization.zh-CN.md)与[运行恢复](docs/guides/runtime-recovery.zh-CN.md)。

池化 Profile 可以分别设置 `budget.min_vram_per_experiment` 与
`budget.initial_vram_per_experiment`。初始估算只能在获得完整、成功且可比较的实验测量后
下调；工作负载下限、OOM 反馈和 reserve 仍然有效。旧运行不会随模板更新自动改变预算。

## 暂停与恢复研究

在 TUI 按 **s** 核对并确认操作。也可以在 Claude Code、Antigravity 或 Codex
的新会话中调用 `autoresearch` 技能并传入相同参数。支持斜杠命令的客户端可任选一条输入。

```text
/autoresearch pause
/autoresearch resume
/autoresearch resume RUN_ID --state-root /absolute/state/run
```

选择任务并核对路径。选择 **Resume and monitor** 会在恢复后打开监控。
可以跨会话、跨客户端操作，无需重新初始化。**q** 只退出监控，**x** 请求永久取消任务。

新版 Host 接受暂停后，立即冻结研究时间预算和阶段重试计时，停止派发新的模型任务、
重试和实验。**暂停中** 表示已启动的智能体或实验还在收尾，仍可能消耗额度。
**研究已暂停** 表示已无进行中的执行尝试。恢复会沿用原运行 ID、研究结果和已有
token 用量，保留单独暂停的专家。如果收尾期间出现 Grounding 提问，请先回答再恢复。

### 订阅额度

TUI 和 Web 的电池表示账号在各模型组、各时间窗口的**剩余百分比**，重置时间按本地时区显示。
Web 可展开“剩余额度趋势”查看近期记录。问号表示读数缺失或过期，服务商未返回的窗口会省略。
本任务的 token 用量单独统计。

新 Host 确认所选订阅模型组额度耗尽后会暂停研究。单次模型调用限流会先触发复查与冷却，
连续三轮受限也会保护性暂停，并标明尚未确认额度耗尽。Telegram 订阅 `error` 后可收到
低额度预警、暂停与恢复通知。先检查受影响的模型组，再按 **s** 或用
`/autoresearch resume RUN_ID` 继续。到达重置时间仍需核对实际额度。

默认手动恢复。新建任务时可在 `/autoresearch init PROFILE` 或 bootstrap 检查指令中
加上 `--quota-auto-resume`。仅当 Host 在线、原暂停由明确的订阅窗口耗尽触发、
重新查询确认该窗口恢复且本地检查通过时才会自动继续。手动暂停或原因未确认的限流
仍需人工恢复。详见[订阅额度窗口](docs/guides/agent-runtimes.zh-CN.md#订阅额度窗口)。

恢复前会检查本地凭据、配置的代理监听端口、GPU 访问权限及已有的额度读数。
这些检查无法保证远端登录有效或 GPU 何时空闲。若托管 Host 已离线，明确确认后可以用
user-systemd 重启经验证的原运行包。该目录须只有一个已暂停的任务、无未结束的尝试，
且原运行环境可用。检查失败会保留暂停状态。供应商登录或 API 恢复仍用 **p** 处理。

若 TUI 显示 **暂停新探索**，说明旧版 Host 仍可能继续其他模型调用和研究计时。
重开监控不会升级已冻结的 Host。原有 CLI 的 `hypoloom pause` 和 `hypoloom resume`
用于参与者控制。要单独操作专家，可在技能命令中指定运行 ID 并添加 `--expert ROLE`。

## 结束运行

优先使用 TUI 的 End run。CLI 需要先取得当前 revision，再提交取消：

```bash
hypoloom cancel --state-root /absolute/state/run --run-id RUN_ID \
  --request-id RUN_ID-cancel-1 --expected-revision REVISION
```

请求超时表示回复未知。先查询同一请求和运行状态，保留原 Request ID；不要重复提交新身份。
被接受的取消与 Host 已退出是两个观察点。托管 Host 使用 `--exit-when-terminal` 等待终态
及副作用清理后退出；手工启动的常驻 `serve` 可以继续等待其他显式请求。

`pause`/`resume` 是参与者控制，不是退出服务或跨版本恢复命令。
DISPATCH PAUSED 时使用只读诊断确认原因，不能通过重写 SQLite 强行推进状态。
当前候选在运行级调度异常后，会结束该运行中仍在执行的 Agent 调用，以
`dispatch_paused` 记录失败并保留会话和费用观察，避免反复等待消耗模型调用。
已提交的实验仍按原执行路径结束；暂停期间尚未收集的结果不会被宣称为成功或丢弃。
这不等于 End run，需按实际诊断决定后续操作。源码修复仅用于新的运行；既有 bundle
不会自动更新，也不支持把旧运行切换到新版本恢复。

## API 等待与恢复

服务不可用时，Web/TUI 会显示冷却或等待人工处理。已提交实验继续执行，
持续连接故障不会逐个耗尽科研节点。排除故障后，在 TUI 按 **p** 或运行以下命令，
放行一个待办调用。

```bash
hypoloom provider-retry-clear --state-root /absolute/state/run --run-id RUN_ID
```

Claude Code 原有 API 工作流可添加 `--settings /absolute/private/connection.json` 切换兼容连接，模型和原始配置仍固定。
使用运行时路由的任务会保留已选厂商和认证方式。订阅登录过期时，先通过官方 CLI 重新登录再重试。
发起重试不等于恢复，实际响应才提供恢复证据。私有文件格式、Web 操作权限、定时重试和重启行为见
[API 恢复](docs/guides/provider-recovery.zh-CN.md)。

文献与 Telegram 重试是独立操作。通知重试不会重新加载代理配置，详见[通知指南](docs/guides/notifications.zh-CN.md)。

## 故障反馈与模块排障

```bash
hypoloom debug inspect --state-root /absolute/state/run --run-id RUN_ID
hypoloom debug export --state-root /absolute/state/run --run-id RUN_ID \
  --support-bundle --preview
```

确认范围后，将 `--preview` 替换为 `--archive --output /absolute/new-support.zip` 导出支持包。
默认过滤研究正文、自由文本错误及本地路径；私有内容需要显式 `--include-private-data`。
导出不会自动上传。

Web 中点击 **运行趋势**，可以查看随时间变化的实验／Agent 并发数、总 RPM 和各专家 RPM。
曲线下方的 **时间窗口** 显示全程 RPM 缩略图。拖动选框两端可调整范围，拖动中间可
整体平移窗口，两张曲线与本地起止时间输入同步更新。支持手机触摸和方向键，按住
Shift 可移动十个时间段，点击 **查看全程** 可复位。也可使用预设范围，或输入精确
起止时间后点击 **应用时间段**。页面标明时区与实际记录范围；选区保留完整重叠的时间桶，
放大不会产生比已有记录更细的数据。无效输入保留原视图，没有记录的范围会明确提示。
点击图例可隐藏或显示请求曲线，在曲线上悬停、触摸，或聚焦曲线后使用方向键可查看单点数值。
刷新会保留已应用的时间范围和正在查看的位置，也不会覆盖尚未应用的输入。
下方数值区使用固定布局，RPM 位数和未知状态变化不会引起位置跳动。
并发实线显示时间段末尾的占用数，虚线显示段内峰值；RPM 包含重试，按时间段折算为
每分钟请求数，记录不完整时显示缺口。这些占用记录不代表进程实际存活。
数据来自服务端已有记录，关闭浏览器也不会中断来源。前端更新后刷新页面即可加载；
不含趋势接口的旧观察器才需要在更新后重新打开。旧运行只要保留相关诊断记录，也可以
回看，不需要迁移或重启研究 Host。

有指定运行的下载包会默认附带 `runtime-trends.json` 和 `runtime-trends.csv`，即使只选择
某次执行或最近的失败，也包含整个运行的趋势。公开包将专家名称替换为匿名别名；数据缺失
和大小限制会在 `report.json` 中列明，无需额外勾选。

`--recent-failures` 按实际失败时间选取最近三个失败命令及重试，同时保留首次未恢复失败的
重试链、已记录的最终报告 Attempt，以及目标、实验结果和最终判定的来源事实。
包内分别列出全运行概览、选中详情、直接来源和省略记录；`--attempt-id` 将详情限制在
指定 Attempt 及其直接来源。源记录存在不等于导出内容完整：脱敏或省略后的正文不能当作
精确回放夹具。README 和 report.json 展示观察时的运行状态、revision、失败分组与导出环境；
实际 Attempt 的记录版本单独列出，无法取得时保持未知。下载会重新读取证据，活动运行可能
在预览后产生新记录。

选取范围、私有内容和大小上限相互独立；私有导出不等于全部 Attempt。各范围均保留精简的
全运行终局事实与产物索引，以及现有计费逻辑给出的已观测用量、未知用量预留、运行及角色
累计限额。指定 Attempt 时不额外包含其他研究正文。报告不会独立复算科学结果，进程成功
退出也不等于科学目标成立。

导出先采集关键元数据，再处理大体积转录和 provider 正文。预览与 README 展示总大小、
单文件、文件数、检查数量和 15 秒附件采集窗口；该窗口不是整个导出的耗时承诺。
详情空间为总字节额度的四分之一。`not_inspected` 表示尚未访问的剩余范围，文件数未知；
`not_applicable` 表示记录证明该效应未启动。采集窗口不足时可选择单个 Attempt；单文件
过大时使用 `--max-file-mib`，总大小或文件数不足时分别使用 `--max-total-mib`、
`--max-files`。原始记录不存在时，增大导出额度也不能重建它。

浏览器支持填写可选的问题描述；CLI 对应 `--issue-actual`、`--issue-expected`、
`--issue-steps` 和 `--issue-occurred-at`（请注明时区）。这些字段也会进入公开包，分享前
请检查是否包含私密信息；每个字段最多 2,000 字符。

新运行的 Profile 准入会在一次性临时目录中，使用执行阶段的同一验证器检查绑定的确切
Git 提交。树外链接等不兼容问题会在研究启动前报出。准入报告的 `resource_visibility`
展示显式授权目录在通用执行中的挂载投影，但不保证具体课题所需的数据和模型已经齐全。

`debug rehearse-chain` 会在全新状态根运行后继模块，属于需要明确授权的
实验操作；源运行始终只读。参数见 `hypoloom debug rehearse-chain --help`。

## 备份与同版本恢复

`backup` 通过 Host 取得一致快照；`restore` 离线写入尚不存在的新根，保留运行原有版本边界。
恢复所需的私有模型设置单独提供，不进入备份。不要将恢复解释为当前工作树接管旧运行，
也不要覆盖已有状态根。具体参数见 `hypoloom backup --help` 和 `hypoloom restore --help`。

通知配置见[通知指南](docs/guides/notifications.zh-CN.md)。新的昂贵课题运行前，核对
[资格状态与验收规则](docs/qualification.zh-CN.md)。

### 阅读科研进展和 token 用量

Grounding 接纳目标判据后，GOAL 会为每个数值指标显示面板，尚无结果时显示等待。
布尔判据及有效性检查按实验单独展示；缺失值保持未知。LOCAL 卡片显示已声明的
判据及记录中的通过状态。LOCAL 通过不等于优于基线，也不等于共享 GOAL 达成。

专家指示灯仅在存在持久化 OPEN 工作且本次轮询收到 Host 回复时呼吸；未确认
Host 联系时显示静态黄色。两种状态都不能单独证明 worker 存活或科研进展。
**Tokens by stage** 与 **Expert details** 显示各阶段已报告 token、失败调用和
上下文恢复子集、开放调用观察及预留额度。子集可能重叠，预留额度不是实际消耗。
TUI 证据面板使用同一阶段汇总。
