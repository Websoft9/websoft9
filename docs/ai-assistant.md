# Websoft9 平台 AI 与 AI 助手架构设计

| 项目 | 内容 |
| --- | --- |
| 文档版本 | 1.11 |
| 文档状态 | 评审稿 |
| 日期 | 2026-12-30 |
| 适用范围 | Websoft9 Console、AppHub、平台 AI（询问 AI）、AI 助手（多 Agent 工作区） |
| 关联文档 | [系统架构设计](architecture.md)、[CLI 实施设计](cli-implementation-design.md) |

## 修订记录

| 版本 | 日期 | 变更说明 |
| --- | --- | --- |
| 1.0 | 2026-12-29 | 基于平台 AI 与多 Agent 架构讨论整理；替代 2026-12-24 只读首版方案 |
| 1.1 | 2026-12-29 | 补充 AppHub/Portainer/Gitea/NPM 组件 Provider 能力层及能力汇总边界 |
| 1.2 | 2026-12-29 | 对齐当前实现：AI 读写工具改为直接服务访问；写操作采用 OpenCode 原生权限审批；更新 MCP 工具、API、SSE 与数据模型 |
| 1.3 | 2026-12-30 | 接入 `appstore.search` MCP 工具；聊天合成上下文收缩为仅保留页面上下文 |
| 1.4 | 2026-12-30 | 接入 `platform.services` 与 `platform.logs` MCP 只读工具，支持核心服务健康和受限日志查询 |
| 1.5 | 2026-12-30 | 接入 `databases.list` 与 `backups.list` MCP 只读工具，支持应用数据库组件和备份快照查询 |
| 1.6 | 2026-12-30 | 接入 `app_access.get` MCP 只读工具，支持应用访问地址、域名绑定和服务端口查询 |
| 1.7 | 2026-12-30 | 接入 `scheduled_tasks.list` 只读工具（按当前用户隔离）与 `apps.restart` 写工具；自动模式仅放行 R1/R2 工具 |
| 1.8 | 2026-12-30 | 接入 `files.volumes`、`settings.summary`、`upgrade.status` 只读工具；新增工具调用/权限审批审计表（schema v9） |
| 1.9 | 2026-12-30 | 接入应用安装/取消安装/重部署/卸载，以及域名、Root URL、服务端口和 Let's Encrypt 证书管理写工具；R3 卸载始终人工审批 |
| 1.10 | 2026-12-30 | 将内置 Skill 按搜索/安装/管理/访问拆分为 `websoft9`、`appstore`、`app-install`、`myapps`、`app-access`；空状态推荐问题按应用流程改为扁平推荐 |
| 1.11 | 2026-12-30 | 阶段一主体完成；登记暂缓的矩阵扩展项和后续待办，细化阶段二 AI 助手最小可用工作范围 |

## 摘要

本文定义 Websoft9 平台内置「询问 AI」与「AI 助手（多 Agent 工作区）」的产品边界、
总体架构、读写安全模型、扩展边界和实施计划。当前阶段聚焦询问 AI 的完整平台能力
接入与受控读写；AI 助手按独立工作区容器模式演进。

## 1. 概述

### 1.1 背景

Websoft9 计划分阶段建设 AI 能力：先交付平台内置询问 AI，再建设可运行多种
Coding Agent 的 AI 助手。为避免后续多 Agent、容器化、模型与技能共享带来重复
改造和回归，需要先确定两者的产品边界、共享底座、工具接口和隔离规则。

### 1.2 目标

- 第一阶段完成询问 AI 的完整平台能力接入，支持受控读写。
- 建立与运行时无关的平台工具层、权限与确认机制，供后续 AI 助手复用。
- 明确平台内置服务与用户工作区容器的边界，保证多用户隔离和可扩展性。

### 1.3 范围

- 平台内置询问 AI：入口、会话、领域工具、MCP 接入、写操作权限审批、审计。
- AI 助手：后续工作区容器、原生 Agent UI、模型/技能/MCP 共享与隔离方案。
- 平台能力层：工具注册/执行、权限模型、数据模型和扩展边界。

### 1.4 范围外

- 当前阶段不建设多 Agent 统一聊天运行时和统一 Agent 协议。
- 当前阶段不建设独立模型网关、公网 MCP 服务或 MCP 网关。
- 当前阶段不做自动执行写操作、自动安装/删除或自动回滚。
- 不以第三方多 Agent 工作台作为平台核心底座。

### 1.5 术语

| 术语 | 说明 |
| --- | --- |
| 询问 AI / 平台 AI | Websoft9 控制台内置副驾驶，对应固定 `websoft9` Agent |
| AI 助手 | 用户使用 OpenCode、Codex、Claude 等 Coding Agent 的工作区 |
| Agent | 具备模型调用、工具使用和任务执行能力的运行时角色 |
| Skill | 面向任务的分析手册和提示词方法，不直接执行平台操作 |
| Tool | 平台注册的可执行能力，通过 MCP 等协议暴露给 Agent |
| MCP | Model Context Protocol，工具和资源接入协议 |
| Workspace | 用户工作区容器及其持久化数据卷 |

## 2. 产品定位与边界

### 2.1 产品定位对比

| 维度 | 平台 AI（询问 AI） | AI 助手 |
| --- | --- | --- |
| 定位 | 平台内置副驾驶 | 用户的 AI 工作区 |
| 解决的问题 | 平台/页面状态、异常诊断、操作建议 | 使用 Coding Agent 完成项目任务 |
| 入口 | 顶部全局 Ask AI，自动带当前页面上下文 | 左侧 AI 助手的智能体/工作区入口 |
| 能力 | 平台查询、诊断、建议和受控读写 | 运行 OpenCode/Codex/Claude，执行代码和命令 |
| 配置 | 平台固定 Agent 和策略，用户不维护复杂配置 | 用户可选 Agent、模型、技能，配置和运行隔离 |
| 运行位置 | Websoft9 容器内的无头 OpenCode 服务 | 独立的用户工作区/沙箱容器 |
| 会话 | 平台副驾驶对话，按用户隔离 | 各 Agent 自己的工作区会话 |

### 2.2 共享与隔离边界

- **不共享**：Agent 角色和提示词、工具权限、会话数据、运行环境。
- **共享**：用户身份和 `owner_id` 隔离、模型目录、平台工具/MCP、技能存储、审计和限流。

### 2.3 相关概念定位

- **AI 应用**：场景化入口或模板，组合 Agent、技能、工具和页面入口，不是新的聊天运行时。
- **技能/模型**：中央能力库。询问 AI 只使用平台审核过的固定子集；AI 助手后续
  可使用自己的通用/用户技能和允许的模型。

## 3. 总体架构

### 3.1 设计原则

1. 平台能力与具体 Agent 运行时解耦，工具契约不绑定 OpenCode。
2. 模型不能直接执行平台操作；读操作按需查询，写操作必须用户确认。
3. 所有工具调用都校验用户身份、资源权限、参数和输出范围。
4. 第一阶段不增加微服务，先作为 AppHub 内部模块实现，保留拆分边界。
5. 先定义全局接口和能力目录，再按阶段实现，避免未来重写主流程。

