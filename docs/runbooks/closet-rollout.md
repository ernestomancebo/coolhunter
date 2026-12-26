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

```sh
curl -si -X POST "$PREVIEW/api/queues/read-garment" \
  -H "x-vercel-protection-bypass: $BYPASS" \
  -H 'content-type: application/json' -d '{}'
```

Send the bypass header: without it deployment protection turns the request away and the check proves nothing. The request must be refused **before the function runs**. Look at the deployment's runtime logs: there must be no invocation of `/api/queues/read-garment` for this request. A 400 from the function itself is a failure, not a refusal. If the route can be reached, stop: the closet stays off.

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

```sh
CLOSET_ATTACK_BASE_URL=$PREVIEW CLOSET_ATTACK_BYPASS=$BYPASS \
CLOSET_ATTACK_TOKEN_A=... CLOSET_ATTACK_TOKEN_B=... \
uv run --locked python scripts/closet_upload_attacks.py \
  --preview-host <the preview's host> --photo /path/outside/the/repo/garment.jpg
```

Account B must not have refused to keep pictures. Every line must say `PASS` (exit code 0). Exit code 2 means nothing was proved.

### 5. Speed on real hardware

Add 40 photos in one go. Pass: all are ready within 5 minutes of the last upload, the median `POST /internal/closet/read` span in Logfire is under 6 seconds, and no container ran out of memory. A laptop's timings do not count.

### 6. The secrets

`CLOSET_READ_SECRET` is set for the environment about to be used, is read by both web and api, and differs from `CRON_SECRET`. Gate 2 passing shows the first two on the preview. Repeat this check for staging and for production.

## Evaluation

On the owner's machine, against a labelled set of about 60 photos kept outside the repository: 50 from the [Clothing dataset](https://github.com/alexeygrigorev/clothing-dataset) (CC0) and 10 of the owner's own. It costs one model call for each photo.

```sh
just api fetch-models
just api closet-eval --photos "$HOME/closet-eval/photos" --labels "$HOME/closet-eval/labels.json" \
  --cut-only --cutouts "$HOME/closet-eval/cutouts"     # no model call
# judge each cutout, set "usable" in the labels, then:
just api closet-eval --photos "$HOME/closet-eval/photos" --labels "$HOME/closet-eval/labels.json"
```

The labels file is a JSON list; `just api closet-eval --help` describes each field.

```json
[
  {"photo": "01.jpg", "type": "shirt", "colour": "white", "usable": true},
  {"photo": "02.heic", "type": "t_shirt", "colour": "black", "is_print": true}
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
2. Run gates 2, 3 and 6 again, the evaluation, and the attack script against `https://staging.coolhunter.app`.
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
