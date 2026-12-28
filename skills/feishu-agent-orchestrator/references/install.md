# 从零安装及断点续办

以下命令在当前 Skill 的 `scripts` 下执行，使用稳定路径和本人系统账号。每人单独一套。Agent 按步骤代办可自动完成的部分，手机确认和管理员审批保留给本人。不得将访问令牌、配置或授权链接写入仓库。主机受信任，可接触任务正文、文件分片和回执。请使用加密磁盘，禁用反代请求体日志。

## 1 · 盘点与预备

- macOS 或 Linux，Python 3.9+、SQLite、Node.js 22+ 和 npm。检查 `python3 -B setup_worker.py scan`、`python3 -B -m unittest discover`。Codex Desktop 需要与本机版本匹配的状态、队列、历史索引和支持 `queue --thread --message` 的 CLI。只在本人批准的项目中确认一个未归档的已有 Chat UUID 作为身份锚点，优先用隔离测试 Chat。锚点本身不限制其他 Chat，限定时必须同时传 `--chat`。
- 主机使用[飞书 CLI](https://github.com/larksuite/cli)，核对命名 profile、config init、event schema、auth 和 im 能力。缺少时按官方文档安装并再次检查。核对 `lark-cli profile list`，不要打印其他配置的内容。远程工作机不安装飞书，不复制主机身份。
- 默认使用妙搭的全栈应用、数据库和平台 HTTPS 地址。确认账号具备应用创建、发布、数据库及 OpenAPI 资格。协调机负责常驻，手机和工作机无需互通。授权登录只在本人设备完成，不要在聊天里索取应用密钥。
- 无密码的自动化只能在本人已经明确同意的范围内进行。使用 `python3 -m venv .venv` 后激活。需要运行中控制时装 `python3 -m pip install 'websockets>=14,<17'`。妙搭侧在独立脚手架安装 Web 依赖。随包 web 目录的 npm 锁文件用于本地验证。

## 2 · 建应用、开通 Bot、部署与验明身份

主机先启动以下命令。`mill-private` 为本人的专用命名配置。已确认属于自己的现有专用配置改用 `--adopt` 代替 `--create-app`。已有完整工作台只执行第 3 步。

```sh
python3 -B orchestra.py init --profile mill-private --create-app --authorize
```

1. 安装器用 `lark-cli config init --new --name mill-private --brand feishu` 启动官方创建向导。等待交互时保持进程存活，将官方验证地址原样交给本人并在仓库外私有临时目录用 `lark-cli auth qrcode "$URL" --output verify.png` 生成二维码。仅让本人在官方页面指定组织和确认。用户授权默认请求 `contact:user.base:readonly`，按本租户实际需要核对最小权限。禁止改动其他 profile。中断后先核对后台和同名配置，创建结果不明时保留 creation.json，不得循环重建。
2. 使用已授权浏览器进入[飞书开发者后台](https://open.feishu.cn/app)，按专用 profile 的 App ID 精确匹配，先核查向导已完成的项目。缺少时由安装 Agent 操作「添加应用能力 → 机器人」，设置本人选择的名称。检查「权限管理」机器人单聊读取 `im:message.p2p_msg:readonly` 和以应用身份发消息 `im:message:send_as_bot`。检查「事件与回调 → 长连接 → 接收消息 im.message.receive_v1」。如果后台要求先建立连接，临时运行 `lark-cli --profile mill-private event consume im.message.receive_v1 --as bot`，保存后停止这一个临时监听，再启动主机。已启动主机则使用它的长连接。不得接管其他应用消费者。
3. 核对可用范围仅本人、权限差异、应用名称及目标组织。按本人授权创建版本，提交发布并在后台回读发布状态、实际范围和事件。无法限制可见范围时不要导入真实数据。组织限制、个人账号不具备创建资格或待管理员批准时记录具体阻塞，继续本地验收。向导已发布且配置齐全时不要重复发布。可选菜单使用后台配置文字指令「工作台、最近、执行中、设备」，按客户端实际回传消息验收。`--slash` 可选注册 /mo，无覆盖同名命令的权限，不能假设任意租户会将菜单或斜杠事件作为文本投递。
4. 重跑相同 init 续办。安装器核对 App ID、本人 open ID 和 Bot ID，检查事件命令，建立私有 SQLite。此阶段显示 Cloud pending 属正常。继续[妙搭部署](cloud.md)，发布后使用飞书卡片直接登录。若需要 apps 权限，仅在上述命名 profile 缺少权限时授权。
5. 私聊发送「工作台」并点开。运行 `python3 -B orchestra.py doctor` 核对仅本人范围、长连接收卡、近 40 秒轮询和近 15 分钟本人页面读请求。初发和更新[飞书卡片](https://open.feishu.cn/document/server-docs/im-v1/message-card/patch)均使用 update_multi。只有本人手机真的看到工作台才进行下一步。

`init --local` 只提供本机回环验证。已有专用 HTTPS 反代的兼容模式需要显式指定 --origin，使用私聊二次确认，不是默认试用路径。不要把本地测试状态直接升级为生产工作台。

## 3 · 注册节点和服务

将示例变量替换为本人核准的真实本机值。在主机兼任工作机时运行下列命令。若仅授权单个 Chat，添加 `--chat "$CHAT_UUID"`。未授权媒体、队列或新建应分别添加 `--no-media --no-queue --no-create`。未授权跨会话资料则去掉 `--reference`。多个 `--root` 均需批准，明确用 `--write-root` 取子集，否则 operate 范围内所有指定项目可写。桌面 Agent 自身的工具权限仍由原客户端管理。

```sh
python3 -B orchestra.py add --alias mac --agent codex --root "$PROJECT" --anchor "$CHAT_UUID" --access operate --reference --service
python3 -B orchestra.py status
```

- 本人另行选择 `--controls` 启用同轮干预、停止和空闲原队列启动。需有可用的本机控制 socket。`--hooks` 追加逐次审批和回答回调，先备份后在官方 /hooks 界面由本人逐项审查信任。无接口、桌面独占或超时返回原客户端。多 profile 不要重叠授权同一会话。`--runner workspace-write` 或 `--runner read-only` 独立授权，限定 Chat 时禁止 Runner 和新建。预先核实权限，已注册节点不同参数不会静默扩权。
- 在另一台工作机用同一版本的 Skill。在协调机运行 `python3 -B cloud_setup.py node-key --alias linux`，通过本人的密码管理器将专用节点密钥安全送到目标终端。本人在工作台「设备 → 添加工作机」生成 10 分钟一次性邀请，直接在目标终端隐藏输入。操作命令相同，换唯一代号并加 `--remote "$APP_URL"`。APP_URL 使用本次正式发布回读的完整根地址（包含 /app/app_…），先输入专用节点密钥，再输入邀请码。在手机检查设备、Agent、能力，比较本机显示的 16 位指纹才批准。目标只保存自己的密钥。批准前 pending 是预期状态。本人执行 `python3 -B orchestra.py doctor --alias linux` 检查连接，在手机核对目录。
- 其他 Agent 每个代号一个项目。`--agent workbuddy` 或 `--agent antigravity` 去掉 anchor，复用各自 CLI 的会话。`--agent stdio --exe "$TRUSTED_ADAPTER"` 只接受本地审核过的程序。明确只读时用 `--access inspect`。同机不同 Agent 以不同节点展示。
- 群聊仅在本人授权后将 `--group "$GROUP_ID"` 加到主机 init，可重复指定。仅申请群内 @ 机器人消息权限、发布并把 Bot 加入目标群。本人真实 @ 后默认群内答复，加「私密 」前缀只私聊回复。原问题仍在群里。群聊只做问答，私有管理走私聊。`--clear-groups` 清除授权。配置变更后单独重启 host 服务。不要在真实群里做未授权测试。

## 4 · 运行、升级与撤销

`~/.orchestra/host` 保存主机状态，`~/.orchestra/代号` 保存节点配置和凭据。目录 0700，配置 0600。服务名称 local.feishu.orchestra.代号，host 也是代号。未加 service 时分别前台运行 `python3 -B orchestra.py run --alias host` 和节点。正式服务为 launchd 登录项或 systemd 用户单元。注销、休眠、授权过期都可能导致离线。Linux 若需退出后常驻，另行授权用户 lingering。变更后用系统服务管理器只重启目标单元，勿重复启动消费者。

升级前停止目标单元，备份私有状态，保持程序路径和身份，重新跑测试再启动。`python3 -B orchestra.py disable --alias mac` 只移除匹配的本机服务。工作台撤销节点或主机执行 `python3 -B orchestra.py revoke --alias mac`，工作台拒绝该设备，已执行的任务可能继续。另在妙搭停用该节点对应的 OpenAPI key，避免其继续请求平台。变更授权优先撤销旧节点、使用新代号重新批准。卸载时另外审查三项 Hook、飞书专用应用、私网端口和私有目录，勿整体覆盖已有 Hooks 或删除原项目和会话。