### 3.2 总体架构图

```mermaid
flowchart LR
  C[Console] --> A[AppHub /api/ai/*]
  A --> S[Ask AI 服务<br/>会话归属 / 权限代理 / SSE]
  S --> O[平台 OpenCode<br/>websoft9，Websoft9 容器内无头服务]
  O --> M[平台 MCP Server（本地 stdio）<br/>当前：25 个 AppHub 工具]
  M --> T[PlatformDataProvider<br/>直接调用 AppHub 领域服务]
  S --> D[(ai-assistant.sqlite<br/>会话归属 / 模型可见性)]

  T --> AM[AppManger / OverviewService<br/>应用列表 / 应用详情 / 概览]
  T --> DI[应用诊断服务<br/>AppManger + Portainer 容器与日志]
  T --> AS[应用商店目录<br/>官方目录 / 本地目录]

  subgraph FUTURE[后续 AI 助手 / 扩展]
    U[用户工作区容器<br/>OpenCode / Codex / Claude]
    N[原生 UI / 终端]
    G1[模型网关]
    U --> N
    U --> G1
    U --> M2[平台 MCP Server<br/>按用户令牌访问]
    M2 --> T
    M2 --> PT[Portainer / Gitea / NPM<br/>组件 Provider 规划]
  end
```

### 3.3 组件职责

| 组件 | 职责 |
| --- | --- |
| Console | 统一聊天入口、页面上下文、权限审批卡片、工作区入口 |
| AppHub | 身份和权限校验、会话归属、权限请求代理、SSE 转发和产品 API |
| 平台 OpenCode | 运行平台内置 `websoft9` Agent，无头模式，不暴露原生 UI |
| 平台 MCP Server | 本地 stdio 工具出口；转发到 AppHub 内部 MCP 调用接口并校验收到的会话上下文 |
| PlatformDataProvider | 当前 AI 读工具的统一数据入口，直接调用 AppHub 领域服务和目录服务，不启动 CLI 子进程 |
| 应用诊断服务 | 复用 AppManger 与 PortainerManager 读取容器状态、检查结果和脱敏日志 |
| 产品 CLI（独立保留） | 面向运维人员的命令行；复用共享的应用序列化/诊断服务，不供 AI 运行时调用 |
| 组件 Provider（后续） | 按能力矩阵逐步开放 Portainer / Gitea / NPM 的组件级任务工具，不开放原始 API |
| 模型网关（后续） | 统一模型供应商、密钥、配额和审计，容器只拿受限令牌 |
| 用户工作区容器（后续） | 按用户/任务隔离运行 Coding Agent，保存工作区和原生会话 |

### 3.4 关键数据流

**读流程**

1. 用户在 Console 提问，AppHub 创建或复用当前用户会话，并注入最少量的页面上下文。
2. OpenCode 按需调用本地 MCP 的只读工具（`platform.overview`、`platform.services`、`platform.logs`、`apps.list`、`apps.get`、`apps.diagnose`、`app_access.get`、`appstore.search`、`databases.list`、`backups.list`、`scheduled_tasks.list`、`files.volumes`、`settings.summary`、`upgrade.status`）。
3. 本地 MCP Server 将调用转发到 AppHub 内部接口；AppHub 根据 OpenCode 会话解析 `owner_id`，通过 `AiContextBuilder` → `PlatformDataProvider` 直接调用 `OverviewService`、`CoreServicesService`、`RuntimeLogsService`、`AppManger`、应用诊断服务、`AppAccessManager`、`AppDatabaseManager`、`BackupManager`、`ScheduledTaskService`、`SettingsManager`、`UpgradeManager` 和应用商店目录搜索。
4. 结果经过字段裁剪、敏感信息/IP 脱敏和大小限制后返回模型；模型基于工具结果回答，AppHub 通过 SSE 转发状态和文本增量，并记录工具调用审计。

**写流程**

1. 模型调用写工具（`apps.start`、`apps.restart`、`apps.stop`、`apps.install`、`apps.cancel_install`、`apps.redeploy`、`apps.uninstall`、`app_access.domains_update`、`app_access.root_url_update`、`app_access.ports_update`、`app_access.certs_add`），OpenCode 权限层根据当前会话模式决定是否先请求人工批准。
2. `ask` 模式下 OpenCode 发出 `permission.asked`；AppHub 转成 SSE `permission.required`，Console 在输入区显示权限卡片。
3. 用户选择「允许一次」「本对话内始终允许」或「拒绝」，AppHub 通过权限回复接口调用 OpenCode；`always` 会把该工具加入当前会话的 allow 规则，`once` 只批准当前请求，并记录权限审批审计。
4. 批准后 OpenCode 才调用 MCP 执行工具；AppHub 直接调用应用生命周期、安装服务或 `AppAccessManager` 执行，并把工具结果返回模型；模型在收到成功结果前不得声明操作成功。
5. `auto` 模式由用户显式开启，会话规则允许写工具直接执行，不再弹出权限卡片；R3 高风险工具始终不进入自动放行。

### 3.5 当前实现与目标架构

当前询问 AI 已使用本地 stdio MCP 和 `PlatformDataProvider`：AI 读工具直接调用
AppHub 领域服务，不再通过产品 CLI 子进程预取或查询；`AiContextBuilder` 负责统一的
脱敏、裁剪和工具数据适配，聊天合成上下文只保留 `current_page`。写工具由 AppHub 直接调用
`AppManger`、`accept_store_install` 或 `AppAccessManager` 执行，执行前由 OpenCode 原生权限层
根据会话模式（`ask` / `auto`）审批，AppHub 负责代理权限请求和 SSE 事件。

当前已实现 14 个只读工具、11 个写工具（生命周期/安装管理 7 个、应用访问管理 4 个）和
5 个内置 Skill（`websoft9`、`appstore`、`app-install`、`myapps`、`app-access`）。`apps.install` 异步接受安装请求；
`apps.uninstall` 为 R3，需清理数据时显式传 `purge_data=true`，且始终不进入自动批准。
证书管理仅支持 Let's Encrypt 申请，不通过 AI 上传自定义证书私钥。后续按能力矩阵继续补齐
组件级能力和更多异步任务状态查询。
当前数据模型已移除旧的待确认操作表，权限请求保存在 OpenCode 运行时，工具调用和权限审批
写入 `ai_audit_log` 审计表。

## 4. 平台 AI（询问 AI）详细设计

### 4.1 入口与会话

- 顶部全局 Ask AI 入口，支持抽屉/全屏和当前页面上下文。
- 页面只传最小上下文：页面标识、应用 ID、端点 ID、locale，不传完整页面数据。
- 会话按 `owner_id` 隔离；支持多轮对话、流式输出、停止、历史、重命名和删除。
- 模型与技能配置由平台管理；用户不能修改询问 AI 的核心提示词和安全策略。

### 4.2 平台能力目录

#### 4.2.1 设计口径与风险等级

