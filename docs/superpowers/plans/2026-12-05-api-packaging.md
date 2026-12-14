# API packaging, CLI and test page Implementation Plan (plan 2c)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the finished API from a container: a prod and a dev image, a compose file with Redis and the quota volume, a `coolhunter-api` CLI (`serve`, `match`), a test page at `GET /`, a measured and slimmed image, and a live run through compose.

**Architecture:** One multi-stage `packages/api/Dockerfile` (targets `dev` and `prod`, built with the repo root as context so the workspace lockfile is used), one `docker-compose.yml` at the repo root with profiles. The CLI and the page live in `entrypoints/`; nothing in `application` or `domain` changes. Slimming is measure-first: every step records the image size before and after, and a step that saves nothing is dropped.

**Tech Stack:** Docker 28 / Compose, `python:3.14-slim`, uv, gunicorn + `uvicorn-worker` (prod), uvicorn `--reload` (dev), argparse + httpx (CLI), one static HTML file with plain JavaScript (page).

**Spec:** `docs/superpowers/specs/2026-12-04-api-design.md` (sections "Docker and processes" and "Flow"; the Docker and process decisions of `docs/superpowers/specs/2026-12-03-api-design.md` still stand). Plans 2a and 2b are merged (HEAD `1484a17` or later); their code is the interface this plan builds on. ADRs 0001-0004 apply, in particular 0004 (only masked crops leave the machine).

## Global Constraints

