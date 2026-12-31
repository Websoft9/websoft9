# Websoft9 Single-Container Runtime Image
# Build: docker build -f docker/Dockerfile -t websoft9dev/websoft9:dev .
FROM node:22-bookworm-slim AS console-builder

WORKDIR /build/console
COPY console/package.json console/package-lock.json ./
RUN npm ci
COPY console ./
RUN npm run build

FROM golang:1.24 AS portainer-init-builder

WORKDIR /build
COPY docker/deployment/init_portainer.go /build/init_portainer.go
RUN CGO_ENABLED=0 go build -o /build/init_portainer /build/init_portainer.go

FROM python:3.11-slim AS python-deps-builder

ARG WEBSOFT9_PIP_INDEX_URL=
ARG WEBSOFT9_PIP_TRUSTED_HOST=

WORKDIR /build
COPY apphub/requirements.txt /build/requirements.txt
RUN set -e; \
    export PIP_PROGRESS_BAR=off; \
    export PIP_DEFAULT_TIMEOUT=120; \
    export PIP_DISABLE_PIP_VERSION_CHECK=1; \
    if [ -n "$WEBSOFT9_PIP_INDEX_URL" ]; then export PIP_INDEX_URL="$WEBSOFT9_PIP_INDEX_URL"; fi; \
    if [ -n "$WEBSOFT9_PIP_TRUSTED_HOST" ]; then export PIP_TRUSTED_HOST="$WEBSOFT9_PIP_TRUSTED_HOST"; fi; \
    for attempt in 1 2 3; do \
    python -m pip install \
    --no-cache-dir \
    --retries 10 \
    --timeout 120 \
    --target /opt/websoft9-pydeps \
    -r /build/requirements.txt \
    supervisor && break; \
    if [ "$attempt" -eq 3 ]; then \
    exit 1; \
    fi; \
    echo "pip install failed on attempt $attempt, retrying..."; \
    done

FROM gitea/gitea:1.25.5 AS gitea-runtime
FROM portainer/portainer-ce:2.40.0 AS portainer-runtime
FROM jc21/nginx-proxy-manager:2.12.6 AS npm-runtime

FROM python:3.11-slim

LABEL maintainer="Websoft9<help@websoft9.com>"
LABEL org.opencontainers.image.title="Websoft9 Product Container"
LABEL org.opencontainers.image.description="Converged Websoft9 runtime with AppHub, Gitea, Portainer, and Nginx Proxy Manager"

ENV WEBSOFT9_RUNTIME_LAYOUT=single-container-target \
    WEBSOFT9_DATA_ROOT=/opt/websoft9/data \
    WEBSOFT9_APPHUB_HEALTH_URL=http://127.0.0.1:8080/api/healthz \
    WEBSOFT9_MEDIA_HEALTH_URL=http://127.0.0.1:8081/healthz \
    WEBSOFT9_SUPERVISOR_CONFIG=/etc/supervisor/conf.d/websoft9-platform.conf \
    WEBSOFT9_SUPERVISOR_SOCKET=/run/supervisor.sock \
    WEBSOFT9_SUPERVISOR_PIDFILE=/run/supervisord.pid \
    NPMHOME=/tmp/npmuserhome \
    PATH=/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin \
    PYTHONPATH=/opt/websoft9-pydeps:/websoft9/apphub:/websoft9/apphub/src \
    PYTHONUNBUFFERED=1

WORKDIR /websoft9