平台能力按“能力域 + 任务级工具”组织，不按 REST API 一一映射。首期目标是
40–60 个任务级 Tool，覆盖 Websoft9 完整平台能力；通过 MCP 命名空间/Code Mode
控制工具数量和上下文长度。每个域至少提供一个只读工具；写操作必须标注风险等级和
确认策略，不能因为没有合适工具而静默缺失。

平台能力分为两层：

- **AppHub 业务能力层**：现有产品域能力，经 MCP 的 AppHub Provider 调用 AppHub 服务。
- **内置组件能力层**：Portainer、Gitea、NPM 的用户可见能力，经 MCP 的对应 Provider
  直接调用组件 API，不在 AppHub 二次封装全部接口。

组件能力需要做全量盘点和汇总，但不是全部开放。按“平台任务价值、权限可校验、风险
可控、对象可映射”四个条件分为纳入 AI、只读/引导、明确排除三类；第一阶段用户常用
的平台任务能力必须有覆盖。

| 风险等级 | 含义 | 当前/规划确认策略 |
| --- | --- | --- |
| R0 只读 | 查询状态、列表、摘要、脱敏日志 | 无需确认 |
| R1 低风险 | 可逆、影响小，如启动应用 | OpenCode 原生权限审批；`ask` 模式弹卡片，`auto` 模式按会话规则允许（当前 `apps.start`） |
| R2 中风险 | 可能中断服务或修改对外配置，如停止/重启应用、安装、域名/端口、证书 | OpenCode 原生权限审批，卡片展示目标与风险（当前 `apps.restart`、`apps.stop`、`apps.install`、`apps.cancel_install`、`apps.redeploy`、`app_access.domains_update`、`app_access.root_url_update`、`app_access.ports_update`、`app_access.certs_add`） |
| R3 高风险 | 删除/恢复/覆盖数据、升级平台、修改安全/用户配置 | 当前仅开放 `apps.uninstall`（默认保留数据），仍需 OpenCode 人工审批，且不进入 `auto` 自动放行；其他 R3 操作继续默认关闭 |

当前写工具为应用生命周期/安装管理（`apps.start`、`apps.restart`、`apps.stop`、`apps.install`、`apps.cancel_install`、`apps.redeploy`、`apps.uninstall`）和应用访问管理（`app_access.domains_update`、`app_access.root_url_update`、`app_access.ports_update`、`app_access.certs_add`）。

#### 4.2.2 当前已实现 MCP 工具

| MCP 工具 | OpenCode 权限动作 | 风险 | 实现行为 |
| --- | --- | --- | --- |
| `platform.overview` | `websoft9_platform_overview` | R0 | 通过 `PlatformDataProvider` 直接调用 `OverviewService().collect_overview()`，返回产品/应用/服务/资源摘要与告警 |
| `platform.services` | `websoft9_platform_services` | R0 | 调用 `CoreServicesService().collect_services()`，返回核心服务运行状态、健康状态和脱敏指标 |
| `platform.logs` | `websoft9_platform_logs` | R0 | 调用 `RuntimeLogsService` 或 `CoreServicesService` 查询运行时/核心服务日志，支持级别、关键词、时间窗限制并进行脱敏与总量裁剪 |
| `apps.list` | `websoft9_apps_list` | R0 | 直接调用 `AppManger().get_apps()`，复用共享序列化逻辑返回脱敏应用列表和发布端口 |
| `apps.get` | `websoft9_apps_get` | R0 | 通过会话中的已安装应用上下文返回单应用摘要 |
| `apps.diagnose` | `websoft9_apps_diagnose` | R0 | 直接调用应用诊断服务，返回容器证据、发现问题和脱敏日志摘要 |
| `app_access.get` | `websoft9_app_access_get` | R0 | 通过 `AppAccessManager.get_access_overview()` 返回访问 URL、域名绑定和服务端口；不返回凭据和命令 |
| `appstore.search` | `websoft9_appstore_search` | R0 | 通过 `PlatformDataProvider.search_appstore()` 查询官方与本地目录，返回脱敏的模板摘要、版本与来源 |
| `databases.list` | `websoft9_databases_list` | R0 | 通过 `AppDatabaseManager.get_databases()` 返回应用数据库引擎、模式、内部地址、数据库名和管理工具；不返回账号和密码 |
| `backups.list` | `websoft9_backups_list` | R0 | 通过 `BackupManager.list_snapshots()` 返回备份时间、短 ID、标签和安全摘要；不返回原始路径、主机或凭据 |
| `scheduled_tasks.list` | `websoft9_scheduled_tasks_list` | R0 | 按当前用户隔离计划任务列表并返回平台任务摘要；不返回命令、脚本或主机路径 |
| `files.volumes` | `websoft9_files_volumes` | R0 | 调用 `AppManger.get_app_by_id()` 返回应用持久化卷的名称、驱动、作用域和创建时间；不返回挂载路径和标签 |
| `settings.summary` | `websoft9_settings_summary` | R0 | 调用 `SettingsManager.read_summary()` 返回非敏感设置摘要；跳过敏感/脱敏项和元数据 |
| `upgrade.status` | `websoft9_upgrade_status` | R0 | 调用 `UpgradeManager.status()` 返回版本、通道、升级状态和失败摘要；不返回日志路径或运行 ID |
| `apps.start` | `websoft9_apps_start` | R1 | OpenCode 权限审批通过后，直接调用 `AppManger.start_app()` |
| `apps.restart` | `websoft9_apps_restart` | R2 | OpenCode 权限审批通过后，直接调用 `AppManger.restart_app()` |
| `apps.stop` | `websoft9_apps_stop` | R2 | OpenCode 权限审批通过后，直接调用 `AppManger.stop_app()` |
| `apps.install` | `websoft9_apps_install` | R2 | 通过 `accept_store_install()` 校验并异步接受安装，返回 app_id 和安装跟踪结果；模型不得提前宣称安装完成 |
| `apps.cancel_install` | `websoft9_apps_cancel_install` | R2 | 调用 `request_install_cancel()` 请求取消进行中的安装；不可取消时返回 409 |
| `apps.redeploy` | `websoft9_apps_redeploy` | R2 | 调用 `AppManger.redeploy_app()` 重建/重部署应用，默认不拉取镜像 |
| `apps.uninstall` | `websoft9_apps_uninstall` | R3 | 调用 `AppManger.uninstall_app()`；默认保留数据，`purge_data=true` 才清理；始终人工审批且不自动放行 |
| `app_access.domains_update` | `websoft9_app_access_domains_update` | R2 | 调用 `AppAccessManager.save_domain_binding()` 创建/更新域名绑定，支持证书、HTTPS 和服务端口定位 |
| `app_access.root_url_update` | `websoft9_app_access_root_url_update` | R2 | 调用 `AppAccessManager.update_root_url()` 设置主域名 Root URL |
| `app_access.ports_update` | `websoft9_app_access_ports_update` | R2 | 调用 `AppAccessManager.update_group_ports()` 开放、关闭或修改服务发布端口 |
| `app_access.certs_add` | `websoft9_app_access_certs_add` | R2 | 调用 `AppAccessManager.issue_letsencrypt_certificate()` 申请 Let's Encrypt 证书；不开放自定义私钥上传 |

