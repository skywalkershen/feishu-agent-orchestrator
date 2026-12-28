# 工作机独立 Runner

Runner 为可选的独立任务进程，不接管桌面 Chat。安装节点时单独批准 `--runner workspace-write` 或 `--runner read-only`，限定到本人控制的项目，禁止主目录和他人可写目录。禁止通过聊天修改执行文件、根路径或申请永久授权。默认安装不启用全盘权限。

使用已安装 Codex CLI 的 macOS 或 Linux 工作机。在 scripts 目录配置独立的 Responses HTTPS 网关。密钥由本人在本机私有终端输入，不能写进命令、Bot 或仓库。支持多次指定 --model，工作台「Runner」可选网关、模型、effort 和项目。

```sh
python3 -B runner_profiles.py "$HOME/.orchestra/$ALIAS" --gateway primary --url "$RESPONSES_BASE_URL" --model "$MODEL" --effort medium
python3 -B runner_profiles.py "$HOME/.orchestra/$ALIAS"
```

每配置一个执行槽，最多 8 个未结束任务，排队上限 30 分钟，默认执行超时 900 秒。配置版本变更需重新确认。用无敏感信息的临时 Git 项目测试一次只读任务，再测试停止、重复请求、过期和设置变化。检查原 Chat 未收到新消息。出现 unknown 时先核对本机进程和回执，不能按失败重跑。独立任务使用对应网关的额度和数据策略。未验证的模型、沙箱或网关不能标为可用。

## 关联同机设备授权

前提是本人已按[设备登录](chat-gateway.md)注册 org，当前节点已授权 Runner，且确知所选模型支持 Responses。只在协调机兼任该节点且使用同一系统账号时执行。每个 --model 都应获准，默认先用只读测试项目。

```sh
python3 -B gateway_device.py link-runner org --alias "$ALIAS" --model "$MODEL" --effort low
python3 -B runner_profiles.py "$HOME/.orchestra/$ALIAS"
```

工作台中选择相应网关及模型，运行一次无敏感信息的测试。登记只写入同机绑定引用和许可模型，执行前重新核对身份并临时取钥。关闭 Bot 问答不撤销该授权。门户重登、解绑或身份变化后禁止沿用旧绑定。需要停用时先停止任务和该节点服务，再撤销授权。其他机器使用自己的密钥，不能同步这个目录。
