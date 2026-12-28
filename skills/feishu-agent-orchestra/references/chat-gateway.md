# Bot 对话与联动

不配模型时可用「工作台」「最近」「设备」「搜索 标题」「看第 1 个的进度」「给「会话名」追加：任务」和结构化联动。多个同名目标先选择。写入要在三分钟内核对设备、Agent、项目、会话和原文后回复一次性确认，或发「取消」。选择上下文 15 分钟，重启清空。不通过普通聊天解释器操作审批或 Shell。

在主机 scripts 目录由本人使用私有终端执行，URL 为自己的 HTTPS Chat Completions 网关，密钥通过隐藏提示输入。配置即启用，选择「设备 → 对话网关」修改公开的模型选择或关闭。模型目录不可查询时补 `--models`。

```sh
python3 -B bot_gateway.py configure personal --url "$CHAT_BASE_URL" --model "$MODEL" --models "$MODEL"
python3 -B bot_gateway.py show
python3 -B bot_gateway.py off
```

「管理 …」把不能本地解析的指令交给模型提取意图。普通提问只发本条问题。私聊「联动」后面可按行写 `ref alias/chat`、`alias/chat 任务`、`=> alias/chat 汇总任务`。首段最多 4 个只读引用，执行目标合计最多 12 个，汇总最多 1 个，目标不能重复。每行任务不超过 3000 字，拼接资料后 5800 字，过长中止。引用的是执行时的最近完成答复，确认时不会固定具体轮次。对时点敏感的资料须先单独核对。未确定引用内容可分享时不要批准。

若本人明确允许网关接收最多 200 条候选的代号、Chat ID、Agent、项目和标题，在 init 增加 `--model-routing`，重启主机。非结构化的「联动 …」可生成候选方案，模型看不到历史正文，必须人工预览确认。Bot 问答和联动选路分开，转发给目标 Agent 的资料仍可能被目标模型处理。网关故障时结构化方案仍可使用。

私有聊天内容和卡片预览可能被飞书保留，锁屏也可能显示。群聊默认关闭。开启后只有授权本人在指定群内真正 @ 本应用才响应，私密前缀只改变回答目的地。群问答不会读取会话、分享登录链接或调用 Runner。

## 组织提供兼容设备登录时

此选项用于已获批准且满足下述接口约定的门户。需要协调机上的浏览器、交互终端、专用飞书 profile 和已登录的本人账号。向组织管理员确认 HTTPS 门户、推理服务基址及四个相对路径。两端都要可信，推理服务会收到推理密钥。不要执行来历不明的配置命令。不要将登录链接、回调、令牌或密钥发给安装 Agent。以下命令从 scripts 目录执行。

```sh
python3 -B gateway_device.py login org --portal "$PORTAL" --url "$CHAT_BASE_URL" \
  --login-path "$LOGIN_PATH" --token-path "$TOKEN_PATH" \
  --identity-path "$IDENTITY_PATH" --directory-path "$DIRECTORY_PATH" --prefer "$MODEL"
python3 -B bot_gateway.py show
```

- 门户为不含路径的 HTTPS 源。登录 GET 接受 port、state、code_challenge，浏览器跳回同机 127.0.0.1 的随机端口并携带 code 和 state。交换端点 POST JSON 接受 code、code_verifier。仅适配该约定。普通 OAuth、设备码或扫码协议可能需要独立适配。
- 交换返回 access_token、session_token 或 token。身份和目录接口用该会话作为 Bearer，允许 data 包装。身份需有稳定 ID 和可核对的本人企业邮箱。飞书不返回邮箱时本人须在终端独立核对输入。目录返回 models 和 api_key、key 或 token。掩码密钥无法使用。
- 首次绑定检查本人身份。重登要求同名配置的账号和端点一致。模型按可用目录与 --prefer 顺序选取，续登优先保留原模型。目录过滤只是候选筛选，上线前须实际测试。会话保存在协调机本人目录，每次推理重新核对身份和所选模型，再临时获取推理密钥。有效期取门户声明和本地 30 天上限的较短者，服务端可能提前失效。
- 使用相同命令重新登录和同步模型。重新登录会使原 Runner 关联失效，需要重新确认。关闭 Bot 问答用 `python3 -B bot_gateway.py off`，不会关闭独立 Runner。解除设备绑定用 `python3 -B gateway_device.py forget org`，再前往门户撤销。已开始的任务可能继续。
- 若门户没有上述接口，请走第三方密钥路径，或由管理员开发另一种本机凭据提供器。切勿把企业凭据、接口配置或用户目录提交到公开仓库。
