# Coolhunter

A personal shopper you chat with. It remembers your sizes, budget and colours.

**Live at [https://www.coolhunter.app](https://www.coolhunter.app).** Sign-up is behind a waitlist: join it from the site.

## The problem

Finding clothes that fit you, suit you and stay within your budget means telling every shop and every search the same facts again. Your sizes, your measurements, your budget and the colours that suit you are scattered across forms and memory. Coolhunter keeps those facts in one profile, built up from a short first-run questionnaire, the chat, and three optional studies: a colour study that works out your colour season from one selfie and two questions, a style quiz, and a fragrance quiz. With catalog search switched on, it searches the Shopify Global Catalog for clothes that ship to your country, applies your size, budget and colours, and shows the results in a panel beside the chat ([docs/product.md](docs/product.md)). With fragrance tools switched on, the chat also shows fragrance picks as cards in the same panel and compares two or three fragrances side by side. Each card gives the fragrance's name, house and the app's reasons, with its notes and a link to 10ML when they load; they come from the [10ML Fragrance Index](https://10ml.com/perfume-api), credited in the panel, and are not stored in your chat.

## How it works

```mermaid
flowchart LR
    browser([Browser]) --> web["Next.js chat app<br/>Clerk sign-in<br/>My Profile, quizzes, results panel"]
    web --> api["FastAPI shopper API<br/>runs a LangGraph turn"]
    api --> pg[("Postgres (Neon)<br/>conversations, profiles, studies")]
    api --> blob[("Private Vercel Blob<br/>selfies, deleted once read")]
    api --> gw["Vercel AI Gateway<br/>hosted models"]
    api --> shopify["Shopify Global Catalog<br/>clothing search"]
    api --> tenml["10ML Fragrance Index<br/>quiz and fragrance discovery"]
    api --> cache[("Redis<br/>catalog cache, 5 minutes")]
    browser -. selfie upload .-> blob
    api -. request spans .-> logfire["Logfire"]
```

The live shopper is a routed LangGraph graph: code picks one step for each message, and the models only read messages and write short replies. A model-led agent that calls tools is designed and evaluated, but it is not live. Both are explained in [docs/agent.md](docs/agent.md).

## Explore

- [Product](docs/product.md): what Coolhunter does today, what comes next, and what it keeps about you.
- [Agent](docs/agent.md): how the shopper decides, its run limits, how its models were chosen, what it remembers, and when you must confirm.
- [Full-stack app](docs/app.md): how a chat turn travels through the web app and the API, how to run and test it, and how it ships.
- [Experiments](docs/experiments.md): the vision research for outfit-photo matching, from the garment segmenter to image embedders. Not live.

## Repository map

```
apps/web/              Next.js chat app (Clerk, assistant-ui)
packages/api/          FastAPI shopper API: the LangGraph turn, migrations, evals
packages/core/         coolhunter_core: retrieval, segmentation, outfit matching
src/coolhunter_vision/ CLI for dataset preparation, training and evaluation
ml/                    dataset cards and experiments
scripts/               Vast.ai launchers and helper scripts
tests/                 tests for the vision code
docs/                  the area pages, ADRs, design specs and plans
.github/workflows/     CI, evals, image, deploy and release workflows
.devcontainer/         Linux development container with the versions CI uses
Justfile               root recipes: setup, tests, training and the vision experiments
api.just               API recipes: serve and dev (the older photo-matching API), shopper evals, phrasings
dataset.just           dataset recipes: pull, group, freeze, prepare, prove
shopper.just           shopper recipes: up, purge, down and deploy
```

## Reference

- [GLOSSARY.md](GLOSSARY.md): the domain words (Router, Stylist, Colorist, profile, colour study, hunt).
- [docs/adr/README.md](docs/adr/README.md): the index of decisions, one line each.
- [CHANGELOG.md](CHANGELOG.md): released versions.
- [packages/api/evals/README.md](packages/api/evals/README.md): the eval suites and how to run them.

## Contributing

To run the shopper on your machine, follow [Run it locally](docs/app.md#run-it-locally). The test suites are described in [Test](docs/app.md#test). Run `just` to list every recipe.
