# 个人工作台与独立发行版逐项核对

基线为现用工作台的客户端、中转、桌面桥接、通知和 Runner 代码及安装状态。现用列描述已有功能入口或目标，不代表逐项重跑过线上流程。发行版独立实现，不携带原应用、原网关或任何用户内容。

证据标记：**进程** 表示本机真实服务和 HTTP 配合临时数据，**浏览器** 表示 Chromium 与 WebKit 的手机尺寸自动化，**单测** 表示合成数据或接口替身，**代码** 表示仅核对实现，**待验** 表示需要本人或外部环境。测试文件位于 skills/feishu-agent-orchestrator/scripts，集成测试位于 tools。对应方法省略 test_ 前缀。

|现用能力 / 目标|开源实现|缺口|修复|验收证据|剩余依赖|
|---|---|---|---|---|---|
|个人自建应用与 Bot|部分|此前仅查询配置|init 启动官方创建向导，独立 profile，验证用户和 Bot，创建账本防重|进程 tenant.py 模拟向导，单测 test_setup_feishu|真实扫码和租户资格待验|
|事件、权限、菜单和发布|部分|没有通用后台发布接口|Agent 按控制台步骤检查并补齐，启动长连接，支持可选 /mo，doctor 核对本人收卡回执|CLI 1.0.100 参数、事件 schema、进程模拟卡片更新|发布、菜单、本人可见范围、管理员审批待验|
|手机工作台与中转|已实现候选版|此前要求手机可达协调机|妙搭网页、同源 API、数据库中转，协调机和节点只出站|relay-test、浏览器、脚手架构建|尚需真实租户、平台配额和飞书 WebView 试验，协调机需在线|
|妙搭全栈安装|分阶段安装器|曾需自行寻找后端|创建独立应用、关闭页、仅本人范围、开发库迁移、发布、限定密钥和激活|test_cloud 合成 CLI 与 Git，模板编译|本人授权、平台资格、构建模板及审批待验|
|中转存取与清理|已实现|跨机传输需隔离|RLS、短时信箱、领取互斥、消费删除、过期清扫|PGlite 执行 SQL、拒绝异用户、拒绝重复领取|真实平台角色、日志及备份保留待核对，掉线期间物理清扫延后|
|本人身份与防转发|已实现|静态链接可能被转发|正式入口无凭据，平台登录、本人 ID、范围回读、请求头和数据库策略，独立反代兼容模式保留私聊批准|test_cloud、relay-test、tenant.py|登录注入、转发和跨租户负向测试仍需真机|
|多机登记、改名、撤销|已实现|共享主机身份的风险|按节点分配受限接口密钥，单独设备凭据、一次邀请、指纹批准、固定代号和展示名|本地三节点入网、单测 invite_is_one_use、enroll_revoke|需在平台同步停用对应密钥，异地实测待做|
|自动常驻、续办|部分|登录后需手动启动|launchd 与 systemd 用户服务，重复安装复用，工作机退避重连|单测 managers_without_installing，进程重复安装|无跨夜、休眠唤醒、云端容灾及长期自动续权结论|
|设备、项目、会话隔离|已实现|只读或过宽|显式 operate、按 root 和 write-root、chat 与能力过滤，校验桌面账号|单测 isolation、archives、write、scope|客户端原有工具权限仍需用户配置|
|已有 Chat / 新建|部分|历史可读但不能继续|Codex 本人索引、原队列、新建项目版本核验及首条消息|单测 test_desktop_create、write，进程 mixed.py|桌面版本、队列支持、原客户端唤起待验|
|最近、项目、搜索、状态|已实现|翻卡与误标完成|全局筛选和虚拟列表，区分排队、执行、需输入、未知、完成|浏览器 1530 条，单测 stale_states_match|单设备目录上限 5000 条且 JSON ≤ 3500000 字节|
|进度与历史、派生消息|已实现|把预览当进度、漏掉代理消息|历史向上加载、可折叠进度、角色颜色、定位轮次、委派事件、约 4 秒前台刷新|浏览器、单测 history、delegation|依赖对应索引，轮询有延迟|
|Markdown、图和链接|部分|原始文本难读|本地 marked、DOMPurify、Mermaid，已识别资源链接转预览|浏览器图表，单测 file|不执行任意 HTML 脚本，不覆盖任意图形协议|
|图文视频、产物|部分|只有代码或漏文件|只收录批准目录内答复和进度明确链接的 MD、HTML、图、视频，分片取回，按会话缓存和重试|单测 file、restart_asset_version，代码 media|不扫描整个磁盘，旧的外部媒体不保证回显，视频需解码支持|
|附件与预览|部分|无法粘贴或核对附件|图片粘贴、视频选择、缩略图、移除、分片上传、绑定会话|单测 media_scope，代码 attach|最多 6 项，各 64 MiB，桌面按路径读取，非原生多模态|
|附件生命周期|部分|反复上传占空间|无飞书云盘复制，图片 ≤ 2 MiB 自动加载，其余点开，产物 ≤ 256 MiB，分片 384 KiB|代码 desktop_files、orchestra_node、store|大文件在浏览器拼接，非流式播放。运行时媒体回执约两分钟清理，其他中转任务记录和 incoming 约一天清理，不承诺清飞书消息、原文件、备份或本地 Agent 记录|
|长截图与批注|部分|多图或需翻页|选已加载起止消息生成单张 PNG，选中文字带消息编号加入草稿|浏览器长图，代码 capture|超长画布需缩短，未载入媒体不保证截图，不是客户端原生批注|
|追加、队列与回执|部分|只有手工草稿|按原会话投递、列表、编辑、删除、单项空闲启动，保留版本令牌|单测 dedup、uncertain，进程投递|不保证独占会话立即消费，无原子队列转 steer|
|运行中干预与停止|条件支持|写到下一轮|检查本机活动轮和控制 socket，调用 steer / interrupt|代码 desktop_control|原客户端独占或不开放 socket 时不可用，不模拟键盘操作|
|选择、文字与逐次审批|条件支持|确认被排队|Hook 备份、等待同轮问题、单次答复、超时回退，明确区分已结束问题的跟进|单测 owner_callback_is_not_queue、hook_does_not_replace_existing_commands_or_trust|需信任 Hook，不接管系统弹窗或不支持的工具|
|私聊卡片、进度与通知|部分|只有链接，长任务无反馈|先回卡再更新，联动逐目标状态，订阅仅完成、失败、需输入，完成时尝试同轮短预览|单测 bot_owner_event_and_no_implicit_dispatch，代码 notify|真机推送与卡片更新待验，受平台通知设置影响|
|群内问答|部分|问答和操作混淆|群白名单、本人真实 @、私密前缀、群中禁用工作机控制|单测 group_privacy_and_owner、group_reply_has_no_ticket|需管理员允许；群内 Runner 结果选择性分享、原消息菜单未移植|
|Bot 自然语言和网关|部分|固定企业身份|内置命令、HTTPS Chat Completions、API Key 或可配置设备授权、一次性确认、可选模型规划|单测 test_gateway、test_gateway_device，回环 device_callback.py|需企业提供兼容接口，真实登录待验。无内置企业配置、额度或提额、异机凭据接力或任意生成 UI|
|跨机、跨 Agent、跨项目引用|已实现有限语义|引用被当成收件人|ref 只取最近完成答复，来源、接收方都检查 reference，草稿可删除|单测 ref_never_sends、no_extra_context_grant，进程 mixed.py|非全量索引，不固定预览时的轮次，接收方会看到引用文本|
|一条 Prompt 并行与汇总|已实现|需要手动转发|多行语法或模型草案，核对后并行，按 request、用户输入摘要和 turn 核对全部最终答复再汇总|进程 mixed.py、浏览器、单测 wrong_correlation_fails_closed|最多 4 引用和 12 目标，单层汇总。适配器必须提供精确轮次|
|异常、去重、取消、恢复|已实现有限语义|网络断开可能重做|SQLite 事务领取、重复 ID 校验、工作机持久回执、超时及 unknown 阻断下游|单测 fanout_recovery_and_join、cancel_and_timeout、lost_write_unknown_not_replayed、no_replay_after_offline_ack|不提供分布式恰好一次，已领取取消可能继续执行，过期后不重用旧请求|
|独立 Runner|条件支持|任务和桌面权限混用|项目、网关、模型及 effort 单独配置，可显式关联同机设备授权，可停止、查输出和恢复状态|单测 test_local_runner|需兼容 Responses 的网关和 CLI，单配置一槽，8 个未结束任务|
|不同 Agent|部分|不能假定所有工具都支持现有 Chat|Codex Desktop、两类 CLI、受审 stdio，Cursor 仅读取|单测 test_providers，进程 mixed.py|CLI 仅管理自身会话，未实测真实其他 Agent；未提供 Windows 全量安装|
|开源可复现|已实现候选包|旧历史和环境耦合|MIT、白名单打包、通用网关、锁文件、敏感模式和相对链接检查、固定 ZIP 元数据|tools/release.py 和解压重建|平台模板不随包，第三方许可需按实际分发内容复核|

复跑命令与真机检查见[验收说明](../skills/feishu-agent-orchestrator/references/acceptance.md)。
