# Coolhunter Vision handoff

For the next owner. Everything here was checked against the repository on 2026-12-02. Items that could not be
checked are marked "not verified". Open work is tracked as beads (`bd list`, `bd show <id>`).

## 1. What this is

Input: a street photo of an outfit. Output: for each garment in it, a ranked list of similar items from a store
catalog.

```
street photo -> segmenter -> garment crops -> embedder -> class-filtered similarity search over a catalog
             -> ranked candidates per garment
```

- This is similarity search (image embeddings and an exact FAISS `IndexFlatIP`), not RAG. No LLM generation is
  involved.
- The product plan is the Notion page "Coolhunter — upload a picture of an outfit and pull matching looks from
  stores" (not copied here).
- Decisions already made: single person first (multi-person and pose are deferred); match the outfit, not a brand;
  no RAG.
- Layout: `src/coolhunter_vision/` (CLI, dataset prep, training, metrics), `scripts/` (Vast launchers), `tests/`,
  `packages/core/` (the `coolhunter_core` workspace package: retrieval, segmentation, outfit association and the
  matcher, with its own tests), `ml/` (datasets cards and experiments, see `ml/README.md`), `docs/superpowers/`
  (specs and plans), `README.md` and `Justfile` (setup and recipes; run `just` to list them). Tools: Just, uv, the
  Vast CLI, beads (`bd`). Tests run with pytest (`just test`, or `uv run --locked pytest`).

## 2. The segmenter

Final model: `yolo11s-seg`, 960 px, 12 classes (bag, belt, footwear, outer, dress, sunglasses, pants, top, shorts,
skirt, headwear, scarf/tie). Trained on ModaNet with boots merged into footwear (dataset
`data/prepared/modanet-shoes`). Run stopped at epoch 75, which is the best epoch. Project-scorer mask
mAP50-95 is 65.80 (`runs/final/evaluate-epoch75/evaluate/metrics.json`: 0.65799; mAP50 0.8910, mAP75 0.7406).

Weights and outputs:

- `runs/final/segmenter-12cls-960-epoch75.pt` (also `runs/vast-full-shoes-2/best.pt`)
- `runs/final/evaluate-epoch75/` (metrics, predictions, failure images)
- `runs/vast-full-shoes-2/` holds `results.csv`, `resume.pt` (epoch 75) and `best.pt`; its launcher log is
  `runs/vast-full-shoes-2.launcher.log`.

`runs/`, `data/` and `*.pt` are gitignored, so none of this is in git. Hand it over by copying the `runs/final/`
folder (and `runs/vast-full-shoes-2/` if the training history is wanted) and `data/prepared/` to the next owner
(drive, `rsync`, external disk). The embedder evaluation expects `runs/vast-full-shoes-2/best.pt` by default.

Two scores must never be mixed. Ultralytics' in-training validation score for the same epoch-75 weights is
0.68476 (`metrics/mAP50-95(M)` in `runs/vast-full-shoes-2/results.csv`); the project scorer
(`src/coolhunter_vision/metrics.py`, pycocotools, cleaned validation masks) gives 0.6580. That is a gap of about
2.7 points. When comparing runs, use the same labels and the same scorer for all of them.

What did not help (details in the beads):

- Class weighting (`--cls-pw 0.25` vs 0, two seeds): no gain, seed noise as large as the effect (bead tb1).
- Contrast preprocessing at inference, CLAHE and gamma: no gain (bead yds).
- A continuation with mosaic augmentation turned off (`--close-mosaic`, resumed from epoch 75, stopped at epoch 79)
  gave no gain. On the Ultralytics in-training scorer, mask mAP50-95 was 0.68476 at epoch 75
  (`runs/vast-full-shoes-2/results.csv`) and 0.68443 at epoch 79 (`runs/vast-full-shoes-4/backup/results.csv`).
  Epoch 75 was kept. The project scorer was run on epoch 75 only.

## 3. Vast.ai workflow

