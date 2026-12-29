# Websoft9 平台 AI 与 AI 助手架构设计

| 项目 | 内容 |
| --- | --- |
| 文档版本 | 1.1 |
| 文档状态 | 评审稿 |
| 日期 | 2026-12-29 |
| 适用范围 | Websoft9 Console、AppHub、平台 AI（询问 AI）、AI 助手（多 Agent 工作区） |
| 关联文档 | [系统架构设计](architecture.md)、[CLI 实施设计](cli-implementation-design.md) |

## 修订记录

| 版本 | 日期 | 变更说明 |
| --- | --- | --- |
| 1.0 | 2026-12-29 | 基于平台 AI 与多 Agent 架构讨论整理；替代 2026-12-24 只读首版方案 |
| 1.1 | 2026-12-29 | 补充 AppHub/Portainer/Gitea/NPM 组件 Provider 能力层及能力汇总边界 |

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

- 平台内置询问 AI：入口、会话、领域工具、MCP 接入、写操作确认、审计。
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
  A --> S[Ask AI 服务<br/>会话 / 操作确认 / 审计]
  S --> O[平台 OpenCode<br/>websoft9，Websoft9 容器内无头服务]
  O --> M[平台 MCP Server（本地 stdio）<br/>AppHub / Portainer / Gitea / NPM Provider]
  S --> D[(ai-assistant.sqlite<br/>会话 / 待确认操作 / 审计)]

  M --> T[AppHub 领域服务<br/>应用 / 应用商店 / 概览]
  M --> PT[Portainer API<br/>容器 / Stack / 镜像 / 网络]
  M --> GT[Gitea API<br/>仓库 / 文件 / 分支 / 提交]
  M --> NP[NPM API<br/>代理 / 证书 / 重定向 / Stream]

  subgraph FUTURE[后续 AI 助手]
    U[用户工作区容器<br/>OpenCode / Codex / Claude]
    N[原生 UI / 终端]
    G1[模型网关]
    U --> N
    U --> G1
    U --> M2[平台 MCP Server<br/>按用户令牌访问]
    M2 --> T
    M2 --> PT
    M2 --> GT
    M2 --> NP
  end
