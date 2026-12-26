set positional-arguments
set dotenv-load

# Local runs use the trained segmenter from runs/; override in .env
export COOLHUNTER_SEGMENTER_WEIGHTS := env("COOLHUNTER_SEGMENTER_WEIGHTS", "runs/final/segmenter-12cls-960-epoch75.pt")

# Run the bare uvicorn server on 127.0.0.1 (port defaults to COOLHUNTER_PORT, else 8000)
serve port=env("COOLHUNTER_PORT", "8000"):
    uv run --locked uvicorn coolhunter_api.entrypoints.main:app --host 127.0.0.1 --port {{port}}

# Open a throwaway public HTTPS address for the API (Cloudflare quick tunnel; the address changes each run)
tunnel port="8000":
    cloudflared tunnel --no-autoupdate --url http://127.0.0.1:{{port}}

# Dev server: hot reload plus a debugpy listener (attach your IDE to the debug port; reload restarts are followed)
dev port=env("COOLHUNTER_PORT", "8000") debug_port="5678":
    uv run --locked --with debugpy python -m debugpy --listen 127.0.0.1:{{debug_port}} -m uvicorn coolhunter_api.entrypoints.main:app --host 127.0.0.1 --port {{port}} --reload --reload-dir packages/api/src --reload-dir packages/core/src

# Download the shopper's models (MediaPipe and the garment cutout) to weights/ (checked against their pinned sha256)
fetch-models:
    uv run --locked python -m coolhunter_api.entrypoints.fetch_models

# Write phrasings for the shopper's fixed lines that have none (needs AI_GATEWAY_API_KEY); review the diff, then commit
phrasings *args:
    uv run --locked python -m coolhunter_api.entrypoints.phrasings "$@"

# Score the AI Gateway decision models on the labelled replies in evals/ (needs AI_GATEWAY_API_KEY); --model M, --site S
intent-eval *args:
    VERCEL_ENV="${VERCEL_ENV:-local-eval}" uv run --locked --group evals python -m coolhunter_api.entrypoints.evals --suite intent "$@"

# Benchmark models on the draft conversational shopper, one Logfire experiment per model (paid; needs AI_GATEWAY_API_KEY, LOGFIRE_TOKEN to host them); --agent-model M, --repeat K, --group G, --case C
agent-eval *args:
    VERCEL_ENV="${VERCEL_ENV:-local-eval}" uv run --locked --group evals python -m coolhunter_api.entrypoints.evals --suite agent "$@"

# Run the pydantic-evals suites (needs AI_GATEWAY_API_KEY; LOGFIRE_TOKEN sends them to Logfire); --suite intent|conversation|all (agent only by name, see agent-eval), --model M, --site S, --judge-model M
evals *args:
    VERCEL_ENV="${VERCEL_ENV:-local-eval}" uv run --locked --group evals python -m coolhunter_api.entrypoints.evals "$@"

# Upload the eval datasets to Logfire, then run them there as experiments (needs LOGFIRE_API_KEY with the datasets scopes, plus what evals needs); --suite, --model, --site, --judge-model
evals-push *args:
    VERCEL_ENV="${VERCEL_ENV:-local-eval}" uv run --locked --group evals python -m coolhunter_api.entrypoints.evals --push "$@"

# Compare reader models on a labelled photo set outside the repo, one grid row each (paid: a call per photo per model; needs AI_GATEWAY_API_KEY and fetch-models); --photos DIR --labels FILE (absolute paths), --model M (repeat), --cut-only --cutouts DIR
closet-eval *args:
    uv run --locked python scripts/evaluate_closet.py "$@"