Scripts in `scripts/`: `vast_benchmark.py` (one-epoch CUDA benchmark), `vast_screen.py` (arms A/B/C screen,
`just vast-screen`), `vast_full.py` (full 960 px run, `just vast-full`), `vast_resume.py` (resume a checkpoint on a
chosen offer), `vast_pull.py` (parallel download), `vast_clspw.py` (class-weighting test, no recipe),
`plateau_watch.py` (stops a run once validation plateaus and releases the machine), `vast_validation_replay.py`,
`validation_snapshot.py`. Needs the Vast CLI, `VAST_AI_API_KEY` in `.env`, and the key pair `~/.ssh/id_vast_ai`.
The README sections "Benchmark CUDA on Vast.ai", "Screen model size and resolution" and "Full 960 px run on
Vast.ai" have the commands.

Rules used so far: offers under $0.20 per hour, and every rental needs the owner's explicit approval first.
No instance is running now.

Resume a run:

```sh
just vast-full --budget DOLLARS --resume runs/<old>/resume.pt --out runs/<new>   # best.pt must sit beside resume.pt
uv run --locked python scripts/vast_resume.py --offer OFFER_ID --checkpoint path/to/last.pt --out runs/vast-resume-OFFER_ID
```

`--out` must be a new directory. `vast_full.py --resume` also accepts `--dataset` and `--validation-truth`
(defaults `data/prepared/modanet` and the cleaned masks); the shoes run used `data/prepared/modanet-shoes` and
`validation-shoe-duplicates-collapsed.masks.json`. Look at `runs/vast-full-shoes-3.start.sh` for the exact command
of the last launch.

Recover a checkpoint: the launcher copies `resume.pt`, `best.pt` and `results.csv` into the output directory after
every epoch, verified by checksum; `resume.epoch` says which epoch `resume.pt` is. If you must pull a file from a
live machine, use `scripts/vast_pull.py --instance ID --remote PATH --out FILE --known-hosts FILE [--streams 16]`.
It splits the file over several SSH connections because some hosts throttle each connection (one test saw about
20 KB/s per connection and 316 KB/s over 8), and checks the SHA-256 before replacing the destination. Copy only
finished files.

Confirm the instance is released: the launcher prints `Released instance ID.` and writes `billing-estimate.json`.
It destroys the instance when training ends, fails, is interrupted, hits `--max-hours`, or has had no successful
poll for an hour. If release keeps failing it prints `vastai destroy instance ID`. Run that if told to, then
`vastai show instances` must list nothing. Billing in the Vast console is the final check; the estimates written
by the launcher are not metered. Keep the launching computer awake and online until the release message.

## 4. Data

- ModaNet (annotations CC BY-NC 4.0, from eBay; photos from the PaperDoll set, terms for the photos still to be
  confirmed, see README Milestone 1). Prepared sets, local only: `data/prepared/modanet` (13 classes) and
  `data/prepared/modanet-shoes` (boots merged into footwear, 12 classes, used for the final segmenter). Each has
  `dataset.yaml`, `splits.csv`, `manifest.json` and per-split mask JSONs. Splits are by group so near-duplicate
  photos stay together. Cleaned validation masks: `validation-shoe-duplicates-collapsed.masks.json`.
- OCEANS street snaps (oceans.tokyo.jp), card `ml/datasets/oceans-snaps/README.md`. Licence: none granted;
  private evaluation only, never train on them, never redistribute or publish, ask the publisher before collecting
  more. 100 snaps are fetched. `people.jsonl` tags each `single`, `multi` or `none` (`just oceans-people`);
  89 are single and 11 are multi (the multi ids are listed in bead 0nz). Garment labels are photo-level
  Japanese categories plus brand; `just oceans-labels` maps them into the 12 classes and writes
  `snaps-mapped.jsonl` (unsupported items such as watches, rings, socks are kept apart, never scored).
- Myntra fashion-product-images, from Kaggle: `ml/datasets/fashion-product-images-small` (60x80 px, too small to
  match street crops) and `fashion-product-images-full` (about 44k photos at 1080x1440 or 1800x2400, per-product
  JSON with colour and attributes). This is the catalog side only. Licence not verified (a mirror says MIT);
  confirm before any commercial use (bead e0y).
