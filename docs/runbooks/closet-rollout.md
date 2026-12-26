# Turning the closet on

The closet ([ADR 0022](../adr/0022-closet-photos-are-read-then-deleted.md)) ships off. This is the order for turning it on: release gates on a preview, then staging, then production with the owner's account alone, then everyone. Stop at the first step that fails and report it as it is. **Every production step needs the owner's yes, asked for that step.**

Deployments and variables are described in [app.md](../app.md). A change to a variable takes effect only on a new deployment.

## Settings

| Name | Read by | Value |
| --- | --- | --- |
| `CLOSET_READ_SECRET` | web and api | 32 random bytes (`openssl rand -hex 32`), its own for each environment, and **not** the value of `CRON_SECRET` (the API refuses to start if they match) |
| `COOLHUNTER_CLOSET_ENABLED` | api | `false` until the last step |
| `COOLHUNTER_CLOSET_ACCOUNT_IDS` | api | Clerk user ids that have the closet while the flag is off |
| `COOLHUNTER_CLOSET_READS_AT_ONCE` | api | leave unset (3) until speed has been measured |

Both services are in one Vercel project, so one variable per environment reaches both. Without the secret no photo is read: the web app signs no message, and the API's internal read answers 404.

Preview and staging share a database, a Blob store and a Clerk instance. A preview also migrates that database when it starts, so it creates the closet tables there before the merge.

## Release gates, on a preview

All of these pass before the flag goes on anywhere.

**Set up.** Set `CLOSET_READ_SECRET` for Preview, and `COOLHUNTER_CLOSET_ACCOUNT_IDS` to two test accounts. Keep `COOLHUNTER_CLOSET_ENABLED=false`. Give the pull request the `preview` label.

```sh
PREVIEW=https://<the preview's host>
BYPASS=<Vercel: Deployment Protection, "Protection Bypass for Automation">
```

### 1. The public cannot call the queue consumer

First the control: the same host and headers must reach the app.

```sh
curl -sS -i "$PREVIEW/api/closet/status" \
  -H "x-vercel-protection-bypass: $BYPASS"
```

It must answer **401** with the app's own body, `{"type":"about:blank","title":"Unauthorized","status":401}`. Anything else (a Vercel sign-in page, a failed `curl`) means the request did not reach the app, and the next call would prove nothing.

```sh
curl -sS -i -X POST "$PREVIEW/api/queues/read-garment" \
  -H "x-vercel-protection-bypass: $BYPASS" \
  -H 'content-type: application/json' -d '{}'
```

Fail: any 2xx, or a `curl` that fails or gets no status. The request must be refused **before the function runs**: filter the deployment's runtime logs by the path `/api/queues/read-garment`, and there must be no invocation for this request. A 400 from the function itself is a failure, not a refusal. If the route can be reached, stop: the closet stays off.

Gate 1 passes only after gate 2 has shown, **with the same log filter**, the queue's own invocation. Until then an empty log may only mean that the filter shows nothing.

### 2. One real message leads to a read

As a test account, add one garment photo. Pass: the runtime logs show the queue consumer invoked and `POST /internal/closet/read` answered, the garment turns ready on the Check screen, and its original is gone from `closet-uploads/` in the Blob store.

### 3. The real reader works with zero data retention and the strict schema

On the same garment. Pass, all of these:

- it has a **type**, not only a colour (after four failed model calls a garment is still saved as ready, with its colour alone);
- the logs have no `closet_garment_unnamed` and no `closet_reading_failed`;
- AI Gateway's log shows the call to the reader model (`closet_reader_model`), answered, with zero data retention.

### 4. The links are as narrow as we signed them

Each test account needs a session token that outlasts the run. A normal one lasts 60 seconds. In the test Clerk instance, add a JWT template (say `closet-attacks`, lifetime 1800 seconds); signed in on the preview as each account, run in the browser console:

```js
await window.Clerk.session.getToken({ template: "closet-attacks" })
```

This way of getting a token has not been tried yet. If the script or the API refuses it (401), stop and report it. Delete the template afterwards.