说明：MCP 工具名由本地 MCP Server 注册；OpenCode 侧按 `websoft9_<工具名>` 规范化权限动作。
读写工具都不启动 CLI 子进程；写工具也不创建 AppHub `pending_action`，审批状态由 OpenCode 会话权限机制维护。

#### 4.2.3 后续能力矩阵（规划）

| 能力域 | 只读工具（示例） | 写工具（示例） | 主 Skill | 风险与控制 |
| --- | --- | --- | --- | --- |
| 平台运行 | （当前已实现 `platform.overview`、`platform.services`、`platform.logs`） | 诊断、查询、导航为主；不直接改系统 | `platform-overview` | R0；日志裁剪脱敏 |
| 应用生命周期 | `apps.list`、`apps.get`、`apps.diagnose`（已实现）；后续 `apps.catalog`、`apps.available` | `apps.install`、`apps.redeploy`、`apps.start`、`apps.stop`、`apps.restart`、`apps.uninstall`、`apps.cancel_install`（已实现） | `appstore`、`app-install`、`myapps` | R1–R3；安装异步接受；卸载清理 R3 且不自动放行 |
| 应用接入与网络 | `app_access.get`（已实现）；后续 `app_access.domains`、`app_access.ports`、`app_access.certs`、`app_access.php`、`app_access.fields`、`app_repo.files`、`network.domain_check`、`network.port_check`、`proxy.list` | `app_access.domains_update`、`app_access.root_url_update`、`app_access.ports_update`、`app_access.certs_add`（已实现）；后续 `app_access.update`、`app_access.php_migrate`、`app_access.fields_update`、`app_repo.write`、`proxy.create`、`proxy.update`、`proxy.delete` | `app-access` | R2–R3；域名/端口/证书变更需人工审批；自定义私钥上传不开放 |
| 应用商店 | `appstore.info`、`appstore.catalog`、`appstore.local`、`appstore.sync_status` | `appstore.sync`、`appstore.reload`、`appstore.local_refresh`、`appstore.install` | `appstore`、`app-install` | R1–R2；同步/安装异步 |
| Compose 应用 | `compose.list`、`compose.get`、`compose.content` | `compose.start`、`compose.stop`、`compose.restart`、`compose.redeploy`、`compose.update_content`、`compose.delete` | `compose-apps` | R1–R3；内容变更/删除强确认 |
| 数据库与备份 | （当前已实现 `databases.list`、`backups.list`；后续 `databases.external_test_result`） | `databases.external_test`、`backups.create`、`backups.restore`、`backups.delete` | `databases-backup` | R1–R3；恢复/删除 R3 且异步 |
| 计划任务 | （当前已实现 `scheduled_tasks.list`；后续 `scheduled_tasks.runs`、`scheduled_tasks.log`） | `scheduled_tasks.create`、`scheduled_tasks.update`、`scheduled_tasks.toggle`、`scheduled_tasks.run`、`scheduled_tasks.delete`、`scheduled_tasks.prewarm` | `scheduled-tasks` | R1–R2；执行异步 |
| 文件与卷 | （当前已实现 `files.volumes`；后续 `files.tree`、`files.read`、`app_repo.files`） | `files.write`、`files.move`、`files.copy`、`files.delete`、`files.attributes` | `files-volumes` | R2–R3；默认只读，写/删需强确认 |
| 平台设置与升级 | （当前已实现 `settings.summary`、`upgrade.status`；后续 `settings.get`、`settings.gateway`、`settings.smtp`、`settings.mirrors`、`upgrade.logs`） | `settings.update`、`settings.gateway_apply`、`settings.smtp_test`、`settings.mirrors_update`、`upgrade.check`、`upgrade.prepare`、`upgrade.apply`、`upgrade.retry` | `platform-settings` | 管理员；R2–R3；升级异步 |
| 用户与访问安全 | `users.list`、`host_access.profiles`、`host_access.sftp_status` | `users.create`、`users.update`、`users.disable`、`host_access.update`（全部 R3，默认关闭或仅引导） | `accounts-security` | 管理员 + 强确认；不返回密码、密钥和私钥 |

说明：以上为后续能力域的规划示例，当前并未全部注册为 MCP 工具；实际工具名由命名空间规范化，
同一域可按需要拆分或合并，但必须保持能力覆盖和风险元数据。

#### 4.2.4 内置组件能力规划

三个内置组件计划通过 MCP 组件 Provider 逐步开放；当前仅 AppHub 领域服务读工具已接入，
Portainer 仅由应用诊断服务用于读取容器与日志，Gitea/NPM 尚未暴露为 MCP 工具。
以下为任务级能力规划，最终以能力清单为准；并非所有组件 API 都开放给模型。

| 组件 | 资产/对象映射 | 纳入 AI 的读能力 | 纳入 AI 的写能力 | 不开放或仅引导 | 风险控制 |
| --- | --- | --- | --- | --- | --- |
| Portainer | `app_id` ↔ Stack/Container；Volume/Network 独立对象 | 容器、Stack、镜像、Volume、Network、组件状态 | Stack/容器启停、重启、重部署；镜像拉取/清理；Volume/Network 创建/删除（白名单） | 容器 exec/交互终端、Docker/Portainer 管理账户、主机文件系统、任意 Docker 命令、平台核心容器 | R1–R3；执行类 R3；保护平台核心对象 |
| Gitea | `app_id` ↔ 仓库；文件/分支/提交 | 仓库、文件、分支、标签、提交、Diff、回滚记录 | 文件写入、分支创建/删除、回滚、仓库创建/删除（强确认） | Gitea 系统管理、用户/组织/全局配置、PR/Issue/Webhook 等非平台核心能力（可按需只读） | R2–R3；仓库/文件写强确认；不返回凭据 |
| NPM | `app_id` ↔ 代理主机/证书；平台网关独立对象 | 代理主机、证书、重定向、Stream、Access List、任务状态 | 代理主机/域名/证书/重定向/Stream/Access List 配置 | 平台自身控制台/核心代理主机、NPM 管理员账户和全局系统设置、无所有权映射的全局对象 | R2–R3；代理/证书变更管理员确认；保护平台入口 |

组件能力覆盖规则：

- **汇总但不全开**：每个组件先列全量能力清单，逐项标记“AI 工具 / 只读 / 引导 /
  排除”，工具列表只包含纳入项。
- **优先 AppHub 已有业务能力**：应用运维优先用 AppHub 工具；Portainer/Gitea/NPM
  Provider 主要补组件级能力（镜像、网络、仓库分支、代理/证书扩展等），避免与 AppHub
  应用操作重复。
- **统一治理**：组件 Provider 使用组件服务凭据但不交给模型；写操作需经 OpenCode 原生
  权限审批与 AppHub 会话/资源校验，高风险操作后续增加强确认和独立审计；对象必须
  映射到平台用户可访问的资源。

