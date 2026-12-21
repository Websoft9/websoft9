# 安全扫描与整改记录

> 扫描日期：2026-12-21
> 扫描范围：当前仓库（分支 `feat/services-app-packages`，HEAD `2330f98c`）
> 扫描方式：静态代码与配置审查（只读）
> 说明：扫描时工作区干净，`main/dev` 等分支未发现相关修复，以下问题均处于待修复状态。

## 问题总览

| ID | 等级 | 问题 | 位置 | 状态 |
|---|---|---|---|---|
| SEC-01 | 高 | 媒体上传未限制类型/大小，`/media/` 无鉴权直出，可造成同源存储型 XSS | `apphub/src/media.py`、`docker/gateway/platform-gateway-routes.conf` | 待修复 |
| SEC-02 | 高 | 仓库内硬编码密钥（默认 `api_key`、微信 Webhook key） | `apphub/src/config/config.ini`、`apphub/src/config/system.ini` | 部分修复（新安装 `api_key` 已随机生成；Webhook 暂不处理） |
| SEC-03 | 高 | Docker socket 挂载 + 服务全 root + 临时特权容器，容器失陷即宿主 root | `docker/docker-compose.yml`、`docker/supervisord.conf`、`apphub/src/services/sftp_path_authorization.py`、`apphub/src/services/host_access.py` | 待评估 |
| SEC-04 | 中 | AppHub 监听 `0.0.0.0` 且 API Key 校验大面积跳过，同网段容器可绕过网关 | `docker/supervisord.conf`、`apphub/src/core/api_key_auth.py` | 部分修复（监听已收口到 `127.0.0.1`；跳过列表保留，相关路由已加登录校验） |
| SEC-05 | 中 | CORS 反射任意 Origin 且允许携带凭据 | `docker/gateway/platform-gateway-routes.conf`（`/w9deployment/`、`/w9git/`） | 待修复 |
| SEC-06 | 中 | 网关 `sub_filter` 将 Cookie 值未转义拼入内联脚本 | `docker/gateway/platform-gateway-routes.conf` | 待修复 |
| SEC-07 | 中 | 登录接口无失败计数/限速/锁定 | `apphub/src/services/product_auth.py` | 待修复 |
| SEC-08 | 中 | 缺少安全响应头，且 `/w9deployment/` 剥离上游 CSP/X-Frame-Options | `docker/gateway/default.conf`、`docker/gateway/platform-gateway-routes.conf` | 待修复 |
| SEC-09 | 中 | 供应链校验不足：Python 依赖未锁版本、安装脚本下载无校验、`curl \| sh` | `apphub/requirements.txt`、`install/install_docker.sh`、`scripts/docker-installer.sh` | 待修复 |
| SEC-10 | 低 | 提供 `enable_ssh_root.sh`，会开启 root 密码 SSH 登录 | `scripts/enable_ssh_root.sh` | 待修复 |
| SEC-11 | 低 | 本机 SSH 连接使用 `StrictHostKeyChecking=no` | `apphub/src/services/host_access_prepare.py` | 待修复 |
| SEC-12 | 低 | 特权辅助容器入参校验需持续确认（路径白名单、挂载范围） | `apphub/src/services/app_sftp_acl.py`、`apphub/src/services/app_sftp_prepare.py`、`apphub/src/services/app_sftp_account.py` | 待评估 |
| SEC-13 | 高 | 多个 `/api` 路由跳过 API Key 校验且缺少产品会话校验（#696 等） | `apphub/src/main.py`、`apphub/src/api/v1/routers/proxy.py`、`settings.py`、`app.py`、`appstore_sync.py`、`integrations.py` | 已修复（统一登录依赖），待集成验证 |

## 详细说明与最小修复建议

### SEC-01 媒体上传存储型 XSS（高）

- 现状：`media.py` 直接取上传文件名后缀拼接保存，无扩展名/类型/大小限制；`/websoft9/media` 同时被网关 `location ^~ /media/` 无鉴权提供，控制台页面无 CSP。上传 `.html`/`.svg` 后访问同源地址即可执行脚本。
- 修复建议：上传只允许图片白名单后缀（png/jpg/jpeg/gif/webp/ico）并限制大小；响应加 `X-Content-Type-Options: nosniff`；`/media/` 补基础安全头，暂不加鉴权以免影响应用商店图片。
- 回归点：确认现有商店图片类型都在白名单内；如有 SVG 需单独处理。

### SEC-02 硬编码密钥（高）

- 现状：`config.ini` 含明文默认 `api_key`；`system.ini` 含微信 Webhook key，均已进入仓库与镜像。
- 进展（2026-12-21）：
  - 已清空 `apphub/src/config/config.ini` 中的明文默认 `api_key`。
  - `docker/scripts/platform-sync-config.sh` 新增 `ensure_api_key`：首次启动时若运行时配置无 `api_key` 则生成随机 64 位十六进制值并 `chmod 600`，已有值不覆盖，重复启动幂等。
  - 仅处理新安装；老部署现有值未改动；微信 Webhook 暂不处理。
  - 已验证：脚本语法、首次生成、幂等、不覆盖自定义值、缺失 section 自动补齐、`ConfigManager` 可正常读取；相关单测 127 项通过。
- 待办：后续处理 `system.ini` 的微信 Webhook key。

### SEC-03 容器特权面过大（高）

