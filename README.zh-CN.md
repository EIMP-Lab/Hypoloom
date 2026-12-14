<p align="center">
  <img src="docs/assets/hypoloom_vector.svg" alt="Hypoloom — 开源自主研究引擎">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="许可证: MIT"></a>
  <img src="https://img.shields.io/badge/python-3.12-blue.svg" alt="Python 3.12">
  <img src="https://img.shields.io/badge/platform-linux-blue.svg" alt="平台: Linux">
  <img src="https://img.shields.io/badge/agents-Claude%20Code%20%7C%20Codex%20%7C%20Antigravity-blue.svg" alt="Claude Code、Codex 与 Antigravity">
  <a href="https://www.bilibili.com/video/BV1qLWq6cEjp/"><img src="https://img.shields.io/badge/Bilibili-%E4%B8%AD%E6%96%87%E6%95%99%E7%A8%8B-00A1D6.svg?logo=bilibili&logoColor=white" alt="Bilibili 中文教程"></a>
  <a href="https://youtu.be/fG3u_aYFIkQ"><img src="https://img.shields.io/badge/YouTube-Tutorial-FF0000.svg?logo=youtube&logoColor=white" alt="YouTube Tutorial"></a>
</p>

<p align="center">
  <a href="README.md">English</a> · 简体中文
</p>

Hypoloom 是一个开源的自主研究框架，支持文献调研、假设提出、实验执行和结果分析，
让多个 AI 研究专家围绕同一课题协作。

**工作流调度服务**（Workflow Host，简称 Host）在后台安排任务、分配资源并保存研究进度。
**独立校验器**（Oracle）核对运行记录与实验产物的一致性。科学结论仍需结合实验设计和
实际结果判断。

- **分析**：通过 OpenAlex 检索学术文献，阅读可获取的 PDF 全文，结合你的反馈明确
  研究目标和评估标准。
- **假设**：并行探索不同假设，在执行前记录实验设计，并规划各项实验的资源需求。
- **实验**：在隔离的 Git 工作树中，使用选定的 CPU/GPU 环境运行代码。GPU 设备需明确
  授权；容量允许时，可通过共享 GPU 池让多个实验共用显卡。
- **演化**：分析测量结果，讨论不同解释，修订研究假设，并改进可复用的研究技能。

## 🧩 功能总览

下图展示专家协作、实验执行与独立校验之间的关系。
研究目标、预算和资源权限由你设定。

<p align="center">
  <img src="docs/assets/hypoloom_overview.svg" alt="研究流程：明确目标后，多位专家开展文献调研、假设提出、设计、执行、分析和更新，由 Host 调度并由 Oracle 独立校验记录">
</p>

**目标澄清**（Grounding）帮助明确研究要求，**协调专家**（Leader）提供研究建议，
**结构化辩论**（Debate）用于讨论不同解释。具体流程见
[研究工作流指南](docs/guides/research-workflow.zh-CN.md)。

**课题配置**（Profile）由六个 YAML 文件组成，用于定义研究目标、专家、运行环境、
预算与权限。可从[中英文模板](profiles/README.zh-CN.md)开始，按自己的代码和数据修改。