#### 4.2.5 覆盖规则与限制

- 第一阶段的“完整”指：每个平台能力域至少有一个可达读工具，写工具按风险等级
  接入或明确标记为默认关闭；不允许整块能力域缺失。
- 不直接把全部 REST API 暴露给模型；任务级工具组合底层 AppHub 服务或组件 Provider，
  参数和结果经过校验和裁剪。
- 以下操作不提供 AI 直接执行能力，只做查询或引导：读取/回显密码、API Key、私钥、
  完整环境变量；任意 SQL；任意 shell/主机文件系统操作；初始化向导的初始化动作。
- 敏感写操作（卸载清理、恢复/删除备份、文件删除/覆盖、平台升级、用户/安全配置）
  要求管理员权限、强确认和审计；可按部署策略默认关闭。
- 新增能力先更新能力矩阵、权限与风险声明，再注册工具和 Skill，最后补评测用例。

### 4.3 Skill 与 Tool 职责

- **Tool** 解决“能查什么、能做什么”：参数 schema、风险元数据、读写声明、结果裁剪
  和领域服务调用。当前共 25 个工具：14 个只读、11 个写（`apps.install`、`apps.cancel_install`、`apps.start`、`apps.restart`、`apps.stop`、`apps.redeploy`、`apps.uninstall`、`app_access.domains_update`、`app_access.root_url_update`、`app_access.ports_update`、`app_access.certs_add`）。
- **Skill** 解决“什么时候做、怎么做、怎么回答”：领域分析方法、工具组合顺序、
  判断标准、输出格式和风险提示。
- 当前内置 5 个 Skill：`websoft9`（平台概览、服务、日志、设置和升级）、`appstore`（应用搜索、对比和选型）、
  `app-install`（安装、取消安装和进度确认）、`myapps`（已安装应用诊断、生命周期、数据库、备份、
  计划任务和卷）、`app-access`（域名、Root URL、服务端口和证书）。
- 空状态推荐问题不再增加小标题，按搜索、安装、管理顺序平铺展示，点击后直接进入对应 Skill 的对话流程。
- Skill 不负责授权，不能替代 OpenCode 权限审批和服务端校验。
- 工具结果由 `ai_tool_presentation` 统一格式化为面向运维人员的自然语言，避免暴露内部字段名。
- Skill 可以版本化并共享给其他 Agent，但需按运行时格式打包或转换（详见第 7 节）。

### 4.4 MCP 接入方案

- 平台使用**本地 stdio MCP Server**：`python3 -u -m src.ai_mcp_server`，由平台
  OpenCode 配置（模板 `docker/opencode/opencode.json`）启动；不监听公网端口。
- 本地 MCP Server 将工具调用转发到 AppHub 内部接口
  `POST /api/ai/internal/mcp/call`，使用内部令牌 `x-websoft9-ai-mcp-token` 鉴权。
  OpenCode 只在会话上下文中提供 `sessionID`，AppHub 根据 `sessionID` 查找会话归属
  并得到 `owner_id`，不信任模型传入的身份参数。
- 当前 MCP 工具只包含 AppHub Provider 的任务级工具（见 4.2.2）。数据访问统一经过
  `AiToolRegistry` → `AiContextBuilder` → `PlatformDataProvider`：
  - `OverviewService().collect_overview()`、`CoreServicesService().collect_services()` 与 `RuntimeLogsService`；
  - `AppManger().get_apps()` 与 `AppManger().get_app_by_id()`；
  - 应用诊断服务（AppManger + PortainerManager 容器 inspect / 受限日志）；
  - `AppAccessManager().get_access_overview()` 与 `AppManger` 应用卷查询；
  - `AppDatabaseManager().get_databases()`、`BackupManager().list_snapshots()` 与 `ScheduledTaskService.collect_tasks_for_owner()`；
  - `SettingsManager().read_summary()` 与 `UpgradeManager().status()`；
  - 官方与本地 App Store 目录加载、搜索和统一字段映射（`appstore.search`）。
  - 工具调用与权限审批写入 `ai_audit_log`，不保存原始参数和敏感内容。
  AI 读写路径不调用产品 CLI；产品 CLI 仍保留给运维使用，并与 AI 共用
  `app_inventory` / `app_diagnostics` 服务实现，避免行为分叉。
- 日志工具只返回脱敏后的有限条目，不返回原始行、密钥或内部 IP；11 个写工具均在 OpenCode 原生
  权限批准后才被调用，调用后由 AppHub 直接执行领域服务并返回结果，不创建待确认操作记录。
- MCP 只影响工具调用，不影响普通对话和模型流式输出；内部调用设置超时、错误映射和
  输出大小限制。
- App Store 搜索已作为 `appstore.search` MCP 工具接入；`build_chat_context` 现在只注入
  `current_page`，不再预置应用商店目录或搜索结果。
- 后续组件 Provider（Portainer / Gitea / NPM）及更多任务级工具按能力矩阵逐步接入。

### 4.5 写操作权限与审批机制

平台写操作使用 OpenCode 原生权限系统，不在 AppHub 维护独立的 `pending_action` 状态机。

会话模式：

| 模式 | UI 文案 | 行为 |
| --- | --- | --- |
| `ask` | 每次询问 | 默认模式；写工具调用前由 OpenCode 请求用户批准 |
| `auto` | 自动批准 | 用户显式选择后，会话规则允许写工具直接执行 |

`ask` / `auto` 保存在 OpenCode 会话 metadata 的 `websoft9.permission_mode`，并同步为
会话 permission rules：`ask` 对写工具设置 `effect=ask`，`auto` 设置 `effect=allow`。

审批流程：

1. 模型调用 `apps.start` / `apps.restart` / `apps.stop` / `apps.install` / `app_access.*` 等写工具。
2. `ask` 模式下 OpenCode 产生 `permission.asked` 事件；AppHub 转为 SSE `permission.required`。
3. Console 在输入区/权限卡片显示待审批工具、目标和风险，提供：
   - **允许一次**：回复 `once`，仅批准当前请求；
   - **本对话内始终允许**：AppHub 先为该工具追加会话级 allow 规则，再回复 `once` 放行当前请求；
   - **拒绝**：回复 `reject`，OpenCode 收到默认拒绝说明，模型不得继续该操作。
4. 用户回复通过 `POST /api/ai/sessions/{session_id}/permissions/{request_id}/reply` 提交；
   OpenCode 回发 `permission.replied`，AppHub 转为 SSE `permission.resolved`。
5. 只有批准后 OpenCode 才调用 MCP 写工具，AppHub 调用领域服务执行，工具结果回传模型；
   模型在收到成功结果前不得声称操作成功。

约束：

- 权限请求和回复始终校验 `owner_id` 与当前会话归属；越权返回 404/权限错误。
- 模型不能自行批准权限请求；`auto` 只能由已登录用户在会话中显式选择。
- 权限卡片和回复事件在中英文环境下均使用本地化文案，不展示内部字段名或堆栈。
- `apps.uninstall` 虽已开放，但属于 R3，不进入 `auto` 自动放行，必须每次人工审批；恢复、删除、
  升级、用户/安全配置等其他 R3 操作继续默认关闭，并增加管理员权限和强确认。