# Keep system package installation BEFORE ARG declarations so that
# changing WEBSOFT9_PRODUCT_VERSION does not invalidate
# this expensive apt cache layer on every build.
RUN apt-get update && \
    apt-get install --no-install-recommends -y \
    acl \
    bash \
    bzip2 \
    ca-certificates \
    certbot \
    cron \
    curl \
    git \
    jq \
    libstdc++6 \
    logrotate \
    openssl \
    sqlite3 \
    util-linux && \
    rm -rf /var/lib/apt/lists/*

ARG WEBSOFT9_PRODUCT_VERSION=
ARG WEBSOFT9_PRODUCT_CHANNEL=
ARG WEBSOFT9_APPSTORE_CHANNEL=release
ARG WEBSOFT9_OPENCODE_VERSION=2.6.7
ARG WEBSOFT9_OPENCODE_NPM_REGISTRY=https://registry.npmjs.org

RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
      amd64) target="linux-x64-baseline"; checksum="c25f16a0ccd911d9f84ebb672b6dfb6504479d0458e3238c27840624c17af2a8";; \
      arm64) target="linux-arm64"; checksum="844e642c5e194f58e0fa30d975edf222ba16549f449a51b726377f034640d5c7";; \
      *) echo "Unsupported architecture for OpenCode: $arch" >&2; exit 1;; \
    esac; \
    package="@opencode/cli-${target}"; \
    url="${WEBSOFT9_OPENCODE_NPM_REGISTRY%/}/${package}/-/${package##*/}-${WEBSOFT9_OPENCODE_VERSION}.tgz"; \
    curl -fsSL --retry 5 --retry-delay 2 --max-time 300 "$url" -o /tmp/opencode.tgz; \
    echo "${checksum}  /tmp/opencode.tgz" > /tmp/opencode.sha256; \
    sha256sum -c /tmp/opencode.sha256; \
    tar -xzf /tmp/opencode.tgz -C /tmp; \
    install -m 0755 /tmp/package/bin/opencode /usr/local/bin/opencode; \
    rm -rf /tmp/package /tmp/opencode.tgz /tmp/opencode.sha256; \
    /usr/local/bin/opencode --version

COPY --from=npm-runtime /app /app
COPY --from=npm-runtime /etc/letsencrypt.ini /etc/letsencrypt.ini
COPY --from=npm-runtime /etc/nginx /etc/nginx
COPY --from=npm-runtime /etc/logrotate.d/nginx-proxy-manager /etc/logrotate.d/nginx-proxy-manager
COPY --from=npm-runtime /usr/bin/node /usr/bin/node
COPY --from=npm-runtime /usr/sbin/nginx /usr/sbin/nginx
COPY --from=npm-runtime /lib/x86_64-linux-gnu/libpcre.so.3 /lib/x86_64-linux-gnu/libpcre.so.3
COPY --from=npm-runtime /lib/x86_64-linux-gnu/libpcre.so.3.13.3 /lib/x86_64-linux-gnu/libpcre.so.3.13.3

RUN mkdir -p /opt/websoft9-npm-frontend && cp -a /app/frontend/. /opt/websoft9-npm-frontend/

RUN getent group npm >/dev/null || groupadd --system npm && \
    id -u npm >/dev/null 2>&1 || useradd --system --gid npm --home-dir /tmp/npmuserhome --shell /usr/sbin/nologin npm

RUN getent group git >/dev/null || groupadd --gid 1000 git && \
    id -u git >/dev/null 2>&1 || useradd --uid 1000 --gid 1000 --home-dir /opt/websoft9/data/gitea --shell /bin/bash git

RUN getent group opencode >/dev/null || groupadd --gid 1001 opencode && \
    id -u opencode >/dev/null 2>&1 || useradd --uid 1001 --gid 1001 --home-dir /var/lib/opencode --shell /usr/sbin/nologin --no-create-home opencode && \
    mkdir -p /var/lib/opencode && chown opencode:opencode /var/lib/opencode

COPY --from=python-deps-builder /opt/websoft9-pydeps /opt/websoft9-pydeps
COPY --from=gitea-runtime /usr/local/bin/gitea /usr/local/bin/gitea
COPY --from=gitea-runtime /app/gitea/gitea /app/gitea/gitea
COPY --from=gitea-runtime /lib/ld-musl-x86_64.so.1 /lib/ld-musl-x86_64.so.1
COPY --from=gitea-runtime /lib/libc.musl-x86_64.so.1 /lib/libc.musl-x86_64.so.1
COPY --from=portainer-runtime /portainer /portainer
COPY --from=portainer-runtime /public /opt/websoft9-portainer/public
COPY --from=portainer-init-builder /build/init_portainer /usr/local/bin/init_portainer

