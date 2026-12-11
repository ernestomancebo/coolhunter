set positional-arguments

mod api
mod dataset
mod shopper

# Show the available workflows
default:
    @just --list --list-submodules

# Install the project's locked environment
setup:
    uv sync --locked

# Train the garment segmentation baseline
train *args:
    uv run --locked coolhunter-vision train "$@"

# Exercise one training batch and a tiny validation set
smoke *args:
    uv run --locked coolhunter-vision smoke "$@"

# Run screening arm A: yolo11s-seg at 640 px (the baseline)
screen-a *args:
    uv run --locked coolhunter-vision screen A "$@"

# Run screening arm B: yolo11m-seg at 640 px
screen-b *args:
    uv run --locked coolhunter-vision screen B "$@"

# Run screening arm C: yolo11s-seg at 960 px
screen-c *args:
    uv run --locked coolhunter-vision screen C "$@"

# Rent a Vast.ai GPU and run arms A, B and C
vast-screen *args:
    uv run --locked python scripts/vast_screen.py "$@"

# Rent a Vast.ai GPU for the full 960 px run, keeping this Mac from idle sleep
vast-full *args:
    caffeinate -is uv run --locked python scripts/vast_full.py "$@"

# Pull OCEANS street snaps (photos plus garment lists) for private evaluation; resumable, rate-limited
oceans-snaps *args:
    uv run --locked python ml/experiments/oceans_snaps/snaps.py --out ml/datasets/oceans-snaps "$@"

# Tag the OCEANS snaps as single or multi person (writes people.jsonl)
oceans-people *args:
    uv run --locked python ml/experiments/oceans_snaps/people.py --images ml/datasets/oceans-snaps/images --out ml/datasets/oceans-snaps/people.jsonl "$@"

# Translate OCEANS categories to English and map them into our 12 classes
oceans-labels *args:
    uv run --locked python ml/experiments/oceans_snaps/labels.py "$@"

# Evaluate a saved segmentation checkpoint
evaluate *args:
    uv run --locked coolhunter-vision evaluate "$@"

# Compare two runs on validation and an independent street set
compare *args:
    uv run --locked coolhunter-vision compare "$@"

# Embedder evaluation A: type agreement and perturbation test per embedder
embedder-eval-a *args:
    uv run --locked python ml/experiments/embedder_eval/run.py a "$@"

# Embedder evaluation: write blind outfit sheets and the judgments template from street photos
embedder-eval-sheets *args:
    uv run --locked python ml/experiments/embedder_eval/run.py sheets "$@"

# Embedder evaluation: score the filled judgments against the key
embedder-eval-score *args:
    uv run --locked python ml/experiments/embedder_eval/run.py score "$@"

# Embedder evaluation: match the garments of one street photo to catalog items (JSON)
embedder-match *args:
    uv run --locked python ml/experiments/embedder_eval/run.py match "$@"

# Street test set: build the queries, the segmenter check and the pool for hand judging
street-build *args:
    uv run --locked python ml/experiments/embedder_eval/run.py street-build "$@"

# Street test set: serve the local page for hand-judging pooled candidates (127.0.0.1 only)
street-judge *args:
    uv run --locked python ml/experiments/embedder_eval/judge.py "$@"

# Street test set: score fine-type and hand-judged retrieval into results/street.md
street-score *args:
    uv run --locked python ml/experiments/embedder_eval/run.py street-score "$@"

# Outfit assembly: photos, masks and predictions for hand-labelling who wears each garment (no retrieval)
outfit-build *args:
    uv run --locked python ml/experiments/embedder_eval/run.py outfit-build "$@"

# Outfit assembly: serve the click-to-assign page (127.0.0.1 only)
outfit-assign *args:
    uv run --locked python ml/experiments/outfit_assembly/assign.py "$@"

# Outfit assembly: compare the whole-photo and person-first segmentation strategies (single-person recall, multi-person disagreement)
strategy-bench *args:
    uv run --locked python ml/experiments/embedder_eval/run.py strategy-bench "$@"

# Presence labels: photos, person masks and data.json for the 11 snaps where the strategies disagree most (needs strategy-bench first)
presence-build *args:
    uv run --locked python ml/experiments/embedder_eval/run.py presence-build "$@"

# Presence labels: serve the tick-the-classes page (127.0.0.1 only)
presence-label *args:
    uv run --locked python ml/experiments/outfit_assembly/presence.py "$@"

# Presence labels: score the whole-photo and person-first strategies against the hand labels
presence-score *args:
    uv run --locked python ml/experiments/embedder_eval/run.py presence-score "$@"

# Outfit assembly: score the person association against the hand labels (--single: the single-person check)
outfit-score *args:
    uv run --locked python ml/experiments/embedder_eval/run.py outfit-score "$@"

# Attribute labels: normalised colour, pattern, sleeve, neck, fit, length and the split from the Myntra style JSONs
attribute-labels *args:
    uv run --locked python ml/experiments/attributes/attribute_labels.py --root ml/datasets/fashion-product-images-full --out ml/datasets/attribute-labels/labels.jsonl --report ml/experiments/attributes/results/label-stats.md "$@"

# Run the tests (the root tests and the core and api package tests) with pytest
test *args:
    uv run --locked pytest "$@"

# Check the api layer rules with import-linter
lint-imports:
    uv run --locked lint-imports --config packages/api/pyproject.toml
