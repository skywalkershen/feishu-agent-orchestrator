# Feishu Agent Orchestrator

**又名“本核动力驴给自己搓了个磨”**

**手机只需飞书，无需自购域名、安装 VPN 或开放工作机入站端口。** 用自己的飞书 Bot 打开自己的妙搭工作台，查看多台电脑上的项目和已有会话，向原 Chat 追加任务，也能让不同 Agent 分头处理，再交给指定 Chat 汇总。

**MIT · Alpha**　首次试用请只授权隔离项目。扫码、权限审查、首次发布和管理员批准需本人参与。

## 给安装 Agent 的一条 Prompt

复制下面一段给能操作本机终端和浏览器的 Agent。它会拉取[公开仓库](https://github.com/skywalkershen/feishu-agent-orchestrator)，无需手动下载或上传压缩包。下方指令锁定[更名后的提交](https://github.com/skywalkershen/feishu-agent-orchestrator/commit/d7458b451e398327200d1104c6d183841c8b10ad)。需要复现初次预发布时，请使用[发布页](https://github.com/skywalkershen/feishu-agent-orchestrator/releases)对应的固定提交。

```text
请从 https://github.com/skywalkershen/feishu-agent-orchestrator.git 克隆到独立目录，执行 git checkout --detach d7458b451e398327200d1104c6d183841c8b10ad，确认 git rev-parse HEAD 与该值完全一致，否则停止。读取该版本 README.md 和 skills/feishu-agent-orchestrator/SKILL.md，直接为我搭建可写的个人飞书工作台。先检查飞书自建应用、妙搭全栈应用与数据库资格、工作机和 Agent 接口。新建时用独立 profile 创建我的 Bot，配置权限、长连接和仅本人可见。用仓库中的安装器在我自己的妙搭应用部署手机页面和中转，先发布关闭页，回读确认仅本人后再部署实际功能。不要复用其他人的工作台，不要求域名、VPN 或手机额外安装。已有自己的工作台时只加入节点。确认我同意的设备、项目、会话、读写范围和跨机引用，对话优先用内置命令。如需自然语言，按组织提供的授权参数或第三方 API Key 接入。独立 Runner 另行征得同意。扫码、数据库变更及发布审批由我确认，完成后续办。密钥只在本地安全输入。用隔离 Chat 实测手机登录、阅读、追加、通知、附件、只读引用、并行和收齐后汇总、断线与撤销。没有足够真机时先跑隔离测试，列出未测项。交付入口、回执和停用办法。
```

## 使用

- 私聊自己的机器人发送 **工作台**，点卡片，使用本人飞书身份进入妙搭。安装完成后无需到工作机取配对码。
- **会话** 支持按项目、设备、状态筛选，向上连续读历史，按轮定位，展开进度，选中文字批注，粘贴图片，查看产物，截一张长图。能否新建、编辑队列、答复和停止取决于目标 Agent 的接口和授权。
- **联动** 选择来源、并行目标和汇总目标。也可以将下例作为一条私聊消息发送，用工作台中的实际代号和会话 ID 替换示例。确认范围后启动。

```text
联动
ref design/spec
mac/frontend 根据参考结论列出界面改动与风险
linux/backend 根据参考结论核对接口兼容性
=> review/release 对照两份结果，给出发布建议
```

`ref` 读取最近完成的一条答复，来源 Chat 不收消息。两路都返回可核对的本轮最终结果，才投递最后一行。省略汇总行即可只并行。可选模型能把自然语言转换成待核对计划。任务和引用可能进入对方的模型上下文，确认前检查接收方。过程有逐目标回执，取消阻止后续派发，已领取的任务要在原会话单独停止。

## 工作原理

| 组件 | 职责 |
|---|---|
| 飞书 Bot | 接收本人消息，发送入口、可更新的任务卡片和通知 |
| 妙搭全栈应用 | 托管手机界面，核验登录身份，用 PostgreSQL 暂存请求与回执 |
| 协调机 | 主动向妙搭领请求，管理设备、权限、编排、去重及 Bot 长连接，可兼任工作机 |
| 其他工作机 | 各自持有限定用途的凭据，主动连妙搭，按本机授权访问原 Chat |

每人独立部署。手机和不同工作机只需能访问对应的飞书及妙搭服务。文中的无域名指无需自己准备域名，平台会分配 HTTPS 地址。协调机需要常在线，休眠时即使页面可打开，也无法读写工作机。对话、附件分片及结果会经过你的妙搭租户。请先确认组织允许，并检查平台配额和日志保留规则。

## 哪些能力已验证

这是供个人隔离试装的 Alpha 版。**目前通过的是本地复现和模拟平台验收。** 首个新租户仍需完成实际发布，在手机飞书内验证登录、追加、执行和收到通知。以下把代码覆盖、隔离实测和外部依赖分开。

| 功能 | 本地已检查 | 仍需在你的环境确认 |
|---|---|---|
| 创建 Bot、发布妙搭工作台 | 用模拟 CLI 和 Git 演练创建、重入、关闭页、限制为本人、数据库迁移、二次发布和激活 | 真实账号资格、管理员审批、Git 推送、模板兼容性、可见范围和 WebView 登录 |
| 个人中转、多机接入 | 执行实际 TypeScript 查询与 PostgreSQL 策略，验证非本人拒绝、离线、单次领取、回执消费、三节点登记。另测设备撤销 | 平台鉴权、OpenAPI 路由、生产角色、异地网络、限流和费用 |
| 手机读 Chat | Chromium 390 px 和 WebKit 360 px 浏览 1,530 条合成会话，首屏挂载 12 行。滚动、历史、折叠区、Markdown、图表和单张长图通过 | 真机输入法、超长截图、批注、图文视频混排和大文件加载 |
| 跨机联动 | 合成适配器中只读引用不收消息，两个目标各收一次，收齐两份结果后汇总。另测超时、取消、断线去重和不明结果 | 真实不同 Agent 的精确轮次、模型输出、目标电脑的权限和在线情况 |
| 原 Chat 操作 | 已实现新建、追加、队列编辑、干预、停止和同轮答复，部分有协议或模拟索引单测 | 原客户端是否允许写入、实时连接及 Hook。入队后须见到新轮，不能仅据 queued 判断已执行 |
| Bot 问答与通知 | 模拟本人事件、卡片更新和非本人拒绝，验证受限群聊与写入确认。已实现订阅完成、失败及需输入提醒 | 手机系统通知、群内真实 @、菜单回传、卡片更新送达 |
| 网关与独立 Runner | 通用密钥、设备授权接口、模型校验、同机显式绑定、失效拒绝及模拟执行进程测试 | 各网关真实登录、额度、模型协议、工具能力和操作系统沙箱 |

详见[逐项对照表](docs/parity.md)和[复现命令及真机验收清单](skills/feishu-agent-orchestrator/references/acceptance.md)。用户在旧环境中使用过的功能，仍需在这里重新验收。

## 实现同一目标有哪些选择

| 需要的功能 | 推荐路径 | 另一条路径或限制 |
|---|---|---|
| 手机工作台 | 本人飞书 Bot、妙搭全栈网页和数据库，协调机主动连接 | 已有自己的 HTTPS 服务可显式选 `--origin` 并自行负责 TLS 与可达性。仅本地试验用 `--local`。[Lite](skills/feishu-agent-orchestrator/references/lite.md) 只读 |
| 查进度、追加、并行汇总 | 内置命令和结构化联动，无需给 Bot 配模型 | 自然语言问答需要 [Bot 网关](skills/feishu-agent-orchestrator/references/chat-gateway.md)。目标 Agent 仍使用自己的账号及额度 |
| 公司有统一模型门户 | 若支持本项目的回环 PKCE、身份、模型目录和临时取钥约定，按公司批准的参数运行 `gateway_device.py login`，由本人登录 | 其他 OAuth、SSO 或代理协议需要适配。开源包不带任何公司的地址或专属账号 |
| 第三方模型服务 | 用 `bot_gateway.py configure` 指定 HTTPS 基址、Chat Completions 模型和本人 API Key | 不支持 `/models` 时用 `--models` 列出模型。密钥在本机隐藏输入，续期和轮换由本人管理 |
| 自然语言生成联动计划 | 另行同意 `--model-routing` 后，最多将 200 个候选的设备代号、会话 ID、Agent、项目和标题发给模型 | 不同意时使用手写计划。计划都需本人核对。引用和汇总会将所选答复发给目标 Agent |
| 独立执行任务 | 单独启用 [Runner](skills/feishu-agent-orchestrator/references/runner.md)，使用支持 Responses 的网关、CLI 和授权项目 | 可单独填 Key，也可显式关联同机已登录的兼容门户。Bot 登录不会自行启用 Runner |
| 接其他 Agent | Codex 用现有桌面会话。WorkBuddy、Antigravity 使用各自 CLI 管理的会话 | 可按 [stdio 协议](skills/feishu-agent-orchestrator/references/contract.md) 自写适配器。Cursor 只读。没有现成的任意 Agent 桌面接管能力 |

## 依赖清单

- **平台**　个人自建应用创建权限、Bot 消息收发和长连接事件、仅本人发布权限、妙搭全栈应用、开发与线上数据库、Git 仓库及按路由限定的 OpenAPI 密钥。纯个人账号和免费团队能否开齐尚未验证。首次发布前须同意关闭页的初始可见范围可能未知。
- **协调机**　常在线的 macOS 或 Linux、Python 3.9+（含 SQLite）、Node 22+、npm、Git、飞书 CLI（参考版本 1.0.100，含 apps、auth、event、im）、可交互登录的浏览器。常驻使用 launchd 或 systemd 用户服务。需要出站访问飞书、妙搭及所选模型服务，构建时还需要依赖仓库。无需手机 VPN。
- **网页与中转**　随包锁定 marked、DOMPurify、Mermaid、html2canvas。发布时从自己的妙搭模板取得 React、NestJS、平台 SDK、Drizzle 和 PostgreSQL 环境。不能用随包的测试数据库直接替代线上角色。模板结构或 CLI 返回字段不匹配时安装器会中止。
- **工作节点**　Python、与适配器相匹配的已登录客户端或 CLI、获准项目。Codex 桌面需要兼容的本地状态和历史库、队列及 app-server 接口。运行中控制另需 `websockets>=14,<17` 和可用的本机控制 socket。同轮审批需亲自审查和信任 Hook。附加节点无需复制协调机凭据或安装飞书客户端。
- **本地验收**　建议 Node 24，依照[验收指南](skills/feishu-agent-orchestrator/references/acceptance.md)安装两份锁文件依赖，准备 Chrome 或 Chromium、Playwright WebKit 和本机回环端口。PGlite 用于本地测试。无需真实账号或模型即可跑隔离验收。
- **许可**　[MIT](LICENSE) 覆盖随包项目源码，依赖和平台模板保留各自条款。

## 已知缺陷和数据边界

- 协调机是单点。休眠、注销、平台授权过期、网络中断会影响服务。尚未验证跨夜、七天无人值守、自动续权、故障切换或 Windows 完整部署。
- 只读引用取执行时最近一条完成答复，无法锁定预览时的轮次。最多 4 个引用、12 个执行目标、一级汇总。已领取任务可能在取消后继续。结果不明时先查原 Chat，禁止自动重投。
- 原客户端独占时可能只能排队。没有原子化的队列转即时干预，不能代替操作系统授权弹窗。群聊限白名单内本人 @ 问答，不开放工作机控制。
- 当前实现单次追加最多 6 个附件，每个 64 MiB。产物单文件上限 256 MiB，按 384 KiB 分片。2 MiB 以内图片自动加载，其余按需查看。大文件在浏览器内拼接，视频非流式播放。平台、网络或手机内存可能进一步降低上限。
- 手机和节点的内容经过个人妙搭应用。中转请求逻辑有效期 25 秒，物理清理由后续轮询触发。消息、工作机记录、平台备份和日志各有保留策略。API Key 或设备会话存于权限受限的本地文件，未集成系统钥匙串。请使用受信账号和加密磁盘。
- 尚无通用的企业余额查询、提额、异机凭据接力或任意生成式界面。接入前核对数据出境、商业使用、组织保密要求及费用。

[妙搭部署](skills/feishu-agent-orchestrator/references/cloud.md) · [安装与续办](skills/feishu-agent-orchestrator/references/install.md) · [能力对照和限制](docs/parity.md) · [验收与复现](skills/feishu-agent-orchestrator/references/acceptance.md) · [适配器协议](skills/feishu-agent-orchestrator/references/contract.md) · [Bot 网关](skills/feishu-agent-orchestrator/references/chat-gateway.md) · [独立 Runner](skills/feishu-agent-orchestrator/references/runner.md)
