---
title: 'Services 安装计划：版本与服务映射'
type: 'feature'
created: '2026-12-07'
status: 'done'
baseline_commit: '867907e5'
context: []
---

<frozen-after-approval reason="human-owned intent">

## 目标与范围

目前 Caddy、WordPress 安装试点按应用名分支。先实现一个无副作用的新版计划器：输入同一包快照的服务声明和 Compose、所选 edition、拟用实例 ID；输出主服务、容器名映射、镜像清单和版本变量。不创建容器、不写文件或生成密钥。

**始终遵守：** 正式旧包原路径不改；过渡 `access` 数组不适配，也不进入新版计划。只处理根 Compose；发现所选版本依赖覆盖文件则明确标为不支持，不误用根模板。新版不支持 profile，含 profile 声明的包不进入本批计划。

**先确认：** 任何上游 schema 变更、部署入口切换或线上环境更新。本批不新增 `primaryService` 字段，也不猜测多入口的主服务。

| 输入 | 预期 |
| --- | --- |
| WordPress `7.1`，实例 `wordpress-1uy84` | 主容器为 `wordpress-1uy84`，MySQL 为 `wordpress-1uy84-mysql`；只改业务镜像 tag，固定 MySQL 镜像不动。 |
| Dify，首项是内部 API，唯一 Web 入口为 `nginx` | 主服务为 `nginx`，不依赖声明顺序；`plugin_daemon` 的容器名后缀为 `plugin-daemon`，Compose 键不改。 |
| FFmpeg 无端口；Django 使用 `versionEnv` | 单服务 FFmpeg 自动选主；Django 返回版本变量赋值，固定底座镜像不变。不以端口或应用名推断版本。 |
| 多服务无明确唯一主入口；服务键归一化后重名；目标名超过 63 字符 | 拒绝并指出原因，不选择首项、不静默改名。 |
| 所选版本不在 `edition`、声明与 Compose 服务键不一致、出现 profile 或选定版本覆盖文件 | 返回具体不支持原因；不得降级走旧安装。 |

</frozen-after-approval>

## 代码位置与任务

- [x] `apphub/src/services/service_package.py` — 在现有试点旁增加可独立调用的计划构建逻辑；先解析版本与服务，再计算主服务、容器映射和最终镜像。保留试点调用方。
- [x] `apphub/tests/test_service_package.py` — 覆盖上表行为、tag 模板、原输入不被修改，以及打乱服务声明顺序仍得到同一主服务。

## 验收

- 给定相同输入，重复构建得到相同结果，不拉镜像、不写 `.env`，不解析或生成密钥。
- 给定现有正式旧包及两套试点，运行原测试时行为不变；新计划不会被误认为可部署。

## 后续接入顺序

先补齐数据库来源、参数和密钥规则，再算网络与访问。提交时复核并预留资源，冻结 Compose、`.env` 与代理目标；后台复用 Gitea、镜像拉取、Portainer、健康检查和回滚。过渡数组与 profile 均不纳入本次改造。

## 验证

批准并实现后，在 `apphub` 执行 `python3 -m pytest -q --no-cov tests/test_service_package.py tests/test_install_prechecks.py`。

结果：81 项通过；WordPress、Dify、Django、SQL Server 和 FFmpeg 的真实上游包均完成只读试算。

## Suggested Review Order

**计划入口**

- 检查根 Compose、选定版本和容器名映射。
	[service_package.py:63](../../apphub/src/services/service_package.py#L63)

- 公开 HTTP(S) 的 Web 或管理入口可成为主服务候选。
	[service_package.py:27](../../apphub/src/services/service_package.py#L27)

- 仅版本驱动的镜像改 tag；纯构建服务不列入拉取清单。
	[service_package.py:39](../../apphub/src/services/service_package.py#L39)

**行为验证**

- 从 WordPress 正常流程开始，再检查命名、版本和拒绝条件。
	[test_service_package.py:24](../../apphub/tests/test_service_package.py#L24)