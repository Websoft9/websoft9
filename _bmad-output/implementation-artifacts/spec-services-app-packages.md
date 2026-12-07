---
title: 'Services 应用包迁移基线'
type: 'feature'
created: '2026-12-04'
status: 'done'
baseline_commit: '8ee28ffff6a8f92bef2ef6dac9f5b394f92f7edd'
context: []
---

<frozen-after-approval reason="human-owned intent">

## 目标与范围

从更新后的 `origin/main` 建立独立分支。以本地 `dev` 为界面和通用能力的参考，不整体合并，也不继承开发期 `access` 数组的包解析、分流和试验安装入口。正式 release 旧实例继续使用原有行为，不做数据迁移。

首批迁移与包格式无关的域名检查、端口推荐及冲突判断，再迁移「我的应用」和安装界面的布局、交互和文案。没有正式 API 的动作先不接通，不用模拟成功掩盖依赖。`services` 安装器和运行态接入另行实现。

**始终遵守：** 不修改 `dev` 或 `main`，不提交、不推送、不替换当前运行容器；不引入过渡数组适配。

**先确认：** 是否纳入本地商店重载、损坏 Stack 修复或发布构建改动，分别按缺陷和测试评估，不随迁移合入。

## 行为矩阵

| 场景 | 预期 |
| --- | --- |
| 安装前检查已绑定域名 | 识别占用；DNS 不可用时不把诊断失败当成抢占校验通过 |
| 推荐 TCP/UDP 宿主机端口 | 排除已占用和用户已选的同协议端口；兼容未指定协议的旧调用 |
| 正式 release 已安装实例 | 域名、端口、凭据和数据库访问行为与 main 一致 |
| 新布局对应接口尚未接入 | 保留既有可用操作，不发出对废弃接口的请求 |

</frozen-after-approval>

## 代码范围与任务

- [x] `apphub/src/api/v1/routers/domains.py`、`apphub/src/services/domain_check.py`、`apphub/src/services/dns_client.py`：从 `dev` 选择性迁移域名占用和 DNS 诊断，验证路由、输入边界及代理记录匹配。
- [x] `apphub/src/services/port_allocator.py`、`apphub/src/api/v1/routers/ports.py`：迁移协议感知及推荐排除；沿用 main 的安装任务来源，不移植旧冻结计划的存储与分流。
- [x] `apphub/src/services/app_database_manager.py`：保留正式旧版路径。记录可复用的规则：已部署 Compose 缺少原内置库且外接连接配置有效；等 `services.providers` 接入后按实例实际配置应用，不移植数组时期的声明适配。
- [x] `console/src/features/my-apps/my-app-access-panel.tsx`、`console/src/features/my-apps/my-app-detail-page.css`、`console/src/features/app-store/app-store-page.tsx`：迁移独立凭据弹窗与安装域名占用提示，继续使用 main 的正式接口或本批已验证的通用接口。按服务分组的界面待 `services` 数据和操作接口就绪。

## 独立能力评估

- 冻结产物、并发资源预留及失败清理值得用于 `services` 新安装器，但不整段移植旧安装计划。
- 一次性服务成功退出的判定复用到新部署流程；不贸然放宽正式旧版部署检查。
- 本地重载和损坏 Stack 修复属于独立功能，拆开验证；应用库 schema 3 与镜像打包修复，仅在目标制品或构建验证确实需要时单独引入。

## 验收

- 给定 main 的安装 API，迁移以后旧包可正常安装，且没有新增开发期专用安装入口。
- 给定 TCP/UDP 占用和 DNS 失败样本，后端单测能分别确认占用判断与诊断降级。
- 给定正式旧实例和 `dev` 的视觉参考，旧操作仍可用，表格和弹窗在桌面及移动布局不重叠。

## 验证

- 在 AppHub 跑域名、DNS、端口和受影响的正式旧包回归测试。
- 在控制台跑类型检查、i18n 校验及相关界面用例；对照 `dev` 验证桌面和移动布局。
- 检查最终差异不包含 `access` 数组安装分支、无关配置或 `dev` 分支变动。

本批验证：AppHub 120 项、控制台 57 项单测通过；构建和 i18n 检查通过。Playwright 用模拟访问 API 验证了 1440px 和 390px 凭据弹窗；未连接真实平台执行安装。按服务分组的界面与数据库适配留到 `services` 接入。

## Suggested Review Order

- 域名占用和诊断入口。
	[domains.py:27](../../apphub/src/api/v1/routers/domains.py#L27)
- 按协议推荐端口，继续支持旧调用。
	[port_allocator.py:88](../../apphub/src/services/port_allocator.py#L88)
- 安装提交前显示已确认的域名冲突。
	[app-store-page.tsx:2008](../../console/src/features/app-store/app-store-page.tsx#L2008)
- 凭据弹窗继续使用旧访问数据。
	[my-app-access-panel.tsx:1285](../../console/src/features/my-apps/my-app-access-panel.tsx#L1285)
- 覆盖协议隔离及排除项。
	[test_port_allocator.py:4](../../apphub/tests/test_port_allocator.py#L4)

## Caddy 试点结果

- 以上游 `docker-library` 的 `f8c9cb8b` 为验证样本。AppHub 暂只支持该 Caddy 单服务 HTTP 合同，其他 `services` 包和开发期 `access` 数组不会进入旧安装器。
- 仅域名安装不发布宿主机端口；显式提交 `W9_HTTP_PORT_SET` 才发布到容器 `80/tcp`，直连安装必须显式提供该端口。代理始终转发到平台网络上的实例容器名和 `80/tcp`。
- 部署以复制到工作目录的包为准，保存原始服务声明和渲染后的 Compose 到实例仓库。官方同步支持 library schema 3，并验证 `accessTypes` 字典和应用索引；不以清单 schema 判定单个包格式。
- 模拟集成验证 Gitea、Portainer 和网关调用及网关失败回滚。隔离 Docker 验证真实包无宿主机绑定且可从同网络访问并返回 `Hello, Caddy!`。没有替换或改动现有平台实例。
- 新版安装弹窗使用 `service_install` 清单字段。正式旧包保留原入口，开发期 `access` 数组和未支持的 `services` 包不展示可用安装入口。
- 将固定 Caddy 包发布到独立本地商店后，通过新版前端预览向真实 dev 后端提交仅域名安装。实例在 `websoft9` 网络运行，无宿主机端口绑定；真实网关按测试域名返回 `Hello, Caddy!`。验收实例已通过安装平台卸载，容器、卷和域名路由均已清除，本地试点包保留。
- 运行中的 dev 镜像尚未包含新版前端和本地清单构建器。官方商店的已发布 dev 模板仍是过渡期 `access` 数组；通用 `services` 渲染、WordPress 外接数据库及实例服务分组展示仍待接入。