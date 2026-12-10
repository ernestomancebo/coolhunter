#!/usr/bin/env bash
# Runs once when the container is created: install the Python and web dependencies.
set -euo pipefail

# A named volume mounted inside the bind mount starts out owned by root.
sudo chown vscode:vscode apps/web/node_modules

uv sync --locked
pnpm --dir apps/web install --frozen-lockfile
