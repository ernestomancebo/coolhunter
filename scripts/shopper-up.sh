#!/usr/bin/env bash
# Runs the shopper on this machine: Postgres and Redis in Docker, the API and the web app as
# processes here. `just shopper::up` calls it with .env loaded and the local
# defaults set. Ctrl-C stops the API and the web app; Postgres and Redis keep
# running until `just shopper::down`. Prints variable names, never their values.
set -euo pipefail
cd "$(dirname "$0")/.."

missing=()
for name in \
    NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY \
    COOLHUNTER_AUTHENTICATION_CLERK_SECRET_KEY \
    CLERK_ENCRYPTION_KEY \
    COOLHUNTER_USER_KEY_SECRET \
    CRON_SECRET \
    CLOSET_READ_SECRET \
    COOLHUNTER_BLOB_READ_WRITE_TOKEN; do
    [ -n "${!name:-}" ] || missing+=("$name")
done
[ -n "${COOLHUNTER_AI_GATEWAY_API_KEY:-}${AI_GATEWAY_API_KEY:-}" ] || missing+=(AI_GATEWAY_API_KEY)
if [ "${#missing[@]}" -gt 0 ]; then
    echo "Set these in .env (README, \"Run the shopper locally\"; just shopper::secrets makes the generated ones):" >&2
    printf '  %s\n' "${missing[@]}" >&2
    exit 2
fi

docker compose -f compose.shopper.yaml up -d --wait
uv run --locked python -m coolhunter_api.entrypoints.migrate
uv run --locked python -m coolhunter_api.entrypoints.fetch_models
pnpm --dir apps/web install --frozen-lockfile --prefer-offline

# one process group: Ctrl-C, or either side exiting the script, stops both
trap 'trap - INT TERM EXIT; kill 0 2>/dev/null' INT TERM EXIT
prefix() { awk -v p="$1" '{ print p $0; fflush() }'; }

uv run --locked uvicorn coolhunter_api.entrypoints.shopper_main:app \
    --host 127.0.0.1 --port 8010 \
    --reload --reload-dir packages/api/src --reload-dir packages/core/src \
    2>&1 | prefix "[api] " &
pnpm --dir apps/web dev --port 3000 2>&1 | prefix "[web] " &

echo "Shopper: http://localhost:3000 (API on http://127.0.0.1:8010). Ctrl-C stops it."
wait