COPY version.json /websoft9/version.json
COPY apphub /websoft9/apphub
COPY docker/opencode/opencode.json /websoft9/opencode/opencode.json
COPY docker/opencode/skills /websoft9/opencode/skills
COPY docker/scripts/platform-stamp-image-version.py /websoft9/platform-stamp-image-version.py
RUN python3 /websoft9/platform-stamp-image-version.py
COPY --from=console-builder /build/console/dist /etc/websoft9/console
# Runtime source of truth for the platform nginx zone definitions. The data
# root is bind-mounted from the host at runtime, so the npm start scripts
# re-seed $data/nginx/custom/http.conf from this image path before nginx starts.
COPY docker/proxy/config/http.conf /etc/websoft9/nginx/http.conf
COPY docker/proxy/default_www/ /var/www/html/
COPY docker/proxy/init_nginx.sh /app/init_nginx.sh
COPY mirrors.json /websoft9/mirrors.json
# The accelerators an image ships with belong to the network it was built for: the China
# list is dead weight anywhere else, and an operator outside China should not be sent to a
# host that cannot serve them. The marker is written next to the list so the running
# platform can ask the artifact server for its own regional list as well.
ARG WEBSOFT9_REGION=cn
RUN printf '{"region":"%s"}\n' "$WEBSOFT9_REGION" > /websoft9/region.json \
    && if [ "$WEBSOFT9_REGION" != "cn" ]; then printf '{\n  "mirrors": []\n}\n' > /websoft9/mirrors.json; fi
COPY docker/gateway/nginx.conf /etc/websoft9/platform-gateway/nginx.conf
COPY docker/gateway/default.conf /etc/websoft9/platform-gateway/default.conf
COPY docker/gateway/platform-gateway-routes.conf /etc/websoft9/platform-gateway/platform-gateway-routes.conf
COPY docker/gateway/startup.html /etc/websoft9/platform-gateway/startup.html
COPY docker/apphub/logging_config.yaml /etc/supervisor/conf.d/logging_config.yaml
COPY docker/supervisord.conf /etc/supervisor/conf.d/websoft9-platform.conf
COPY docker/scripts/platform-container-entrypoint.sh /websoft9/script/platform-container-entrypoint.sh
COPY docker/scripts/platform-entrypoint.sh /websoft9/script/platform-entrypoint.sh
COPY docker/scripts/platform-healthcheck.sh /websoft9/script/platform-healthcheck.sh
COPY docker/scripts/platform-service-control.sh /websoft9/script/platform-service-control.sh
COPY docker/scripts/platform-start-gateway.sh /websoft9/script/platform-start-gateway.sh
COPY docker/scripts/platform-start-gitea.sh /websoft9/script/platform-start-gitea.sh
COPY docker/scripts/platform-start-npm-backend.sh /websoft9/script/platform-start-npm-backend.sh
COPY docker/scripts/platform-start-npm-nginx.sh /websoft9/script/platform-start-npm-nginx.sh
COPY docker/scripts/platform-start-portainer.sh /websoft9/script/platform-start-portainer.sh
COPY docker/scripts/platform-start-opencode.sh /websoft9/script/platform-start-opencode.sh
COPY docker/scripts/platform-sync-config.sh /websoft9/script/platform-sync-config.sh
COPY docker/scripts/platform-ensure-product-metadata.py /websoft9/script/platform-ensure-product-metadata.py
COPY docker/scripts/platform-sync-runtime-assets.py /websoft9/script/platform-sync-runtime-assets.py
COPY docker/crontab /etc/cron.d/websoft9-maintenance

RUN chmod 0644 /etc/cron.d/websoft9-maintenance

# Cache buster: changes on every workflow run so the appstore sync layer
# always fetches fresh remote data even when other build args are unchanged.
ARG WEBSOFT9_CACHE_BUSTER

ENV WEBSOFT9_RUNTIME_ASSET_CHANNEL=${WEBSOFT9_APPSTORE_CHANNEL}

