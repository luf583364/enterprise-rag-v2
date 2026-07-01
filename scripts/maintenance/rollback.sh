#!/usr/bin/env sh
set -eu

# P5 rollback helper. Target: 5-10 minutes.
#
# Modes:
#   flag-off  - set FF_V2_CHAT_API=false in an env file used by the deployment.
#   nginx-v1  - copy a known-good V1 nginx config over the active config and reload.
#
# Examples:
#   scripts/maintenance/rollback.sh flag-off .env
#   scripts/maintenance/rollback.sh nginx-v1 deploy/nginx/v1.conf deploy/nginx/current.conf "nginx -s reload"

mode="${1:-}"

case "$mode" in
  flag-off)
    env_file="${2:-.env}"
    if [ ! -f "$env_file" ]; then
      echo "rollback: env file not found: $env_file" >&2
      exit 1
    fi
    tmp_file="${env_file}.tmp"
    if grep -q '^FF_V2_CHAT_API=' "$env_file"; then
      sed 's/^FF_V2_CHAT_API=.*/FF_V2_CHAT_API=false/' "$env_file" > "$tmp_file"
    else
      cat "$env_file" > "$tmp_file"
      printf '\nFF_V2_CHAT_API=false\n' >> "$tmp_file"
    fi
    mv "$tmp_file" "$env_file"
    echo "rollback: set FF_V2_CHAT_API=false in $env_file"
    echo "rollback: restart/reload the API service so the flag is picked up"
    ;;
  nginx-v1)
    v1_conf="${2:-}"
    active_conf="${3:-}"
    reload_cmd="${4:-nginx -s reload}"
    if [ -z "$v1_conf" ] || [ -z "$active_conf" ]; then
      echo "usage: $0 nginx-v1 <v1.conf> <active.conf> [reload command]" >&2
      exit 1
    fi
    if [ ! -f "$v1_conf" ]; then
      echo "rollback: v1 config not found: $v1_conf" >&2
      exit 1
    fi
    cp "$v1_conf" "$active_conf"
    sh -c "$reload_cmd"
    echo "rollback: nginx now points at V1 using $active_conf"
    ;;
  *)
    echo "usage: $0 {flag-off [env_file]|nginx-v1 <v1.conf> <active.conf> [reload command]}" >&2
    exit 2
    ;;
esac