### 4.6 OpenCode 配置与权限隔离

- 平台 OpenCode 使用受控配置（模板 `docker/opencode/opencode.json`，运行时由
  `OpenCodeConfigManager` 管理），默认策略 `{"action":"*","resource":"*","effect":"deny"}`
  拒绝全部非显式允许动作。
- 仅允许平台 Skill（`websoft9`、`appstore`、`app-install`、`myapps`、`app-access`）和平台 MCP 工具
  （`websoft9_*`）；shell、文件编辑、webfetch/websearch、任意本地命令等因默认 deny 不可用。
- Agent 默认允许 `websoft9_*` 工具，并对全部 11 个写工具显式设置 `ask`（含 `apps.uninstall`）；
  实际会话可通过权限模式（`ask`/`auto`）允许 R1/R2 写工具，但 R3 始终需要人工审批。
- OpenCode 原生权限询问**就是**当前平台写操作的审批入口；AppHub 负责会话归属校验、
  权限请求转发和 SSE 映射，不重复实现第二套待确认操作流程。
- 平台 OpenCode 只监听内部地址并使用内部认证，不向 Console 前端直接暴露其 API、配置或
  原始事件；不授予 Docker Socket、平台数据库凭据或模型密钥。
- 如果 AI 助手允许用户修改模型、技能或 Agent 配置，询问 AI 与 AI 助手必须使用独立的
  OpenCode 实例和配置/数据目录。

### 4.7 API 与前端交互

- Console 只访问 AppHub `/api/ai/*`，主要接口包括：
  - 会话：`POST/GET /api/ai/sessions`、`PATCH/DELETE /api/ai/sessions/{session_id}`、
    `GET /api/ai/sessions/{session_id}/messages`；
  - 对话：`POST /api/ai/chat`、`POST /api/ai/sessions/{session_id}/regenerate`、
    `POST /api/ai/abort`；
  - 权限：`GET /api/ai/sessions/{session_id}/permissions`（返回当前 `permission_mode` 和待处理请求）、
    `POST /api/ai/sessions/{session_id}/permissions/{request_id}/reply`
    （`once` / `always` / `reject`）；
  - 模型与配置：`/api/ai/models`、`/api/ai/agents`、`/api/ai/skills`、
    `/api/ai/custom-providers` 等。
- `POST /api/ai/chat` 使用 SSE 返回：`session`、`status`（`started` / `tool`）、`delta`、
  `permission.required`、`permission.resolved`、`done`、`error`。旧的 `action.*` 事件和
  `/api/ai/actions/*` 接口已移除。
- 前端 `use-ai-chat` 维护流式状态、会话恢复、权限模式与权限请求回复；`ai-chat` 展示消息，
  `ai-permission-card` 在输入区展示审批卡片，支持「允许一次」「本对话内始终允许」「拒绝」。
- 错误统一使用本地化错误码，不暴露技术堆栈、密钥、内部路径或 OpenCode 原始错误。

### 4.8 数据模型与审计

当前 `ai-assistant.sqlite`（schema v9）保存会话归属、模型可见性和轻量审计：

| 数据 | 关键字段 | 说明 |
| --- | --- | --- |
| `ai_sessions` | `id`、`opencode_session_id`、`owner_id`、`agent_id`、`scope`、`app_id`、`endpoint_id`、`title`、`pinned`、时间戳 | 平台会话归属与 OpenCode 会话运行时映射；对话消息保存在 OpenCode 自己的数据库 |
| `ai_model_preferences` | `model_key`、`enabled` | 旧版模型可见性兼容表 |
| `ai_model_agent_preferences` | `agent_id`、`model_key`、`enabled` | 按 Agent 控制模型可见性 |
| `ai_audit_log` | `id`、`owner_id`、`session_id`、`opencode_session_id`、`event_type`、`tool_name`、`risk_level`、`decision`、`status`、`summary`、`created_at` | 工具调用和权限回复审计；不保存原始参数、凭据或日志内容 |

- 迁移 v8 已删除 `ai_pending_actions` 和 `ai_action_audit` 表；当前审批请求由 OpenCode
  运行时保存，通过权限 API 查询和回复。
- 会话权限模式保存在 OpenCode 会话 metadata（`websoft9.permission_mode`）中，不属于
  AppHub 业务表字段。
- 迁移 v9 新增 `ai_audit_log`：MCP 工具调用和权限回复会记录事件类型、工具名、风险等级、
  决策、状态和时间；独立审计查询 API/UI 仍可后续补充。
- 删除会话时清理 AppHub 的 `ai_sessions` 映射，并同步删除 OpenCode 会话；OpenCode
  session ID 不直接暴露给前端。

## 5. AI 助手（多 Agent 工作区）详细设计

### 5.1 目标形态

- 用户工作区以容器或沙箱为隔离单位，按用户或任务划分。
- 容器内可运行 OpenCode、Codex、Claude 等 Agent，保留各自原生 CLI/UI/会话。
- Console 提供统一入口、工作区管理、访问代理和中央配置，不先自研统一多 Agent
  聊天协议。
- 平台模型网关统一管理模型、密钥、配额和审计，容器只拿受限令牌。
- 平台 MCP 工具统一提供应用、日志、数据库等能力，按用户令牌鉴权和审批。
- 技能库统一保存，运行时按兼容格式只读挂载或注入。

### 5.2 工作区容器与隔离

- 一个容器对应一个用户或任务工作区；不同用户不共享执行容器。
- 同一用户需要多种 Agent 时，可在一个工作区容器内运行多个 Agent 进程，或为需要
  独立环境/强隔离的 Agent 单独起容器。
- 每个工作区有独立持久化卷、配置和凭据；原生 UI 通过平台代理访问，不直接暴露
  容器端口。
- 工作区可以共享项目文件，但 Agent 的配置、会话和令牌按实例隔离。

### 5.3 模型、技能与 MCP 共享

- **模型**：平台模型网关统一 provider、密钥、配额和模型目录；容器只配置网关地址
  和受限令牌。原生 UI 中的 provider/API Key 管理隐藏或只读。
- **MCP**：平台 MCP 工具对所有 Agent 复用；每个 Agent 使用独立用户令牌和工具
  子集，写操作遵循 Agent 原生权限审批和平台校验。
- **技能**：领域 Skill 以版本化包维护；不同运行时通过适配器转换成其格式并只读
  提供，用户自定义技能只在自己的作用域内生效。
- **配置锁定**：OpenCode 可使用系统配置 + `policies` 限制 provider、MCP、技能和
  plugin；界面隐藏只是体验层，安全由只读配置、策略、网关和容器隔离保证。

### 5.4 原生 UI 与配置管理

- 原生 UI 用于聊天、会话、工作区和运行时参数，不作为平台模型/技能/密钥的管理源。
- 平台托管模式下，模型供应商、密钥、平台技能和 MCP 设置只读或不可用；需要自定义
  的运行时走独立模式，明确不接入平台中央策略。