- Committed: code, tests, docs, dataset cards (`ml/datasets/*/README.md`). Not committed (gitignored): `data/`,
  `runs/`, `*.pt`, `.env`, everything else under `ml/datasets/`. A new owner gets these by copy, or rebuilds
  them: `just dataset::pull`, `just dataset::prepare`, `just oceans-snaps`, Kaggle downloads.

## 5. Evaluation and street test set

Code: `ml/experiments/embedder_eval/` (`README.md` there is the reference). Candidates: FashionCLIP, DINOv2,
OpenCLIP, exact `IndexFlatIP`, against the Myntra catalog.

| Step | Command | State |
| --- | --- | --- |
| A: type agreement and perturbation | `just embedder-eval-a` | running on this Mac (FashionCLIP and DINOv2 indexes built, OpenCLIP in progress) |
| B: blind outfit sheets, hand rating, scoring | `just embedder-eval-sheets`, `just embedder-eval-score` | pending; sheets use single-person OCEANS snaps (`--subset single`, default) |
| One photo to ranked items (JSON) | `just embedder-match` | built, tested with fakes; default is RRF of DINOv2 and FashionCLIP; not run on real models |
| Street test set | `just street-build`, `just street-judge`, `just street-score` | code done and tested with fakes; real run pending |

Street set: build the queries after evaluation A, hand-judge about 40 garments on a local page, then score.
Level 1 (automatic fine article type) and level 2 (hand judgments) are never merged. Split: the 89 single snap ids
ordered by `sha1(str(id))`, first 25 dev, other 64 test. Metrics (Recall, hit, mAP, NDCG at K, perturbation
retrieval) are in `retrieval_metrics.py`. Results go to `ml/experiments/embedder_eval/results/`.

Default retrieval for `just embedder-match` is reciprocal rank fusion (RRF) of DINOv2 and FashionCLIP on masked
crops: on 80 hand-judged street garments it scored hit@1 0.50, hit@5 0.90, NDCG@5 0.51 against 0.425/0.825/0.471
(DINOv2) and 0.325/0.850/0.403 (FashionCLIP); see `ml/experiments/embedder_eval/results/street-rrf.md`. Caveats: only
80 garments, DINOv2 beats it on footwear, and routing by class (DINOv2 for footwear) is an untested hypothesis.
OpenCLIP was clearly behind and is not part of it.

Design docs: `docs/superpowers/specs/2026-12-02-embedder-eval-design.md`,
`docs/superpowers/specs/2026-12-02-street-test-set-design.md`; plans in `docs/superpowers/plans/`
(`embedder-eval`, `street-test-set`, `people-chain-recall`). Do not open `key.json` files before rating.
The photos and catalog images stay local.

## 6. Open work (dependency order)

Output of `bd list` on 2026-12-02; use `bd show` for detail.

1. ov0 (P1, in progress): run the embedder evaluation (A, B, masked vs rectangular crop) and pick an embedder.
2. tgf (closed): single-photo chain `just embedder-match`; the real-model run is covered by ov0.
3. 2rz (P1, in progress): street test set and retrieval metrics; metrics and code done, real run and hand
   judging pending.
4. 0nz (P2): outfit assembly and per-person schema; holds the 11 multi-person OCEANS snaps.
5. 00j (P2): attribute classification (colour, pattern, fit, length, material, sleeve); OCEANS has no per-item
   attribute labels, Myntra has colour, so label sourcing comes first.
6. e0y (P2): real catalog access and licence checks (Myntra, GLAMI, Fashionpedia, retailers in ES/IT/JP).
7. tb1, yds (P2): the closed-out findings in section 2; kept open for the follow-up ideas they list.
8. 6jn (P3): fine-tune the embedder on street/shop pairs.
9. z9a (P3): `api/` service, latency monitoring, versioning, catalog refresh.
10. zwt (P4): deferred: pose, multi-person photos, DeepFashion2/Fashionpedia mix, finer taxonomy.

Housekeeping: `ml/README.md` says to move the segmenter training code into `ml/` after the 100-epoch run; that run
stopped at epoch 75, so the move is still undone.
