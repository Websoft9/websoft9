#!/usr/bin/env bash

set -euo pipefail

data_root="${WEBSOFT9_DATA_ROOT:-/opt/websoft9/data}"
opencode_data_dir="${WEBSOFT9_OPENCODE_DATA_DIR:-$data_root/opencode}"
opencode_data_home="${WEBSOFT9_OPENCODE_DATA_HOME:-$opencode_data_dir/data}"
opencode_config_home="${WEBSOFT9_OPENCODE_CONFIG_HOME:-$opencode_data_dir/config}"
opencode_state_home="${WEBSOFT9_OPENCODE_STATE_HOME:-$opencode_data_dir/state}"
opencode_cache_home="${WEBSOFT9_OPENCODE_CACHE_HOME:-$opencode_data_dir/cache}"
opencode_home="${WEBSOFT9_OPENCODE_HOME:-$opencode_data_dir/home}"
opencode_work_dir="${WEBSOFT9_OPENCODE_WORK_DIR:-$opencode_data_dir/work}"
opencode_password_file="${WEBSOFT9_OPENCODE_PASSWORD_FILE:-$opencode_data_dir/password}"
opencode_port="${WEBSOFT9_OPENCODE_PORT:-4197}"

if ! id opencode >/dev/null 2>&1; then
  echo "OpenCode user does not exist" >&2
  exit 1
fi

install -d -m 0700 -o opencode -g opencode \
  "$opencode_data_dir" \
  "$opencode_data_home" \
  "$opencode_config_home/opencode" \
  "$opencode_state_home" \
  "$opencode_cache_home" \
  "$opencode_home" \
  "$opencode_work_dir"

config_file="$opencode_config_home/opencode/opencode.json"
if [[ ! -f "$config_file" ]]; then
  install -m 0600 -o opencode -g opencode /websoft9/opencode/opencode.json "$config_file"
fi

mcp_token_file="${WEBSOFT9_AI_MCP_TOKEN_FILE:-$data_root/config/apphub/ai-mcp-token}"
mkdir -p "$(dirname "$mcp_token_file")"
if [[ ! -s "$mcp_token_file" ]]; then
  umask 027
  openssl rand -hex 32 >"$mcp_token_file"
fi
chown root:opencode "$mcp_token_file" 2>/dev/null || true
chmod 0640 "$mcp_token_file"

if [[ ! -s "$opencode_password_file" ]]; then
  umask 077
  openssl rand -hex 32 >"$opencode_password_file"
fi
chown root:root "$opencode_password_file"
chmod 0600 "$opencode_password_file"

export HOME="$opencode_home"
export XDG_DATA_HOME="$opencode_data_home"
export XDG_CONFIG_HOME="$opencode_config_home"
export XDG_STATE_HOME="$opencode_state_home"
export XDG_CACHE_HOME="$opencode_cache_home"
export OPENCODE_DB="${OPENCODE_DB:-$opencode_data_home/opencode.db}"
OPENCODE_PASSWORD="$(tr -d '\r\n' <"$opencode_password_file")"
export OPENCODE_PASSWORD

opencode_uid="$(id -u opencode)"
opencode_gid="$(id -g opencode)"

cd "$opencode_work_dir"
exec setpriv --reuid="$opencode_uid" --regid="$opencode_gid" --init-groups -- \
  /usr/local/bin/opencode serve --hostname 127.0.0.1 --port "$opencode_port" --print-logs
