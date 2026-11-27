#!/usr/bin/env bash
# Run on the existing Linux server after git pull and uploading the signed APK.
set -euo pipefail
FINANCE_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FINANCE_APK_NAME=moi-finansy-1.5.2.apk
FINANCE_APK="${1:-/home/hazdeen/$FINANCE_APK_NAME}"
FINANCE_DOWNLOAD_URL=https://finance.hazdeen.xyz/moi-finansy.apk
FINANCE_BACKEND_URL="${FINANCE_BACKEND_URL:-http://127.0.0.1:8003}"
cd "$FINANCE_ROOT"
require_commands() {
  for finance_command in "$@"; do
    command -v "$finance_command" >/dev/null || { echo "Required command missing: $finance_command" >&2; exit 1; }
  done
}
require_commands python3 curl sha256sum
if [ "${FINANCE_PREBUILT:-0}" != 1 ]; then
  require_commands node npm
fi
if [ "${FINANCE_CONFIGURE_CADDY:-1}" != 0 ]; then
  require_commands caddy systemctl
fi
finance_admin() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    sudo "$@"
  fi
}
select_running_pm2() {
  local daemon_pid daemon_exe daemon_path daemon_home
  daemon_pid="$(ps -o ppid= -p "$FINANCE_PM2_WORKER_PID" | tr -d '[:space:]' || true)"
  if [[ ! "$daemon_pid" =~ ^[0-9]+$ ]] || [[ ! -O "/proc/$daemon_pid" ]] ||
     [[ "$(cat "/proc/$daemon_pid/comm")" != PM2* ]]; then
    echo 'FINANCE_PM2_WORKER_PID must be an active API process under PM2. Run as the PM2 owner.' >&2
    exit 1
  fi
  daemon_exe="$(readlink -f "/proc/$daemon_pid/exe")"
  daemon_path="$(tr '\0' '\n' < "/proc/$daemon_pid/environ" | sed -n 's/^PATH=//p')"
  daemon_home="$(tr '\0' '\n' < "/proc/$daemon_pid/environ" | sed -n 's/^PM2_HOME=//p')"
  export PATH="$(dirname "$daemon_exe")${daemon_path:+:$daemon_path}:$PATH"
  export PM2_HOME="${daemon_home:-$HOME/.pm2}"
  require_commands pm2
  if [ ! -S "$PM2_HOME/rpc.sock" ]; then
    echo 'The existing PM2 RPC socket was not found.' >&2
    exit 1
  fi
  FINANCE_PM2_TARGET="$(pm2 jlist | python3 -c '
import json
import sys

pid = int(sys.argv[1])
matches = [app["pm_id"] for app in json.load(sys.stdin) if app.get("pid") == pid]
if len(matches) != 1:
    raise SystemExit("Could not match the API PID to one PM2 process.")
print(matches[0])
' "$FINANCE_PM2_WORKER_PID")"
}
if [ -n "${FINANCE_SYSTEMD_UNIT:-}" ]; then
  require_commands systemctl
  if [[ "$FINANCE_SYSTEMD_UNIT" != *.service ]] ||
     ! systemctl is-active --quiet -- "$FINANCE_SYSTEMD_UNIT"; then
    echo "Set FINANCE_SYSTEMD_UNIT to the active systemd service for the finance API." >&2
    exit 1
  fi
  FINANCE_RESTART=(finance_admin systemctl restart -- "$FINANCE_SYSTEMD_UNIT")
elif [ -n "${FINANCE_PM2_WORKER_PID:-}" ]; then
  select_running_pm2
  FINANCE_RESTART=(pm2 restart "$FINANCE_PM2_TARGET")
elif command -v pm2 >/dev/null; then
  FINANCE_RESTART=(pm2 restart smart-finance-api)
else
  echo 'Find the running API service and rerun with FINANCE_SYSTEMD_UNIT=<service>.service.' >&2
  echo "On the server, run: ss -ltnp 'sport = :8003'" >&2
  exit 1
