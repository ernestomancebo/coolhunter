# Keiki Turn Route Implementation Plan (plan 2d)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person texts a Photo to the Keiki agent and gets the Garments and Matches back as text, through one new route `POST /keiki/turn` in the existing API.

**Architecture:** Keiki (external harness, `push` mode) posts a signed turn. The route verifies the signature, answers `202`, and a tracked background task downloads the Photo, runs the same graph as `POST /v1/match`, sends at most two text messages through Keiki's turn API, and completes the turn. Signature check and reply formatting are pure functions; the Keiki HTTP client is an infrastructure adapter; the turn processor and route live in `entrypoints`.

**Tech Stack:** FastAPI, httpx (already a dependency), tenacity (already used in adapters), Redis (already used), stdlib `hmac`. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-05-keiki-interface.md` (binding). Also ADR 0004, ADR 0005, `docs/superpowers/specs/2026-12-04-api-design.md`. Keiki's own docs are saved outside the repo; the facts this plan needs are copied into the tasks.

## Global Constraints

- Python >=3.14; code in `packages/api/src/coolhunter_api`; tests in `packages/api/tests`; run `cd packages/api && uv run --locked lint-imports` (existing 7 contracts must pass; do not weaken one), `uv run --locked pytest packages/api packages/core -q` from the repo root, `uv run ruff check` and `uv run ruff format --check` from the repo root.
- No new dependency. Never `uv pip install` into the project venv; never `uv run --exact`.
- Nothing from a Photo, a Description, a Listing, the Conversation id, the turn token or the signing secret is logged or placed in an exception message. Logs carry only an outcome slug and elapsed time.
- Secrets are `SecretStr`; a quoted value is rejected like the other keys.
- `keiki_enabled` is false by default; with it false, `POST /keiki/turn` answers `404` and no Keiki code runs.
- Hosts: the turn URL and the attachment URL must be `https` with a host in `keiki_hosts` (default `("onkeiki.com",)`, subdomains allowed only if listed). Never send the turn token to any other host. Redirects are not followed.
- At most 2 messages per turn; each at most 1500 characters; Matches that do not fit are dropped, never split mid-entry.
- Commit subjects: plain imperative, no attribution lines, explicit pathspecs. Never stage `.env.example`, `AGENTS.md`, `docs/agents/`, `README.md`, `.beads/metadata.json`, images, `ml/datasets/`, `runs/`, `*.pt`. OCEANS photos never leave the machine; a live run uses only the owner's own photo and only with the owner's go-ahead.
- Real SerpAPI output is never committed. Fixtures are hand-written.

## Review Focus

- A body altered by one byte, a missing or malformed signature header, a timestamp older than 5 minutes or in the future: `401`, no work, no reply.
- A turn delivered twice (same turn id): processed once.
- A Conversation that is not the allow-listed one: `202`, no download, no reply, no log line containing it.
- An attachment whose URL host is not allowed, redirects off-host, is not an image, is larger than the upload limit, or is a decompression bomb: one failure message, turn completed `failed`, token never sent elsewhere.
- A result with zero Garments, a Match with no price or merchant, a Description full of non-ASCII or 500 characters, 10 Persons: the reply stays under the length cap and never raises.
- Two turns at once: the second waits (one pipeline run at a time) and the first is not delayed.
- The pipeline raising any error, or running past `keiki_turn_timeout_seconds`: the person gets one short failure text and the turn is completed once.
- The API shutting down while a turn runs: the task is cancelled, nothing hangs.

---

## File Structure

- Modify `platform/settings.py`: Keiki settings.
- Create `entrypoints/keiki_signature.py`: `verify_signature`.
- Create `entrypoints/keiki_reply.py`: reply and failure texts.
- Create `infrastructure/keiki.py`: `KeikiClient` (host guard, download, send, complete).
- Modify `entrypoints/uploads.py`: public `decode_photo`.
- Create `entrypoints/keiki_turn.py`: payload model, `TurnProcessor`.
- Create `entrypoints/keiki_route.py`: the route, tunnel guard, task tracking; modify `entrypoints/api.py` to mount it.
- Create `docs/keiki-setup.md`; modify `docs/running-the-api.md` if it exists by then.
- Tests: `test_keiki_settings.py`, `test_keiki_signature.py`, `test_keiki_reply.py`, `test_keiki_client.py`, `test_keiki_turn.py`, `test_keiki_route.py`.

### Task 1: Settings and signature verification

**Files:** modify `platform/settings.py`; create `entrypoints/keiki_signature.py`; tests `test_keiki_settings.py`, `test_keiki_signature.py`.

**Interfaces:**
- Produces on `Settings`: `keiki_enabled: bool = False`, `keiki_signing_secret: SecretStr | None`, `keiki_conversation_id: str | None`, `keiki_pairing: bool = False`, `keiki_hosts: tuple[Hostname, ...] = ("onkeiki.com",)`, `keiki_turn_timeout_seconds: float = Field(480, gt=0)`.
- Produces: `verify_signature(header: str | None, body: bytes, secret: str, now: float, tolerance: float = 300.0) -> bool`.

- [ ] **Step 1: Failing tests.** Settings: defaults above; `COOLHUNTER_KEIKI_SIGNING_SECRET='"abc"'` is rejected the way the SerpAPI key is (copy that test's style); `keiki_enabled=True` without a secret is not a Settings error (the app start-up check in Task 5 owns it). Signature: build `header = f"t={t},v1={hmac.new(secret, f'{t}.'.encode()+body, sha256).hexdigest()}"`; assert True for a valid header at `now=t`; False for: body changed by one byte, wrong secret, `None`, empty string, missing `v1`, non-hex `v1`, non-numeric `t`, `t` 301 s old, `t` 301 s in the future; True at exactly 300 s; extra unknown fields in the header ignored; two `v1` values where one is valid → True.
- [ ] **Step 2: Run, see them fail.** `uv run --locked pytest packages/api/tests/test_keiki_settings.py packages/api/tests/test_keiki_signature.py -q`
- [ ] **Step 3: Implement** both. Header format is exactly `t=<unix>,v1=<hex>[,v1=<hex>]` with HMAC-SHA256 over `"<t>." + raw body`. Compare with `hmac.compare_digest`. Never raise: any parse problem returns False.
- [ ] **Step 4: Run tests, ruff, lint-imports. Commit** "Add the Keiki settings and signature check" (pathspecs: the two source files, two test files).

### Task 2: Reply formatting

**Files:** create `entrypoints/keiki_reply.py`; test `test_keiki_reply.py`.

**Interfaces:**
- Consumes: `MatchResponse` (`entrypoints/schemas.py`: `people[].person.index`, `people[].garments[]` with `class_`, `description`, `matches[]` {title, price, currency, merchant, link}, `unassigned`, `notes`).
- Produces: `ACK = "Working on it, this takes a minute or two."`, `HELP: str`, `FAILURES: dict[str, str]` with keys `"quota"`, `"timeout"`, `"error"` (texts from the spec), `format_result(response: MatchResponse, limit: int = 1500) -> str`.

- [ ] **Step 1: Failing tests** (inline `MatchResponse` built from small dicts; no real Listing data): one Person, one Garment, three Matches → text contains `Person 1`, the class, the Description, and per Match `title, price currency, merchant` and the link on its own line, exactly 3 Matches even if 5 exist; a Garment with empty `matches` prints "no matches found"; `price=None` and `merchant=None` print without "None"; zero Persons and zero Garments → "I could not find any garments in that photo."; `notes` → one final line `Note: ` plus the notes joined by `; `; 10 Persons × 3 Garments → length <= 1500 and no entry cut in the middle (every link present in the text is complete, every entry present is whole); a 500-character Description is truncated with `…` to 200; text never contains a link that is not `https://`; `HELP` contains "one photo" and "90 days" and "third-party".
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Build entries per Garment (header line, Description, up to 3 Match lines); add whole entries while the running length stays under the limit; if entries were dropped add `(N more garments not shown)` and keep the limit. Only `https` links are printed; others are skipped.
- [ ] **Step 4: Run tests, ruff. Commit** "Format the Keiki text replies".