- 运行时原生 UI 的权限和设置入口是否需要代理隐藏，按具体 Agent 版本验证；不为
  隐藏 UI 牺牲稳定性和安全边界。

### 5.5 与平台 AI 的运行隔离

- 平台询问 AI 的无头 OpenCode 留在 Websoft9 容器内，是系统服务，不是用户工作区容器。
- AI 助手使用独立工作区容器；其启停、升级、配置修改不影响询问 AI。
- 如果 AI 助手允许用户修改配置，必须与询问 AI 分开 OpenCode 实例、配置目录和数据目录。

### 5.6 第三方参考

- **Cloudflare Agent Lee**：平台助手独立，按用户保存会话，使用 MCP 工具，写操作需审批。
- **Cloudflare Sandbox + AI Gateway**：Coding Agent 在任务沙箱中运行，真实模型密钥
  由控制层持有，Agent 保留原生运行方式。
- **VS Code / Cursor**：统一宿主界面 + 各 Agent 扩展/适配器，适合必须统一聊天 UI
  的路线，但适配成本更高。
- 第三方多 Agent 桌面/工作台产品可借鉴工作区设计，但产品更迭快，不作为平台核心依赖。

## 6. 安全与多用户隔离

### 6.1 身份与权限

- 所有会话、工作区、工具调用和模型调用都携带 `owner_id` 与权限范围。
- 读取、创建、修改、删除前均校验当前用户权限；管理员跨用户操作需审计。
- 当前询问 AI 会话按 `owner_id` 隔离，MCP 调用由会话映射解析归属；后续高风险写操作和
  平台设置类操作按管理员/普通用户角色区分。
- 模型参数不能指定其他用户或资源的归属。

### 6.2 凭据与工具安全

- 模型密钥不进入容器、提示词和日志；由模型网关统一持有和注入。
- MCP 工具使用当前用户受限令牌，禁止共享全局管理员令牌。
- 询问 AI 禁止 shell、文件编辑、Docker Socket 和任意命令执行。
- 用户 Agent 的代码执行只发生在工作区容器内，受文件、网络和资源限制。
- 写操作必须经过服务端会话/资源校验，并遵循会话权限模式：默认 `ask` 由用户审批，
  `auto` 仅在用户显式选择后生效；不能依赖提示词约束。高风险操作后续增加强确认和幂等，
  工具调用与权限审批已写入 `ai_audit_log`。

### 6.3 数据隔离与审计

- 询问 AI 共用平台无头服务时，通过平台会话归属做逻辑隔离；禁止直接暴露 OpenCode API。
- 用户 Agent 使用按用户/工作区隔离的容器和数据卷；快照、临时目录和预热池不能跨
  用户复用。
- 工具输出执行字段裁剪、脱敏和大小限制；不返回密码、密钥、完整环境变量和原始日志。
- 工具调用与权限回复写入 `ai_audit_log`，并结合结构化日志追踪错误；审计查询 API/UI
  和保留策略待后续补充；删除会话/工作区时清理关联运行数据。

### 6.4 非功能要求

- **可用性**：OpenCode 不可用时，平台登录、应用管理和控制台其他功能不受影响；询问 AI
  返回本地化不可用提示。
- **性能**：工具结果限制大小；MCP 调用配置超时；长任务异步化并提供状态查询。
- **可观测性**：按用户、会话、Agent、模型、工具记录调用量、耗时和错误率。
- **兼容性**：OpenCode 版本固定并记录；升级前验证权限、MCP、技能和会话兼容性。

## 7. 扩展性与兼容性设计

### 7.1 稳定边界

1. **身份边界**：`owner_id`、权限和资源范围，不在业务代码中写死单用户。
2. **工具注册/执行边界**：领域能力以工具注册，读写、风险、权限和确认元数据统一。
3. **模型访问边界**：业务层不直接依赖模型供应商或 OpenCode 模型细节；后续可替换为
   模型网关。
4. **运行适配边界**：查询、会话、流式输出和取消封装在 OpenCode 适配层；未来
   工作区容器或其他 Agent 只新增实现。
5. **对外 API/事件边界**：Console 只认 AppHub `/api/ai/*` 和平台事件格式，不暴露
   OpenCode session ID、配置或原始事件。

### 7.2 跨 Agent 复用

- **Tool** 与运行时无关，首期通过本地 MCP 提供给询问 AI；后续支持 MCP 的 Agent
  可复用同一套工具，但必须使用各自的用户令牌、工具子集和审批策略。
- **Skill** 可按域版本化共享，但不同运行时的目录、格式和加载方式不同，需要适配
  打包；询问 AI 专用的页面交互和确认流程 Skill 不对外暴露。
- **模型目录** 由平台统一维护；每个 Agent 只看到被授权的模型范围。
- **组件 Provider**：MCP 工具按 AppHub、Portainer、Gitea、NPM 分 Provider；
  组件 Provider 直接调用组件 API，不依赖 AppHub 二次封装。
- 工具和 Skill 都不携带平台管理员凭据；权限始终由平台服务端校验。

### 7.3 扩展影响范围

- 新领域 → 新增工具注册和权限；
- 新 Agent → 新增 Agent Profile/工作区容器或运行时适配器；
- 新组件能力 → 新增或扩展对应 MCP Component Provider，不改 AppHub 产品接口；
- 新模型 → 模型目录或模型网关；
- 新写操作 → 新增工具、确认策略和审计；
- 新 UI → 只消费稳定 API，不改询问 AI 主流程。

### 7.4 兼容与回归策略

- `/api/ai/*` 和 SSE 事件保持版本兼容，新增能力通过可选字段或 capabilities 声明。
- 工具注册表、会话归属、权限请求/回复建立契约测试；每个能力域至少有一组评测用例。
- OpenCode 升级先验证工具权限、MCP、技能加载、会话恢复和流式事件。
- 新 Agent 或新领域上线不改变询问 AI 的接口和默认行为，避免大面积回归。

## 8. 实施计划与验收

### 8.1 阶段一：平台 AI（当前）

已完成：

1. 本地 stdio MCP Server + AppHub 内部调用链路；14 个只读工具（`platform.overview`、
   `platform.services`、`platform.logs`、`apps.list`、`apps.get`、`apps.diagnose`、`app_access.get`、
   `appstore.search`、`databases.list`、`backups.list`、`scheduled_tasks.list`、`files.volumes`、
   `settings.summary`、`upgrade.status`）通过 `PlatformDataProvider` 直接调用领域服务，不再使用
   CLI 子进程；`app_inventory` / `app_diagnostics` 与产品 CLI 共享。
2. 平台 OpenCode 默认 deny，仅允许平台 Skill 与 `websoft9_*` MCP 工具，并锁定危险工具。
3. 11 个写工具（应用启停/重启、安装/取消安装/重部署/卸载，以及域名/Root URL/端口/证书管理）
   接入 OpenCode 原生权限审批；支持会话模式 `ask` / `auto`、权限查询/回复 API、SSE
   `permission.required` / `permission.resolved` 和 Console 权限卡片；`auto` 仅放行 R1/R2 工具，
   `apps.uninstall`（R3）始终人工审批。
