set positional-arguments
set dotenv-load

# Local defaults; a value in .env wins. The database and Redis are the ones in compose.shopper.yaml.
export COOLHUNTER_DATABASE_URL := env("COOLHUNTER_DATABASE_URL", "postgresql://coolhunter:coolhunter@127.0.0.1:5433/coolhunter")
export COOLHUNTER_DATABASE_URL_UNPOOLED := env("COOLHUNTER_DATABASE_URL_UNPOOLED", COOLHUNTER_DATABASE_URL)
export COOLHUNTER_CACHE_REDIS_URL := env("COOLHUNTER_CACHE_REDIS_URL", "redis://127.0.0.1:6380/0")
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

# Check the 10ML fragrance MCP live: up to four paced calls; prints counts and statuses only
smoke-fragrance:
    uv run --locked python -m coolhunter_api.entrypoints.cli smoke-fragrance

# Stop the local Postgres and Redis; Postgres data is kept, the catalog cache is not (persistence is off)
down:
    docker compose -f compose.shopper.yaml stop

# Add the local secrets .env lacks (user key, cron, Clerk encryption, closet read); prints names only
secrets:
    #!/usr/bin/env bash
    set -euo pipefail
    touch .env
    for name in COOLHUNTER_USER_KEY_SECRET CRON_SECRET CLERK_ENCRYPTION_KEY CLOSET_READ_SECRET; do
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

# Convert landing photos to 1920 px WebP in apps/web/public/landing: [--src DIR] [--force] [--quality N]
landing-webp *args:
    #!/usr/bin/env bash
    set -euo pipefail
    src=.landing-originals
    force=0
    quality=75
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --src) src="${2:?--src needs a directory}"; shift 2 ;;
            --force) force=1; shift ;;
            --quality) quality="${2:?--quality needs a number}"; shift 2 ;;
            *) echo "unknown option: $1 (use --src DIR, --force, --quality N)" >&2; exit 2 ;;
        esac
    done
    for tool in cwebp magick; do
        command -v "$tool" >/dev/null || { echo "$tool is not installed (macOS: brew install webp imagemagick)" >&2; exit 1; }
    done
    [ -d "$src" ] || { echo "source directory not found: $src" >&2; exit 1; }
    out=apps/web/public/landing
    mkdir -p "$out"
    shopt -s nullglob nocaseglob
    files=("$src"/*.jpg "$src"/*.jpeg)
    [ "${#files[@]}" -gt 0 ] || { echo "no .jpg or .jpeg files in $src" >&2; exit 1; }
    for file in "${files[@]}"; do
        name="$(basename "${file%.*}")"
        dest="$out/$name.webp"
        if [ "$force" = 0 ] && [ -e "$dest" ] && [ "$dest" -nt "$file" ]; then
            echo "skip  $dest (up to date)"
            continue
        fi
        # longest side at most 1920 px, never enlarged; metadata dropped
        magick "$file" -auto-orient -strip -resize '1920x1920>' png:- \
            | cwebp -quiet -q "$quality" -metadata none -o "$dest" -- -
        echo "wrote $dest ($(( $(wc -c < "$dest") / 1024 )) KB)"
    done
