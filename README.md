<div align="center">

# Weix

### 让 AI 接入你的微信回复流程

本地数据库收消息 · 视觉模型定位 · 可配置的 AI 回复

[![Build](https://github.com/zqaini002/weix/actions/workflows/build.yml/badge.svg?branch=master)](https://github.com/zqaini002/weix/actions/workflows/build.yml)
[![Stars](https://img.shields.io/github/stars/zqaini002/weix?style=flat&color=14b8a6)](https://github.com/zqaini002/weix/stargazers)
[![Usage](https://img.shields.io/badge/usage-Non--commercial-orange)](DISCLAIMER.md)

**[下载测试版](https://github.com/zqaini002/weix/releases/tag/nightly) · [全部版本](https://github.com/zqaini002/weix/releases) · [快速开始](#快速开始) · [反馈问题](https://github.com/zqaini002/weix/issues)**

</div>

> **使用声明：仅供非商业学习、技术研究和个人娱乐参考，禁止违法、侵权及未经授权的活动。第三方自动化可能违反微信规则，本项目不保证账号安全或不被封禁。使用前请阅读 [使用限制与免责声明](DISCLAIMER.md)。**

## 下载与版本

| 平台 | 自动构建下载 | 使用方式 |
| --- | --- | --- |
| Windows | [Weix-Windows.zip](https://github.com/zqaini002/weix/releases/download/nightly/Weix-Windows.zip) | 解压完整目录，以管理员权限运行 `Weix.exe`，保留 `_internal` 目录 |
| macOS · Apple Silicon | [Weix-macOS.dmg](https://github.com/zqaini002/weix/releases/download/nightly/Weix-macOS.dmg) | 适用于 M 系列芯片，首次使用见下方说明 |

`master` 构建成功后自动更新 **Releases → 最新测试版**；`v*` 标签构建成功后发布版本 Release。首次构建发布完成后下载链接生效。构建包的管理页面为 **http://127.0.0.1:8000**。

配置模板随程序提供，API key 和白名单由你在本机填写。发布包不包含开发者的密钥或聊天数据。GUI 自动化需要可操作的微信窗口，频率限制和校验机制不能保证账号不受平台限制。

### macOS 安装与首次打开

1. 当前 DMG 适用于 Apple Silicon（M 系列芯片），Intel 构建和实机仍待验证。打开 DMG 后把 `Weix.app` 拖到 `Applications`。
2. 双击打开 Weix。测试包使用本地签名，macOS 提示无法验证开发者时，先关闭提示，再到“系统设置 → 隐私与安全性”点击“仍要打开”并确认。[Apple 首次放行说明](https://support.apple.com/zh-cn/102445)
3. 应用自动启动后台并打开管理页面。初始账号为 `admin`，密码为 `admin123`。登录后填写自己的 AI API key，配置允许回复的会话，并为 Weix 授予辅助功能和屏幕录制权限。

此版本起，Mac 配置和数据库保存在 `~/Library/Application Support/Weix/`，应用升级和移动后继续使用该目录。DMG 内附有“首次使用.txt”。后台窗口可以查看启动日志。

仓库默认使用本地临时签名，所以首次打开需要“仍要打开”。如果希望下载后双击即开，请在 GitHub 仓库 Secrets 中配置 `WEIX_MACOS_SIGNING_IDENTITY`、`WEIX_APPLE_ID`、`WEIX_APPLE_APP_PASSWORD`、`WEIX_APPLE_TEAM_ID`，构建脚本会自动用 Developer ID 签名并提交 Apple 公证。

### macOS 数据库密钥（微信 4.1.10+）

微信 4.1.10 起不再在进程内存中保留 `x'<64hex key><32hex salt>'`，因此旧的内存扫描在 `task_for_pid: kr=5` 后只会得到 0 个候选密钥。这是微信进程保护的结果，不是 Weix 配置错误。

Weix 现在提供 LLDB 捕获流程：

1. 打开管理页“聊天配置 → macOS 数据库密钥”，点击“获取密钥”。
2. Weix 会复制一份微信到 `~/Library/Application Support/Weix/key-capture/WeChatDebug.app`，用临时签名启动，并在 CommonCrypto 的密钥派生/加密调用点设置断点。
3. 在随后弹出的微信副本中完成登录（同一账号），保持窗口打开；消息库和联系人库密钥都捕获后会自动停止并写入 `~/Library/Application Support/Weix/data/all_keys.json`。
4. 捕获成功后可直接使用自动回复；不再使用时请退出调试副本，重新打开 `Applications/Weix.app`。调试副本只影响本机，不会改动 `/Applications/WeChat.app`。

原理：微信仍用 SQLCipher 4；4.1.10+ 只在打开数据库时把 32 字节密钥交给 CommonCrypto。Weix 在 `CCKeyDerivationPBKDF`、`CCCryptorCreate` 处读取寄存器并在本机做页 1 HMAC 校验，再把密钥按数据库 salt 归类。整个过程不联网、不上传密钥。

### macOS 已知问题

- 普通权限和系统管理员授权下内存读取都可能返回 `task_for_pid: kr=5`；请使用上面的 LLDB 捕获流程，而不是反复重试内存扫描。[Issue #4：mac 获取不到密钥](https://github.com/zqaini002/weix/issues/4)
- 已在 Apple Silicon Mac 的干净源码环境中验证后台启动、登录和配置重启后保留。微信窗口截图、视觉发送及其他 Mac 的兼容性仍待实机验证。[Issue #2：mac 有实测过了吗](https://github.com/zqaini002/weix/issues/2)
- 2026-12-08 本机复核了 macOS 27.2.1、Apple Silicon、App Store 微信 4.1.11：LLDB 捕获成功，消息库和联系人库共 18 个数据库通过 HMAC 校验，可读取 261,364 条历史消息。未配置 AI API key 时，发送走无视觉校验的私聊脚本，本机未能回读到目标会话消息；真实自动回复请配置 API key，使用带截图/视觉校验的发送路径。

## 已验证的进展

| 项目 | 当前结果（2026-12-08） |
| --- | --- |
| Windows 微信 | 4.1.15.13：本机数据库密钥恢复、数据库监听、视觉定位和发送回读已验证 |
| 切换会话测试 | 两个私聊交替三轮，6 条消息均回读到正确会话 |
| 后端测试 | 本机测试记录：220 项通过，4 项跳过 |
| 自助点单 | 多组表格、分条补全、群别名与持久化防重；Windows 测试群发送及数据库回读通过，真实私聊端到端验收进行中 |
| macOS 密钥 | 微信 4.1.11 + 无 Xcode 工程签名环境：LLDB 捕获 18/18 个数据库密钥，HMAC 全部通过 |
| macOS 读消息 | 解密 `message_0.db` 读取 261,364 条消息；新增 WAL 合并，未 checkpoint 的新消息也能读取 |
| macOS 发送 | 已修复 AppleScript 前台切换；带视觉校验的发送仍需配置 AI API key 后实机验收 |

## 私聊自助点单

在 Web 的“聊天配置”启用“私聊点单”，私聊权限选“所有人”即可接待所有客户，无需逐个添加私人白名单。

1. 将允许转发的群加入“群白名单/转发目标”；不需要回复群消息时，群消息回复权限保持“禁用”。
2. 添加填写简称，例如“女1”对应你选定的群，避免简称或相似群名导致误发。
3. 客户发送“在吗？”等触发词后，机器人回复可配置表格。客户填写“发送群聊”和“发送内容”后，机器人只把发送内容转到目标群，支持多组目标及分条补全。
4. 目标不在白名单、群名重复或定位失败时停止转发；发送结果不确定会提示核实，不自动重发。相同消息重复读取和程序重启均有持久化防重保护。

点单模式启动仅处理新消息。Windows 发送后核对实际群聊的数据库记录；macOS 已同步发送逻辑，仍需实机验收。GUI 测试包可使用 `WeixUserTest.exe --start` 打开并启动服务。

## 核心原理

- **收消息**：直接读取微信本地 SQLite 数据库（纯文件 I/O，微信进程无感知）
- **AI 回复**：LangChain 编排大模型，支持多轮对话、工具调用、意图识别
- **发消息**：两个平台均采用 GUI 模拟操作，不注入、不 Hook，与真人操作无异
  - Windows：pyautogui 模拟鼠标点击 + 右键粘贴
  - macOS：AppleScript 模拟键盘输入
- **可视化管理**：Vue3 Web 后台，配置 AI、规则、模板，开箱即用

## 功能

### 核心功能：全 AI 自动回复
- **智能对话**：接入 DeepSeek / OpenAI / 硅基流动等大模型，像真人一样聊天
- **多轮记忆**：记住上下文，长期记忆支持 90 天回溯
- **工具调用**：天气查询、地图导航、搜索、计算等，AI 自动调用工具
- **意图识别**：点单、投诉、咨询等意图自动触发对应工作流
- **人设定制**：自定义 System Prompt，设定回复风格和角色
- **本人 Skill**：AI 分析你的历史聊天记录，自动学习你的语气、风格和习惯，替你以假乱真地回复

### 增强功能
- 关键词 / 正则规则兜底（AI 没匹配到时走规则）
- 工作流引擎（陪玩点单流程：填单 → 确认 → 转发接单群 → 分配）
- 消息模板（文本 / 卡片 / 表单 / 列表，支持变量替换）
- 转发规则（关键词 / 工作流事件触发，多目标群转发）
- 统计分析（发言排行 / 时段热力图 / TF-IDF 关键词 / AI 摘要）
- 定时任务（日报 / 周报 / 数据清理 / 健康检查）
- 防封号策略（频率控制 / 行为模拟 / 熔断保护）

## 系统架构

```
微信客户端 ──(只读)──▶ 数据库解密层 ──▶ 消息监听器 ──▶ AI Agent（核心）
                                                         │
                                               LangChain + 大模型
                                                         │
                                          ┌──────────────┼──────────────┐
                                          ▼              ▼              ▼
                                      规则引擎       工作流引擎      工具调用
                                          │              │              │
                                          └──────────────┼──────────────┘
                                                         ▼
                                                  消息发送层（GUI 模拟）
                                              ┌─────────┴─────────┐
                                              ▼                   ▼
                                    Windows (pyautogui)   macOS (AppleScript)
```

## 平台支持

| 维度 | Windows | macOS |
|------|---------|-------|
| 微信版本 | PC 微信 4.1.15.13：本机密钥恢复、数据库收消息、视觉发送与交替会话发送已验证 | Mac 微信 4.x (App Store)，视觉路径待实机验证 |
| DB 路径 | `Documents/xwechat_files/<账号>/db_storage/`，兼容旧 `WeChat Files/<账号>/Msg/` | `~/Library/Containers/com.tencent.xinWeChat/...` |
| 密钥提取 | `ReadProcessMemory` (Win32 API) | `mach_vm_read_overwrite` (Mach VM) |
| 消息发送 | pyautogui 模拟鼠标点击 + 右键粘贴 | AppleScript 模拟键盘输入 |
| 发送校验 | 前台与标题核对；发送后按会话 ID 回读数据库 | 标题核对；待实机验收 |
| 管理员权限 | 需要 | 需要 |

## 技术栈

- 后端：FastAPI + SQLAlchemy (async) + aiosqlite
- AI：LangChain 0.3+ + LangGraph
- 前端：Vue 3 + Element Plus + ECharts + Pinia
- 定时：APScheduler
- 数据库解密：pycryptodome (SQLCipher 4)

## 快速开始

### 1. 克隆项目

```bash
git clone https://github.com/zqaini002/weix.git
cd weix
```

### 2. 创建本地配置文件

```bash
# 复制配置模板
cp config/config.example.yaml config/config.yaml

# 复制环境变量模板
cp .env.example .env
```

然后编辑这两个文件，填入你的 API Key 等信息。

### macOS

```bash
# 3. 环境初始化
bash scripts/setup.sh

# 4. 授予辅助功能权限
# 系统偏好设置 → 隐私与安全性 → 辅助功能 → 添加终端

# 5. 启动（首次提取密钥需 sudo）
sudo bash scripts/start.sh
```

### Windows

```cmd
REM 3. 环境初始化
scripts\setup.bat

REM 4. 以管理员权限启动
scripts\start.bat
```

启动时会验证**当前电脑**的数据库密钥；缓存失效时重新提取并验证。`data/all_keys.json` 属于本机数据，不应从另一台电脑复制。收消息始终依赖数据库；消息库或联系人库无法打开时，自动回复保持停发。旧配置中的 `monitor.source: vision` 会自动按数据库模式处理。

发送定位需要在本机 `.env` 中设置 `DEEPSEEK_API_KEY`，例如 `DEEPSEEK_API_KEY=...`；程序会读取它，进程环境变量优先。如 Windows 自动提取数据库密钥失败，可在本机 `.env` 设置 `WEIX_WECHAT_DB_KEY`（消息库密钥）和 `WEIX_WECHAT_CONTACT_DB_KEY`（联系人库密钥），均为 64 位十六进制；密钥仍须通过本机数据库验证。不要提交 `.env`、`config/config.yaml` 或 `data/all_keys.json`。Windows 需能截取并操作微信窗口；macOS 需给运行程序的终端或应用授予“辅助功能”和“屏幕录制”权限。两平台发送前都会重新搜索联系人、让视觉模型定位联系人行，并再次识别当前聊天标题；任何一步不确定都会停发。

Web 私聊白名单为空时自动回复停发，保存后会尝试重建数据库监听。启动日志显示 `source=database`；缺少 API key、白名单为空或数据库不可用时，日志会给出停用原因。Windows 已实测数据库新消息触发 AI 生成回复，以及视觉定位和发送回读；2026-09-30 两个私聊交替三轮、六条消息全部回读到正确会话，用户反馈效果正常。macOS 已有模拟测试，仍需在 Mac 上完成界面验证。

Windows 发送器会在截图、视觉判断返回及鼠标操作前检查微信是否处于前台；激活失败或被其他窗口抢走焦点时停止操作，并记录具体原因。自动回复操作期间请避免切换窗口，以便完成搜索、标题确认和发送。

Windows 自动回复发送后会按数据库会话 ID 回读确认消息；视觉模型只接收搜索结果和聊天标题。独立实机测试脚本为 `backend/live_reply_probe_windows.py`：默认仅检查数据库联系人，`--allow-vision` 启用定位检查，另加 `--send` 才发送测试消息。`--alternate-with` 可指定第二个联系人，执行三轮交替测试；任一步失败立即停止，不自动重发。联系人可用昵称或备注指定，脚本会解析为唯一会话 ID 和本机备注，报告保存在 `data/live-reply-probe.json`。

Windows 微信 4.1.15.13 已适配 `Config.Cipher` 内存缓存：只读恢复逐库密钥，并通过本机 SQLCipher 页校验后缓存。2026-09-30 本机实测约 4.4 秒提取并验证 20 个数据库密钥，成功打开联系人库和消息库；新版本或其他电脑仍以实际验证结果为准。此 Windows 对象布局不用于 macOS；Mac 保留自己的本机提取与验证路径。

### 实机测试与 EXE

本次 Windows 产物为 `dist/Weix415Reply/Weix415Reply.exe`，使用时保留旁边的 `_internal` 目录，先关闭旧程序再启动。EXE 与本地配置均不上传 Git。Windows 后端测试结果为 166 项通过、4 项跳过；这不替代另一台电脑或 Mac 的实机验证。

以下脚本默认只核对联系人。加入 `--allow-vision` 后会把搜索结果和聊天标题截图发送至 DeepSeek；只有另加 `--send` 才发送三轮测试消息，请先取得测试对象的授权。

```powershell
.venv/Scripts/python.exe backend/live_reply_probe_windows.py `
  --receiver "测试账号A" --alternate-with "测试账号B" `
  --package-dir dist/Weix415Reply --keys data/all_keys.json
```

原始测试报告、日志、截图和数据库密钥保存在本机 `data/`，不作为公开文档提交。发现历史泄露时须清理 Git 历史并更换泄露的凭据；仅删除当前文件或添加 `.gitignore` 不会清除旧提交。

## 管理后台

访问 http://localhost:5173，默认用户名/密码在 `config/config.yaml` 中配置（从 `config/config.example.yaml` 复制后修改）。

- **仪表盘**：在线状态、消息数、活跃群聊、订单数
- **统计报告**：发言排行、时段分布、关键词、AI 摘要
- **消息日志**：历史消息查询与详情
- **聊天配置**：群聊白名单、私聊权限、回复模式
- **自动回复规则**：关键词/正则/意图规则管理
- **消息模板**：文本/卡片/表单/列表模板编辑器
- **工作流配置**：状态机定义（默认含陪玩点单流程）
- **转发规则**：触发条件 + 目标群配置
- **AI 配置**：Provider、API Key、模型、System Prompt
- **本人 Skill**：AI 分析你的聊天记录，自动生成你的语气人设、自我记忆、私聊/群聊 Prompt
- **定时任务**：日报/周报/健康检查/数据清理管理
- **系统配置**：日志级别、数据保留、异常告警、备份恢复

## 配置文件

主配置 `config/config.yaml`（从 `config/config.example.yaml` 复制），关键配置项：

| 配置项 | 说明 |
|--------|------|
| `platform` | 运行平台 (auto / windows / macos) |
| `ai` | LLM 配置 (provider, api_key, model 等) |
| `auto_reply.rules` | 自动回复规则（关键词/正则/意图） |
| `templates` | 消息模板定义 |
| `workflows` | 工作流状态机定义 |
| `anti_detect` | 防检测参数（发送间隔/频率/熔断） |
| `admin` | 管理后台用户名/密码 |

## 目录结构

```
weix/
├── backend/
│   └── app/
│       ├── core/       # 平台自适应核心（密钥提取/DB读取/消息发送/监听/防检测）
│       ├── ai/         # LangChain AI 引擎（Agent/工具/提示词/记忆/模型）
│       ├── workflow/   # 工作流引擎（规则/模板/状态机/转发）
│       ├── api/        # REST API 路由
│       ├── services/   # 业务逻辑
│       ├── models/     # ORM 模型 + Pydantic schemas
│       └── utils/      # 工具（限流器/日志）
├── frontend/           # Vue3 管理前端
├── config/             # 配置文件
├── scripts/            # 部署脚本
└── README.md
```

## 防封号策略

1. **只读收消息**：从本机数据库读取消息，并验证数据库密钥
2. **GUI 发送**：Windows / macOS 均采用界面操作；发送前核对联系人和聊天标题
3. **频率控制**：全局每分钟 ≤ 20 条，单会话冷却 30s
4. **行为模拟**：发送间隔随机化（Win 15-45s / Mac 8-20s）
5. **熔断保护**：连续失败 3 次暂停 5 分钟

## 使用限制与免责声明

本项目当前自有部分仅供非商业学习、技术研究和个人娱乐参考，不得用于违法活动。完整条款见 [DISCLAIMER.md](DISCLAIMER.md)。第三方组件仍适用其各自许可证，历史版本已经有效授予的许可不因新声明而被追溯撤回。
