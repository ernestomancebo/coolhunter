# Shopper evals

Two [pydantic-evals](https://ai.pydantic.dev/evals/) suites that measure the shopper against the real AI Gateway models. They cost money, so nothing runs them on a pull request or a push: run them yourself, locally or from the Actions tab. CI only runs their unit tests, which never call a model.

## What each suite measures

**intent**: how well each AI Gateway decision model reads a user's reply (ADR 0011). Every row of `intent_phrasings.jsonl` is one case: a reply to one of the shopper's questions at one site, labelled with the intent it expresses (a choose row) or the yes, no or unsure it gives (a confirm row, `null` for unsure). Each model is scored alone, with no fallback. A case passes when the model reads the label; a failed call fails the case and its cause is kept (`failure` attribute: error type and HTTP status, so a 404 is a bad model slug and a `TimeoutError` a slow model). Each case records the `latency_ms` and `cost` the Gateway reported. Per model you get the accuracy overall and per site, the replies it got wrong, p50/p95 latency, the total cost and the failure causes.

**conversation**: whether whole conversations end in the right state and read well. Each case is a scripted conversation (`coolhunter_api/entrypoints/conversation_eval.py`) run through the real shopper graph with the configured models (Router, Stylist and the decision models, with fallback as deployed), on in-memory stores: nothing is saved anywhere and no photo is read (a fake analyser measures the "selfie"). The scenarios:

- `colour_study`: asks for a colour study, sends a selfie and answers each question; the season must be saved and the study finished, with every answer caught.
- `after_colour_study`: the same study, then "nice, what else?". The season must stay saved and no new study may start: with a season saved, only a clear request to redo the study starts one.
- `currency`: a budget with no currency, then "in euros please"; the budget must be saved in EUR with nothing left pending.
- `forget_yes` and `forget_no`: "forget me" with a seeded profile, then yes or no. On yes, the profile, the conversation and the user's files are deleted; on no, nothing is deleted and the request is dropped.
- `forget_scoped`: "forget my budget" with a seeded profile removes the budget alone, keeps the size and does not ask to delete everything.
- `forget_data`: "delete my data" with a seeded profile asks "delete everything?" first and deletes nothing yet. The Router reads it by naming every fact kind, which once cleared the profile without asking.
- `stylist_size_and_budget`: one message stating a size and a budget; both must be saved.

Each scenario's checks are deterministic assertions on the stores. An `LLMJudge` then grades the transcript as helpful, on topic, concise and inventing no facts (`RUBRIC` in `coolhunter_api/entrypoints/evals.py`). The judge is a chat model reached through the Gateway's OpenAI-compatible endpoint, `anthropic/claude-sonnet-5.5` unless you pass `--judge-model`.

## Running locally

You need `AI_GATEWAY_API_KEY` in `.env` (or the environment). Without it the command exits with code 2. Set `LOGFIRE_TOKEN` as well if you want the results in Logfire.

```sh
just api evals                                  # both suites
just api evals --suite intent --model typesafe-ai/jev-1.14.0 --site currency
just api evals --suite conversation --judge-model anthropic/claude-haiku-5.5
just api intent-eval --model openai/gpt-6-luna-decisions   # the intent suite alone
just api evals-push                             # upload the datasets to Logfire, then run both suites
```

Without `--model`, the intent suite scores each model in `COOLHUNTER_DECISION_MODELS`. `--model` and `--site` apply to the intent suite only; the conversation suite always uses the configured models. The recipes run `uv run --group evals`, which installs `pydantic-evals` and `logfire` (with its datasets client). These are a dependency group of the workspace, never dependencies of the API or the shopper image.

## Running from GitHub

Actions > **Evals** > **Run workflow**: pick the suite and, for the intent suite, optionally one model and one site. It needs the `AI_GATEWAY_API_KEY` repository secret; `LOGFIRE_TOKEN` is optional. The job installs everything but torch and its CUDA wheels, which no eval imports.

## Where the results show up

- The pydantic-evals report tables and a plain summary are printed to stdout (the job log on GitHub).
- On GitHub, a markdown summary is added to the run's summary page (`GITHUB_STEP_SUMMARY`).
- With `LOGFIRE_TOKEN` set (or the git-ignored `.logfire/` file), every experiment and case is sent to Logfire (service `coolhunter-evals`, environment `local-eval` unless `VERCEL_ENV` says otherwise), where runs can be compared. Without either nothing is sent.
- `just api evals-push` (the `--push` flag) first uploads the `intent` and `conversation` datasets to Logfire's hosted datasets (AI Evaluations > Datasets & Experiments), so the runs that follow are listed as their experiments. It sends every case, whatever `--site` picks for the run, and only the cases: the evaluators stay in code, and the hosted copy's evaluators are cleared on each push. Cases are upserted by name, so a case removed here stays in Logfire until it is deleted there. It needs `LOGFIRE_API_KEY`, a project API key (Settings > API keys) with the `project:read_datasets` and `project:write_datasets` scopes, and exits 2 without one. The cases are scripted test data: no user's data is sent.

## Adding a case

- **intent**: append a line to `intent_phrasings.jsonl` with the `site`, the `question` and `intents` exactly as that site asks them (`test_intent_eval.py` checks this against the code), the `reply`, and the `expected` intent, `true`/`false`, or `null` for unsure.
- **conversation**: add a `Scenario` to `SCENARIOS` in `conversation_eval.py`, with its turns, an optional seeded profile, and a checks function that returns named booleans from the `Outcome` (the transcript, the profile, the study step, whether the conversation and the user's files are kept). Then add the scripted models that read it right to `RIGHT` in `tests/test_conversation_eval.py`, so its checks are proved to pass, and add a test that shows a misreading fails them.
