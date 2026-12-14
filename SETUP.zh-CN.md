# 安装与配置 / Setup

[English](SETUP.md) · 简体中文

为 Claude Code、Codex 或 Google Antigravity 分配阶段、选择 API 或订阅登录时，请先完成第 1 步，再按[多运行时指南](docs/guides/agent-runtimes.zh-CN.md)配置。

初始化所用的客户端与执行研究的模型供应商可以不同。在仓库根目录打开客户端。
在 Codex CLI 对话框输入 `$autoresearch init`，在 Claude Code 或 Antigravity CLI 中输入 `/autoresearch init`。
选择本地 Profile，核对启动方案后再选择 `Prepare only` 或 `Start now`。Claude Code 的项目交互配置以
[settings.example.json](.claude/settings.example.json) 为来源；已有配置需要人工合并，
不能覆盖。正常 `Start now` 不需要先 export 四组变量、退出 Claude Code 或重开会话，
也不要求用户另开 Host/monitor 终端。

个人配置入口见 [config/README.zh-CN.md](config/README.zh-CN.md)。文献密钥、Telegram token
直接填写在被 Git 忽略的本地 Profile 的 `methodology.yaml`／`notify.yaml`，
文件权限为 0600；公开 Profile 模板只提供空白字段，无需单独维护 env。使用控制 Python 执行
`python -B -m hypoloom.bootstrap paths --profile <name>`，可查看默认路径和
Profile 实际引用路径、存在性、权限，不显示秘密内容。模型认证仍单独配置。