fi
if [ ! -f "$FINANCE_APK" ]; then
  echo "Upload $FINANCE_APK_NAME to $FINANCE_APK first, or pass its path as the first argument." >&2
  exit 1
fi
FINANCE_EXPECTED_SHA="$(awk 'NR == 1 {print $1}' android/SHA256SUMS-1.5.2.txt)"
FINANCE_ACTUAL_SHA="$(sha256sum "$FINANCE_APK" | awk '{print $1}')"
if [ "$FINANCE_ACTUAL_SHA" != "$FINANCE_EXPECTED_SHA" ]; then
  echo "APK checksum mismatch. Upload the signed $FINANCE_APK_NAME again." >&2
  exit 1
fi
if [ "${FINANCE_PREBUILT:-0}" = 1 ]; then
  if [ ! -f frontend/dist/index.html ] ||
     ! cmp -s "$FINANCE_APK" "frontend/dist/$FINANCE_APK_NAME" ||
     ! cmp -s "$FINANCE_APK" frontend/dist/moi-finansy.apk; then
    echo 'Extract the full release archive before using FINANCE_PREBUILT=1.' >&2
    exit 1
  fi
fi
apply_migrations() {
  if [ "${FINANCE_SKIP_MIGRATIONS:-0}" = 1 ]; then
    echo 'Using the existing database schema.'
    return
  fi
  if [ -z "${DATABASE_URL:-}" ] && [ ! -f backend/.env ]; then
    echo 'backend/.env or DATABASE_URL is required: refusing to migrate a default database.' >&2
    exit 1
  fi
  if [ -z "${FINANCE_PYTHON:-}" ]; then
    for finance_candidate in "$FINANCE_ROOT/.venv/bin/python" "$FINANCE_ROOT/venv/bin/python" "$FINANCE_ROOT/backend/.venv/bin/python" "$FINANCE_ROOT/backend/venv/bin/python" "$(command -v python3)"; do
      if [ -x "$finance_candidate" ] && "$finance_candidate" -c 'import alembic, asyncpg, fastapi' >/dev/null 2>&1; then
        FINANCE_PYTHON="$finance_candidate"
        break
      fi
    done
  fi
  if [ -z "${FINANCE_PYTHON:-}" ]; then
    echo 'Backend Python environment not found. Set FINANCE_PYTHON to its Python executable.' >&2
    exit 1
  fi
  printf 'Applying database migrations using %s\n' "$FINANCE_PYTHON"
  (cd backend && "$FINANCE_PYTHON" -m alembic upgrade head)
}
apply_migrations
# Keep the APK in public so every future frontend build includes it.
install -m 644 "$FINANCE_APK" "frontend/public/$FINANCE_APK_NAME"
install -m 644 "$FINANCE_APK" frontend/public/moi-finansy.apk
if [ "${FINANCE_PREBUILT:-0}" != 1 ]; then
  npm ci --prefix frontend
  VITE_API_URL=/api/v1 npm run build --prefix frontend
fi
"${FINANCE_RESTART[@]}"
python3 scripts/check-server.py --base-url "$FINANCE_BACKEND_URL"
if [ "${FINANCE_CONFIGURE_CADDY:-1}" != 0 ]; then
  finance_admin python3 scripts/configure-caddy.py
fi
python3 scripts/check-server.py
if ! FINANCE_PUBLIC_SHA="$(curl -fsS --max-time 30 "$FINANCE_DOWNLOAD_URL" | sha256sum | awk '{print $1}')" ||
   [ "$FINANCE_PUBLIC_SHA" != "$FINANCE_EXPECTED_SHA" ]; then
  echo "APK verification failed at $FINANCE_DOWNLOAD_URL. Check the Caddy route and the published file." >&2
  exit 1
fi
printf 'Updated. APK: %s\n' "$FINANCE_DOWNLOAD_URL"
