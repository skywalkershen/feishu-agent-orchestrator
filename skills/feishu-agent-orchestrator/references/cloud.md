# 用飞书和妙搭部署独立工作台

本页供安装 Agent 执行。随包提供网页、中转、数据库策略和分阶段安装器。需要飞书账号具备相应资格，能用专用 profile 操作全栈应用、数据库、可见范围、发布以及按接口限定的 OpenAPI 密钥。已做本地隔离演练。新租户真机发布仍需验证。

## 运行条件

先完成[安装与续办](install.md)第 1、2 步的 Bot 绑定。以下命令在 Skill 的 `scripts` 目录运行。用本机 `lark-cli apps --help` 核对命令、版本及权限，读取本机 lark-apps 指引。按正式发布所需的最小范围申请授权。不要启动真实安装来试探账号资格。已有个人工作台只需遵循下方「其他机器」。
 
手机使用飞书登录和平台分配的 HTTPS 网页。协调机运行 Bot 长连接并主动向妙搭拉取操作。其他机器各自向妙搭发出请求。无需本机公网 IP、自备域名、VPN 或手机插件。协调机离线时无法操作，恢复后检查原任务状态。此版本没有第二台自动接管的协调机。

## 第一阶段 · 专用应用与关闭页

确认创建后依次执行，遇到平台审批保留当前阶段。不自动购买或向全组织发布功能。

```sh
python3 -B cloud_setup.py status
python3 -B cloud_setup.py create
python3 -B cloud_setup.py init
```

若数据库尚未启用，说明条款和用量，经本人批准后重跑 `init --enable-database`。在 `~/.orchestra/host/cloud-source` 阅读新脚手架的 AGENTS、技能、依赖、分支和构建要求。当前只支持可识别的全新模板、`sprint/default` 分支及独立 origin。不要签入 .env、用户配置、密钥、真实会话或其他项目。模板结构不符即停下核查。

```sh
python3 -B cloud_setup.py lock
```

此时只生成「尚未开放」页面，不装业务路由或读取设备。检查差异和依赖，按脚手架指令完成依赖安装、类型检查和生产构建。核对 Git 提交身份及远端确为本人的新应用。征得推送和首次发布许可，告知首次可见范围可能未知。下列 push 仅进入该应用的云端仓库。

```sh
python3 -B cloud_setup.py push
python3 -B cloud_setup.py release --reason '首次发布关闭页，随后仅向本人开放'
python3 -B cloud_setup.py scope
```

在平台确认需登录、指定范围恰好是本人、不含其他用户或群组、无法申请加入。未通过程序回读时禁止继续。若控制台不能限制为本人，保持关闭页。

## 第二阶段 · 私有数据库

检查数据库环境、空库状态、`../cloud/schema.sql` 和模板角色。开发和线上隔离。对每条变更先预检，展示目标、SQL 或迁移差异和风险。确认后执行同一条命令加 `--approve-database-change`，验明结果后再进入下一行。若已存在独立开发环境，跳过 db-split，并在 db-init 的预检和执行命令均加 `--existing-dev`。

```sh
python3 -B cloud_setup.py db-split
python3 -B cloud_setup.py db-init
python3 -B cloud_setup.py db-promote
```

检查线上表结构、策略、索引及角色。只允许应用的受信服务处理工作机请求。登录用户的行级权限仅开放本人手机通道和心跳。请求逻辑有效期 25 秒，读取回执后删除，过期行在协调机后续轮询时清理。协调机长期下线会延后物理清理。该期限不覆盖平台日志、备份、飞书消息或本地历史。中转会处理可读数据，使用前确认组织数据政策。

## 第三阶段 · 工作台、密钥和验收

执行 `python3 -B cloud_setup.py render`，再到脚手架审核文件差异、依赖和锁文件，按模板安装依赖并全量类型检查、生产构建。确认没有意外路径、遥测、其他 OpenAPI、对外数据或权限变化。经本人同意后执行下列步骤，每个外部动作完成后检查结果。

```sh
python3 -B cloud_setup.py push
python3 -B cloud_setup.py release --reason '仅向本人发布会话工作台与受限中转接口'
python3 -B cloud_setup.py activate
python3 -B orchestra.py service --alias host
```

activate 创建仅能访问 `POST /openapi/orchestra-host` 的协调机密钥，带独立校验值做探测。工作台地址由正式发布结果回读。服务安装需本人同意，前台验证可改用 `python3 -B orchestra.py run --alias host`。在本人私聊发送「工作台」，手机点开，再执行 `python3 -B orchestra.py doctor`。检查他人无权访问、未登录被拦截、协调机断开时状态清晰。依照[验收](acceptance.md)用隔离项目跑写入测试。不得把 CLI 返回成功当作真机通过。

## 其他机器

在协调机执行 `python3 -B cloud_setup.py node-key --alias linux`。每台机器使用独立的 `POST /openapi/orchestra-node` 专用密钥。通过个人密码管理器转交，不要贴入聊天。手机创建一次性邀请，在目标机用 `orchestra.py add` 指定 `--remote`、批准的项目和 Agent，按[注册步骤](install.md)核对指纹。设备代号与授权由协调机的登记记录控制，路径密钥本身不能代替设备批准。撤销设备还应在平台单独停用其密钥。

## 中断、恢复与停用

- `status` 展示阶段标记。`~/.orchestra/host` 中的状态、源目录和凭据必须私有。用户名、分支、身份或远端变化时停止，禁止删除标记后自动重建。
- 网络中断后先对照平台实际结果。已保存本地提交的推送使用 `resume-push`。已获取发布编号时重复 `release` 只查询该次发布。创建、迁移、密钥签发结果不明时先人工核对，没有自动重试。标记不一致时需要维护者核实并修复，不承诺任意故障都可自动续办。
- 收回授权时先停用平台密钥，停止协调机和各节点服务，检查残留 Hook，按本人决定停用 Bot 与工作台。删除数据库和本地状态前另行确认。保留原 Chat 和项目。