4. Console 会话、流式输出、停止、历史、重命名、删除、页面上下文、自然语言结果格式化及
   中英文文案；聊天合成上下文已收缩为仅保留页面上下文。
5. 工具调用与权限审批写入 `ai_audit_log`（schema v9），不记录原始参数和敏感内容。

阶段一状态：**核心闭环已完成**（平台查询、应用搜索/安装/管理/访问、MCP、权限审批、审计、技能和会话 UI）；
以下矩阵扩展项暂缓，作为后续迭代持续开发，不影响当前阶段验收：

1. 应用级日志/运行时/脱敏配置读取工具（`apps.logs`、`apps.runtime`、`apps.config`）。
2. 异步安装/重部署的持久任务状态、进度查询、取消与完成通知。
3. 历史对话内容全文搜索后端接口。
4. 其余能力矩阵读写工具：应用商店元数据/同步、数据库外接测试、备份创建/恢复/删除、
   计划任务执行记录与写操作、Compose 应用管理、文件树/文件读写、平台设置/升级、
   访问 PHP/字段/代理/网络检查等。
5. Portainer / Gitea / NPM 组件 Provider 与回归测试（当前暂缓）。
6. 其他 R3 高风险操作的管理员权限、强确认和独立审计入口。

### 8.2 阶段二：AI 助手最小可用

目标：在现有询问 AI 的 MCP、权限、技能和模型基础上，交付独立的用户 AI 工作区，
让用户在 Console 中运行原生 Coding Agent，而不再只是对话副驾驶。

主要工作：

1. **工作区容器与生命周期**：按用户/任务创建独立工作区容器和持久化卷，提供创建、启动、
   停止、重启、升级、删除与回收；与平台询问 AI 的 OpenCode 实例、配置目录、数据目录完全分离。
2. **Console 入口与代理**：AI 助手入口、工作区列表和状态、原生 Agent UI/终端代理；
   容器端口不直接暴露，访问统一经平台鉴权和代理。
3. **Agent 运行与配置锁定**：首期支持单个 OpenCode 工作区/实例并保留原生 CLI、UI 和会话；
   使用受控配置 + policies 锁定 provider、MCP、技能和插件，后续通过 Agent Profile/适配器
   接入 Codex、Claude 等。
4. **模型网关/受限模型访问**：统一管理模型供应商、密钥、模型目录和配额；工作区只拿受限
   令牌或代理地址，不直接持有真实模型密钥。
5. **平台 MCP 与技能共享**：工作区通过用户级令牌调用平台 MCP 工具子集，继续遵守写操作
   审批和 AppHub 服务端校验；平台技能按 Agent 格式只读注入，用户自定义技能按用户隔离。
6. **安全与审计**：工作区资源限制、网络/文件边界、多用户隔离、命令/工具审计、异常回收；
   不影响询问 AI 的可用性和配置。

阶段二暂不做：统一多 Agent 聊天运行时、统一 Agent 协议、跨用户共享工作区、完整计费体系，
以及把平台管理员凭据或宿主机 Docker/SSH 权限交给工作区容器。

### 8.3 阶段三：多 Agent 扩展

- 工作区容器按用户/任务隔离；
- 通过 Agent 包/profile 接入 Codex、Claude 等，不依赖单一 Agent 类型；
- 如确有统一多 Agent 对话需求，再为有稳定 API 的 Agent 增加适配器或 ACP；
  不提前建设统一协议。

### 8.4 验收标准

- 当前 AI 读写路径不启动 CLI 子进程；MCP 工具参数、读写声明和风险元数据完整且契约稳定。
- 默认 `ask` 模式下写操作必须经用户批准，模型不能自行批准或声称成功；`auto` 仅在用户
  显式选择后生效。权限回复（允许一次 / 本对话内始终允许 / 拒绝）与 SSE 事件一致。
- 两个用户不能读取、审批、停止或删除对方会话及权限请求。
- 读工具只返回当前用户有权查看的脱敏数据，不泄露环境变量、密钥、原始日志或内部 IP。
- OpenCode 不可用不影响平台其他功能；多轮、流式、停止、历史恢复和中英文文案正常。
- 新工具/新 Agent 接入不改变询问 AI 现有页面和接口，回归测试通过。

## 9. 风险与待确认事项

| 风险/事项 | 影响 | 处理建议 |
| --- | --- | --- |
| 全平台写操作风险不一致 | 卸载、恢复、删除、升级等操作破坏性高 | 当前卸载默认保留数据且始终人工审批；其他 R3 继续默认关闭并按风险分级 |
| `auto` 权限模式潜在误操作 | 用户开启自动批准后模型可直接执行写工具 | 仅低/中风险工具可自动批准；后续 R3 不进入自动模式，UI 明确提示 |
| 审计查询入口尚未开放 | 审计已写入 `ai_audit_log`，但缺少查询 API/UI 和保留策略 | 后续增加审计查询接口、保留周期和导出能力 |
| OpenCode 与 MCP 版本变化 | 工具权限、事件或配置格式变化 | 固定版本、契约测试、升级前验证 |
| 原生 Agent UI 设置无法锁定 | 用户修改供应商/技能导致配置漂移 | 系统配置只读 + `policies`；不支持的 Agent 走独立模式 |
| 多 Agent 统一 UI 成本高 | 各 Agent API 和交互差异大 | 先保留原生 UI/终端，不先自研统一聊天 |
| 模型协议与订阅认证差异 | Claude/Codex 等模型接入不一致 | 模型网关支持多协议；明确原生账号与平台模型模式 |
| 工具数量增长 | 上下文膨胀、误调用 | 任务级工具、命名空间/Code Mode、领域 Skill 和评测矩阵 |

## 10. 后续决策点

- 高风险写操作的具体开放范围（卸载、恢复、删除、升级、用户管理）及强确认方式。
- 工作区容器和 AI 助手多 Agent 的入口形态（统一 UI 或原生 UI/终端）。
- 模型网关作为独立服务的引入时间。
- 多用户角色和资源权限模型的细化（普通用户、管理员、只读角色）。
- `ai_audit_log` 的数据保留周期、查询权限和导出方式。
- 异步写任务（安装、重部署、备份恢复）的任务状态和取消接口。

## 11. 参考文档

- [OpenCode 配置](https://opencode.ai/docs/config/)
- [OpenCode 权限](https://opencode.ai/docs/permissions/)
- [OpenCode Policies](https://opencode.ai/docs/policies/)
- [OpenCode Skills](https://opencode.ai/docs/skills/)
- [OpenCode MCP](https://opencode.ai/docs/mcp-servers/)
- [Cloudflare Agent Lee](https://developers.cloudflare.com/agent-lee/)
- [Cloudflare Sandbox Coding Agents](https://developers.cloudflare.com/sandbox/coding-agents/)
- [Websoft9 系统架构](architecture.md)
- [Websoft9 CLI 实施设计](cli-implementation-design.md)