### Task 3: Keiki client

**Files:** create `infrastructure/keiki.py`; test `test_keiki_client.py` (httpx `MockTransport`).

**Interfaces:**
- Produces: `class KeikiClient(client: httpx.AsyncClient, hosts: tuple[str, ...])` with
  - `def check_url(url: str) -> bool` (https and host in `hosts`),
  - `async def download(url: str, max_bytes: int) -> bytes` raises `KeikiError` on a bad host, a redirect, a non-200, or more than `max_bytes` (stream, stop early),
  - `async def send_message(turn_url: str, token: str, text: str, key: str) -> None` (`POST {turn_url}/messages` JSON `{"text","idempotencyKey"}`, `Authorization: Bearer <token>`),
  - `async def complete(turn_url: str, token: str, status: str, error: str | None = None) -> None` (`POST {turn_url}/complete`, JSON `{"status": ..., "error"?: ...}`),
  - `class KeikiError(Exception)` with a fixed message (never the URL, token or body).
- The downloaded attachment is fetched without the bearer token (the signed URL carries its own access). Tenacity: at most 3 attempts on connect errors, timeouts and 5xx, jittered, for `send_message` and `complete` only (the idempotency key makes them safe).

- [ ] **Step 1: Failing tests:** allowed host OK; `http://`, `onkeiki.com.evil.test`, `evil.test`, IP literal, userinfo URL (`https://onkeiki.com@evil.test/`) all refused before any request is made; download over `max_bytes` raises after reading at most `max_bytes + 1`; a 302 raises and no second request is made; the Authorization header is absent on download and present on `send_message`/`complete`; `send_message` body has the idempotency key; two 503 then 200 succeeds, three 503 raises `KeikiError`; no error message contains the token or URL.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Use `follow_redirects=False` per request. Register the client for closing the way the other adapters do (see `infrastructure/container.py`: the shared httpx client is a Singleton with a closer; reuse it, do not open a second one) and add `keiki_client` as a provider with `hosts=settings.provided.keiki_hosts`.
- [ ] **Step 4: Run tests, ruff, lint-imports. Commit** "Add the Keiki client".

