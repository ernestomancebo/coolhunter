# Coolhunter Vision

New owner: start with [docs/HANDOFF.md](docs/HANDOFF.md).

Use Just for the local garment segmentation workflow. Recipes forward arguments to the installed `coolhunter-vision` CLI. The CLI runs the checksum-verified shell downloader and the Python preparation, training, and validation code.

## Develop in a container

`.devcontainer/` gives a Linux environment with the versions CI uses: Python 3.14 through uv 0.13.1, Node 24 with pnpm, just, and a throwaway Postgres. Open the repo in VS Code and choose **Reopen in Container**, or use any tool that reads `devcontainer.json`. The first start installs every dependency, including the CUDA build of PyTorch that Linux gets from the lock file, so give Docker about 15 GB of disk.

Inside the container, `just test` runs the whole suite, the Postgres tests included: `COOLHUNTER_TEST_DATABASE_URL` points at the `db` service. The Python environment and `apps/web/node_modules` live in Docker volumes, so they never mix with the ones on your Mac. Training stays on the host or on Vast.ai, since the container has no GPU.

## Milestone 0

Install Just and uv, then run these commands from the checkout. Run `just` to list recipes or `just train --help` to inspect options.

```sh
just setup
just dataset::pull
just dataset::prepare
just smoke
just train
just evaluate --model runs/train/weights/best.pt
```

