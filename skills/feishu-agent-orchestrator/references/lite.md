# Lite · 从空目录到第一条状态

以下命令都在 Skill 的 scripts 目录执行。使用 Python 3.9+ 和 UTF-8，示例以 macOS / Linux 为主。桌面浏览器只打开生成的单文件页面。它不依赖远程脚本或托管服务。

## 接入前检查

在 scripts 目录运行 `python3 -B -m unittest discover`。检查用户授权的 Agent、项目和本机可用接口。以下本机读取器仅覆盖部分 Agent。接入其他工具请看[工作机安装说明](install.md)和[适配器协议](contract.md)。已有工作台优先沿用已有登记流程。

## 接入本机

取得本人授权后，运行 `python3 -I -B mill.py init --project "$PROJECT" --alias Studio`。PROJECT 是本人选定的具体项目绝对路径。Codex 读取器在本机枚举 ~/.codex/sessions 的 JSONL 并检查首行，仅读取工作目录匹配的会话正文来判断状态。无合适记录时先用本人授权的测试项目创建一条非敏感会话，或改用 Cursor。不要退回读取整个主目录。若拥有多身份的共享设备，使用独立系统账号。

初次配置写入 ~/.config/mill/config.json。已有文件不会覆盖。运行 `python3 -I -B mill.py board` 获取快照。使用 Cursor 时运行 `python3 -I -B mill.py init --agent cursor --project "$PROJECT" --alias Studio`。它按项目路径匹配 Cursor 的 agent-transcripts 目录。路径映射可能有重名，先核对归属。无记录时不要扫描其他项目。配置目录仅本人可读写，POSIX 目录 0700，文件 0600。以下字段按需合并，删除未用的来源。路径和标识是示意值。

```json
{
  "sources": {
    "Studio": {"agent":"Codex","path":"~/projects/example"},
    "Notes": {"agent":"Cursor","path":"~/.cursor/projects/example/agent-transcripts"},
    "Linux": {"ssh":"mill-lab"}
  }
}
```

## 跨机

仅使用已有且受信的 SSH 别名。本人确认远端目录后，将本包 scripts 下的 mill.py、worker.py、cursor_reader.py 复制到远端 ~/.local/share/mill/，先检查文件冲突。远端自己配置 ~/.config/mill/config.json，例如 `{"export":{"agent":"Codex","path":"~/projects/example"}}`。执行 `python3 -I -B ~/.local/share/mill/mill.py export` 核实只输出状态。主机从 SSH 登录后的家目录调用该程序，固定命令，不转发 Agent，不接受聊天提供的命令或路径。首次主机指纹须独立核实，不能自动接受。若没有已有的安全连接，保持本机模式。删除来源配置只停止查询，撤销访问还需在远端撤掉相应专用授权。

## 自动引导新建个人应用

只在用户打算自建时运行。已有工作台接入设备请用 [工作机安装](install.md)，不要另建 Bot。

1. 运行 `python3 -I -B setup_feishu.py --profile mill-private` 仅检查配置。CLI 需支持命名 profile 与 JSON 格式的 profile list。如果 CLI 不支持，停在离线模式并提示升级。不要切换默认配置。
2. 使用者明确同意创建专用应用后，运行 `python3 -I -B setup_feishu.py --profile mill-private --create`。会调用 lark-cli 官方创建向导。只在本人的私有终端继续。若由 Agent 代办，遇到 CLI 返回的验证网址，原样交给本人并用 `lark-cli auth qrcode "$URL" --output verify.png` 在仓库外的私有临时目录生成二维码。等待本人操作，勿复制凭据。中断先检查应用是否已创建。命名配置已存在时不会覆盖。
3. 由本人核对专用应用与用户身份。按该 profile 的官方登录流程完成验证后，在初始化过本地目录的前提下，运行 `python3 -I -B setup_feishu.py --profile mill-private --bind-verified-owner`。绑定仅作用于本机个人配置。身份不符时拒绝覆盖，禁止自动信任首位发信人。
4. 官方向导涉及扫码、应用审批或版本发布时需要本人处理。此脚本不会授予权限、开通妙搭托管、发布版本或代发消息。继续下方私聊验收。实际完成后才标记可用。

## 手机私聊

1. 先核对个人账号是否能创建并发布自建应用、启用机器人、设置仅本人可见。申请单聊读取 im:message.p2p_msg:readonly、机器人发送 im:message:send_as_bot，按开发者后台实际要求核验。订阅 im.message.receive_v1，选择长连接。后台要求连接后保存时，先完成下一步并启动监听，再保存事件和发布版本。不同账号可能需要管理员批准。不要复用正在运行的应用。
2. 本机使用独立的 lark-cli profile。参考 `lark-cli profile --help` 和 `lark-cli config init --help` 完成专用配置。私密信息在本机录入，勿让 Agent 读取密钥。核验本人在该应用下的 open_id，不可把第一位来信人作为主人。将顶层字段 `"profile":"mill-private"` 和 `"owner":"ou_REPLACE_WITH_VERIFIED_OWNER"` 加到主机配置，替换为实值。不要提交配置。该路径依赖专用应用身份和该应用下的用户标识。
3. 本包按 lark-cli 1.0.100 的扁平事件格式编写。运行 `lark-cli event schema im.message.receive_v1 --json` 核对 sender_id、chat_type、message_type、content、create_time 和 message_id。内容应为纯文本，时间为毫秒。仅在确认允许机器人自动回复本人查询后，用 `python3 -I -B mill.py bot --enable-owner-replies` 前台启动。每个应用只保留一个消费者。服务不会主动发起消息。
4. 本人私聊发送 /mill，检查实际收到的别名和状态。只在本地构造事件验证陌生人、群聊、过期和重复消息。不要让用例向第三方发消息。去重保存在进程内，另传平台幂等键，不保证跨进程恰好一次。机器人运行期间保持主机在线。不要将账号开通、模型调用或真实手机投递标为已验证，除非实际完成。

## 停用与清理

Ctrl+C 结束前台进程。用 `lark-cli event status` 检查是否仍有专用总线，查看 stop 帮助后只操作本应用。按需撤销飞书事件订阅、机器人权限和专用凭据。移除本人确认的配置、远端导出脚本、生成的临时 HTML。不要删除原项目、会话、共用密钥或其他 CLI 配置。更新时先在新目录试跑，沿用私有配置。撤销不清理已经投递的飞书消息。