### Task 4: Turn processor

**Files:** modify `entrypoints/uploads.py` (add `async def decode_photo(data: bytes, max_bytes: int, max_pixels: int) -> Photo`, with `read_photo` calling it); create `entrypoints/keiki_turn.py`; test `test_keiki_turn.py` (fake `KeikiClient`, fake graph, fakeredis or the existing Redis fake used by `test_redis_stores.py`).

**Interfaces:**
- Produces: `class KeikiTurn(BaseModel)` (extra ignored): `turn_id` (alias `turnId`), `conversation_id` (alias `conversationId`), `held_back` (alias `heldBack`, default False), `turn_url` (from `keiki.turnUrl`), `messages: list[Message]` where `Message.attachments: list[Attachment]` (`id`, `mimeType`, `size`, `url`). A model validator flattens `keiki.turnUrl`.
- Produces: `class TurnProcessor(client, graph_runner, redis, settings)` with
  - `async def accept(turn: KeikiTurn, token: str) -> bool` (dedupe `SET NX` key `keiki:turn:<id>` TTL 3600; allow-list; pairing; host checks; returns True when work should start),
  - `async def process(turn: KeikiTurn, token: str) -> None` (never raises; always completes the turn exactly once).
- `graph_runner` is `Callable[[Photo], Awaitable[MatchResponse]]`; a module-level `asyncio.Lock` (one per processor) serialises runs. Timeout via `asyncio.timeout(settings.keiki_turn_timeout_seconds)`.

- [ ] **Step 1: Failing tests** (each asserts the messages sent and the single `complete` call): image turn → ACK then result text, `completed`; no attachment, two attachments, `application/pdf` → HELP, `completed`; attachment host not allowed → failure text `error`, `failed`, `download` never called; attachment bigger than the limit, corrupt bytes, huge pixel count → `error`, `failed`; `SearchCapExhausted` → `quota` text, `failed`; runner raises `RuntimeError("secret description")` → `error` text, `failed`, the string "secret description" appears in no log record (use `caplog`); runner sleeps past a 0.05 s timeout → `timeout` text, `failed`; `accept` twice with the same id → True then False; other Conversation → False and nothing sent; pairing on and no Conversation id configured → prints the id once (capsys) and returns False; idempotency keys are `<turn id>:ack` and `<turn id>:result`; two concurrent `process` calls never overlap inside the runner; sending the ACK failing does not stop the result; `complete` failing is swallowed and logged as a slug only.
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** The log line is `keiki_turn outcome=<slug> elapsed=<s>`; never log `turn`, text, URLs or ids. Map errors: `SearchCapExhausted` → quota; `TimeoutError` → timeout; any other `Exception` → error. `CancelledError` propagates (shutdown) without completing.
- [ ] **Step 4: Run tests, ruff, lint-imports. Commit** "Add the Keiki turn processor".

### Task 5: The route, the tunnel guard and the wiring