当前为 **dev** 分支，包含开发指南、资格检验记录和维护上下文。
公开版本见 [main 分支](https://github.com/EIMP-Lab/Hypoloom/tree/main)。

## 🆕 特性更新

### 2026-12-13 · 订阅代理分流与 tmux 监控

- Codex、Antigravity 和 Claude Code 订阅可共用一个[本机代理](docs/guides/agent-runtimes.zh-CN.md#可选的订阅代理)。
  将[示例](config/network.example.yaml)复制到 `.local/network.yaml`，设置一次端口即可沿用交互式 CLI 的域名分流。
  API 调用、文献检索和[通知](docs/guides/notifications.zh-CN.md)可分别选择是否共用。
- 启动预览列出各厂商的路由，并核对 Codex 本机模型目录。TUI 和 Web 显示每次调用的代理模式。
- 新运行的 TUI 和 Web 可显示[订阅 Agent 的最近一次模型输入](docs/guides/context-management.zh-CN.md#订阅模式的上下文观测)及其占工作窗口的比例，累计 Token 单独统计。
- [Antigravity 调用诊断](docs/guides/agent-runtimes.zh-CN.md#antigravity-订阅调用失败)
  可区分地区限制与临时服务故障。最终报告生成失败时，可在运行的 `projection` 目录查看 `FAILURE_REPORT.md`。
- 在 Claude Code 或 Antigravity CLI 中输入 `/autoresearch-monitor RUN_ID` 即可
  [打开 TUI](USAGE.zh-CN.md#tuiweb-与人工决策)。在 Linux 上，如果命令环境缺少 `TMUX`，
  启动器会通过父进程在默认 tmux 服务器上查找所属会话，匹配到唯一会话后自动开窗。

### 2026-11-14 · 独立代码实现检验

init 明确选择检验模型，Host 发起独立代码检查、执行有界探针并复核证据，之后才开始
正式计算。TUI 和 Web 在 Grounding 旁展示逐专家的问题与交付进展。
参见[代码实现检验](docs/guides/implementation-verification.zh-CN.md)。

### 2026-11-10 · 专家人数按需配置

支持至少一位、无固定人数上限的专家名单，准入、调度和独立审计采用一致规则。
并发和资源预算仍单独配置。参见[专家配置](config/README.zh-CN.md#expertsyaml)。

### 2026-11-08 · GPU 资源池初始化与运行中选卡

- **自动管理全部 GPU**：启用 GPU 模式后，init 默认将全部可访问 GPU 纳入托管池，
  不再逐张询问；项目初始选卡由 Profile 决定。
- **运行中调整选卡**：通过 TUI（**大写 G**）、Web 或 CLI，在池内增减或替换项目使用的
  GPU。已启动任务在原卡完成，后续任务使用更新后的选择。

使用方式与兼容性说明见 [GPU 资源指南](docs/guides/gpu-resource-planning.zh-CN.md)。

## 🎬 视频教程

观看完整教程视频，了解 Hypoloom 的环境配置、课题准备与自主研究运行流程。

<p align="center">
  <a href="https://www.bilibili.com/video/BV1qLWq6cEjp/">
    <img src="docs/assets/tutorial-video-zh.jpg" alt="在 Bilibili 观看 Hypoloom 中文教程视频" width="760">
  </a>
</p>

<p align="center">
  <a href="https://www.bilibili.com/video/BV1qLWq6cEjp/">在 Bilibili 观看（中文）</a> · <a href="https://youtu.be/fG3u_aYFIkQ">Watch on YouTube (English)</a>
</p>

## 🚀 快速开始

需要 Linux、Conda、Git、bubblewrap、可用的用户命名空间，以及至少一种智能体 CLI。
后台运行还需要 user-systemd。依赖说明见[安装指南](SETUP.zh-CN.md)。

### 1. 安装 Hypoloom

```bash
git clone --branch dev https://github.com/EIMP-Lab/Hypoloom.git
cd Hypoloom
conda env create --prefix ./.conda/envs/hypoloom --file environment.yml
conda run --prefix ./.conda/envs/hypoloom python -m pip install -e '.[dev,monitor,notify]'
```

上述命令安装控制环境、终端监控界面、通知图表和开发工具。GPU 实验另行选择 CUDA 环境。

### 2. 配置项目与模型访问

[多运行时指南](docs/guides/agent-runtimes.zh-CN.md)覆盖 **Claude Code、Codex 和 Google Antigravity**。用 `--provider codex` 全程选用一家，或加上 `--stage-provider verifier=claude` 单独指定检验阶段。各家可分别选择 API 或订阅登录，只需安装所选的 CLI。可在 `methodology.yaml` 的 `agent_runtime` 中保存分工，独立检验模型也在同一处的 `stage_providers.verifier` 设置。

以下交互示例使用 Claude Code。沿用其原有 API 工作流时，按[安装指南](SETUP.zh-CN.md)启用项目配置并设置模型认证。
文献与通知凭据在下一步填写到本地 Profile 中。

### 3. 准备课题配置

将中文模板复制到新的、被 Git 忽略的目录：

```bash
mkdir -p profiles/local
(umask 077 && mkdir profiles/local/my-topic && \
  cp profiles/templates/multi-expert-zh/*.yaml profiles/local/my-topic/)
```

若 `my-topic` 已存在，请编辑已有配置或换一个名称；以上命令不会覆盖已有 Profile。
按[中文个人配置指南](config/README.zh-CN.md)修改本地副本：

| 文件 | 作用 |
| --- | --- |
| `goal.yaml` | 研究目标、约束与完成标准 |
| `experts.yaml` | 专家职责、模型选择与研究链上限 |
| `methodology.yaml` | 实验环境、文献访问、研究策略与预算 |
| `language.yaml` | 提示、报告与代码注释的语言 |
| `notify.yaml` | 本地日志、看板与可选外部通知 |
| `safety.yaml` | 数据读取路径、GPU 选择与沙箱限制 |

修改研究目标与 `/REPLACE_ME/` 占位路径，填写必要的文献凭据，并核对预算。
保持上述命令创建的目录权限 0700、YAML 文件权限 0600。模板默认使用 CPU，关闭 Telegram。

**建议**使用已有、可运行的基准评测（benchmark）项目作为实验工作区（workspace）的
代码基础，在 `methodology.yaml` 的 `runtime.target_repo` 中填写其本地 Git 仓库绝对路径。
复用数据加载、基线实现和评测脚本，可减少重复搭建工作，让后续实验更集中于假设验证。
Hypoloom 会从该仓库创建私有实验工作树，原始代码保持只读。

### 4. 初始化、确认并启动

在仓库根目录打开客户端，在对话框中输入对应的技能指令。

| 客户端 | 交互式初始化 | 指定已有课题 |
| --- | --- | --- |
| Codex CLI | `$autoresearch init` | `$autoresearch init my-topic` |
| Claude Code、Antigravity CLI | `/autoresearch init` | `/autoresearch init my-topic` |

未指定课题时，先选择 Profile。根据提示选择计算资源和文献访问方式，再核对模型、登录方式、时间限制和通知接收者。
订阅调用统计 token 数和轮数，美元预算仅适用于 API 调用。
最后单独确认启动。**Prepare only**（仅准备）保留已有 Profile，不分配资源。选择 **Start now**（立即启动）才开始研究。
配置检查本身不会发起付费模型调用。

阶段统计会分别显示已报告的 token、用量未知时的预留量和模型调用前的失败次数。
可以在 `methodology.yaml` 中用 [`budget.stage_tokens`](config/README.zh-CN.md)
为不同阶段设置单次调用目标。已有 Profile 的限额保持不变。

### 5. 查看进展

在 Claude Code 或 Antigravity CLI 中输入监控指令。

```text
/autoresearch-monitor
```

选择要查看的研究运行，也可使用初始化返回的终端或 Web 命令。
在 Codex CLI 中输入 `$autoresearch-monitor`，也可在指令后附上运行 ID。
已知运行 ID 时，可在 Antigravity CLI 的 Bash 模式中[直接打开 TUI](USAGE.zh-CN.md#tuiweb-与人工决策)，无需调用模型。

在 TUI 按 **s** 可确认暂停或恢复研究。也可在新会话中输入 `/autoresearch pause` 或
`/autoresearch resume` 选择任务。旧版 Host 只能暂停新探索，研究仍会计时。
TUI 和 Web 用电池显示服务商返回的订阅剩余额度与重置时间。
新 Host 确认额度耗尽后会自动暂停，默认由你手动恢复。
详见[暂停与恢复研究](USAGE.zh-CN.md#暂停与恢复研究)。

**q / Leave monitor** 只退出监控，研究继续；**x / End run** 请求取消并等待清理。
人工答复与恢复操作见[使用指南](USAGE.zh-CN.md)。

## 🔍 运行实况

使用 `hypoloom web` 在浏览器中查看研究进展，或通过 `hypoloom monitor` 打开终端界面。
两者均显示 Host 保存的运行记录。回答问题、切换 API 连接和结束运行均需明确操作。
Web 界面默认仅允许本机连接，通过包含访问令牌的链接控制访问；请妥善保管该链接。

### 📊 运行总览

**运行总览**（Operations）显示课题状态、最近一次 Oracle 校验结果，以及假设、实验、
文献和技能的进展。执行可靠性统计帮助你了解输出校验、重试、恢复和任务完成情况。

每条**执行尝试**（Attempt）记录一次具体任务的执行，例如一次模型任务调用或实验运行。
可筛选这些记录，查看失败原因和重试情况。

<p align="center">
  <img src="docs/assets/web-overview.png" alt="Web 运行总览：课题状态、最近一次 Oracle 校验结果、研究活动、执行可靠性与共同研究目标">
</p>

### 🧑‍🔬 专家卡片

专家的研究循环包含文献调研、假设提出、实验设计、执行、分析和更新六个阶段。
**研究智能体**（Agent）通过模型和工具完成其中的具体任务。专家卡片显示当前阶段、
正在工作的智能体、上下文用量和 token 消耗；token 是模型处理文本的计量单位。

协调状态会提示与辩论相关的调度暂停，皇冠标识当前的协调专家。

<p align="center">
  <img src="docs/assets/web-expert.png" alt="专家卡片：当前研究阶段、活跃智能体与实验、上下文用量、执行可靠性，以及辩论相关的调度暂停提示">
</p>

### 🧬 假设谱系

查看研究假设如何分支和演化。颜色区分负责各项假设的专家，连线区分执行修复、
实验方案修订和科学假设调整。停止探索某条分支属于流程控制；科学评估结果单独记录。

<p align="center">
  <img src="docs/assets/Hypo.png" alt="假设谱系图：按专家区分假设，展示评估状态、执行修复、方案修订，以及已停止探索的分支">
</p>

### 📈 指标趋势

对照实验执行前设定的目标，查看各次实验的测量结果。图表按初始假设链分组，
帮助你跟踪不同研究路线的进展。

<p align="center">
  <img src="docs/assets/web-metrics.png" alt="指标趋势图：按初始假设链展示实验测量值、目标线和可点击的图例">
</p>

### 💻 终端界面

**终端用户界面**（TUI）在命令行中显示相同的研究记录，包括目标、结果、预算、
专家活动和假设历史。你可以在这里回答问题、处理 API 恢复、查看诊断信息和结束运行。

<p align="center">
  <img src="docs/assets/TUI.png" alt="终端界面：运行状态、预算、专家活动、假设历史，以及人工答复、诊断和结束运行的操作入口">
</p>

Web 与终端命令、只读访问分享及操作方式见[使用指南](USAGE.zh-CN.md)。

## 📚 文档

| 指南 | 内容 |
| --- | --- |
| [安装与配置](SETUP.zh-CN.md) | 准备依赖、模型认证与首次启动 |
| [多运行时与认证](docs/guides/agent-runtimes.zh-CN.md) | 选择厂商、按阶段分配模型、配置 API 或订阅登录 |
| [使用指南](USAGE.zh-CN.md) | 监控、人工答复、停止与恢复 |
| [操作员指南](docs/operator-guide.zh-CN.md) | 启动审阅、预算、资源与结果解读 |
| [课题配置](config/README.zh-CN.md) | 六个 Profile 文件、字段说明与中文示例 |
| [Profile 模板](profiles/README.zh-CN.md) | 起始模板、配置流程与运行限制 |
| [架构概览](docs/architecture.zh-CN.md) | 组件职责、执行边界与证据 |
| [文档索引](docs/README.zh-CN.md) | GPU、文献、通知等专题指南 |
| [贡献指南](CONTRIBUTING.zh-CN.md) | 开发环境、验证、文档维护与问题反馈 |

每篇指南均有独立中英文版本，顶部提供语言切换链接。
[English homepage](README.md) 直接链接英文指南。

### 开发与验证

| 参考资料 | 内容 |
| --- | --- |
| [资格检验](docs/qualification.zh-CN.md) | G0–G5 流程、被测候选、结果与适用范围 |
| [本地工作目录](docs/guides/local-workspace.zh-CN.md) | 私有证据、当前工作与原路径保留 |
| [设计记录](docs/design/) | 工程决策与修复依据，保留原文语言 |
| [Codex 开发约定](AGENTS.md) | 仓库规范与授权边界，英文 |
| [当前开发状态](docs/codex-memory/CURRENT.md) | 当前决策与证据入口，英文 |
| [开发记忆索引](docs/codex-memory/INDEX.md) | 历史决策与支撑记录，英文 |
| [Claude Code 指令](CLAUDE.md) | 研究运行时配置，与维护上下文分开，英文 |

开发时仍通过 `manage_host.py`、user-systemd 和运行的 `control.sock` 管理生命周期；
具体操作见[安装指南](SETUP.zh-CN.md)与[使用指南](USAGE.zh-CN.md)。
修改代码或执行资格检验前，请阅读[贡献指南](CONTRIBUTING.zh-CN.md)。

## 🗺️ 后续计划

当前方向，不分先后——是计划而非承诺；具体安排取决于实现与资格检验结果。

- **跨运行时验证**。使用小规模在线课题验证 Codex 与 Antigravity 的研究产出、恢复行为、token 计数和 API 费用估算。
- **研究基准评测**：探索将 Hypoloom 适配 AutoResearch 相关基准任务，并设计比较
  实验，评估研究过程与产出质量。

## 🚧 开发状态

dev 分支持续开发，接口、Profile 结构和内部契约可能随候选版本变化。
资格结论仅适用于被测候选及其环境；模型与服务提供方的兼容性按实际采样的绑定确认。
已完成的检查、失败与限制见[资格检验记录](docs/qualification.zh-CN.md)。

建议先运行一个小课题，设定时间上限，使用 API 时再设定费用上限。
公开模板仅用于演示配置方法。
执行成功或资格检验通过都不能证明科学结论；仍需检查实验记录、测量结果和最终报告。

保留的运行使用自己的运行时包和配置，更新本仓库不会升级它们；不支持跨版本运行迁移。
操作限制见[运行恢复指南](docs/guides/runtime-recovery.zh-CN.md)。

## ⚖️ 许可证

[MIT](LICENSE)，版权 © 2026 EIMP Lab and the Hypoloom Authors。
