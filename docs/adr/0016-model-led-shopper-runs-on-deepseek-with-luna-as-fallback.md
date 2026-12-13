# The model-led shopper runs on deepseek-v4.1-flash, with gpt-6-luna as its fallback

The model-led conversation (the agent suite in `packages/api/evals`) will run on `deepseek/deepseek-v4.1-flash` through AI Gateway, and fall back to `openai/gpt-6-luna` when deepseek fails or times out. The choice comes from the agent suite's first clean baseline, run on 2026-12-13: 43 rows, 3 runs each, the lean draft prompt (`agent_prompt.txt`, 954 words), stub tools, temperature 0 and the shopper's 600-token reply cap, scored by deterministic assertions and sent to Logfire as one experiment per model. Cost is what the Gateway reported on each case's span.

| model | runs passed | rows that always pass | p50 / p95 | cost per run |
|---|---|---|---|---|
| deepseek/deepseek-v4.1-flash | 96.9% | 41/43 | 1.5 s / 4.3 s | $0.00061 |
| anthropic/claude-haiku-5.5 | 94.6% | 37/43 | 2.3 s / 6.7 s | $0.00073 |
| openai/gpt-6-luna | 93.8% | 37/43 | 1.9 s / 5.5 s | $0.00015 |
| zai/glm-5.3-flash | 84.5% | 33/43 | 1.1 s / 3.6 s | $0.00029 |

Deepseek was the most reliable model (41 of 43 rows passed every run) and the fastest of the three strong ones, at well under a tenth of a cent a run. Luna was within about three points of it at a quarter of its cost, and it comes from a different provider, so an outage or a regression at one is unlikely to take out both: that makes it the fallback. We rejected haiku, which cost the most and was no more reliable than luna, and GLM, which was twelve points behind and, as a reasoning model, returns nothing under a 600-token cap unless its reasoning effort is set low (the suite sets `reasoning_effort="low"` for it).

The cost is that this rests on one fixture set of 43 rows at 3 runs a row, with stubbed tools, so a gap of a few points between models is partly noise, and the ranking should be re-checked whenever the prompt, the tools or the models change. Deepseek's known weaknesses at the time were "let's do the measuring", which it takes as a request to start the colour study (the row itself is ambiguous), and an occasional run past the four-call cap. Luna's were skipping the over-budget check-in on some runs and not mentioning the colour study when no colour season is saved. Neither model is wired yet: today's chat still uses the `shopper_model` setting; the primary and the fallback are set when the model-led conversation is built, and the fallback path needs its own rows in the suite.