The read probes need a control, so that a refusal is known to be of an address that works: the test Blob store's read-write token. Without it that check fails. Never use the production store's token.

Paste the secrets at a silent prompt, so they stay out of the shell history:

```sh
for name in CLOSET_ATTACK_TOKEN_A CLOSET_ATTACK_TOKEN_B CLOSET_ATTACK_BLOB_TOKEN; do
  printf '%s: ' "$name"; read -rs "$name"; export "$name"; echo
done
CLOSET_ATTACK_BASE_URL=$PREVIEW CLOSET_ATTACK_BYPASS=$BYPASS \
uv run --locked python scripts/closet_upload_attacks.py \
  --preview-host <the preview's host> --photo /path/outside/the/repo/garment.jpg
unset CLOSET_ATTACK_TOKEN_A CLOSET_ATTACK_TOKEN_B CLOSET_ATTACK_BLOB_TOKEN
```

Account B must not have refused to keep pictures. Every line must say `PASS` (exit code 0). Exit code 1 means a check failed or a garment was left behind (its id is printed); 2 means nothing was proved.

The script accepts only 401 or 403 as a refusal (400 and 413 too for a file of the wrong size or type), and prints what Blob answered otherwise. How the real store words each refusal has not been tried: if one fails with another status, report it and the code, and do not widen the list without reading why. A second write to one path may answer 400.

### 5. Speed on real hardware

Add 40 photos in one go, with nothing else using the preview. `LOGFIRE_TOKEN` must be set for it, or there is nothing to measure. Pass, all of these:

- all 40 turn ready within 5 minutes of the last upload, each with a type (so each was cut and named), and the logs have no `closet_garment_unnamed`;
- no container ran out of memory;
- the median reading time is under 6 seconds.

Most `POST /internal/closet/read` spans answer at once ("busy", or nothing to read), so a median over all of them says nothing, and no child span marks a real read (the model call is not traced). Instead take the 40 longest, in Logfire's Explore, over the time window of this batch:

```sql
SELECT count(*) AS spans, median(duration) AS median_seconds
FROM (
  SELECT duration FROM records
  WHERE span_name = 'POST /internal/closet/read'
  ORDER BY duration DESC
  LIMIT 40
) AS longest
```

`spans` must be 40. With 40 real reads in the window, the median of the 40 longest is at least the median of those reads, so under 6 seconds proves the target. It can only err on the slow side. A laptop's timings do not count.

### 6. The secrets

`CLOSET_READ_SECRET` is set for the environment about to be used, is read by both web and api, and differs from `CRON_SECRET`. Gate 2 passing shows the first two on the preview. Repeat this check for staging and for production.

## Evaluation

On the owner's machine, against a labelled set of about 60 photos kept outside the repository: 50 from the [Clothing dataset](https://github.com/alexeygrigorev/clothing-dataset) (CC0) and 10 of the owner's own. It costs one model call for each photo and model: 240 calls for 60 photos and the default grid.

```sh
just api fetch-models
just api closet-eval --photos "$HOME/closet-eval/photos" --labels "$HOME/closet-eval/labels.json" \
  --cut-only --cutouts "$HOME/closet-eval/cutouts"     # no model call
# judge each cutout, set "usable" in the labels, then:
just api closet-eval --photos "$HOME/closet-eval/photos" --labels "$HOME/closet-eval/labels.json"
```

The run prints one grid with a row per reader model. By default they are `openai/gpt-6-luna`, `zai/glm-5.3-flash`, `deepseek/deepseek-v4.1-flash` and `alibaba/qwen3.8-flash`; `--model M`, once for each model, replaces the list. Each photo is cut once and the same grey picture goes to every model, through the app's reader with zero data retention and the strict schema.

| Column | Meaning |
| --- | --- |
| family, type, colour, pattern | share right; pattern only over photos that label one (no target) |
| failed | reads that raised an error or named neither family nor type, of the photos cut |
| read s, total s | median over successful reads: the model call, and cut plus call |
| per 100 | US dollars for 100 photos as the Gateway reported it, else `n/a` |
| verdict | `pass`, or the targets missed |

