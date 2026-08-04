#!/usr/bin/env bash
# ov-session-sync.sh -- OPTIONAL. Push hot+warm memory into a local OpenViking
# instance for semantic recall. Meant to run daily via cron (e.g. 06:30).
#
# No-ops unless OPENVIKING_URL/KEY/ACCOUNT are set (in the environment or in a
# .env next to the agent) and the `ov` CLI is on PATH. Safe to install and leave
# unconfigured — it simply logs "not configured" and exits 0.
set -euo pipefail
PATH="$HOME/.local/bin:$PATH"

AGENT_WS="${AGENT_WS:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
ENV_FILE="${OPENVIKING_ENV_FILE:-$AGENT_WS/.env}"
OVCLI_CONFIG="${OPENVIKING_CLI_CONFIG_FILE:-$HOME/.openviking/ovcli.conf}"
RECENT="$AGENT_WS/core/hot/recent.md"
DECISIONS="$AGENT_WS/core/warm/decisions.md"
LOG_DIR="$AGENT_WS/logs"
LOG_FILE="$LOG_DIR/memory-cron.log"
mkdir -p "$LOG_DIR"

log() { echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] [ov-session-sync] $*" >> "$LOG_FILE" 2>/dev/null || true; }

# Whitelist-parse .env (no eval, no source) for just the OpenViking keys.
parse_env_value() {
  local v="$1"
  if [ "${#v}" -ge 2 ]; then
    local first="${v:0:1}" last="${v: -1}"
    if [ "$first" = "$last" ] && { [ "$first" = '"' ] || [ "$first" = "'" ]; }; then
      v="${v:1:${#v}-2}"
    fi
  fi
  printf '%s' "$v"
}
if [ -f "$ENV_FILE" ]; then
  while IFS= read -r raw || [ -n "$raw" ]; do
    case "$raw" in ''|\#*) continue ;; esac
    trimmed="${raw#"${raw%%[![:space:]]*}"}"
    key="${trimmed%%=*}"; [ "$key" = "$trimmed" ] && continue
    value="${trimmed#*=}"; key="${key%"${key##*[![:space:]]}"}"
    case "$key" in OPENVIKING_URL|OPENVIKING_KEY|OPENVIKING_ACCOUNT) ;; *) continue ;; esac
    value="$(parse_env_value "$value")"
    case "$value" in *\`*|*\$*) continue ;; esac
    export "$key=$value"
  done < "$ENV_FILE"
fi

if [ -z "${OPENVIKING_URL:-}" ] || [ -z "${OPENVIKING_KEY:-}" ] || [ -z "${OPENVIKING_ACCOUNT:-}" ]; then
  log "OpenViking not configured — skip (set OPENVIKING_URL/KEY/ACCOUNT to enable)"; exit 0
fi
command -v ov >/dev/null 2>&1 || { log "ov CLI not on PATH — skip"; exit 0; }
[ -f "$OVCLI_CONFIG" ] || { log "ovcli.conf missing at $OVCLI_CONFIG — skip"; exit 0; }

synced=0
for f in "$DECISIONS" "$RECENT"; do
  [ -f "$f" ] || continue
  if ov memory add --account "$OPENVIKING_ACCOUNT" --file "$f" >/dev/null 2>&1; then
    synced=$((synced + 1))
  fi
done
log "ov-session-sync complete (synced $synced file(s))"
