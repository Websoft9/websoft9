---
title: 'Services 安装输入计划'
type: 'feature'
created: '2026-12-07'
status: 'done'
baseline_commit: '867907e5'
context: []
---

<frozen-after-approval reason="human-owned intent">

## 目标

把同一包快照的 `services`、数据库字典和密钥字典，连同模板变量名与提交项，编译为可验证的输入计划。输出数据库选择、待移除服务键、参数与绑定声明、按依赖排序的密钥任务；只输出名称、规则和引用，不带提交值或模板值。

## 边界

不调用、不修改主服务判定，容器名由后续阶段提供。正式旧包和试点不改，过渡 `access` 数组和 profile 不纳入。不生成密钥、不渲染最终 `.env`、不连接数据库或改 Compose；端口级绑定、URL 渲染、依赖清理和部署接入留到后续。上游契约或运行入口变更须先确认。

| 输入 | 预期 |
| --- | --- |
| WordPress 默认内置 MySQL | 采用字典驱动与端口、库和账号；服务同名配置覆盖整项列表。两个 `source: env` 密码变量各计划生成一次 24 字符密码；连接引用应用账号，不引用 root。 |
| WordPress 选外接 MariaDB | 仅接受声明允许的驱动；将 `mysql` 标记为待移除，不为其生成密码；保留服务项的消费者绑定，连接引用外接表单。 |
| Django 未选择可选外接库；Graylog 明确 `users: []` | 前者不覆盖模板连接配置；后者不继承 MongoDB 账号，仍计划无认证 URI 所需的主机、端口和库名引用。 |
| 安装参数和服务级绑定 | 校验必填值非空、拒绝未声明的提交项。保留 `${VAR}`；识别数据库、`{instanceId}`、`{service.<key>}` 引用，拒绝未知或已排除的服务引用。 |
| 显式密钥声明 | 使用新版字典的算法与默认值，允许兼容的 `length`、`bytes` 和 `prefix`；Fernet 固定 32 字节，JWT 仅 HS256，SHA-256 依赖 `from` 且输出固定。显式规则覆盖同名数据库隐式密码任务；字面密码不生成。 |
| 重复写入、未知规则、缺失引用或循环 | 返回带字段名的错误，不包含值；不同来源争写同一变量时拒绝，允许同一数据库变量的相同隐式任务合并。 |

</frozen-after-approval>

## 代码地图

- [service_package.py](../../apphub/src/services/service_package.py) 同时承载拓扑计划和输入校验；两者尚未接入实际部署流程。
- [install_secrets.py](../../apphub/src/services/install_secrets.py) 与 [secret_rules.py](../../apphub/src/services/secret_rules.py) 仍处理旧格式，不改变其字典契约。

## 任务与验收

- [x] `apphub/src/services/service_package.py`：在同一模块内编译数据库选择、绑定与密钥依赖。以服务键标识选择，未选择时优先使用声明的内置库。
- [x] `apphub/tests/test_service_package.py`：覆盖表中正反用例、Graylog 派生顺序、输入不变和计划中不泄露提交值。
- 给定相同快照与选择，重复编译应得到相同计划，不调用主服务判定或密钥生成器。
- 给定旧包和上一阶段试点，运行现有测试时行为不变。

## 规格变更记录

## 验证

在 `apphub` 运行 `python3 -m pytest -q --no-cov tests/test_service_package.py tests/test_install_prechecks.py`。

结果：99 项通过；WordPress 内置与外接、Graylog、Django、Dify、Supabase 均通过真实包只读试算。

## Suggested Review Order

- 入口只编译引用和任务，不接部署。
	[service_package.py:369](../../apphub/src/services/service_package.py#L369)
- 区分内置与外接，保留应用账号引用。
	[service_package.py:162](../../apphub/src/services/service_package.py#L162)
- 校验参数、绑定占位符和写入冲突。
	[service_package.py:256](../../apphub/src/services/service_package.py#L256)
- 合并密钥任务并按依赖排序。
	[service_package.py:329](../../apphub/src/services/service_package.py#L329)
- 从内置数据库用例开始审阅验收测试。
	[test_service_package.py](../../apphub/tests/test_service_package.py)