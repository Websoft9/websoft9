---
title: 'V3 Appstore 选包与安装'
type: 'feature'
created: '2026-12-15'
status: 'draft'
context: []
---

<frozen-after-approval reason="human-owned intent">

## Intent

**Problem:** 新装只读根模板；Oracle 子包与 InfluxDB 版本拓扑无法正确安装。安装页还依赖临时 `access` 投影和写死的端口默认值。

**Approach:** 先按来源、应用、发行版、版本解析有效 V3 包，再让清单、预览、预拉、预检与部署使用一致的结果。

## Boundaries & Constraints

**Always:** 在现有未提交代码上增量修改。新装只消费 `services`；保留 `access-types.json`、实例访问管理及 `access` 之前旧实例的原路径。

**Ask First:** 启用正式库、发布或迁移既有实例。

**Never:** 保留过渡 `access` 格式的兼容分支，或用同名新版模板覆盖旧实例配置。域名建议按端口提供，不因建议自动创建域名；不用 `kind` 筛掉访问或凭证行。

## I/O & Edge-Case Matrix

| 场景 | 输入 | 预期 | 失败处理 |
| --- | --- | --- | --- |
| InfluxDB | `community/3-core` | 使用版本 Compose、`.env`、资源及完整 `versionServices`，只显示 8181 | 不回退到根 8086 |
| Oracle | 切换已发布发行版 | 版本清单随子包更新；根据发行版解析同名 `latest` | 非法组合在启动任务前拒绝 |
| Kong | 8002 域名、8001 直连 | 保留各组 `public` 默认值；8001 写入自己的 API URL | 无可达地址不伪造链接 |
| 旧实例 | `access` 之前的已装实例 | 继续用保存的部署配置操作 | 不自动接管或迁移 |

</frozen-after-approval>

## Code Map

- `apphub/src/services/service_package.py` -- 解析有效包、渲染端口和地址绑定。
- `apphub/src/services/common_check.py`, `apphub/src/services/app_manager.py`, `apphub/src/api/v1/routers/app.py` -- 官店与本地预检、预留、执行。
- `apphub/src/services/image_prewarm.py` -- 按同一发行版与版本解析镜像。
- `docker/scripts/platform-sync-runtime-assets.py`, `apphub/src/services/local_app_store.py` -- 清单识别子包及有效版本。
- `console/src/features/app-store/app-store-page.tsx`, `console/src/features/app-store/use-app-store-apps.ts` -- 发行版联动和 V3 端口表。
- `apphub/src/services/app_access_manager.py` -- 实例访问与旧路径回归边界。

## Tasks & Acceptance

**Execution:**
- [ ] `apphub/src/services/service_package.py` -- 实现纯选包、有效模板读取及逐端口地址解析。
- [ ] `apphub/src/api/v1/routers/app.py`, `apphub/src/services/common_check.py`, `apphub/src/services/app_manager.py`, `apphub/src/services/image_prewarm.py` -- 共用选包结果，保持现有安装 API。
- [ ] `docker/scripts/platform-sync-runtime-assets.py`, `apphub/src/services/local_app_store.py` -- 识别发行版索引，去掉过渡格式入口。
- [ ] `console/src/features/app-store/app-store-page.tsx`, `console/src/features/app-store/use-app-store-apps.ts` -- 发行版置于应用版本上方，移除派生 `app.access` 与写死默认值，切换时清理旧输入。
- [ ] `apphub/tests/test_service_package.py`, `apphub/tests/test_local_app_store.py`, `apphub/tests/test_image_prewarm.py`, `apphub/tests/test_appstore_manifest_builder.py`, `apphub/tests/test_app_access_manager.py` -- 覆盖矩阵及两条安装 API。

**Acceptance Criteria:**
- 给定未正式发布的 V3 测试产物，当通过隔离环境的官店同步、激活和安装入口时，实际部署与预览同版；环境不具备时明确记录未验收项。
- 给定多发行版或多版本，当用户改选时，只使用新选择所支持的入口、参数和镜像。
- 给定旧实例，当新版库刷新后管理该实例时，启停、重建、访问和改域名仍走原路径，未请求的配置不变。

## Spec Change Log

## Verification

- `cd apphub && .venv/bin/python -m pytest tests/test_service_package.py tests/test_local_app_store.py tests/test_image_prewarm.py tests/test_appstore_manifest_builder.py tests/test_app_access_manager.py` -- 聚焦回归通过。
- `cd console && npx tsc --noEmit -p tsconfig.app.json` -- 类型检查通过。
- 隔离 dev 环境验证实际官店安装和 Oracle 表单联动，不改现有应用。