init 通过 `hypoloom.bootstrap prepare` 在内存中填写、验证模板，默认零写入；
明确添加 `--write` 才创建新六文件 Profile。`bootstrap launch` 默认只预览启动
参数，授权后添加 `--start` 才执行既有托管流程，在 Host 就绪前后重读并核对 Profile。
准备期间配置变化会中止启动。配置检查不调用模型服务，不等于模型实际可用或科学
质量已验证。辅助命令用法见 [Profile 指南](profiles/README.zh-CN.md#命令行准备)。

实际模型优先级、Profile 集中预算和托管通知凭据见[初始化指南](docs/guides/initialization.zh-CN.md)。

服务器需要通过 Clash/Mihomo 访问 Telegram 时，在新 init 前填写私有
`notify.yaml` 顶层的 `proxy_url`，使用服务器实际的 HTTP CONNECT 端口。
通知不会自动继承其他代理；操作与已有运行的生效限制见
[服务器代理配置](docs/guides/notifications.zh-CN.md#服务器-clash-代理)。

Windows 机构客户端首次接入或换机时，先完成
[用户级 SSH 密钥与免交互登录配置](docs/guides/institutional-access.zh-CN.md#首次接入或更换-windows-机器账户)，
再运行连接脚本的 `Setup`；只有密码登录可用还不够。每次 init 在本次所选电脑
执行一次程序生成的入口；助手只服务该准备／运行，不登录自启或接入未来运行。
详见[单运行接入步骤](docs/guides/institutional-access.zh-CN.md#windows-终端统一-init-入口)。

init 同时显示针对已配置远端分支的[版本提醒](docs/guides/version-check.zh-CN.md)，
可用 `hypoloom version-check` 手动检查，或 `bootstrap paths --offline` 跳过远端查询。
发现更新、超时或检查失败均只提醒，不自动更新代码或迁移运行。

## 1. 安装控制环境

服务器需要 Linux、Conda、Git、bubblewrap（`bwrap`）、可用的用户命名空间和
所选的智能体 CLI。托管后台运行还需要 user-systemd。项目环境提供 Python 3.12
及兼容的 SQLite。运行时要求 SQLite 3.51.3 或更高版本。

```bash
conda env create --prefix ./.conda/envs/hypoloom --file environment.yml
conda run --prefix ./.conda/envs/hypoloom python -m pip install -e '.[monitor,notify,dev]'
./.conda/envs/hypoloom/bin/python -c \
  'import sqlite3; print(sqlite3.sqlite_version); assert sqlite3.sqlite_version_info >= (3, 51, 3)'
./.conda/envs/hypoloom/bin/hypoloom --help
```

提供的环境已包含简报绘图所需的 matplotlib。精简安装可补装 `notify` 可选依赖；
启动预检会明确提示图表不可用及其原因。

`monitor` 安装 Textual，`notify` 提供通知图表，`dev` 安装测试和打包工具。
CPU/GPU 实验可以使用独立的研究
环境，不能把控制 Python 自动当作项目的 CUDA 环境。公开模板中的运行路径需要替换。
默认 CPU 沙箱要求解释器位于完整运行环境内部。普通 venv 的 Python 可能是指向环境外的
符号链接，不能据此替代完整 Conda 环境；本项目的安装与进程闭环验证使用后者。
Web 浏览器测试还需要本机 Chrome/Chromium，`dev` 已包含其 Python 驱动依赖 `websockets`。

使用不带完整路径的 `hypoloom` 命令前，激活控制环境：

```bash
conda activate ./.conda/envs/hypoloom
```

### 项目交互配置

先检查 [.claude/settings.example.json](.claude/settings.example.json)。
新检出的仓库尚无 `.claude/settings.json` 时，复制一次：

```bash
(umask 077; set -C; cat .claude/settings.example.json > .claude/settings.json)
```

该命令拒绝覆盖已有文件。已有配置需手动合并所需的 hooks 和 MCP 配置；
修改 hook 注册后重启 Claude Code。项目交互配置用于保护框架文件并配置研究工具，
模型 API 认证按下一节单独设置。

## 2. 模型与文献认证

通过运行时配置使用 API 或订阅时，按[多运行时指南](docs/guides/agent-runtimes.zh-CN.md)设置。
以下模型认证选项适用于原有的 Claude Code API 流程。

使用 provider 实际支持的 pinned exact selector，不能以营销别名代替已经验证的模型。
init 使用当前选定认证来源解析模型选项，展示模型标识，不显示密钥。

- **environment auth**：使用已批准的 `ANTHROPIC_API_KEY`，以及需要时的
  `ANTHROPIC_BASE_URL`。可选模型映射同样来自明确选择的来源。
- **已有设置文件**：`--claude-settings` 只接受已经存在、绝对路径、普通非符号链接、
  mode-0600 的合格文件。支持的文件内认证包括 `env.ANTHROPIC_API_KEY` 或
  `env.ANTHROPIC_AUTH_TOKEN`。`apiKeyHelper` 不能据此判为可用认证。
- 交互式 `/login` OAuth 不等于受隔离 Host 的认证。实验会话的设置和工具边界由 Host
  明确构造；不要把交互项目的设置直接交给 Agent，也不要自行追加 `--bare` 改变入口。

运行中遇到 API 限流、额度耗尽或凭据失效，请按[API 状态与恢复](docs/guides/provider-recovery.zh-CN.md)
操作，其中包含私有连接 JSON 格式、TUI/Web/CLI 切换步骤和恢复确认方式。连接可切换，
运行的模型仍固定；不要修改原始私有 settings 副本，也不要把模型 key 填进文献/通知
字段。

文献检索使用 OpenAlex。在私有 `methodology.yaml` 中填写
`literature.openalex_api_key`，选用 Unpaywall PDF 后备时填写
`literature.unpaywall_email`。可选 `literature.elsevier_api_key` 启用 ScienceDirect 官方全文接口；
`literature.elsevier_insttoken` 仅在 Elsevier 签发机构令牌后填写。
使用[有界样本检查](docs/guides/institutional-access.zh-CN.md#elsevier-api)验证实际全文权限。
文件必须为普通非符号链接文件、权限 0600。
准入剥离明文，并由原 YAML 路径派生既有 `--credentials-file` 参数传给
`serve`、`profile-check` 和 `start`，不会生成第二份密钥文件。
旧 dotenv／单密钥参数仍兼容，但不能覆盖 Profile 中冲突的凭据来源。
填写步骤见[凭据教程](config/README.zh-CN.md)。PDF 路径需要 Poppler 的 `pdfinfo` 和 `pdftotext`。
网络超时、响应/PDF 大小和页数上限由 init 一并审阅。检索会保留来源 URI 与提取证据；
未取得 PDF 或元数据不足不应被描述成已阅读全文。

原生 `web_search` 默认直接访问 DuckDuckGo，不读取 HTTP(S)_PROXY。该出口不可用时，
可在 Host `serve` 参数中显式选择 `--web-search-fallback openalex`，复用上述 OpenAlex
配置。后备结果保留原始搜索错误，并标注 `academic_literature`；它只提供学术文献元数据，
不代表通用网页搜索恢复，也不代表取得全文。此选项不写入 Profile，不传给 `profile-check`
或 `start`。应分别核验直接搜索和后备路径；未返回费用信息不能计为零。
显式 `web_search(..., scope="academic")` 则直接复用 `--literature-adapter openalex`
配置的客户端，无需开启网页后备。两种选择在运行配置中分别显示为 `academic_provider`
和 `search_fallback`，不可将后备关闭误判为 OpenAlex 未配置。
PDF 默认后备为 Semantic Scholar，也可显式选择 Unpaywall：在同一组文献参数中加入
`--literature-pdf-fallback unpaywall`，一起传给 `serve`、`profile-check` 和 `start`；
此时 Profile 还必须提供 `literature.unpaywall_email`（旧的 `--unpaywall-email-file`
仍兼容，不可与已配置的凭据来源混用）。邮箱留在私有 Profile，不进入 Agent 输入。此选项
只按精确 DOI 查找开放全文，
不调用 Unpaywall 标题搜索，也不把 OpenAlex key 发给 Unpaywall。
返回地址仍经过现有 HTTPS/DNS、大小、PDF 格式和 Poppler 校验。后备遇到 429 后，会在
同一 Host 内冷却 60 秒，跨专家批次复用该状态；直接开放 PDF 下载不受后备限流影响。
配置检查不发送网络请求，应另外验证一次实际 DOI 查询与全文获取。

密钥、真实 Profile、本地 `.claude/settings.json`、研究数据和运行记录均不提交到 Git。

## 3. 准备本地 Profile

先复制并编辑模板，再通过交互式初始化选择已准备的 Profile。
[个人配置指南](config/README.zh-CN.md)逐一说明六个文件及模板字段，
[模板指南](profiles/README.zh-CN.md)介绍研究控制和开发兼容性。
`multi-expert-zh` 为中文模板，`multi-expert-en` 为英文模板，均使用 v4。

```bash
mkdir -p profiles/local
(umask 077 && mkdir profiles/local/my-topic && \
  cp profiles/templates/multi-expert-zh/*.yaml profiles/local/my-topic/)
```

替换课题目标、运行环境和数据路径，填写凭据并审阅预算。该命令拒绝覆盖已有 Profile。
init 也可引导用户审阅并创建全新 Profile，不覆盖已有目录。

预算来自准入后的 `create_run_payload.research_contract.budget.agent_invocation`，
包括 `max_turns`、`max_tokens`、`max_output_bytes`、`wall_seconds`、`max_cost` 与
`token_enforcement_mode`。Host 参数必须匹配这些值。`max_cost` 是传给 CLI 的单次调用
费用阈值；总额和每专家阈值在 `methodology.yaml.budget`。已发出的响应可能在回报费用时超过剩余额度，
因此这些参数不等于上游账单的硬上限。Host 如实计入超额并阻止后续调用；预算规划需要为
重试、分析、报告及未知费用留出余量。观察模式只改变 token 阈值，不能解除费用、时间或资源约束。

默认 Run ID 为 `<profile>-<YYYYMMDDHHMM>`，Request ID 为同一标识加 `-create-1`。
时间戳只取一次，状态目录为 `state/<Run ID>`。冲突时应重新审阅路径，不能复用旧根。

## 4. GPU 与后台 Host

模板默认为 CPU。GPU 需要填写 Profile 并审阅精确 UUID、GPU runtime prefix、可用显存、
reserve 和并发预算。Init 可在已审阅的 Start now 中创建、复用、恢复或升级项目托管池，
变更服务前检查依赖；外部池仍需操作者明确配置。`gpu-pool-status` 保持只读。
汇总检查与生成启动参数的用法见[初始化指南](docs/guides/initialization.zh-CN.md)。
共享池允许同卡多实验，实际容量和并发上限仍然生效。

“允许使用其他用户也在使用的卡”与“接入共享池”是两个独立选择。共享池绑定通过 Host 的
`--gpu-pool-socket`、`--gpu-pool-namespace` 和可选的 `--gpu-pool-server-uid` 传入，
不保存在六文件 Profile 中。在新的 CC 会话中复用已有池时，应提供已确认的 socket 路径，
为新状态目录选择独立 namespace，并在最终评审中核对实际 `serve` 参数和 UUID。
只搜索 `/tmp` 或 `/run/user` 无法判断项目目录下是否已有池；无需因此重建池或退回 nonpooled。
接入池也不会把显式 `gpus: 0` 的提交或已经发出的 CPU grant 自动改为 GPU。

`Start now` 调用 `.claude/skills/autoresearch/scripts/manage_host.py`，通过 user-systemd
启动后台 Host 并确认 `control.sock` 就绪，然后提交已经审阅的创建请求。Host readiness
timeout 默认为 30 秒，范围必须大于 0 且不超过 300 秒。
`Prepare only` 完成批准的配置准备，不启动 Host。`Linger=no` 表示退出最后一个登录会话
后不能承诺后台持续运行；init 不修改 linger。

## 5. custom interpreter（可选回退）

若不使用默认控制环境，先验证自己的 Python/SQLite 及依赖，再显式提供路径。以下是
自定义交互会话的可选方式；正常托管 init 会将路径传给所需子进程，不需要重启 Claude Code。

```bash
export HYPOLOOM_RUNTIME_FAMILY=hypoloom
export HYPOLOOM_PYTHON=/absolute/qualified/environment/bin/python
export HYPOLOOM_HOOK_PYTHON="$HYPOLOOM_PYTHON"
claude
```

安装成功不等于完成资格验收。下一步见 [日常操作](USAGE.zh-CN.md)、
[操作员指南](docs/operator-guide.zh-CN.md) 和 [G0–G5](docs/qualification.zh-CN.md)。
