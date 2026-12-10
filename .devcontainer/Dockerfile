# The development container: Python through uv, plus just. Node and pnpm come
# from the devcontainer feature in devcontainer.json; Postgres is the db service
# in compose.yaml. The virtualenv lives in a volume, not in the bind-mounted
# repo, so the host's macOS .venv and this Linux one never share a directory.
FROM mcr.microsoft.com/devcontainers/base:bookworm

COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /uvx /usr/local/bin/

ENV UV_PYTHON_INSTALL_DIR=/opt/uv/python \
    UV_TOOL_DIR=/opt/uv/tools \
    UV_TOOL_BIN_DIR=/usr/local/bin \
    UV_LINK_MODE=copy

# The same Python minor as .python-version, and the same just as the Justfiles expect.
RUN uv python install 3.14 \
    && uv tool install rust-just==1.59.0 \
    && chmod -R a+rX /opt/uv

# Mount points for the named volumes, owned by the dev user so the volumes are too.
RUN mkdir -p /home/vscode/.venv-linux /home/vscode/.cache/uv \
    && chown -R vscode:vscode /home/vscode/.venv-linux /home/vscode/.cache