```

### 3.3 组件职责

| 组件 | 职责 |
| --- | --- |
| Console | 统一聊天入口、页面上下文、操作确认卡片、工作区入口 |
| AppHub | 身份和权限、会话归属、操作确认、审计和产品 API；不在 AppHub 重复封装全部组件 API |
| 平台 OpenCode | 运行平台内置 `websoft9` Agent，无头模式，不暴露原生 UI |
| 平台 MCP Server | 统一工具出口；内部按 AppHub、Portainer、Gitea、NPM Provider 组织任务级工具 |
| 组件 Provider | 直接封装对应组件 API，提供参数校验、资源映射、风险声明和脱敏；不开放原始 API |
| Portainer / Gitea / NPM | 作为 Websoft9 内置能力提供者，保存各自资源和配置 |
| 模型网关（后续） | 统一模型供应商、密钥、配额和审计，容器只拿受限令牌 |
| 用户工作区容器（后续） | 按用户/任务隔离运行 Coding Agent，保存工作区和原生会话 |

### 3.4 关键数据流

**读流程**

1. 用户在 Console 提问，AppHub 创建或复用当前用户会话。
2. OpenCode 按需调用平台 MCP 读工具。
3. MCP Provider 根据当前用户和工具声明，调用 AppHub 领域服务或对应组件 API，返回裁剪、脱敏后的结果。
4. 模型基于工具结果回答，AppHub 通过 SSE 转发文本和状态事件。

**写流程**

1. 模型调用写工具，AppHub 只校验并生成待确认操作，不执行。
2. Console 显示确认卡片，用户确认或取消。
3. AppHub 再次校验权限和目标状态，调用对应 Provider 或领域服务执行。
4. 操作状态和结果回填会话并写入审计。

### 3.5 当前实现与目标架构

当前询问 AI 使用自定义 Console 聊天 UI 和无头 OpenCode，上下文由 AppHub 通过
CLI 预取后拼成 `<websoft9_context>` 注入；三个内置 Skill 仅用于分析和回答。
该实现可作为过渡，但无法支持完整平台能力、按需查询和受控写入。

目标架构保留现有入口、会话归属和 SSE，新增平台 MCP 工具出口与组件 Provider；
读操作改为按需工具调用，写操作走待确认流程。当前 `AiContextBuilder` 的清洗逻辑
可复用为工具实现，但写操作不得通过 CLI 或 shell 执行。AppHub 已有组件 Manager 可被
Provider 复用，但不要求把 Portainer、Gitea、NPM 的全部 API 在 AppHub 再封装一遍。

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

| 风险等级 | 含义 | 确认策略 |
| --- | --- | --- |
| R0 只读 | 查询状态、列表、摘要、脱敏日志 | 无需确认 |
| R1 低风险 | 可逆、影响小，如启动应用、修改名称 | 普通确认卡片 |
| R2 中风险 | 可能中断服务或修改对外配置，如停止、重启、域名/端口、代理 | 确认卡片展示影响与参数，异步操作跟踪状态 |
| R3 高风险 | 删除/恢复/覆盖数据、升级平台、修改安全/用户配置 | 管理员权限 + 强确认（如输入目标名称），默认策略可关闭 |

#### 4.2.2 完整能力矩阵

| 能力域 | 只读工具（示例） | 写工具（示例） | 主 Skill | 风险与控制 |
| --- | --- | --- | --- | --- |
| 平台运行 | `platform.overview`、`platform.services`、`platform.logs` | 诊断、查询、导航为主；不直接改系统 | `platform-overview` | R0；日志裁剪脱敏 |
| 应用生命周期 | `apps.list`、`apps.get`、`apps.diagnose`、`apps.catalog`、`apps.available` | `apps.install`、`apps.redeploy`、`apps.start`、`apps.stop`、`apps.restart`、`apps.uninstall`、`apps.cancel_install` | `myapps` | R1–R3；安装/重部署异步；卸载清理 R3 |
| 应用接入与网络 | `app_access.get`、`app_access.domains`、`app_access.ports`、`app_access.certs`、`app_access.php`、`app_access.fields`、`app_repo.files`、`network.domain_check`、`network.port_check`、`proxy.list` | `app_access.update`、`app_access.domains_update`、`app_access.ports_update`、`app_access.root_url_update`、`app_access.certs_add`、`app_access.php_migrate`、`app_access.fields_update`、`app_repo.write`、`proxy.create`、`proxy.update`、`proxy.delete` | `app-access` | R2–R3；域名/代理/证书变更需影响提示；仓库写文件 R3 |
| 应用商店 | `appstore.search`、`appstore.info`、`appstore.catalog`、`appstore.local`、`appstore.sync_status` | `appstore.sync`、`appstore.reload`、`appstore.local_refresh`、`appstore.install` | `appstore` | R1–R2；同步/安装异步 |
| Compose 应用 | `compose.list`、`compose.get`、`compose.content` | `compose.start`、`compose.stop`、`compose.restart`、`compose.redeploy`、`compose.update_content`、`compose.delete` | `compose-apps` | R1–R3；内容变更/删除强确认 |
| 数据库与备份 | `databases.list`、`databases.app_list`、`databases.external_test_result`、`backups.list` | `databases.external_test`、`backups.create`、`backups.restore`、`backups.delete` | `databases-backup` | R1–R3；恢复/删除 R3 且异步 |
| 计划任务 | `scheduled_tasks.list`、`scheduled_tasks.runs`、`scheduled_tasks.log` | `scheduled_tasks.create`、`scheduled_tasks.update`、`scheduled_tasks.toggle`、`scheduled_tasks.run`、`scheduled_tasks.delete`、`scheduled_tasks.prewarm` | `scheduled-tasks` | R1–R2；执行异步 |
| 文件与卷 | `files.volumes`、`files.tree`、`files.read`、`app_repo.files` | `files.write`、`files.move`、`files.copy`、`files.delete`、`files.attributes` | `files-volumes` | R2–R3；默认只读，写/删需强确认 |
| 平台设置与升级 | `settings.summary`、`settings.get`、`settings.gateway`、`settings.smtp`、`settings.mirrors`、`upgrade.status`、`upgrade.logs` | `settings.update`、`settings.gateway_apply`、`settings.smtp_test`、`settings.mirrors_update`、`upgrade.check`、`upgrade.prepare`、`upgrade.apply`、`upgrade.retry` | `platform-settings` | 管理员；R2–R3；升级异步 |
| 用户与访问安全 | `users.list`、`host_access.profiles`、`host_access.sftp_status` | `users.create`、`users.update`、`users.disable`、`host_access.update`（全部 R3，默认关闭或仅引导） | `accounts-security` | 管理员 + 强确认；不返回密码、密钥和私钥 |

说明：表格中的工具名为任务级能力示例，实际 MCP 工具名由命名空间规范化；同一域
可按需要拆分或合并，但必须保持能力覆盖和风险元数据。

#### 4.2.3 内置组件能力汇总

三个内置组件通过 MCP 组件 Provider 直接封装；以下为任务级能力范围，最终以能力
清单为准。并非所有组件 API 都开放给模型。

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
- **统一治理**：组件 Provider 使用组件服务凭据但不交给模型；写操作仍走 AppHub
  待确认、权限复核和审计；对象必须映射到平台用户可访问的资源。

#### 4.2.4 覆盖规则与限制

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

- **Tool** 解决“能查什么、能做什么”：参数 schema、权限、风险、确认、异步状态、
  领域服务调用。
- **Skill** 解决“什么时候做、怎么做、怎么回答”：领域分析方法、工具组合顺序、
  判断标准、输出格式和风险提示。
- Skill 按能力域/任务划分（当前约 10 个，与能力矩阵的主 Skill 对应），不按工具
  划分；简单查询由工具描述完成。
- Skill 不负责授权，不能替代工具层的权限校验和写操作确认。
- Skill 可以版本化并共享给其他 Agent，但需按运行时格式打包或转换（详见第 7 节）。

### 4.4 MCP 接入方案

- 使用**本地 stdio MCP Server**，不做 OpenCode 专用插件；按 Provider 分为
  AppHub、Portainer、Gitea、NPM 四类工具模块。
- MCP Provider 是统一能力出口：AppHub Provider 调领域服务，组件 Provider 直接调
  Portainer/Gitea/NPM API；AppHub 只负责用户身份、会话、确认和审计，不重复封装组件
  的全部 API。
- OpenCode 通过会话上下文中的 `sessionID` 调用 MCP；MCP/AppHub 根据会话映射得到
  当前用户，不信任模型传入的身份参数。
- MCP Server 不对外监听，不开放公网端口；后续供用户工作区容器使用时，改为按用户
  受限令牌鉴权。
- 读工具直接返回裁剪后的结构化数据；写工具只创建待确认操作，执行 API 不注册为
  MCP 工具，确认后由 AppHub 调度对应 Provider 执行。
- MCP 引入一次本地转发，但只影响工具调用，不影响普通对话和模型流式输出；需要设置
  超时、错误映射和大小限制。

### 4.5 写操作确认机制

操作流程：

```text
模型调用写工具
→ AppHub 校验参数、用户权限、目标资源
→ 创建 pending_action，返回等待确认
→ Console 显示确认卡片（操作、目标、参数、影响、风险）
→ 用户确认或取消
→ AppHub 再次校验权限与目标状态
→ 调用 AppHub 服务或对应组件 Provider 执行
→ 记录结果/任务 ID，并回填会话
```

状态：`pending → confirmed → executing → succeeded / failed`，另有
`cancelled / expired / conflict`。

必须满足：

- 操作带过期时间、幂等键，只能执行一次；
- 执行前重新检查权限、目标状态和参数，目标变化时返回冲突并要求重新确认；
- 异步安装、重部署、备份恢复等返回任务 ID，未完成前不得报告成功；
- 记录操作者、会话、工具、目标、参数摘要、结果和时间；
- 支持只读模式；模型不能自行确认，确认只能由已登录用户操作；
- 前端支持确认卡片、状态卡片和历史还原。

### 4.6 OpenCode 配置与权限隔离

- 平台 OpenCode 使用系统级只读配置（Linux `/etc/opencode`）和 `policies` 硬限制。
- 全局默认 `deny`，只允许平台 MCP 工具；禁用 shell、文件编辑、外部目录访问、
  webfetch、websearch 和用户插件。
- OpenCode 原生权限询问不用于平台写操作；写操作统一由 AppHub 待确认流程控制。
- 如果 AI 助手允许用户修改模型、技能或 Agent 配置，询问 AI 与 AI 助手必须使用
  独立的 OpenCode 实例和配置/数据目录；不能共享可写配置。
- OpenCode 服务仅监听本机/内部网络并启用内部认证，不授予 Docker Socket 或平台密钥。

### 4.7 API 与前端交互

- 保持 `/api/ai/chat` 和现有会话接口；Console 只访问 AppHub `/api/ai/*`。
- 新增操作接口：
  - `POST /api/ai/actions/{id}/confirm`
  - `POST /api/ai/actions/{id}/cancel`
  - `GET /api/ai/actions/{id}`
- SSE 增加 `action.required`、`action.updated` 事件；
- 前端 `use-ai-chat` 接收操作事件，`ai-chat` 展示确认和状态卡片；历史加载时按会话
  还原操作记录；
- 错误统一返回本地化错误码，不暴露技术堆栈、密钥或内部路径。

### 4.8 数据模型与审计

在现有 `ai-assistant.sqlite` 中扩展（当前 schema v5）：

| 数据 | 关键字段 | 说明 |
| --- | --- | --- |
| `ai_pending_actions` | `id`、`session_id`、`owner_id`、`tool_name`、`target`、`params`、`risk_level`、`status`、`idempotency_key`、`task_id`、`expires_at`、`result` | 待确认操作和执行结果 |
| `ai_action_audit` | `id`、`owner_id`、`session_id`、`action_id`、`tool_name`、`summary`、`status`、`error_code`、`created_at` | 工具调用和操作审计 |

会话归属仍保存在 `ai_sessions`；OpenCode session ID 仅用于运行时映射，不直接暴露给
前端。删除会话或重建会话时清理关联的待确认操作和临时数据。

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
  子集，写操作仍由平台确认和审计。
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
- 询问 AI 的写操作和平台设置类操作按管理员/普通用户角色区分。
- 模型参数不能指定其他用户或资源的归属。

### 6.2 凭据与工具安全

- 模型密钥不进入容器、提示词和日志；由模型网关统一持有和注入。
- MCP 工具使用当前用户受限令牌，禁止共享全局管理员令牌。
- 询问 AI 禁止 shell、文件编辑、Docker Socket 和任意命令执行。
- 用户 Agent 的代码执行只发生在工作区容器内，受文件、网络和资源限制。
- 写操作必须经过服务端校验、用户确认、幂等和审计，不能依赖提示词约束。

### 6.3 数据隔离与审计

- 询问 AI 共用平台无头服务时，通过平台会话归属做逻辑隔离；禁止直接暴露 OpenCode API。
- 用户 Agent 使用按用户/工作区隔离的容器和数据卷；快照、临时目录和预热池不能跨
  用户复用。
- 工具输出执行字段裁剪、脱敏和大小限制；不返回密码、密钥、完整环境变量和原始日志。
- 记录会话、模型、工具、操作和错误审计；删除会话/工作区时清理关联数据。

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
- 工具注册表、会话归属、操作状态机建立契约测试；每个能力域至少有一组评测用例。
- OpenCode 升级先验证工具权限、MCP、技能加载、会话恢复和流式事件。
- 新 Agent 或新领域上线不改变询问 AI 的接口和默认行为，避免大面积回归。

## 8. 实施计划与验收

### 8.1 阶段一：平台 AI（当前）

1. 建立完整能力矩阵和工具注册/执行层，接入本地 stdio MCP 读工具。
2. 锁定平台 OpenCode：只允许平台 MCP 工具，禁用原生危险工具。
3. 增加 `ai_pending_actions`、审计、确认/取消 API 和前端确认卡片。
4. 按风险接入写操作：先启停/重启等中低风险操作，再接入安装/重部署异步任务；
   高风险操作默认关闭或强确认。
5. 补齐领域 Skill、权限、过期、幂等、冲突、只读模式和回归测试。

### 8.2 阶段二：AI 助手最小可用

- 单个 OpenCode 工作区容器，与询问 AI 实例和配置隔离。
- Console 提供入口/代理和原生 UI/终端，不自研多 Agent 对话。
- 中央 MCP 工具、技能和模型配置注入，用户不需要在每个 Agent 重复配置。

### 8.3 阶段三：多 Agent 扩展

- 工作区容器按用户/任务隔离；
- 通过 Agent 包/profile 接入 Codex、Claude 等，不依赖单一 Agent 类型；
- 如确有统一多 Agent 对话需求，再为有稳定 API 的 Agent 增加适配器或 ACP；
  不提前建设统一协议。

### 8.4 验收标准

- 每个平台能力域有明确的读工具或排除说明；所有工具参数、权限和风险元数据完整。
- 写操作必须用户确认，模型不能自行执行或声称成功；操作具备幂等、过期和冲突处理。
- 两个用户不能读取、停止或删除对方会话和操作。
- 读工具只返回当前用户有权查看的脱敏数据。
- OpenCode 不可用不影响平台其他功能；多轮、流式、停止和历史恢复正常。
- 新工具/新 Agent 接入不改变询问 AI 现有页面和接口，回归测试通过。

## 9. 风险与待确认事项

| 风险/事项 | 影响 | 处理建议 |
| --- | --- | --- |
| 全平台写操作风险不一致 | 卸载、恢复、删除、升级等操作破坏性高 | 按风险分级，默认关闭高风险自动执行，强确认或管理员开启 |
| OpenCode 与 MCP 版本变化 | 工具权限、事件或配置格式变化 | 固定版本、契约测试、升级前验证 |
| 原生 Agent UI 设置无法锁定 | 用户修改供应商/技能导致配置漂移 | 系统配置只读 + `policies`；不支持的 Agent 走独立模式 |
| 多 Agent 统一 UI 成本高 | 各 Agent API 和交互差异大 | 先保留原生 UI/终端，不先自研统一聊天 |
| 模型协议与订阅认证差异 | Claude/Codex 等模型接入不一致 | 模型网关支持多协议；明确原生账号与平台模型模式 |
| 工具数量增长 | 上下文膨胀、误调用 | 任务级工具、命名空间/Code Mode、领域 Skill 和评测矩阵 |

## 10. 后续决策点

- 高风险写操作的具体开放范围（卸载、恢复、删除、升级、用户管理）。
- 模型网关作为独立服务的引入时间。
- AI 助手是否引入统一多 Agent 对话，还是长期保留原生 UI/终端。
- 多用户角色和资源权限模型的细化（普通用户、管理员、只读角色）。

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
