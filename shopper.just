set positional-arguments
set dotenv-load

# Local defaults; a value in .env wins. The database and Redis are the ones in compose.shopper.yaml.
export COOLHUNTER_DATABASE_URL := env("COOLHUNTER_DATABASE_URL", "postgresql://coolhunter:coolhunter@127.0.0.1:5433/coolhunter")
export COOLHUNTER_DATABASE_URL_UNPOOLED := env("COOLHUNTER_DATABASE_URL_UNPOOLED", COOLHUNTER_DATABASE_URL)
export COOLHUNTER_CATALOG_REDIS_URL := env("COOLHUNTER_CATALOG_REDIS_URL", "redis://127.0.0.1:6380/0")
export COOLHUNTER_CLERK_AUTHORIZED_PARTIES := env("COOLHUNTER_CLERK_AUTHORIZED_PARTIES", "http://localhost:3000")

# Run the shopper on this machine: Postgres, migrations, then the API (:8010) and the web app (:3000)
up:
    bash scripts/shopper-up.sh

# Run the daily purge now, through the web app's cron route (the shopper must be up)
purge:
    #!/usr/bin/env bash
    set -euo pipefail
    : "${CRON_SECRET:?CRON_SECRET is not set in .env (just shopper::secrets makes one)}"
    # the header goes in on stdin, so the secret never shows in the process list
    printf 'Authorization: Bearer %s\n' "$CRON_SECRET" \
        | curl --fail-with-body --silent --show-error -H @- http://localhost:3000/api/cron/purge
    echo

# Check the Shopify Global Catalog live: its tools, one search, one lookup; prints counts only
smoke-catalog:
    uv run --locked python -m coolhunter_api.entrypoints.cli smoke-catalog

# Stop the local Postgres and Redis; Postgres data is kept, the catalog cache is not (persistence is off)
down:
    docker compose -f compose.shopper.yaml stop

# Add the local secrets .env lacks (user key, cron, Clerk encryption); prints names only
secrets:
    #!/usr/bin/env bash
    set -euo pipefail
    touch .env
    for name in COOLHUNTER_USER_KEY_SECRET CRON_SECRET CLERK_ENCRYPTION_KEY; do
        if grep -q "^${name}=" .env; then
            echo "kept    $name"
        else
            printf '%s=%s\n' "$name" "$(openssl rand -hex 32)" >> .env
            echo "added   $name"
        fi
    done

# Build the shopper image and push it to Vercel Container Registry as shopper:<commit>-manual-<UTC time>; needs Docker and `vercel link`
push-image:
    #!/usr/bin/env bash
    set -euo pipefail
    [ -f .vercel/project.json ] || { echo "Run vercel link first" >&2; exit 1; }
    # a unique tag per push: CI owns shopper:<commit sha>, and the checkout may hold uncommitted changes
    tag="$(git rev-parse HEAD)-manual-$(date -u +%Y%m%dT%H%M%SZ)"
    npx --yes vercel vcr login docker
    npx --yes vercel vcr build docker . "shopper:${tag}" --push -- -f packages/api/shopper.Dockerfile
    echo "pushed shopper:${tag}"

# Push the shopper image, then deploy this checkout with the Vercel CLI (a preview; pass --prod for production)
deploy *args: push-image
    npx --yes vercel deploy "$@"
