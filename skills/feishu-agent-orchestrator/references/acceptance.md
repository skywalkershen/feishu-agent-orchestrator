# 验收与复现

在检出的仓库根目录执行。Python 测试使用临时数据。妙搭模拟中转测试请使用 Node 24。浏览器测试需要本地允许监听回环、Chrome（macOS）或 Chromium（Linux）和 Playwright WebKit。按需先用锁定版本的 Playwright 安装对应浏览器。

```sh
S=skills/feishu-agent-orchestrator
(cd "$S/scripts" && python3 -B -m unittest discover)
npm ci --prefix "$S/web" --ignore-scripts --no-audit --no-fund
npm ci --prefix tools/relay-test --ignore-scripts --no-audit --no-fund
node --check "$S/web/ui.js"
python3 -B tools/device_callback.py
python3 -B tools/accept.py --browser
python3 -B tools/relay-test/accept.py --browser
python3 -B tools/release.py
```

device_callback.py 只访问随机回环端口，校验错误 state 被拒、正确回调只交换一次、PKCE 校验值匹配。授权服务和账号均为模拟。去掉 --browser 可只测安装与中转。脚本创建临时 HOME、随机回环端口和独立工作进程。先用模拟飞书 CLI 验证重复创建防护、本人卡片和二次确认、设备审批和撤销，再重复安装相同配置，验证三个 510 条会话的适配器、两个手机宽度下的渲染和滚动、图表、长图、并行与汇总及旧密钥拒绝。随后以模拟 Desktop 索引、模拟 CLI 验证三种适配器的引用、不同收件人、收齐再投递和相同请求去重。测试不使用真实账号或模型。release 只输出白名单源码和校验值，禁止将开发目录整体发布。用同一 Python 和 zlib 版本重建并比较 SHA-256。

## 妙搭中转隔离演练

tools/relay-test 使用 PGlite 执行 PostgreSQL 建表、策略和实际 TypeScript 邮箱逻辑，模拟租户身份和平台网络边界。覆盖越权、离线、重复领取、凭据分离、三节点收发、前端同源请求、两个手机尺寸和收齐再投递。用 ORCHESTRA_DIST 指定已构建的 Vite 产物目录可另测正式前端资源，默认不需要平台脚手架。CLI、发布、Git 和平台鉴权使用替身，未验证真实授权、服务限额或手机飞书 WebView。测试不创建云端资产。

## 真实安装必须另行记录

1. 使用独立租户配置，核对应用范围、已发布版本、真实本人消息和手机网页确认。其他发信人、转发链接和过期申请用本地合成事件测试。勿在真实群里冒名测试。
2. 仅在获准的项目和测试 Chat 验证。核对同名项目、归档、跨账号和未授权目录不可写。对照原会话的时间、进度、最终回答、折叠和轮次。跨屏滚动不丢位置。验证图、视频、MD、HTML、粘贴、附件与源文件变化后拒绝旧句柄。
3. 追加唯一标记并观察原客户端产生对应的新轮和最终回答。只有 queued 不通过。按能力验证新建、队列增删改、同轮答复、拒绝、超时、停止与独立 Runner。检查订阅有完成、失败或需输入通知，没有进度轰炸。
4. 至少两台机器、两个不同适配器、三个写目标和一个参考。先预览后确认，核对参考 Chat 未被写入。第二目标掉线时第三个不得开始。恢复后每个目标只执行一次。验证取消、失败、撤销、已领取后断电的 unknown，不自动重做。比较原文、任务 ID 和轮次。
5. 记录主机和手机系统、Agent 版本、网关、能力清单、延迟、网络、睡眠和重启结果。将真机、模拟、不可用、未测和人工审批分开。值守可靠性需另做跨夜及登录过期演练。不得把本地浏览器通过视作员工账号或多人部署验收。
