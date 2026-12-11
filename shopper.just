set positional-arguments
set dotenv-load

# Local defaults; a value in .env wins. The database is the one in compose.shopper.yaml.
export COOLHUNTER_DATABASE_URL := env("COOLHUNTER_DATABASE_URL", "postgresql://coolhunter:coolhunter@127.0.0.1:5433/coolhunter")
export COOLHUNTER_DATABASE_URL_UNPOOLED := env("COOLHUNTER_DATABASE_URL_UNPOOLED", COOLHUNTER_DATABASE_URL)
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

# Stop the local Postgres; its data is kept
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