- Layers `domain`, `application`, `infrastructure`, `entrypoints`, `platform`, root `container`; the 7 import-linter contracts stay kept (`cd packages/api && uv run --locked lint-imports`). New modules live inside `entrypoints` (contract 5 only sees listed packages).
- Services publish on `127.0.0.1` only (`127.0.0.1:${COOLHUNTER_PORT:-8000}:8000`). Redis has no published port. The SerpAPI terms review (bead `coolhunter-vision-423`) gates any exposure beyond loopback: nothing here may widen it.
- No secret, weight file, photo, dataset, run output or `.env` in an image layer or in git. Secrets reach the container only as run-time environment from compose interpolation.
- Never print, log or store the SerpAPI key. The key lives in the repo `.env` as `SERAPI_API_KEY="..."` with quotes; compose strips the quotes when it interpolates `${SERAPI_API_KEY}`, and `Settings` rejects a quoted value, so compose must be the only reader of that file.
- Never `uv pip install` into the project `.venv`; add dependencies with `uv add --package coolhunter-api <pkg>`, verify with `uv sync --locked` and `uv lock --check`. Do not use `uv run --exact`.
- Docker: never `docker push`, never stop or remove containers or images this plan did not create (another project's Docker Desktop listener already holds host port 8000: use `COOLHUNTER_PORT=8010` for live runs). Name this plan's containers, volumes and images with the `coolhunter-` prefix so cleanup can be exact.
- OCEANS (numbered) photos never reach the VLM, SerpAPI or the test page. Live runs use only `ml/datasets/oceans-snaps/images/ern-demo/demo-01.png` (and `demo-02.png`), with at most 6 real SerpAPI searches per run and a stated total budget of 12 for the whole plan.
- Commits: plain imperative subject, no `Co-Authored-By`, no session id, no mention of Claude, AI, agents or automation. Explicit pathspecs. Never stage `.env.example`, `AGENTS.md`, `docs/agents/`, `.beads/metadata.json`, `README.md`. Never commit images, anything under `ml/datasets/` or `runs/`, `*.pt`, or a result JSON of a real search (bead 423). If pre-commit reformats, re-add, re-commit and verify with `git log -1 --format=%s`.
- Test-first in every code task (test, see it fail, implement, see it pass). Full suite from the repo root: `uv run --locked pytest -q` (warning-free). Ruff: `uv run --locked ruff check . && uv run --locked ruff format --check .`. Tenacity is not touched by this plan.

## Decisions this plan makes (owner to confirm; the ledger records each as a ruling)

- Dockerfile at `packages/api/Dockerfile`, build context the repo root, a root `.dockerignore`; compose file at the repo root. Install with `uv sync --locked --no-dev --package coolhunter-api` so training-only dependencies (vastai, albumentations) stay out.
- `python:3.14-slim` base and `ghcr.io/astral-sh/uv` copied in for the build stage. Task 4 is a gate: if the dependencies do not install or import on Python 3.14 for the local architecture (linux/arm64 on this Mac), stop and report instead of lowering the floor.
- gunicorn with `uvicorn-worker`, default 1 worker (`WEB_CONCURRENCY`), models loaded in the worker lifespan, never `--preload`; request timeout 300 s, graceful timeout 30 s (a first request took 106 s with the local VLM).
- Weights are volumes, never in the image: `${COOLHUNTER_WEIGHTS_DIR:-./weights}` mounted read-only at `/app/weights`; a named volume `coolhunter-hf` holds the Hugging Face cache; a named volume `coolhunter-quota` holds the SQLite quota file.
- The VLM stays on the host (Ollama): containers reach it at `http://host.docker.internal:11434/v1`, with `extra_hosts: host.docker.internal:host-gateway` so Linux hosts work too.
- The production segmenter is `runs/final/segmenter-12cls-960-epoch75.pt` (docs/experiments.md); the owner copies or links it to `weights/segmenter.pt`. `weights/` is git-ignored through `*.pt` and is not created by this plan.
- `opencv-python` is replaced by `opencv-python-headless` for every platform through a uv override (nothing in the repo calls `imshow`, `namedWindow` or `waitKey`: Task 7 re-checks). CPU-only torch comes from the PyTorch CPU index on Linux only.
- The test page loads no external script or stylesheet; match thumbnails are `<img>` elements pointing at the listing hosts, because the spec hotlinks thumbnails to the client. The page sets a Content-Security-Policy and renders every response string with `textContent`, never `innerHTML`.

## Review Focus

- `SERAPI_API_KEY` missing in `.env`: `docker compose up` stops at once with a one-line message naming the variable, not a restart loop and not a first-request 502.
- Weights or the Hugging Face cache not mounted, or Ollama not running: startup fails fast (weights, Redis) or the first request returns a problem+json with a note, never a hang; the container is not restarted in a loop (`restart: on-failure:3`).
- Host port 8000 already taken: `COOLHUNTER_PORT` moves it; the Redis service is unreachable from the host.
- A listing title such as `<img src=x onerror=alert(1)>` and a link such as `javascript:alert(1)` render as inert text and a disabled link on the page.
- An EXIF-rotated photo: boxes and polygons drawn by the page line up, because the service returns coordinates of the oriented image and the browser displays the oriented image.
- A photo with zero garments, a response with `matches: []`, and `description: null` render without a JavaScript error.
- CLI: server down prints one line and exits 2 with no traceback; a non-image file prints the problem slug the server returned and exits 1; a missing file exits 2; the photo's file name never appears in the output.
- Read-only root filesystem and non-root user: uploads spool to a tmpfs `/tmp`, the cache and quota paths are the only writable mounts, and the app still serves a request.
- The quota count survives `docker compose down` and `up` (volume), and Redis content does not (no persistence).
- Several gunicorn workers starting at once do not fail with `database is locked` on the quota file.

---

## File Structure

```
packages/api/src/coolhunter_api/
  platform/settings.py                modify: port setting (Task 1)
  entrypoints/cli.py                  create: coolhunter-api serve | match (Task 1)
  infrastructure/quota.py             modify: busy_timeout before WAL (Task 2)
  entrypoints/page.py                 create: GET / handler, CSP (Task 3)
  entrypoints/static/index.html       create: the test page (Task 3)
  entrypoints/api.py                  modify: mount the page route (Task 3)
packages/api/pyproject.toml           modify: script entry, gunicorn, uvicorn-worker, package data (Tasks 1, 3, 4)
packages/api/Dockerfile               create: stages base, build, dev, prod (Tasks 4, 5, 7)
.dockerignore                         create (Task 4)
docker-compose.yml                    create: redis, api (prod), api-dev (dev) (Task 5)
api.just, Justfile                    create / modify: `mod api` recipes (Task 6)
pyproject.toml, uv.lock               modify: CPU torch source, opencv override (Task 7)
docs/running-the-api.md               create: owner-facing run guide (Task 8)
docs/api-image-size.md                create: measurements table (Tasks 4, 7)
docs/superpowers/specs/2026-12-04-api-design.md   modify: status, Docker section, measurements (Task 8)
packages/api/tests/                   test_cli.py, test_quota.py, test_page.py, test_deploy_files.py
```

---

### Task 1: `coolhunter-api` CLI and the `port` setting

**Files:**
- Create: `packages/api/src/coolhunter_api/entrypoints/cli.py`
- Modify: `packages/api/src/coolhunter_api/platform/settings.py`, `packages/api/pyproject.toml`
- Test: `packages/api/tests/test_cli.py`, `packages/api/tests/test_settings.py`

**Interfaces:**
- Consumes: `Settings`; `POST /v1/match` and `GET /healthz` as built in plan 2b (problem+json errors have `type`, `title`, `status` and an empty `detail`).
- Produces: `Settings.port: int = Field(8000, ge=1, le=65535)`; `def main(argv: list[str] | None = None) -> int`; a `[project.scripts]` entry `coolhunter-api = "coolhunter_api.entrypoints.cli:main"`.

- [ ] **Step 1: Failing tests.** In `test_settings.py`: `port` defaults to 8000 and `COOLHUNTER_PORT=0` and `=70000` are rejected. In `test_cli.py`, with `httpx.MockTransport` injected through a module-level `_client(timeout)` factory the tests monkeypatch:
  - `match photo.png` posts a multipart `photo` field to `<url>/v1/match`, prints the response JSON (indented with `--pretty`, one line otherwise) to stdout and returns 0.
  - `match --summary` prints one line per person and garment (`person 0: jeans: <description> -> 5 matches`), never the file name.
  - a 4xx/5xx problem+json prints `error: <slug> (<status>)` to stderr and returns 1.
  - a connection error prints `error: cannot reach <url>` to stderr and returns 2; a missing file prints `error: no such file` and returns 2; neither prints a traceback or the file name.
  - `match` sends the file bytes unchanged (compare the multipart body) and never reads `.env` or any environment variable other than `COOLHUNTER_API_URL` (default `http://127.0.0.1:8000`, overridden by `--url`).
  - `serve` calls `uvicorn.run("coolhunter_api.entrypoints.main:app", host=str(settings.host), port=settings.port)` (monkeypatch `uvicorn.run`) and logs one warning, type and host only, when the host is not loopback.
- [ ] **Step 2: Run them; expect FAIL** (`ModuleNotFoundError: coolhunter_api.entrypoints.cli`).
- [ ] **Step 3: Implement** `cli.main` with `argparse` subparsers `serve` and `match PHOTO [--url] [--timeout 300] [--pretty] [--summary]`; `uvicorn` is imported inside `serve` only. Add the `port` field and the script entry (`uv sync --locked` afterwards; no new dependency).
- [ ] **Step 4: Run the new tests, the import-linter contracts and ruff; expect PASS.**
- [ ] **Step 5: Commit** `Add the coolhunter-api command line and a port setting`.

### Task 2: Quota file survives several workers starting at once

**Files:**
- Modify: `packages/api/src/coolhunter_api/infrastructure/quota.py`
- Test: `packages/api/tests/test_quota.py`

**Interfaces:**
- Consumes: `SqliteQuotaStore` from plan 2b (WAL, `busy_timeout=5000`, `BEGIN IMMEDIATE`).
- Produces: the same store; `PRAGMA busy_timeout` is issued before `PRAGMA journal_mode=WAL` on every new connection.

- [ ] **Step 1: Failing test** `test_first_connections_wait_for_a_locked_database`: a raw `sqlite3` connection holds `BEGIN EXCLUSIVE` on a fresh quota file for 0.3 s in a thread while `SqliteQuotaStore.start()` and a first `reserve` run; both must succeed instead of raising `database is locked`. Also assert from a recorded pragma list that busy_timeout is set before journal_mode.
- [ ] **Step 2: Run it; expect FAIL** (OperationalError, or the pragma-order assertion).
- [ ] **Step 3: Reorder the pragmas** in the connect hook (one-line change plus a comment saying why).
- [ ] **Step 4: Run the quota tests; expect PASS.**
- [ ] **Step 5: Commit** `Wait on a locked quota file before switching it to WAL`.

### Task 3: Test page at `GET /`

**Files:**
- Create: `packages/api/src/coolhunter_api/entrypoints/page.py`, `packages/api/src/coolhunter_api/entrypoints/static/index.html`
- Modify: `packages/api/src/coolhunter_api/entrypoints/api.py`, `packages/api/pyproject.toml` (the HTML must ship in the wheel/editable install: confirm with `uv build --package coolhunter-api` listing it)
- Test: `packages/api/tests/test_page.py`

**Interfaces:**
- Consumes: the `MatchResponse` JSON of plan 2b (`people[].person{index,box,score}`, `people[].garments[]{id,class,score,box,polygon,region,association,description,matches[]{title,price,currency,merchant,thumbnail_url,link,score}}`, `unassigned[]`, `notes[]`, `versions`), box and polygon in pixels of the oriented photo.
- Produces: `def page_response() -> HTMLResponse` in `page.py`, registered as `GET /` with `include_in_schema=False`; the response carries `Content-Security-Policy: default-src 'none'; script-src 'self' 'sha256-<hash of the inline script>'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data: https:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`. The hash is computed at import time from the file, so editing the page cannot desync it.

- [ ] **Step 1: Failing tests** (httpx `ASGITransport` against `create_app` with fakes):
  - `GET /` returns 200, `text/html`, the four headers above, and a CSP whose script hash equals the SHA-256 of the page's single inline `<script>` body.
  - The page source contains no `http://` or `https://` URL, no `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write` or `eval(`, and no external `<script src>` or `<link href>`.
  - `/docs`, `/redoc`, `/openapi.json` stay 404 and `POST /` is 405 with `Allow: GET`.
  - `GET /` does not construct or touch the container's adapters (use a container whose providers raise if resolved).
- [ ] **Step 2: Run; expect FAIL** (404).
- [ ] **Step 3: Write the page**, plain JavaScript, no framework:
  - a file input and a Match button; it shows the chosen photo in an `<img>` from `URL.createObjectURL` (revoked on change) and overlays a `<canvas>` sized to the image's `naturalWidth` x `naturalHeight`, scaled with CSS;
  - `fetch('/v1/match', {method:'POST', body: FormData})`, a busy state with elapsed seconds (a request can take minutes), problem+json shown as `error: <slug> (<status>)`;
  - boxes and polygon outlines drawn per person in distinct colours, a garment list per person with class, description and up to 5 matches (thumbnail `<img referrerpolicy="no-referrer" loading="lazy">`, title, price and merchant as text);
  - every response string is assigned through `textContent` or `setAttribute` on a created element; a match `link` becomes an `<a>` only when `new URL(link).protocol === 'https:'` (else plain text), with `rel="noopener noreferrer"`, `target="_blank"`; `notes[]` and `versions` are shown at the bottom.
- [ ] **Step 4: Run the page tests; expect PASS.** Add a Node-free JavaScript logic check only if Node is already installed: otherwise the live browser check in Task 8 covers rendering.
- [ ] **Step 5: Commit** `Serve a test page that draws the match response over the photo`.

### Task 4: Production image and the Python 3.14 gate

**Files:**
- Create: `packages/api/Dockerfile`, `.dockerignore`, `docs/api-image-size.md`
- Modify: `packages/api/pyproject.toml`, `uv.lock` (gunicorn, uvicorn-worker)
- Test: `packages/api/tests/test_deploy_files.py`

**Interfaces:**
- Consumes: `coolhunter_api.entrypoints.main:app`, `Settings`.
- Produces: image target `prod`, tagged `coolhunter-api:prod`; build command `docker build -f packages/api/Dockerfile --target prod -t coolhunter-api:prod .`; user `app` (uid 10001); `WORKDIR /app`; env `HF_HOME=/models/hf`, `COOLHUNTER_HOST=0.0.0.0`, `COOLHUNTER_QUOTA_DB_PATH=/data/quota.db`, `COOLHUNTER_SEGMENTER_WEIGHTS=/app/weights/segmenter.pt`, `COOLHUNTER_PERSON_WEIGHTS=/app/weights/yolo11n-seg.pt`; `CMD` gunicorn with `-k uvicorn_worker.UvicornWorker -w ${WEB_CONCURRENCY:-1} -b 0.0.0.0:8000 --timeout 300 --graceful-timeout 30 coolhunter_api.entrypoints.main:app`.

- [ ] **Step 1: Gate.** Run `uv add --package coolhunter-api gunicorn uvicorn-worker`, then a throwaway build with the target Dockerfile stage `build` and `docker run --rm coolhunter-api:build python -c "import torch, timm, open_clip, ultralytics, faiss, cv2, redis, langgraph, fastapi, dependency_injector, coolhunter_core, coolhunter_api.entrypoints.main"`. If any dependency has no Python 3.14 wheel for linux/arm64 or an import fails, stop and report the exact error; do not lower `requires-python` or change the base image on your own.
- [ ] **Step 2: Failing tests** in `test_deploy_files.py` (read files from the repo root; PyYAML is already in the lock through ultralytics, confirm before using it):
  - `.dockerignore` lists `.git`, `.env`, `.venv`, `runs`, `data`, `ml/datasets`, `*.pt`, `.superpowers`, `.beads`, `docs`, `tests`, `__pycache__`, `weights`;
  - the Dockerfile has stages named `build`, `dev`, `prod`; `prod` sets `USER app` before `CMD` and has no `COPY` of `.env`, `*.pt`, `runs`, `ml` or `data`; no `ARG` or `ENV` name containing `KEY`, `SECRET`, `TOKEN` or `PASSWORD`; it never runs `--preload`.
- [ ] **Step 3: Write the Dockerfile.** Stage `build`: `FROM python:3.14-slim`, uv copied from `ghcr.io/astral-sh/uv`, `UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy`, copy `pyproject.toml uv.lock` plus `packages/` (and the root `src/` only if `uv sync` needs the root project's sources: confirm; the root project is not installed because of `--package`), `uv sync --locked --no-dev --package coolhunter-api --no-editable`. Stage `prod`: `FROM python:3.14-slim`, create user `app`, copy `/app/.venv` from `build`, `PATH` first on `.venv/bin`, `HEALTHCHECK` with `python -c "urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"`, `EXPOSE 8000`.
- [ ] **Step 4: Build, run the import smoke again against `prod`, start it with a throwaway Redis and no weights, and confirm it exits with the settings message `weights not found` (fail fast) and not a traceback of a model load.** Record the image size in `docs/api-image-size.md` as row "baseline (before slimming)" with date, architecture, `docker image ls` size and the `docker history` top 5 layers.
- [ ] **Step 5: Commit** `Add a production image for the API` (the Dockerfile, `.dockerignore`, the size note, pyproject, lock and the test file; explicit pathspecs).

### Task 5: Dev target and compose file

**Files:**
- Modify: `packages/api/Dockerfile`
- Create: `docker-compose.yml`
- Test: `packages/api/tests/test_deploy_files.py`

**Interfaces:**
- Consumes: the `prod` target from Task 4; `.env` for interpolation only.
- Produces: services `redis` (`redis:8`, command `redis-server --save "" --appendonly no`, no `ports`, healthcheck `redis-cli ping`), `api` (target `prod`, profile `prod`) and `api-dev` (target `dev`, profile `dev`, source bind-mounted); image names `coolhunter-api:prod` and `coolhunter-api:dev`; volumes `coolhunter-hf` and `coolhunter-quota`; one default compose network (the API needs outbound access to the host VLM and SerpAPI; Redis is reachable only by service name and publishes nothing).

- [ ] **Step 1: Failing tests** (parse `docker-compose.yml`):
  - `redis` has no `ports` and its command contains `--save ""` and `--appendonly no`;
  - `api` and `api-dev` publish exactly `127.0.0.1:${COOLHUNTER_PORT:-8000}:8000`, are in profiles `prod` / `dev` respectively and in no other, and `depends_on` redis with `condition: service_healthy`;
  - `COOLHUNTER_SERPAPI_KEY` is `${SERAPI_API_KEY:?set SERAPI_API_KEY in .env}`, no literal key-looking string appears anywhere in the file, no `env_file:` entry points at `.env`;
  - `COOLHUNTER_REDIS_URL` is `redis://redis:6379/0`; `COOLHUNTER_VLM_BASE_URL` defaults to `http://host.docker.internal:11434/v1`; `extra_hosts` contains `host.docker.internal:host-gateway`;
  - `api`: `read_only: true`, `tmpfs: [/tmp]`, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, `restart: on-failure:3`; weights mounted `:ro`.
- [ ] **Step 2: Run; expect FAIL** (no file).
- [ ] **Step 3: Write the compose file and the `dev` target** (`FROM build AS dev`; `uv sync --locked --package coolhunter-api` with the dev group, editable, `CMD uvicorn coolhunter_api.entrypoints.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir /app/packages`; compose bind-mounts `./packages` over `/app/packages` for `api-dev` only). Run `docker compose --profile prod config -q` and `--profile dev config -q` with a dummy `SERAPI_API_KEY` exported inline for the command only; both must validate. `docker compose config` must not be piped to a file or the log (it prints interpolated secrets).
- [ ] **Step 4: Run the deploy-file tests and the missing-key check:** `env -u SERAPI_API_KEY docker compose --profile prod config -q` must fail with the `set SERAPI_API_KEY in .env` message (run it in a directory without a `.env`, e.g. a temp copy of the compose file with `--project-directory`).
- [ ] **Step 5: Commit** `Add a compose file with Redis, a quota volume and dev and prod profiles`.

### Task 6: `just` recipes

**Files:**
- Create: `api.just`
- Modify: `Justfile` (one line: `mod api`)

**Interfaces:**
- Produces: `just api::build`, `up` (prod profile, detached), `up-dev` (dev profile, foreground), `down`, `logs`, `match PHOTO` (runs `uv run --locked coolhunter-api match PHOTO --url http://127.0.0.1:${COOLHUNTER_PORT:-8000} --summary`), `size` (prints `docker image ls coolhunter-api` and appends nothing).

- [ ] **Step 1:** Write the recipes; every recipe is a single documented command (a comment line above each, as in the Justfile).
- [ ] **Step 2:** `just --list --list-submodules` shows the `api` module; `just api::build` builds the prod image; no recipe prints the environment or `docker compose config`.
- [ ] **Step 3: Commit** `Add just recipes for building and running the API`.

### Task 7: Slim the image, measure each step

**Files:**
- Modify: `pyproject.toml`, `uv.lock`, `packages/api/Dockerfile`, `packages/core/pyproject.toml` (only if the override needs the headless name), `docs/api-image-size.md`
- Test: `packages/api/tests/test_deploy_files.py`

**Interfaces:**
- Consumes: the baseline row from Task 4.
- Produces: `docs/api-image-size.md` as a table `step | image size | saved | kept`, and the kept changes.

- [ ] **Step 1: Re-check the headless claim:** `grep -rnE "imshow|namedWindow|waitKey|destroyAllWindows" packages src ml scripts tests --include='*.py'` returns nothing (if it does, keep `opencv-python` on non-Linux through the override marker and say so in the table).
- [ ] **Step 2: One change at a time, each followed by `uv lock`, `uv sync --locked`, the full suite, a rebuild and a recorded size:**
  1. CPU torch on Linux: `[[tool.uv.index]] name = "pytorch-cpu", url = "https://download.pytorch.org/whl/cpu", explicit = true` and `[tool.uv.sources] torch` / `torchvision` with `index = "pytorch-cpu", marker = "sys_platform == 'linux'"` in the root `pyproject.toml` (keep the existing workspace sources). On linux/arm64 the PyPI wheel is already CPU-only, so the saving is expected on amd64 only: record the arm64 number and mark the amd64 number "not measured (no amd64 builder)" unless `docker buildx build --platform linux/amd64` runs in reasonable time.
  2. Headless OpenCV: `[tool.uv] override-dependencies = ["opencv-python; sys_platform == 'never'"]` plus `opencv-python-headless>=5.1.0.95` in `coolhunter-core` (and the root project, which also lists `opencv-python`). Verify `python -c "import cv2; print(cv2.__version__)"` on the Mac venv and in the image, and that the core and api suites pass.
  3. Image hygiene: `--no-install-project` cache layering, removal of `*.pyc` duplicates only if `UV_COMPILE_BYTECODE` doubled the size, no pip/uv in the runtime stage, `PYTHONDONTWRITEBYTECODE`. Keep a step only when it saves at least 20 MB.
  4. List, do not implement, the next candidates with their measured size (`pip`-style `du` of site-packages top 10): `faiss-cpu` (core dependency the API never loads), `pycocotools`, `open-clip-torch` transformers duplicates.
- [ ] **Step 3: A test** asserts the Dockerfile still has no `pip install` or `uv pip` line and that `uv lock --check` passes in the repo (run as a normal command, not inside pytest).
- [ ] **Step 4: Commit each kept step separately** (`Use the CPU torch wheels on Linux`, `Use headless OpenCV`, ...), then `Record the measured image size`.

### Task 8: Live run through compose, guide, spec and beads

**Files:**
- Create: `docs/running-the-api.md`
- Modify: `docs/superpowers/specs/2026-12-04-api-design.md`

**Interfaces:**
- Consumes: everything above; Ollama running on the host with `gemma3:12b`; the weights placed at `weights/segmenter.pt` and `weights/yolo11n-seg.pt` (the controller copies them for the run; the controller, not the plan, decides whether to link or copy, and neither is committed).

- [ ] **Step 1: Prepare.** `mkdir -p weights && ln -sf "$PWD/runs/final/segmenter-12cls-960-epoch75.pt" weights/segmenter.pt && ln -sf "$PWD/yolo11n-seg.pt" weights/yolo11n-seg.pt` (symlinks resolve outside the mount: copy the files instead if the mount cannot follow them, and say which was used). `export COOLHUNTER_PORT=8010`; the key is read only by compose from `.env`.
- [ ] **Step 2: First run.** `just api::up`, wait for `healthy`, then `just api::match ml/datasets/oceans-snaps/images/ern-demo/demo-01.png`. Expect 200, people and descriptions, at most 5 matches per searched garment, `versions` filled, searches used reported from the quota file (`docker compose exec`-free: read it with `docker run --rm -v coolhunter-quota:/data:ro python:3.14-slim python -c ...`). Record first-request time and memory (`docker stats --no-stream`). Stop and report on any 5xx with the container log lines (they contain no secrets by design).
- [ ] **Step 3: Repeat** the same request: same descriptions, zero new searches, faster. Then `docker compose --profile prod down` and `up` again: the quota count is unchanged and the cache is empty (a new photo request searches again, budget permitting: otherwise only check the count).
- [ ] **Step 4: Page.** Open `http://127.0.0.1:8010/` with the browser tools, load `demo-01.png`, run the match, confirm boxes, outlines, descriptions and thumbnails render and the console has no CSP violation other than blocked thumbnails from hosts the CSP should allow (record any). Save no screenshot in the repo.
- [ ] **Step 5: Read-only filesystem check:** `docker inspect` shows `ReadonlyRootfs true` and the run above passed under it; `docker run --rm coolhunter-api:prod sh -c 'ls -a /app; find / -name "*.pt" -o -name ".env" 2>/dev/null | head'` shows no weights and no `.env` in the image.
- [ ] **Step 6: Clean up exactly:** `docker compose --profile prod down` (keep the volumes), remove `weights/` symlinks, confirm port 8010 is free and no `coolhunter-` container is left running, and that only `coolhunter-*` objects were touched.
- [ ] **Step 7: Write `docs/running-the-api.md`:** prerequisites (Docker, Ollama with `gemma3:12b`, weights, `.env` with `SERAPI_API_KEY`), the four commands, ports, what each volume holds, the CLI, the page, how to move the port, how to read the quota, what is not done (exposure beyond loopback, bead 423). Update the spec: Status line (plan 2c implemented and verified live on its date), replace the "Docker and processes" paragraph's file layout with the real one, add the measured sizes and latencies to "Measured". Update beads with `bd update coolhunter-vision-z9a` (note only; leave 423 and uqu open as appropriate).
- [ ] **Step 8: Commit** `Document running the API and record the container run`.

---

## Self-review notes

- Spec coverage ("Order of work" step 4: Docker targets, compose with Redis, CLI client, test page, image slimming and measurement): Tasks 4-5, 5, 1, 3, 7; guide and live proof: Task 8. Deferred 2b items that belong here: quota pragma order (Task 2), the unused `host` setting (Task 1 wires `host` and `port` into `serve`).
- Left out on purpose: HEIC upload support (owner chose not to add `pi-heif`), authentication, TLS, any exposure beyond `127.0.0.1`, CI, the garment-cap remedy (a separate spec change awaiting the owner's decision), amd64 image measurement unless a builder is available.
