# Keiki setup

How to connect the Coolhunter agent on Keiki to your local API. Read `docs/superpowers/specs/2026-12-05-keiki-interface.md` for the design and `docs/adr/0005-the-keiki-channel-receives-whole-photos.md` for the privacy decision. Never paste secrets into chat, and never quote them in shell commands.

## 1. Switch the agent to the external harness

The Coolhunter agent starts on Keiki's hosted harness. Switching it to `external` in `push` mode replaces its hosted prompt. Do this only on purpose.

- Dashboard: open the agent, Setup, Connect your agent, External, Push.
- Or the Keiki API: `agents.post_by_id` with `harness: "external"`, then `agents.put_harness_connection` with `{mode: "push"}`.

The dispatch URL comes later (step 6), once the tunnel exists.

## 2. Create the signing secret

1. After switching to external, generate the signing secret in the dashboard (or with `agents.post_harness_signing_secret`).
2. It is per agent, looks like `whsec_...` and is shown once. Generating it again rotates it and invalidates the old one.
3. Put it in the repo `.env`:

   ```
   COOLHUNTER_KEIKI_SIGNING_SECRET=<the secret>
   ```

## 3. Settings

All are optional except the secret and the Conversation id once paired. Set them in `.env`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `COOLHUNTER_KEIKI_ENABLED` | false | With false the route does not exist (404). Enabled without a secret fails at startup. |
| `COOLHUNTER_KEIKI_SIGNING_SECRET` | none | The `whsec_...` secret. |
| `COOLHUNTER_KEIKI_CONVERSATION_ID` | none | The only Conversation that is answered. Until it is set, nothing is answered. |
| `COOLHUNTER_KEIKI_PAIRING` | false | Print the first Conversation id seen, once. Setup only. |
| `COOLHUNTER_KEIKI_HOSTS` | `["onkeiki.com"]` | Hosts allowed for the turn and attachment URLs, as a JSON list. |
| `COOLHUNTER_KEIKI_TURN_TIMEOUT_SECONDS` | 480 | Our limit per turn. |

Set the hosts as JSON, for example `COOLHUNTER_KEIKI_HOSTS=["onkeiki.com","api.onkeiki.com"]`. The real turn URL and attachment hosts are unverified. If the first Live Test (step 7) logs `outcome=ignored reason=host`, add the real host to this list and restart.

`COOLHUNTER_KEIKI_API_KEY` in `.env` is not a setting of the API. Only Keiki's own tunnel script uses it (see step 5).

## 4. Start the services

0. Start Postgres and migrate it, once per database: `just api db`. The API keeps its search quota and chat memory there.
1. Start Redis: `docker start coolhunter-redis`. The first time, create it with persistence off: `docker run -d --name coolhunter-redis -p 127.0.0.1:6379:6379 redis:8 --save "" --appendonly no`. Later runs use `docker start coolhunter-redis`.
2. Ollama must serve gemma3:12b on 127.0.0.1:11434.
3. Start the API on a fixed port: `COOLHUNTER_KEIKI_ENABLED=true just api::serve 8010` (or `just api::dev` with the variable set).

## 5. Open the tunnel

1. Run `just api::tunnel 8010`. It is a quick Cloudflare tunnel, so the address changes on every run.
2. Copy the printed `https://...` address for the next step.
3. The quick tunnel is for the smoke test only. Before any unattended use, a named Cloudflare tunnel whose ingress allows only `/keiki/turn` is required.
4. The tunnel guard answers 404 to every path except `/keiki/turn` for requests that came through the tunnel, so `/v1/match`, `/` and `/healthz` stay local.

Alternative: Keiki's own `tunnel.sh` (run with `curl | sh` and the agent API key) registers the URL for you, so you can skip step 6. Run it with `PORT=8010 TURN_PATH=/keiki/turn`. Read the script before running it.

## 6. Set the dispatch URL

1. Set the agent's `dispatchUrl` to `https://<address>/keiki/turn`: dashboard (Setup, Connect your agent, External, Push) or `agents.put_harness_connection` with `{mode: "push", dispatchUrl: "https://<address>/keiki/turn"}`.
2. Redo this on every tunnel run, because the address changes.

## 7. Pair the Conversation

1. Restart the API once with `COOLHUNTER_KEIKI_PAIRING=true` and no `COOLHUNTER_KEIKI_CONVERSATION_ID`.
2. In the Keiki dashboard, Live Test, send "hi".
   The pairing turn is never completed, so Live Test waits up to 10 minutes and the turn then fails. That is expected: copy the id without waiting.
3. Copy the Conversation id printed in the API's terminal into `COOLHUNTER_KEIKI_CONVERSATION_ID`.
4. Set `COOLHUNTER_KEIKI_PAIRING=false` (or remove it) and restart.

## 8. Smoke checklist

Do these in order and tick them off.

1. Live Test, text only. Expect the help text.
2. Live Test with your own photo. Expect the "working" message, then the result. Live Test and `talk_to_agent` replies are captured by Keiki, not delivered.
3. One real iMessage through the shared free line (5 messages in, 5 out). Ask before connecting it.
4. Watch the API log for `keiki_turn outcome=...` lines. A `rejected reason=signature` line on the first Live Test (a 401 for Keiki) can mean `whsec_` is not the raw HMAC key (unverified).
5. Delivery check: stop the API and send a turn. Push turns are synchronous, so the turn fails and Keiki does not queue it. The agent page shows the latest delivery outcome.

If a real turn differs from what the spec assumes, record it in the spec's "Unverified" section.

## Privacy

- Keiki stores photos for up to 90 days (no delete call; clearing the conversation history removes them) and a third-party media model describes them (ADR 0005).
- Send only your own photos, or ones you may share. Never OCEANS photos.
- Our service still sends only masked crops onward (ADR 0004).
- Open questions for Keiki support: turning the media step off, deletion on request, hosting region and subprocessors, a data processing agreement, whether the signed attachment link is single use. The ticket is "Ask Keiki support".
- Bead 423 still gates any wider exposure of the API.

## Limits

- v1 is text only. No cards.
- One Conversation, and one turn at a time.
- Push mode only. Inbox mode is a later option.
- Keiki's turn deadline defaults to 10 minutes. Ours is 8 (480 seconds).
- HEIC: iPhone photos arriving as `image/heic` or `image/heif` are supported and converted to PNG locally; supported, verify on the first iPhone photo. HEIC and HEIF image sequences still get the help text.
- Unverified: whether a plain-text link renders as a link in iMessage, and whether the shared free line can serve a push agent.

## Sources

- Rotating the signing secret: `agents.post_harness_signing_secret` (Keiki API, `POST /agents/:id/harness/signing-secret`) rotates an external harness credential and returns the secret once.
- Switching and push mode: `agents.put_harness_connection` configures mode `inbox` or `push` and `dispatchUrl`; `agents.post_by_id` accepts `harness: "external"` (Keiki API).
- Tunnel script: Keiki's `tunnel.sh` supervisor, with `KEIKI_API_KEY`, `PORT` and `TURN_PATH`, registers the public URL in push mode (external-harness doc, section "Push through a tunnel", https://onkeiki.com/docs/external-harness.md, fetched 2026-12-05).
- Synchronous push turns: if the endpoint is down the turn fails rather than being queued, and the agent page shows the latest delivery outcome (same doc).
- Live Test and `talk_to_agent` turns are held back, so replies are captured, not delivered: from the docs (Keiki research notes), not yet confirmed on this agent.