# Pre-populate app store assets during image build so every image includes a
# usable Appstore baseline. Do not publish an image when this initial download
# fails; runtime sync is only an update mechanism, not initialization.
RUN WEBSOFT9_RUNTIME_ASSET_SYNC_MODE=build \
    WEBSOFT9_APP_STORE_SYNC_STATE=/websoft9/appstore/image-state.json \
    python3 /websoft9/script/platform-sync-runtime-assets.py

RUN printf '%s\n' '#!/bin/sh' 'exec python3 -m supervisor.supervisord "$@"' > /usr/local/bin/supervisord && \
    printf '%s\n' '#!/bin/sh' 'exec python3 -m supervisor.supervisorctl "$@"' > /usr/local/bin/supervisorctl && \
    printf '%s\n' '#!/bin/sh' 'export PYTHONPATH="/opt/websoft9-pydeps:/websoft9/apphub:/websoft9/apphub/src"' 'export WEBSOFT9_CLI_NAME="websoft9"' 'export WEBSOFT9_DATA_ROOT="${WEBSOFT9_DATA_ROOT:-/opt/websoft9/data}"' 'export WEBSOFT9_APPHUB_CONFIG_PATH="${WEBSOFT9_APPHUB_CONFIG_PATH:-$WEBSOFT9_DATA_ROOT/config/apphub/config.ini}"' 'export WEBSOFT9_APPHUB_SYSTEM_CONFIG_PATH="${WEBSOFT9_APPHUB_SYSTEM_CONFIG_PATH:-$WEBSOFT9_DATA_ROOT/config/apphub/system.ini}"' 'exec python3 /websoft9/apphub/src/cli/apphub_cli.py "$@"' > /usr/local/bin/websoft9 && \
    chmod +x /usr/local/bin/supervisord /usr/local/bin/supervisorctl /usr/local/bin/websoft9

RUN chmod +x /app/init_nginx.sh \
    /websoft9/script/platform-container-entrypoint.sh \
    /websoft9/script/platform-entrypoint.sh \
    /websoft9/script/platform-healthcheck.sh \
    /websoft9/script/platform-service-control.sh \
    /websoft9/script/platform-start-gateway.sh \
    /websoft9/script/platform-start-gitea.sh \
    /websoft9/script/platform-start-npm-backend.sh \
    /websoft9/script/platform-start-npm-nginx.sh \
    /websoft9/script/platform-start-portainer.sh \
    /websoft9/script/platform-start-opencode.sh \
    /websoft9/script/platform-ensure-product-metadata.py \
    /websoft9/script/platform-sync-config.sh \
    /websoft9/script/platform-sync-runtime-assets.py && \
    mkdir -p /etc/websoft9 \
    /etc/websoft9/console \
    /etc/websoft9/platform-gateway \
    /run/nginx \
    /run/websoft9 \
    /tmp/nginx/body \
    /tmp/npmuserhome \
    /var/cache/nginx \
    /var/lib/nginx/cache/private \
    /var/lib/nginx/cache/public \
    /var/log/nginx \
    /opt/websoft9/data/config \
    /opt/websoft9/data/logs \
    /opt/websoft9/data/nginx/custom \
    /opt/websoft9/data/nginx/default_host \
    /opt/websoft9/data/nginx/default_www \
    /opt/websoft9/data/nginx/dead_host \
    /opt/websoft9/data/nginx/proxy_host \
    /opt/websoft9/data/nginx/redirection_host \
    /opt/websoft9/data/nginx/stream \
    /opt/websoft9/data/nginx/temp \
    /opt/websoft9/data/custom_ssl \
    /opt/websoft9/data/gitea/conf \
    /opt/websoft9/data/portainer \
    /opt/websoft9/data/opencode \
    /websoft9/media \
    /websoft9/library/apps \
    /websoft9/library/metadata/catalog \
    /websoft9/apphub/swagger-ui

HEALTHCHECK --interval=15s --timeout=5s --retries=6 CMD ["/websoft9/script/platform-healthcheck.sh", "--readiness"]

WORKDIR /websoft9
ENTRYPOINT ["/websoft9/script/platform-container-entrypoint.sh"]