The usable cutout is shown once above the grid. It and the main colour come from the cutter, so no model changes them. A failed read counts as wrong; its error class is printed under the grid. A model whose host rejects the strict schema, or has no zero-data-retention route, shows as failed reads and does not stop the others. Do not relax the schema or the retention to make it run.

The exit code judges only the reader model in the settings (`COOLHUNTER_CLOSET_READER_MODEL`, the one that would ship): 0 every target met, 1 a target missed, 2 it could not run or that model is not in the grid. So include it when you pass `--model`.

A scored run needs at least 40 photos, each named once. `--cut-only` checks no target: its exit code 0 is not a pass.

The labels file is a JSON list; `just api closet-eval --help` describes each field.

```json
[
  {"photo": "01.jpg", "type": "shirt", "colour": "white", "usable": true},
  {"photo": "02.heic", "type": "t_shirt", "colour": "black", "pattern": "graphic", "is_print": true}
]
```

| Measure | Target |
| --- | --- |
| Usable cutout, including no visible hanger | at least 90% |
| Right family | at least 90% |
| Right type | at least 75% |
| Right main colour name | at least 85% |
| Reading time per photo, median | under 6 seconds |

If a target is missed, only the constants of the colour and verdict code, the cutout's constants and the reader's prompt may change. Judge the cutouts again after any change to the cutter. If it still misses, report it; the targets are not lowered. The earlier cutout experiment ([checks](../research/closet-reading-checks.md)) was below the cutout target.

## Staging

1. Set `CLOSET_READ_SECRET` and `COOLHUNTER_CLOSET_ACCOUNT_IDS` (the test accounts) for `staging`, then merge.
2. Run gates 1, 2, 3 and 6 again with `https://staging.coolhunter.app` (no bypass header where staging is not protected; the control of gate 1 must still answer the app's 401), the evaluation, and the attack script against it.
3. The full flow, on a phone and on a computer:
   - 40 photos ready in under 5 minutes;
   - close the tab after the upload, come back, and finish the questions and Check;
   - delete a garment, turn the pictures off, and use "It's a print" on a refused photo;
   - say "forget me" in the chat while photos are still being read. Then confirm that no `closet_garments` row remains for that `user_key` (it is in the upload path), and nothing under `closet-uploads/{user_key}/` or `closet/{user_key}/`. The day's upload count stays in `closet_settings` until the sweep, on purpose.

Crons do not run on staging or previews. To run the daily sweep by hand:

```sh
curl -H "Authorization: Bearer $CRON_SECRET" https://staging.coolhunter.app/api/cron/purge
```

## Production, the owner's account only

Each step needs the owner's yes.

1. Set `CLOSET_READ_SECRET` (a new value) for Production.
2. Set `COOLHUNTER_CLOSET_ACCOUNT_IDS` to the owner's Clerk user id. `COOLHUNTER_CLOSET_ENABLED` stays `false`.
3. Release (merge the release pull request), which migrates and deploys.
4. Repeat gate 1 on the production host, then gates 2, 3 and 6 with the owner's account.
5. Use it. Watch the logs for `closet_` warnings; after the first night, check that the sweep ran and logged no failure.

The attack script is not meant for production. It refuses without `--production`, which needs the owner's yes like any other step there.

## Everyone

With the owner's yes: set `COOLHUNTER_CLOSET_ENABLED=true` and redeploy. Then move "Closet cleanup" out of "Next" on the landing page.

A failed sweep is only logged, so until an alert exists someone has to look for `closet_` warnings.

## Switching off

Set `COOLHUNTER_CLOSET_ENABLED=false` with `COOLHUNTER_CLOSET_ACCOUNT_IDS` empty, and redeploy (production: with the owner's yes). The closet's routes then answer 404 and the navigation entry goes. Photos already queued are still read. Data stays until the sweep removes it or the person says "forget me".