**Acquire.** The pull recipe downloads the published training and validation annotation JSON into `data/raw/modanet/`. It checks both SHA-256 hashes and reuses verified files. Supply the corresponding PaperDoll photographs separately under `data/raw/modanet/images/`, using the filenames in the annotations. See the [ModaNet distribution and terms](https://github.com/eBay/modanet).

**Prepare.** Provide `data/raw/modanet/splits.csv` with the columns below. Use actual source image IDs, give related photos the same group, and assign each group to a single split. Only listed images enter the snapshot. The default annotation source is the published training JSON. Keep independently sourced street photos separate.

```csv
image_id,group_id,split
736791,shoot-a,train
997730,shoot-b,val
763229,shoot-c,test
```

These rows illustrate the format. The group assignments are examples. Override input or output locations as needed.

```sh
just dataset prepare --images "/Volumes/Data/PaperDoll images" --splits ./splits.csv --out ./data/prepared/v1
just smoke --data ./data/prepared/v1/smoke.yaml
just train --data ./data/prepared/v1/dataset.yaml
```

Preparation writes normalized YOLO polygons, an image and annotation ID manifest, and dataset YAMLs. It joins disconnected polygons for the YOLO label and retains the annotation IDs for lookup in the original COCO JSON. Images are hard-linked where possible. Treat source images as immutable. Choose a fresh output directory for a new snapshot.

**Train.** Smoke training uses up to two images in each of train and validation for one epoch. The baseline uses pretrained YOLO11s-seg at 640 px on MPS, batch 8, up to 100 epochs, and patience 20. Ultralytics downloads the weights on first use. Pass `--model` for local weights or `--device cpu` for CPU runs. Training and evaluation save to distinct directories under `runs/`. Repeated runs get numbered directories. Evaluate defaults to validation and accepts `--split test` for a prepared test split.

The same workflows run directly, for example `uv run --locked coolhunter-vision dataset prepare --help`.

## Milestone 1 · Prepare and verify the data

eBay distributes the annotations under CC BY-NC 4.0. The official training JSON has 52,377 image records and 265,705 labeled instances across 13 categories. The published validation JSON has 2,799 image records and zero garment annotations. Build local scored train, validation and test splits from the labeled file. [ModaNet distribution and license](https://github.com/eBay/modanet)

PaperDoll supplies the photographs separately. The original repository link returns 404. Kota Yamaguchi's archive lists 43.42 GB of files, including an LMDB of Chictopia photos and SQL metadata. The download page asks for acceptance of terms and describes copyright as jurisdiction-dependent. The terms applicable to this project still need confirmation. [PaperDoll archive and usage statement](https://academictorrents.com/details/e829e7857cc6fae44428122fe5d16ad22963b827)

The Cadoppi research project publishes a ZIP of the ModaNet photo subset. The local copy is `data/raw/modanet/paperdoll-images.zip`. Use the original eBay annotation JSON with these photos. The local `data/reports/paperdoll-photo-coverage.json` records the ZIP checksum and the results of matching filenames and validating dimensions. The ZIP contains photos. PaperDoll's Chictopia grouping metadata is a separate download. [Published photo ZIP](https://github.com/cad0p/maskrcnn-modanet/releases/download/v0.9/images.zip)

Place the annotation-named photos in the image directory. When source metadata is available, use it to assign a shared group ID to related shots. The current split uses image-based grouping because the metadata download is stalled. `just dataset::group` links byte-identical files and near-identical photos using a perceptual hash and an RGB thumbnail check. Its report lists each matched pair. Different poses, crops, or views of the same outfit can escape this check. The freeze command assigns whole groups with a seeded 80/10/10 target by group count and creates a new CSV.

```sh
just dataset::group
just dataset::freeze --groups data/raw/modanet/groups.csv
just dataset::prepare
just dataset::gallery
just dataset::prove --out data/reports/validation-evaluator-proof.json
```

Preparation freezes the split CSV beside the manifest and exports original-size RLE instance masks for each split. The canonical masks preserve disconnected garment regions and source annotation IDs. Review `runs/ground-truth/index.json` and the corresponding overlays, including any listed missing categories.

The evaluator can also be checked directly from the publisher's polygons. This check sampled 89 annotated images with 195 instances, 15 per class. Mask mAP50–95 was 1.000000 with copied ground truth, 0.504950 after removing alternate instances, and 0.000000 after rotating labels.

```sh
just dataset::prove --annotations data/raw/modanet/modanet2018_instances_train.json \
  --out data/reports/modanet-evaluator-proof.json
```

Maintain separate development and held-out street photo sets. Target 50 held-out photos covering layers, small accessories and multiple people. Record each source URL, creator, license and group with the image record. Annotate visible garment polygons in COCO JSON using the ModaNet category names. One source for candidate photos is Wikimedia Commons, with license and attribution reviewed at the file level. [Street fashion candidates](https://commons.wikimedia.org/wiki/Category:Street_fashion) · [File reuse terms](https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia)

```sh
just dataset::street --annotations data/street/heldout/polygons.json \
  --images data/street/heldout/images --out data/street/heldout/masks.json
```

The retailer check is pending candidate links. Record permission to use product imagery in the demo, live product URLs and category coverage.

## Milestone 2 · Measure the baseline

Run `just smoke` and then `just train` on the prepared ModaNet data. The full run writes the checkpoint, training config and duration, split and image manifests, and a `validation/` directory. That directory contains scored mask predictions, mask mAP50–95, per-class AP and recall at IoU 0.50, instance counts, per-image latency and a paired ground-truth/prediction gallery. Gallery flags use score 0.25 and IoU 0.50. Possible merged layers need visual review. Scoring uses predictions from score 0.001.

## Milestone 3 · Test one change and compare

Use validation errors to choose the trial. If small garment misses dominate, repeat the baseline at 960 px with identical split, weights and other training settings. For confirmed mapping errors, correct the mapping and regenerate the affected baseline. Consider DeepFashion2 consumer images if poses and occlusion dominate and its usage terms fit the experiment. Keep the original validation and test samples fixed.

```sh
just train --imgsz 960 --project runs/resolution-trial
just evaluate --model runs/train/weights/best.pt --imgsz 640 \
  --truth data/street/heldout/masks.json --images data/street/heldout/images \
  --project runs/heldout-baseline
just evaluate --model runs/resolution-trial/train/weights/best.pt --imgsz 960 \
  --truth data/street/heldout/masks.json --images data/street/heldout/images \
  --project runs/heldout-trial
just compare --baseline runs/train/validation/metrics.json \
  --candidate runs/resolution-trial/train/validation/metrics.json \
  --street-baseline runs/heldout-baseline/evaluate/metrics.json \
  --street-candidate runs/heldout-trial/evaluate/metrics.json \
  --out runs/comparison.json
```

The comparison reports absolute scores and per-class deltas on both sets. Selection uses validation mask mAP50–95, then median per-photo latency for a tie. The baseline stays selected if the trial provides neither gain.

## Benchmark CUDA on Vast.ai

The launcher uses the approved prepared ModaNet dataset and a snapshot of `runs/train/weights/last.pt`. It requires the Vast CLI, `VAST_AI_API_KEY` in `.env`, and the SSH key pair at `~/.ssh/id_vast_ai`. It rents one on-demand instance at up to $0.20 per hour with 32 GB of disk, uses a 48-minute deadline, and destroys its instance after retrieving the results or on error.

```sh
uv run --locked python scripts/vast_benchmark.py
```

To continue from a downloaded cloud checkpoint, pass `--checkpoint path/to/benchmark/weights/last.pt`.

The launcher saves logs, training metrics, a resumable checkpoint, and estimated compute and disk charges under `runs/vast-benchmark-*/`. Actual bandwidth and instance charges appear in the Vast billing console.

To resume the remaining training schedule on a selected RTX 4070 Ti Super offer, run the long-lived launcher from the Mac:

```sh
uv run --locked python scripts/vast_resume.py --offer OFFER_ID \
  --checkpoint path/to/last.pt --out runs/vast-resume-OFFER_ID
```

The launcher copies each completed epoch's resumable checkpoint back to the output directory. It releases the instance after training and evaluation, or when the 24-hour limit is reached. Keep the launcher running to allow checkpoint transfers and cleanup. `progress.log` shows the latest remote status, and `resume.pt` contains the most recent downloaded checkpoint.

## Screen model size and resolution

Three short runs each start from pretrained weights and share 25% of the training photos (the first quarter in filename order), 20 epochs, batch 8 and seed 0. All are scored on the full validation set.

| Arm | Model | Training and scoring size | Recipe |
| --- | --- | --- | --- |
| A (baseline) | `yolo11s-seg` | 640 px | `just screen-a` |
| B | `yolo11m-seg` | 640 px | `just screen-b` |
| C | `yolo11s-seg` | 960 px | `just screen-c` |

Each recipe needs `--validation-truth path/to/masks.json` and saves to `runs/screen/ARM/`. To rent one Vast.ai GPU under $0.20 per hour and run all three:

```sh
just vast-screen --dry-run
just vast-screen --out runs/vast-screen-N
```

To run arms on separate machines, give each launcher its own `--out`, plus `--arms` and optionally `--offer`. Then compare the saved results:

```sh
just vast-screen --arms B --offer OFFER_ID --out runs/vast-screen-B
just vast-screen --combine runs/vast-screen-A runs/vast-screen-B
```

The launcher scores against the cleaned validation masks, copies each arm back as it finishes, writes `comparison.json` and releases the instance within 14 hours. A failed baseline ends the screen. Keep the launcher running: cleanup depends on it. B or C passes if it beats A by at least 2 points of mask mAP50–95. Compare arms with each other only. With this few iterations Ultralytics' automatic optimizer choice differs from the full run's, and one seed makes this a screening result.


## Full 960 px run on Vast.ai

This trains arm C (`yolo11s-seg`, 960 px) on all the training photos: up to 100 epochs, stopping early after 20 without improvement, batch 8, seed 0. A rough estimate from the screen is 23 to 27 hours for all 100 epochs on an RTX 5070 Ti.

```sh
just vast-full --budget DOLLARS --dry-run
just vast-full --budget DOLLARS --out runs/vast-full-1
```

- **Limits.** Offers must cost under $0.20 per hour. `--budget` is required: it rejects offers whose worst-case estimate (the whole time limit plus bandwidth) reaches it. It filters offers and does not meter billing. `--max-hours` (default 36) is enforced by the launcher, and the remote training has its own timeout. `--offer`, `--gpu`, `--country` and `--wait` work as for screening.
- **Keep this computer awake and online** until it prints `Released instance`. Only this computer releases the instance; the remote timeout stops training but not billing. The recipe uses macOS `caffeinate` to block idle sleep. Keep the lid open and the power connected. If release fails for an hour of retries, the launcher prints the `vastai destroy instance ID` command; run it and confirm with `vastai show instances`.
- **Checkpoints.** After each epoch the output directory receives `resume.pt`, `best.pt` and `results.csv`; transfers are verified by checksum.
- **Recovery.** If a rental ends early, continue on another machine, into a new directory:

```sh
just vast-full --budget DOLLARS --resume runs/vast-full-1/resume.pt --out runs/vast-full-2
```

- **Slow hosts.** If the first few epochs show that all 100 would not fit in `--max-hours`, the launcher releases the instance. Early stopping might have finished sooner, but the launcher does not count on it.
- **Giving up.** The launcher also releases the instance after an hour without a successful check, or if training fails.

Final outputs are under `full/train/` in the output directory, with the project score in `full/train/validation/metrics.json`.

## OCEANS street snaps (private evaluation only)

Single-person street photos with a garment list (category and brand) for each. Used to check the
garment model and the embedder on real street photos. The photos belong to the publisher
(oceans.tokyo.jp): they are not committed, not redistributed and not used for training. Read
`ml/datasets/oceans-snaps/README.md` before collecting more.

```bash
just oceans-snaps --limit 30
```

- Pulls the newest snaps that are not already in `ml/datasets/oceans-snaps/`, so re-running continues
  where it stopped. The list is newest first, so a later run fetches different snaps than an earlier one.
- Waits 3 s between page requests and 1.5 s between images, and stops at the first server error.
- Writes `snaps.jsonl` (metadata) and `images/<id>/` (a `main.jpg` and `editorN.jpg` photos). All of it
  is gitignored; only the dataset card is tracked.
- Keep samples small. The site has no terms-of-use page and grants no licence, so ask the publisher
  before collecting more than a trial set.
- `just oceans-labels` translates each Japanese category to English and maps it into our 12 classes,
  writing `snaps-mapped.jsonl`. Items we have no class for (watches, rings, bracelets, socks, gloves) are
  kept as `unsupported` with a group name, and labels the table has not seen are listed as `unknown`.
  Our model has no "other" or "accessory" class, so unsupported items are never scored against it.