**Files:** create `entrypoints/keiki_route.py`; modify `entrypoints/api.py` (lifespan builds the processor when `keiki_enabled`; extract `async def match_photo(graph, photo) -> MatchResponse` used by both `/v1/match` and the processor, in `entrypoints/pipeline.py`); modify `platform/container.py`/`infrastructure/container.py` only as needed to provide `keiki_client`; test `test_keiki_route.py` using the existing app-with-fakes fixture style of `test_api.py`.

**Interfaces:**
- Produces: `POST /keiki/turn` (only when enabled); a `TunnelGuard` ASGI middleware: any request carrying `Cf-Ray` or `Cf-Connecting-Ip` whose path is not `/keiki/turn` gets a bare `404` problem response, no body detail.
- The route reads the raw body capped at 256 KiB (`413` above), verifies `Keiki-Signature` with the secret, then parses JSON (`422` on bad JSON), reads `Keiki-Turn-Token` (`401` if missing), calls `accept`; if True schedules `process` in a tracked task set on `app.state.keiki_tasks`; always answers `202` with an empty JSON body once the signature is valid. Missing or bad signature: `401` problem response.
- Lifespan: with `keiki_enabled` and no secret, startup raises `RuntimeError("keiki signing secret missing")` before serving; on shutdown all tasks are cancelled and awaited.

- [ ] **Step 1: Failing tests:** disabled → `404`; enabled and signed correct turn → `202` and the processor sees one call with the parsed turn and token; wrong signature → `401` and the processor sees nothing; replayed old timestamp → `401`; body > 256 KiB → `413` before verification work; bad JSON with a valid signature → `422`; missing token header → `401`; tunnel guard: `GET /`, `GET /healthz`, `POST /v1/match` with `Cf-Ray` → `404`, same without the header → unchanged; `POST /keiki/turn` with `Cf-Ray` works; enabled without a secret → app startup raises; shutdown with a running task cancels it within a second; `/v1/match` behaviour unchanged (existing `test_api.py` passes untouched).
- [ ] **Step 2: Run, see them fail.**
- [ ] **Step 3: Implement.** Keep `keiki_route.py` free of business logic: it only authenticates, parses, and hands off. No route is registered when disabled (do not register-and-check).
- [ ] **Step 4: Run the whole suite, ruff, lint-imports, `uv lock --check`. Commit** "Serve the Keiki turn route".

### Task 6: Setup guide and owner-run smoke test

**Files:** create `docs/keiki-setup.md`; update the spec's "Unverified" section with what is learned; test that the guide's env names match `Settings` (small test in `test_keiki_settings.py` that every `COOLHUNTER_KEIKI_*` name in the guide is a real field).

- [ ] **Step 1: Write the guide** for the owner: (1) generate the signing secret in the Keiki dashboard (Setup, Connect your agent, External, Push) and set `COOLHUNTER_KEIKI_SIGNING_SECRET` in the compose environment, never in chat; (2) `COOLHUNTER_KEIKI_ENABLED=true`; (3) a named Cloudflare tunnel with an ingress rule that maps the public hostname to `http://127.0.0.1:<port>` and a final `http_status:404` rule, plus the note that the tunnel guard returns 404 for every path except `/keiki/turn`; (4) set the agent's dispatch URL to `https://<host>/keiki/turn`; (5) pairing: run once with `COOLHUNTER_KEIKI_PAIRING=true`, send "hi" from Live Test, copy the printed Conversation id into `COOLHUNTER_KEIKI_CONVERSATION_ID`, turn pairing off; (6) the smoke checklist: Live Test with text only (expect HELP), Live Test with the owner's own photo (expect ACK then result; replies are captured, not delivered), one real iMessage through the shared line (5 in, 5 out only), then a second delivery check with the API stopped; (7) the retention notice from ADR 0005 and the support-question ticket; (8) bead 423 still gates any wider exposure.
- [ ] **Step 2: Add the settings-names test; run the suite; commit** "Document the Keiki setup".
- [ ] **Step 3 (owner, not an agent):** run the checklist; record any field name or behaviour that differs from the spec in the spec's "Unverified" section and fix the payload model if a real turn differs from the assumed shape (the processor must tolerate it, not crash).

## Self-review notes

- Spec coverage: shape, verification, dedupe, allow-list and pairing, hosts, attachment rules, pipeline reuse and lock, reply and failures, help text, privacy, exposure guard and settings each map to Tasks 1-5; setup and verification map to Task 6.
- Held-back (Live Test) turns are handled like real ones (no special case in code).
- Cards, inbox mode, typing, Ed25519, a second Conversation: out of scope by the spec.