- 现状：compose 挂载 `/var/run/docker.sock`；`supervisord.conf` 中服务均以 root 运行；SFTP/主机访问辅助容器使用 `privileged=True` 并挂载宿主目录。
- 修复建议：短期保持功能不变，先收敛临时容器的 capability 与挂载范围；长期再拆分特权助手、降低常驻进程权限。改动较大，单独评估与验证。

### SEC-04 AppHub 监听与校验跳过（中）

- 现状：`uvicorn` 监听 `0.0.0.0:8080/8081`；`api_key_auth.py` 跳过几乎所有业务路径，仅信任网关内部密钥，同一 `websoft9` 网络容器可直连。
- 进展（2026-12-21）：`docker/supervisord.conf` 中 AppHub API/媒体已改为监听 `127.0.0.1`；后续补充各路由统一登录校验（见 SEC-13）。
- 说明：`api_key_auth.py` 跳过列表保留以兼容容器本地调用习惯，敏感路由已通过统一登录依赖保护。

### SEC-05 CORS 反射 Origin（中）

- 现状：`/w9deployment/`、`/w9git/` 使用 `Access-Control-Allow-Origin $http_origin` 且 `Allow-Credentials: true`。
- 修复建议：改为平台自身 Origin 白名单；确认无需跨域携带凭据则移除 `Allow-Credentials`。

### SEC-06 网关脚本注入值（中）

- 现状：`sub_filter` 将 `nginx_tokens`、`nginx_nikeName`、`portainer_jwt` 直接拼进 `<script>` 字符串。
- 修复建议：限制为安全字符集（不匹配则置空），或改由接口下发 JSON 再写入存储。

### SEC-07 登录限速（中）

- 现状：`login` 无失败次数限制；找回密码验证码有 5 次限制。
- 修复建议：按“用户名 + 真实客户端 IP”统计失败次数，5 次后短时锁定，成功登录清零；注意网关转发后需从受信任的 `X-Real-IP`/`X-Forwarded-For` 获取客户端 IP。

### SEC-08 安全响应头（中）

- 现状：缺少 `X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、CSP、HSTS；`/w9deployment/` 主动隐藏上游 CSP 与 X-Frame-Options。
- 修复建议：补基础头；CSP 先用 `Content-Security-Policy-Report-Only` 观察（控制台使用内联样式）；HSTS 待 HTTPS 验证后再加；注意 Nginx `add_header` 继承规则。

### SEC-09 供应链校验（中）

- 现状：`requirements.txt` 未锁版本；`install_docker.sh` 下载无校验；`scripts/docker-installer.sh` 存在 `curl | sh`；升级包仅校验同源 `SHA256SUMS`，无签名。
- 修复建议：生成锁定版本（建议带 hash）；安装脚本下载后校验指纹/哈希再执行；升级签名验证另行排期。

### SEC-10 ~ SEC-12 低风险项

- SEC-10：删除 `scripts/enable_ssh_root.sh` 或增加显著风险提示。
- SEC-11：本机 SSH 连接改用预置 known_hosts，避免关闭主机校验。
- SEC-12：持续复核特权辅助容器的路径白名单与参数校验，确保仅允许应用目录。

### SEC-13 多个 API 路由缺少会话校验（高）

- 问题：`should_skip_api_key_auth` 放行的路由中，`proxy`、`apps`、`settings`、`appstore`、`integrations` 等大量接口未校验登录 Cookie，直连 AppHub 可无凭据调用；包括泄露 `api_key`、关闭 `product_auth`、获取 Gitea/Portainer/NPM 会话、增删代理与执行应用生命周期操作。
- 修复（2026-12-21）：
  - 新增公共依赖 `require_operator_session`（`apphub/src/core/request_auth.py`）：校验产品会话 Cookie，同时兼容 `x-api-key` 服务调用。
  - `apphub/src/main.py` 给 `apps`、`settings`、`proxys`、`appstore`、`integrations` router 统一挂载该依赖。
  - `settings.py` 的 `/settings/internal/upgrade/*` 拆到 `internal_router`，保留升级调度密钥校验、不要求登录 Cookie。
  - `GET /api/settings/api_key` 改为返回脱敏值。
  - `install/lib/validate.sh` 的集成探活改为直接调用内部桥接方法，避免依赖免登录 HTTP 接口。
  - 新增 `apphub/tests/test_route_authentication.py` 覆盖无凭据 401、脱敏、API Key 服务调用、内部升级调度兼容。
- 说明：经网关 9000 访问的公网入口原本由 `auth_request` 拦截，主要风险是直连 AppHub；`backup/compose-apps/ports/domains` 等仍按原 `x-api-key` 规则工作。

## 建议修复顺序

1. 第一批：SEC-02 密钥轮换、SEC-01 媒体上传、SEC-07 登录限速、SEC-08 基础安全头、SEC-10 危险脚本。
2. 第二批：SEC-04 监听收口与校验精简、SEC-05 CORS 白名单、SEC-06 脚本转义、SEC-09 供应链加固。
3. 第三批：SEC-03 特权面收敛、升级包签名（改动大，单独评估）。

## 备注

- 已具备的较好实践：文件代理路径穿越防护、产品认证 Cookie 属性与密码哈希、内部信任密钥权限与常量时间比较、升级 SHA256 校验。
- 每批修复后需运行 `apphub` 单元测试、控制台测试，并手工冒烟：登录、应用商店图片、集成页面、终端、定时任务。
