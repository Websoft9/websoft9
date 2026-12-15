---
title: 'Services 试点安装与访问修复'
type: 'bugfix'
created: '2026-12-07'
status: 'done'
baseline_commit: '867907e5'
context: []
---

<frozen-after-approval reason="human-owned intent">

## 目标与边界

修复真实 WordPress 安装暴露的实例标识、网络、访问地址和展示问题。沿用现有文件和安装入口；不改正式旧包、过渡数组、profile、暂缓的通用主服务算法或 Appstore 上游。不改造数据库变量契约，不迁移现有实例，也不触碰已有数据库。

| 场景 | 预期 |
| --- | --- |
| 新版试点安装 | 用已校验包的 `name` 加 `_` 和五位随机码生成实例 ID；本地和官方入口一致，旧包保留自定义前缀。 |
| WordPress 生成 Compose | `container_name` 紧跟 `image`。两个服务只使用外部默认网络 `websoft9`，不引用 `W9_NETWORK`，不生成 `gateway` 或 `database`。数据库容器使用实例专属名称，应用绑定指向该名称；未选择发布数据库端口时不生成宿主机映射。 |
| WordPress 绑定地址 | 直连用请求中确认的主机和宿主机端口生成完整 HTTP URL；代理使用实际公开域名与协议。两种模式均正确写入 `WP_HOME` 与 `WP_SITEURL`。 |
| 概览与访问 | 新版安装持久化不含凭据值的包名、版本和已选访问结果。概览与访问从实例元数据和 `services` 入口声明显示名称、版本、Web/管理入口及路径；没有新版数据的实例继续走原路径。 |
| 发布端口 | UI 继续使用现有可用端口推荐，API 使用已提交并校验的端口，不硬编码 `19080`、不在提交时偷偷改端口。 |

</frozen-after-approval>

## 任务与验收

- [x] `apphub/src/services/service_package.py`、`apphub/tests/test_service_package.py`：修复默认网络、专属数据库地址、字段顺序和 URL，分别验证直连和代理。
- [x] `apphub/src/services/app_manager.py`、`apphub/src/api/v1/routers/app.py`：跟踪创建使用正确的包目录和名前缀；复用实例元数据位置，持久化安装时选定版本及无凭据的访问信息。
- [x] `apphub/src/services/app_access_manager.py`：基于新版元数据显示入口；保留正式旧包的独立凭据、帮助和已有访问路径，并补现有测试。
- 给定用户手填实例名和一个新版包，安装实例仍以包名开头；给定正式旧包，自定义名前缀保留。
- 给定 dev 有既存 MySQL，用推荐端口真实安装新的 WordPress；新库无宿主机端口，页面进入初始安装向导，平台概览与访问返回正确数据。

## 验证

先跑 WordPress 渲染测试，再跑安装预检、安装执行、应用详情与访问回归。dev 验收只新增测试实例，不修改现有实例，不推送。

结果：164 项后端测试与控制台生产构建通过。dev 推荐端口 `9003`，新实例 `wordpress_n3uoj` 返回 WordPress 初始向导；Web 和 MySQL 均只接入 `websoft9`，MySQL 无宿主机端口；控制台浏览器可见 Web 和管理入口卡片。未执行 WordPress 初始化。

## Suggested Review Order

- [service_package.py](../../apphub/src/services/service_package.py)：Compose、网络和访问地址。
- [app_manager.py](../../apphub/src/services/app_manager.py)：实例命名与安装元数据。
- [app_access_manager.py](../../apphub/src/services/app_access_manager.py)：新版服务入口和旧包回退。
- [test_service_package.py](../../apphub/tests/test_service_package.py)：生成结果的聚焦回归。