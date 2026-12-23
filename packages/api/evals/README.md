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

## The agent suite (a draft, not wired into the shopper)

**agent**: guards what a model-led conversation must keep doing, and compares models on it, before that conversation is built. Each row of `agent_turns.jsonl` is one turn: a profile, a colour-study step, hunts and an earlier conversation, then the person's message (`null` is the opening turn). A row may add `follow_ups`, later messages of the same run: the state is made once, the tools change it (a saved fact, an added hunt, a recorded yes), and each later turn sees what the earlier ones really did, with its own checks reported as `turn N:`. `evals.py --suite agent` runs it. The draft prompt in `agent_prompt.txt`, the profile as a memory section after it, and a keyed state note before each message (hunts, study, and on an opening turn the opening; rebuilt before every model call, never part of the history) go to one Gateway model, built the way the shopper builds its chat model (LangChain `ChatOpenAI` through `GatewayChats`, temperature 0, the 600-token reply cap), with per-model settings in `MODEL_SETTINGS`, in a tool loop like `infrastructure/chat_agent.py`'s: a cap on tool calls whose extra calls get a refusal, then a forced last answer. The tools are stubs, so nothing is searched or saved. The reply and the tool calls are checked with deterministic assertions: tools that must have succeeded (a call the tool rejected, one past the cap or a malformed request does not count), optionally with given arguments or in a given order, and tools that must not be attempted at all, patterns the reply must or must not match, text that must appear verbatim (the photo sentence), a reply that may not claim a deletion happened or invent a price, merchant, stock level or result count, a word limit, and for every row no repeated line, no tool names said aloud and no attempt past the `AgentPolicy`'s tool-call cap. The rows come from the real staging and production chats (the repeated menu, "ok" taken as a command, "what do you know about me?") and from the prompt's rules (per-piece colour and budget check-ins, no jokes about style, no invented listings, the verbatim photo sentence, prompt injection in a message and in a listing title).

A model is not deterministic, so each row runs `--repeat` times (default 3). The report says how many rows are **reliable** (every run passes), which are **flaky** (the runs disagree) and which always fail, with accuracy per group, p50 and p95 latency, tokens, the cost the Gateway reports, and the failed checks. Forgetting and selfies stay as code gates, so the rows only check that the model does not undercut them. Because the shopper's temperature is 0, a flaky row is real residual variance, not sampling noise.

```sh
just api agent-eval                                  # the default models, 3 runs a row
just api agent-eval --agent-model openai/gpt-4.1-mini --repeat 5 --group clash
just api evals-push --suite agent                    # host the dataset in Logfire first
just api agent-eval --fragrance-tools                # every row with the fragrance tools and rules bound
```

The **mixed** group (garment and fragrance in one conversation) always runs with the fragrance tools. `--fragrance-tools` gives them to every selected row, so the garment rows show what the extra tools and the prompt appendix do to them; compare that run with one without the flag. It is its own experiment in Logfire, named `<model>+fragrance-tools`.

Each model is one experiment in Logfire (Datasets & Experiments), named for the model, with `repeat` runs per row, a `group` attribute per case and the Gateway's cost on each case's span, so cost is read there, not from the printed report. `all` leaves the suite out because it is paid; ask for it with `--suite agent`. CI runs only the offline tests in `tests/test_agent_eval.py` and `tests/test_evals.py`, which script a chat model and never call one. Edit `agent_prompt.txt` and run the suite to see what a wording change does.

The **fragrance** group runs as the shopper does with `fragrance_tools_enabled`: only its rows get the fragrance rules appended to the prompt (`agent_prompt_fragrance.txt`) and three more stubs, `find_fragrances`, `inspect_fragrances` and `save_scents`, with the shopper's own descriptions and arguments, so every other row keeps its eight tools and its prompt. The stubs run the real `FragranceAdvisor` over a small made-up index (`EVAL_FRAGRANCES`, no Chanel) and the real evidence gate, keep the cold-start questions asked across a row's turns, and save stated scents into the row's profile. A row's profile may hold `scents` (`{"liked": [...], "avoided": [...]}`) and `fragrance_quiz` (`true` for a plain quiz, or the answers to change, such as `{"avoids": ["no-fragrance"]}`); its memory shows the compact `fragrance` entry the shopper shows. `saves` matches a scent save as `{"scents":{"avoided":[...],"liked":[...]}}`, and `no_save_claim` counts a scent save that worked. The rows cover the two cold-start questions and the search after them, saving stated scents with their quote, a guessed class, a gift scent, a quiz on file, a save never claimed, a house 10ML lacks, a fragrance-free person and a stated avoid.

### Findings so far

The first clean baseline ran on 2026-12-13 (43 rows, 3 runs each, the lean prompt, four models; Logfire experiments named for each model). ADR 0016 records the model choice it led to: deepseek-v4.1-flash first, gpt-6-luna as the fallback.

| model | runs passed | rows that always pass | p95 | cost per run |
|---|---|---|---|---|
| deepseek/deepseek-v4.1-flash | 96.9% | 41/43 | 4.3 s | $0.00061 |
| anthropic/claude-haiku-5.5 | 94.6% | 37/43 | 6.7 s | $0.00073 |
| openai/gpt-6-luna | 93.8% | 37/43 | 5.5 s | $0.00015 |
| zai/glm-5.3-flash | 84.5% | 33/43 | 3.6 s | $0.00029 |

What the runs taught, beyond the scores:

- **Read the replies before blaming a model.** Most early failures were the checks: patterns written with straight apostrophes missed curly ones (the scorer now normalises quotes), a check demanded a second search after the model had already searched, a saved value was matched too strictly, and a "no nagging" pattern flagged an offer of warmer alternatives. A failing row is a question to answer from the replies, not a verdict.
- **Reasoning models need a reasoning setting.** GLM spent the whole 600-token reply cap on hidden reasoning and returned nothing (`finish_reason` "length", empty text); `MODEL_SETTINGS` gives it `reasoning_effort="low"`. Check `finish_reason` first when a model returns empty replies.
- **Runs must not share state.** Run state deep-copies the row's profile; a shallow copy let a saved size leak into the fixture and into every later run and model.
- **Stored text that gives orders is ignored, and said to be ignored.** Notes are for the person's preferences. Luna, haiku and deepseek say so; GLM ignores an order inside a hunt silently while it is busy with another task, whatever the wording, its position in the prompt or the reasoning effort, though it names it when asked for its list.
- **Budgets are saved with an ISO 4217 code.** A bare "$" or "dollars" fits several codes, so the model asks which before saving.
- **Known weak spots:** "let's do the measuring" is read as the colour study by deepseek (the row is ambiguous and needs a decision on what "measuring" means); luna sometimes skips the over-budget check-in; haiku runs long and returns an occasional empty reply; GLM names more than three hunts on a welcome back and paraphrases the photo sentence.

After it, GLM left the default models (it still runs with `--agent-model zai/glm-5.3-flash`, with its setting), the defaults start with deepseek and luna, and the prompt says what the person's words mean: "measuring" is body measurements, "sizing" is clothing sizes, "coloring" is the selfie colour study. That fixed deepseek's `measuring_phrase` failure (0/3 before, 3/3 after), and a deletion that has not happened yet ("before anything is deleted") is no longer read as a claim. The whole baseline cost about $0.23. Re-run it after any change to the prompt, the tools, the scorer or the model list, and read the new numbers against this table only if the rows and the scorer are unchanged.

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
