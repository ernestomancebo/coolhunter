"""Command line runner for the embedder evaluation: `a` (automatic metrics), `sheets` (blind outfit sheets), `score`,
`match` (one street photo to catalog items), and the street test set: `street-build` and `street-score`.

Run it through the Just recipes embedder-eval-a, embedder-eval-sheets, embedder-eval-score, embedder-match,
street-build and street-score (street-judge serves the page for hand judgment).
"""

import argparse
import json
import os
import random
import sys
import time
from collections import Counter
from pathlib import Path

# faiss-cpu and torch each bundle libomp on macOS arm64. With faiss loaded first, torch's parallel kernels
# (timm's DINOv2 weight init) segfault, so torch is imported before faiss (index.py sets the same variable).
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
import torch  # noqa: F401, I001
import coolhunter_core.index as _index  # noqa: F401
from coolhunter_core import fusion
from coolhunter_core.catalog import cached_catalog
from coolhunter_core.matcher import Matcher, OutfitMatcher
from coolhunter_core.segmentation import best_per_slot, crop

# benchmark, outfit_build and the other outfit_assembly scripts stay under ml/experiments
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "outfit_assembly"))
import benchmark
import outfit_build
import outfit_score
import presence_build
import presence_score
from coolhunter_core.person_first import STRATEGIES

HERE = Path(__file__).resolve().parent
MODELS = ["fashionclip", "dinov2", "openclip"]
STYLES = ("masked", "rect")
KS = (1, 5, 10)
DEFAULT_SEGMENTER = "runs/vast-full-shoes-2/best.pt"
DEFAULT_CATALOG_ROOT = "ml/datasets/fashion-product-images-full"
DEFAULT_CACHE_DIR = "ml/datasets/fashion-product-images-full/embeddings"
DEFAULT_TRUTH = (
    "data/prepared/modanet-shoes/validation-shoe-duplicates-collapsed.masks.json"
)
DEFAULT_IMAGES_ROOT = "data/prepared/modanet-shoes"
DEFAULT_STREET_DIR = "ml/datasets/embedder-eval-street"
DEFAULT_OUTFIT_DIR = "ml/datasets/embedder-eval-outfit"
DEFAULT_STRATEGY_DIR = "ml/datasets/embedder-eval-strategy"
DEFAULT_PRESENCE_DIR = "ml/datasets/embedder-eval-presence"
OUTFIT_RESULTS = HERE.parent / "outfit_assembly" / "results"


def write_report(results, path):
    """Write a markdown table (one row per model, one column per metric) and the same dict as JSON beside it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    metrics = []
    for values in results.values():
        metrics.extend(name for name in values if name not in metrics)

    def cell(value):
        return "-" if value is None else f"{value:.3f}"

    lines = [
        "| model | " + " | ".join(metrics) + " |",
        "| --- |" + " --- |" * len(metrics),
    ]
    for model, values in results.items():
        lines.append(
            f"| {model} | "
            + " | ".join(cell(values.get(name)) for name in metrics)
            + " |"
        )
    path.write_text("\n".join(lines) + "\n")
    path.with_suffix(".json").write_text(json.dumps(results, indent=2))


def write_retrieval_section(retrieval, path, ks=KS):
    """Append the "Retrieval (perturbed catalog images)" section to the markdown report and write the numbers as JSON.

    retrieval[model][definition][k] holds recall, hit, map, ndcg and queries; one table per relevance definition
    (rows: model, columns: each metric at each k). The JSON goes beside the markdown as <name>-retrieval.json.
    """
    path = Path(path)
    metrics = ("recall", "hit", "map", "ndcg")

    def cell(value):
        return "-" if value is None else f"{value:.3f}"

    lines = ["", "## Retrieval (perturbed catalog images)", ""]
    for definition in ("exact", "style"):
        lines += [f"### {definition}", ""]
        header = [f"{metric}@{k}" for metric in metrics for k in ks]
        lines += [
            "| model | queries | " + " | ".join(header) + " |",
            "| --- | --- |" + " --- |" * len(header),
        ]
        for model, found in retrieval.items():
            values = [
                cell(found[definition][k][metric]) for metric in metrics for k in ks
            ]
            lines.append(
                f"| {model} | {found[definition][ks[0]]['queries']} | "
                + " | ".join(values)
                + " |"
            )
        lines.append("")
    with path.open("a") as handle:
        handle.write("\n".join(lines))
    path.with_name(path.stem + "-retrieval.json").write_text(
        json.dumps(retrieval, indent=2)
    )


def write_by_class_report(by_class, counts, path, k=5):
    """Per-class weak spots: one table per style (rows: class, columns: query count and each model's type@k).

    by_class[model][style][class][k] is a share or None; counts[style][class] the number of queries. Writes the
    markdown and, beside it, a JSON with the same numbers.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    models = list(by_class)

    def cell(value):
        return "-" if value is None else f"{value:.3f}"

    lines = []
    for style in counts:
        names = sorted(counts[style])
        lines += [f"## {style}: unfiltered type@{k} per class", ""]
        lines += [
            "| class | queries | " + " | ".join(models) + " |",
            "| --- | --- |" + " --- |" * len(models),
        ]
        for name in names:
            shares = [by_class[model][style].get(name, {}).get(k) for model in models]
            lines.append(
                f"| {name} | {counts[style][name]} | "
                + " | ".join(cell(v) for v in shares)
                + " |"
            )
        lines.append("")
    path.write_text("\n".join(lines))
    data = {
        f"type@{k}": {
            m: {st: {n: v.get(k) for n, v in by_class[m][st].items()} for st in counts}
            for m in models
        },
        "counts": counts,
    }
    path.with_suffix(".json").write_text(json.dumps(data, indent=2))


def crop_queries(queries, load_image, styles):
    """Crop every query in each style; returns (crops, classes, skipped) keyed by style.

    A crop that comes back None (empty or too-small mask) is counted in skipped and left out of crops and classes,
    so it is never embedded. load_image(photo) is called once per photo.
    """
    crops = {style: [] for style in styles}
    classes = {style: [] for style in styles}
    skipped = dict.fromkeys(styles, 0)
    images = {}
    for query in queries:
        if query["photo"] not in images:
            images[query["photo"]] = load_image(query["photo"])
        for style in styles:
            piece = crop(images[query["photo"]], query["mask"], style)
            if piece is None:
                skipped[style] += 1
            else:
                crops[style].append(piece)
                classes[style].append(query["our_class"])
    return crops, classes, skipped


def existing_file(text):
    path = Path(text)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"file not found: {path}")
    return path


def add_common(sub, models=True):
    sub.add_argument("--catalog-root", type=Path, default=Path(DEFAULT_CATALOG_ROOT))
    sub.add_argument("--cache-dir", type=Path, default=Path(DEFAULT_CACHE_DIR))
    sub.add_argument("--models", nargs="+", choices=MODELS, default=MODELS)
    sub.add_argument("--device", default="mps")
    sub.add_argument(
        "--limit-catalog",
        type=int,
        default=None,
        help="use only the first N catalog rows (smoke runs)",
    )
    sub.add_argument(
        "--refresh-catalog",
        action="store_true",
        help="re-read the catalog instead of using the cache",
    )
    sub.add_argument("--truth", type=Path, default=Path(DEFAULT_TRUTH))
    sub.add_argument("--images-root", type=Path, default=Path(DEFAULT_IMAGES_ROOT))


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    a = commands.add_parser("a", help="type agreement and perturbation test")
    add_common(a)
    a.add_argument("--per-class", type=int, default=20)
    a.add_argument("--perturb-n", type=int, default=500)
    a.add_argument("--seed", type=int, default=0)
    a.add_argument("--out", type=Path, default=HERE / "results" / "a.md")

    s = commands.add_parser(
        "sheets",
        help="blind outfit sheets for hand judging",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"default segmenter: {DEFAULT_SEGMENTER}",
    )
    add_common(s)
    s.add_argument(
        "--segmenter",
        type=existing_file,
        default=Path(DEFAULT_SEGMENTER),
        help="Ultralytics segmentation weights; must exist",
    )
    s.add_argument(
        "--photos-dir", type=Path, default=Path("ml/datasets/oceans-snaps/images")
    )
    s.add_argument(
        "--subset",
        choices=("single", "multi", "all"),
        default="single",
        help="OCEANS snaps by people count, from people.jsonl (default: %(default)s)",
    )
    s.add_argument(
        "--people",
        type=Path,
        default=None,
        help="people.jsonl (default: next to --photos-dir)",
    )
    s.add_argument(
        "--modanet-photos",
        type=int,
        default=0,
        help="extra ModaNet validation photos, cut with the segmenter",
    )
    s.add_argument(
        "--limit", type=int, default=None, help="use only the first N street photos"
    )
    s.add_argument("--style", choices=STYLES, default="masked")
    s.add_argument("--seed", type=int, default=0)
    s.add_argument(
        "--out",
        type=Path,
        default=Path("ml/datasets/embedder-eval-sheets"),
        help="gitignored: the sheets hold copyrighted images (default: %(default)s)",
    )

    m = commands.add_parser(
        "match",
        help="match the garments of one street photo to catalog items, printed as JSON",
        epilog=f"default segmenter: {DEFAULT_SEGMENTER}",
    )
    m.add_argument("--photo", type=existing_file, required=True)
    m.add_argument("--k", type=int, default=5)
    m.add_argument(
        "--model",
        "--models",
        dest="model",
        choices=[fusion.FUSED, *MODELS],
        default=fusion.FUSED,
        help="retrieval method: rrf (reciprocal rank fusion of dinov2 and fashionclip) or one embedder "
        "(default: %(default)s)",
    )
    m.add_argument(
        "--segmenter",
        type=existing_file,
        default=Path(DEFAULT_SEGMENTER),
        help="Ultralytics segmentation weights; must exist",
    )
    m.add_argument("--catalog-root", type=Path, default=Path(DEFAULT_CATALOG_ROOT))
    m.add_argument("--cache-dir", type=Path, default=Path(DEFAULT_CACHE_DIR))
    m.add_argument("--device", default="mps")
    m.add_argument("--style", choices=STYLES, default="masked")
    m.add_argument(
        "--outfit",
        action="store_true",
        help="group the garments by person (every segmenter instance, person masks, mask association)",
    )
    m.add_argument(
        "--person-weights",
        default="yolo11n-seg.pt",
        help="Ultralytics segmentation weights for the people (class 0), used with --outfit (default: %(default)s)",
    )
    m.add_argument(
        "--person-conf",
        type=float,
        default=0.3,
        help="person detection confidence with --outfit",
    )
    m.add_argument(
        "--no-proximity",
        action="store_true",
        help="with --outfit: do not tie an unowned carried bag to the person it hangs next to (earlier behaviour)",
    )
    m.add_argument(
        "--strategy",
        choices=STRATEGIES,
        default="whole",
        help="with --outfit: segment the whole photo (whole) or a padded crop of each detected person "
        "(person_first, falls back to the whole photo when nobody is detected) (default: %(default)s)",
    )

    c = commands.add_parser("score", help="score the filled judgments")
    c.add_argument("--judgments", type=Path, required=True)
    c.add_argument(
        "--key", type=Path, required=True, help="key.json written with the sheets"
    )
    c.add_argument("--out", type=Path, default=HERE / "results" / "b.md")

    b = commands.add_parser(
        "street-build",
        help="street queries, segmenter check, sample and pool for hand judging",
        epilog=f"default segmenter: {DEFAULT_SEGMENTER}",
    )
    add_common(b)
    b.add_argument(
        "--segmenter",
        type=existing_file,
        default=Path(DEFAULT_SEGMENTER),
        help="Ultralytics segmentation weights; must exist",
    )
    b.add_argument(
        "--photos-dir", type=Path, default=Path("ml/datasets/oceans-snaps/images")
    )
    b.add_argument(
        "--snaps",
        type=Path,
        default=None,
        help="snaps-mapped.jsonl (default: next to --photos-dir)",
    )
    b.add_argument(
        "--people",
        type=Path,
        default=None,
        help="people.jsonl (default: next to --photos-dir)",
    )
    b.add_argument("--crop-style", choices=STYLES, default="masked")
    b.add_argument(
        "--sample", type=int, default=40, help="test garments to pool for hand judgment"
    )
    b.add_argument(
        "--seed",
        type=int,
        default=0,
        help="with --extend it must differ from every seed used before",
    )
    b.add_argument(
        "--extend",
        action="store_true",
        help="add --sample new test garments to the existing pool in --out, keeping its cids and judgments",
    )
    b.add_argument(
        "--add-model",
        choices=(fusion.FUSED,),
        default=None,
        help="pool the reciprocal rank fusion of dinov2 and fashionclip for the garments already in --out, "
        "adding only new candidates (needs a new --seed; --models, --sample and --extend are ignored)",
    )
    b.add_argument(
        "--top", type=int, default=5, help="results per embedder pooled per garment"
    )
    b.add_argument(
        "--out",
        type=Path,
        default=Path(DEFAULT_STREET_DIR),
        help="gitignored: holds copyrighted images (default: %(default)s)",
    )

    t = commands.add_parser(
        "street-score",
        help="score street retrieval: fine type (level 1) and judged (level 2)",
    )
    add_common(t)
    t.add_argument("--dir", type=Path, default=Path(DEFAULT_STREET_DIR))
    t.add_argument(
        "--level1-only",
        action="store_true",
        help="skip the hand-judged level (judging not finished)",
    )
    t.add_argument("--out", type=Path, default=HERE / "results" / "street.md")

    ob = commands.add_parser(
        "outfit-build",
        help="photos, masks, data.json and predictions.json for hand-labelling the "
        "person of each garment (no retrieval)",
        epilog=f"default segmenter: {DEFAULT_SEGMENTER}",
    )
    ob.add_argument(
        "--segmenter",
        type=existing_file,
        default=Path(DEFAULT_SEGMENTER),
        help="Ultralytics segmentation weights; must exist",
    )
    ob.add_argument(
        "--person-weights",
        default="yolo11n-seg.pt",
        help="Ultralytics segmentation weights for the people (default: %(default)s)",
    )
    ob.add_argument("--person-conf", type=float, default=0.3)
    ob.add_argument(
        "--no-proximity",
        action="store_true",
        help="do not tie an unowned carried bag to the person it hangs next to (the earlier behaviour)",
    )
    ob.add_argument(
        "--strategy",
        choices=STRATEGIES,
        default="whole",
        help="segment the whole photo (whole) or a padded crop of each detected person (person_first); "
        "person_first defaults --out to the usual folder with -person-first appended (default: %(default)s)",
    )
    ob.add_argument(
        "--photos-dir", type=Path, default=Path("ml/datasets/oceans-snaps/images")
    )
    ob.add_argument(
        "--people",
        type=Path,
        default=None,
        help="people.jsonl (default: next to --photos-dir)",
    )
    ob.add_argument("--subset", choices=("multi", "single", "all"), default="multi")
    ob.add_argument(
        "--out",
        type=Path,
        default=None,
        help="gitignored: holds the photos (default: "
        f"{DEFAULT_OUTFIT_DIR}, with -single or -all appended for the other subsets)",
    )
    ob.add_argument(
        "--extra-photos",
        type=Path,
        nargs="+",
        default=None,
        metavar="PATH",
        help="append mode: process only these photos (snap id = parent folder name) and merge them into "
        "the existing --out; ignores --subset, --people and --photos-dir",
    )
    ob.add_argument(
        "--force",
        action="store_true",
        help="build even when --out already holds assignments.json (the "
        "labels would not match the new garment ids)",
    )

    os_ = commands.add_parser(
        "outfit-score",
        help="score the person association against the hand labels, or --single",
    )
    os_.add_argument(
        "--single",
        action="store_true",
        help="the single-person check (no labels) over an outfit-build "
        "--subset single folder",
    )
    os_.add_argument(
        "--dir",
        type=Path,
        default=None,
        help=f"outfit-build folder (default: {DEFAULT_OUTFIT_DIR}, "
        "-single with --single)",
    )
    os_.add_argument(
        "--out",
        type=Path,
        default=None,
        help="report (default: ml/experiments/outfit_assembly/results/"
        "outfit.md, outfit-single.md with --single)",
    )

    sb = commands.add_parser(
        "strategy-bench",
        help="compare the whole-photo and person-first segmentation strategies: "
        "single-person recall and multi-person disagreement",
        epilog=f"default segmenter: {DEFAULT_SEGMENTER}",
    )
    sb.add_argument(
        "--segmenter",
        type=Path,
        default=Path(DEFAULT_SEGMENTER),
        help="Ultralytics segmentation weights; only needed when some photo is not cached",
    )
    sb.add_argument(
        "--person-weights",
        default="yolo11n-seg.pt",
        help="people segmentation weights (default: %(default)s)",
    )
    sb.add_argument("--person-conf", type=float, default=0.3)
    sb.add_argument(
        "--seg-conf",
        type=float,
        default=0.25,
        help="garment segmenter confidence (default: %(default)s)",
    )
    sb.add_argument(
        "--no-proximity",
        action="store_true",
        help="do not tie an unowned carried bag to its nearest person",
    )
    sb.add_argument(
        "--photos-dir", type=Path, default=Path("ml/datasets/oceans-snaps/images")
    )
    sb.add_argument(
        "--snaps",
        type=Path,
        default=None,
        help="snaps-mapped.jsonl (default: next to --photos-dir)",
    )
    sb.add_argument(
        "--people",
        type=Path,
        default=None,
        help="people.jsonl (default: next to --photos-dir)",
    )
    sb.add_argument(
        "--extra-photos",
        type=Path,
        nargs="+",
        default=None,
        metavar="PATH",
        help="more photos for the multi-person part (snap id = parent folder name, like outfit-build)",
    )
    sb.add_argument(
        "--cache-dir",
        type=Path,
        default=Path(DEFAULT_STRATEGY_DIR),
        help="gitignored: per-photo results and disagreement.json (default: %(default)s)",
    )
    sb.add_argument(
        "--out",
        type=Path,
        default=OUTFIT_RESULTS / "strategy-bench.md",
        help="report; the .json is written beside it (default: %(default)s)",
    )

    pb = commands.add_parser(
        "presence-build",
        help="photos, person masks and data.json to hand-label which garment classes "
        "each person wears, for the 11 snaps where the strategies disagree most (predictions.json apart)",
    )
    pb.add_argument(
        "--person-weights",
        default="yolo11n-seg.pt",
        help="Ultralytics segmentation weights for the people (default: %(default)s)",
    )
    pb.add_argument("--person-conf", type=float, default=0.3)
    pb.add_argument(
        "--photos-dir", type=Path, default=Path("ml/datasets/oceans-snaps/images")
    )
    pb.add_argument(
        "--extra-photos",
        type=Path,
        nargs="+",
        default=None,
        metavar="PATH",
        help="photos outside the OCEANS folder (snap id = parent folder name, like strategy-bench)",
    )
    pb.add_argument(
        "--cache-dir",
        type=Path,
        default=Path(DEFAULT_STRATEGY_DIR),
        help="the strategy-bench cache holding disagreement.json (default: %(default)s)",
    )
    pb.add_argument(
        "--out",
        type=Path,
        default=Path(DEFAULT_PRESENCE_DIR),
        help="gitignored (default: %(default)s)",
    )
    pb.add_argument(
        "--exclude-from",
        type=Path,
        action="append",
        default=None,
        metavar="DIR",
        help="skip the snaps already in DIR/data.json (repeatable)",
    )
    pb.add_argument(
        "--select",
        choices=("top", "remaining", "random-singles"),
        default="top",
        help="top: the highest-disagreement snaps (default); remaining: every snap not excluded, ordered by "
        "snap id ascending as text; random-singles: --n snaps drawn at random (--seed) from those tagged "
        "single in people.jsonl",
    )
    pb.add_argument(
        "--n",
        type=int,
        default=None,
        help="cap the count (top: default 11; remaining: no cap; random-singles: how many to draw, required)",
    )
    pb.add_argument(
        "--seed",
        type=int,
        default=None,
        help="random-singles: seed of random.Random (required there)",
    )
    pb.add_argument(
        "--people",
        type=Path,
        default=None,
        help="people.jsonl (default: next to --photos-dir)",
    )
    pb.add_argument(
        "--force",
        action="store_true",
        help="build even when --out already holds labels.json",
    )

    ps = commands.add_parser(
        "presence-score", help="score both strategies against the presence labels"
    )
    ps.add_argument(
        "--dir",
        type=Path,
        action="append",
        default=None,
        help="presence-build folder, repeatable to score the union of batches "
        f"(default: {DEFAULT_PRESENCE_DIR})",
    )
    ps.add_argument(
        "--people",
        type=Path,
        default=None,
        help="people.jsonl, to infer the subset of snaps whose folder recorded none "
        "(default: next to the OCEANS images, used when it exists)",
    )
    ps.add_argument(
        "--out",
        type=Path,
        default=OUTFIT_RESULTS / "presence.md",
        help="report; the .json is written beside it (default: %(default)s)",
    )
    return parser


def prepare(args):
    """Load the (cached) catalog and the embedders; returns (rows, stats, {name: embedder})."""
    from coolhunter_core.embedders import load_embedder

    rows, stats = cached_catalog(
        args.catalog_root, args.cache_dir, args.refresh_catalog
    )
    if args.limit_catalog:
        rows = rows[: args.limit_catalog]
    print(f"catalog: {len(rows)} rows used; stats {stats}")
    return rows, stats, {name: load_embedder(name, args.device) for name in args.models}


def run_a(args):
    from coolhunter_core.index import build_index
    from coolhunter_core.segmentation import modanet_queries
    from eval_a import perturbation_test, type_agreement, type_agreement_by_class
    from PIL import Image
    from retrieval_metrics import perturbation_retrieval

    rows, stats, embedders = prepare(args)
    catalog_classes = [row["our_class"] for row in rows]
    queries = modanet_queries(args.truth, args.images_root, args.per_class, args.seed)

    def load_image(photo):
        with Image.open(Path(args.images_root) / photo) as handle:
            return handle.convert("RGB")

    crops, classes, skipped = crop_queries(queries, load_image, STYLES)
    print(
        f"queries: {len(queries)}; skipped crops {skipped}; used {{ {', '.join(f'{s}: {len(crops[s])}' for s in STYLES)} }}"
    )

    results, by_class, retrieval = {}, {}, {}
    counts = {style: dict(Counter(classes[style])) for style in STYLES}
    for name, embedder in embedders.items():
        started = time.time()
        built = build_index(embedder, rows, args.cache_dir, verbose=True)
        print(f"{name}: index ready in {time.time() - started:.1f}s")
        values = {}
        by_class[name] = {}
        for style in STYLES:
            vectors = embedder.embed(crops[style]) if crops[style] else None
            by_class[name][style] = (
                type_agreement_by_class(
                    built, catalog_classes, vectors, classes[style], KS, False
                )
                if vectors is not None
                else {}
            )
            for filtered in (False, True):
                if vectors is None:
                    shares = dict.fromkeys(KS)
                else:
                    shares = type_agreement(
                        built, catalog_classes, vectors, classes[style], KS, filtered
                    )
                suffix = " (filtered)" if filtered else ""
                for k in KS:
                    values[f"A1 type@{k} {style}{suffix}"] = shares[k]
        perturbed = perturbation_test(
            embedder, rows, built, args.perturb_n, args.seed, KS
        )
        for k in KS:
            values[f"A2 type@{k}"] = perturbed["type"][k]
            values[f"A2 colour@{k}"] = perturbed["colour"][k]
        retrieval[name] = perturbation_retrieval(
            embedder, rows, built, args.perturb_n, args.seed, KS
        )
        results[name] = values
        print(f"{name}: done in {time.time() - started:.1f}s")

    write_report(results, args.out)
    write_retrieval_section(retrieval, args.out)
    by_class_path = args.out.with_name(args.out.stem + "-by-class.md")
    write_by_class_report(by_class, counts, by_class_path)
    notes = args.out.with_name(args.out.stem + "-notes.json")
    notes.write_text(
        json.dumps(
            {
                "catalog_stats": stats,
                "catalog_rows_used": len(rows),
                "queries": len(queries),
                "skipped_crops": skipped,
                "perturbation_n": perturbed["n"],
            },
            indent=2,
        )
    )
    print(args.out.read_text())
    print(
        f"wrote {args.out}, {args.out.with_suffix('.json')}, {by_class_path}, {by_class_path.with_suffix('.json')}, {args.out.with_name(args.out.stem + '-retrieval.json')} and {notes}"
    )


def people_subsets(path):
    """{snap id as text: subset} from people.jsonl; the file must exist."""
    if not path.is_file():
        raise SystemExit(
            f"{path} not found: run `just oceans-people` first, or pass --subset all"
        )
    return {
        str(tag["id"]): tag["subset"]
        for tag in map(json.loads, path.read_text().splitlines())
        if tag
    }


def street_photos(args):
    photos = sorted(Path(args.photos_dir).glob("*/main.jpg"))
    if args.subset != "all":
        subsets = people_subsets(
            args.people or Path(args.photos_dir).parent / "people.jsonl"
        )
        untagged = [
            photo.parent.name for photo in photos if photo.parent.name not in subsets
        ]
        if untagged:
            raise SystemExit(
                f"snaps missing from people.jsonl (re-run `just oceans-people`): {', '.join(untagged)}"
            )
        photos = [
            photo for photo in photos if subsets[photo.parent.name] == args.subset
        ]
    if args.limit:
        photos = photos[: args.limit]
    if args.modanet_photos:
        data = json.loads(Path(args.truth).read_text())
        files = sorted(image["file_name"] for image in data["images"])
        chosen = random.Random(args.seed).sample(
            files, min(args.modanet_photos, len(files))
        )
        photos += [Path(args.images_root) / name for name in sorted(chosen)]
    return photos


def run_sheets(args):
    from coolhunter_core.index import build_index, rows_by_class, search
    from coolhunter_core.segmentation import segmenter_queries
    from judging import build_sheets
    from PIL import Image
    from ultralytics import YOLO

    photos = street_photos(args)
    if not photos:
        raise SystemExit(
            f"no photos found: {args.photos_dir}/*/main.jpg is empty and --modanet-photos is 0"
        )
    rows, _, embedders = prepare(args)
    indexes = {
        name: build_index(embedder, rows, args.cache_dir, verbose=True)
        for name, embedder in embedders.items()
    }
    by_class = rows_by_class([row["our_class"] for row in rows])
    segmenter = YOLO(str(args.segmenter))
    retrieved, slots, skipped_total, no_detection, kept = {}, 0, 0, [], []
    for photo in photos:
        with Image.open(photo) as handle:
            image = handle.convert("RGB")
        best = best_per_slot(segmenter_queries(segmenter, [photo]))
        crops, classes, skipped = crop_queries(
            best, lambda _, image=image: image, (args.style,)
        )
        skipped_total += skipped[args.style]
        if not crops[args.style]:
            no_detection.append(
                photo
            )  # a sheet with only an outfit row would have nothing to rate
            continue
        kept.append(photo)
        retrieved[str(photo)] = {name: {} for name in embedders}
        for piece, slot in zip(crops[args.style], classes[args.style], strict=True):
            slots += 1
            for name, embedder in embedders.items():
                hit = None
                if by_class.get(slot):
                    found, _ = search(
                        indexes[name], embedder.embed([piece]), 1, subset=by_class[slot]
                    )
                    if found[0][0] >= 0:
                        hit = rows[int(found[0][0])]["path"]
                retrieved[str(photo)][name][slot] = hit
    if not kept:
        raise SystemExit(
            "the segmenter found no usable garment in any photo; no sheets written"
        )
    build_sheets(kept, retrieved, args.out, args.seed)
    print(
        f"{len(kept)} photos, {slots} slots, {skipped_total} skipped crops, "
        f"{len(no_detection)} photos without detections skipped; sheets in {args.out}"
    )


def run_match(args):
    if args.outfit:
        outfit = OutfitMatcher.from_paths(
            args.segmenter,
            args.model,
            args.cache_dir,
            args.catalog_root,
            args.person_weights,
            args.device,
            args.style,
            args.person_conf,
            not args.no_proximity,
            strategy=args.strategy,
        )
        print(json.dumps(outfit.match(args.photo, args.k), indent=2))
        return
    matcher = Matcher.from_paths(
        args.segmenter,
        args.model,
        args.cache_dir,
        args.catalog_root,
        args.device,
        args.style,
    )
    print(json.dumps(matcher.match(args.photo, args.k), indent=2))


def run_score(args):
    from judging import score

    result = score(args.judgments, json.loads(args.key.read_text()))
    print(json.dumps(result, indent=2))
    models = sorted(result["mean_outfit"])
    table = {}
    for model in models:
        values = {
            "mean outfit": result["mean_outfit"][model],
            "mean slot": result["mean_slot"][model],
        }
        for other in models:
            if other == model:
                continue
            if f"{model}|{other}" in result["win_rate"]:
                values[f"win vs {other}"] = result["win_rate"][f"{model}|{other}"]
            else:
                rate = result["win_rate"].get(f"{other}|{model}")
                values[f"win vs {other}"] = None if rate is None else 1 - rate
        table[model] = values
    write_report(table, args.out)
    print(f"wrote {args.out}")


def _need_build(args, flag):
    missing = [
        name
        for name in ("pool.json", "key.json", "queries.json")
        if not (args.out / name).is_file()
    ]
    if missing:
        raise SystemExit(
            f"{flag} needs an existing build in {args.out}; missing {', '.join(missing)}: run `just street-build` first"
        )


def run_street_add_model(args):
    import street_set
    from coolhunter_core.index import build_index
    from PIL import Image

    _need_build(args, "--add-model")
    queries = json.loads((args.out / "queries.json").read_text())
    args.models = list(fusion.INPUTS)  # load exactly the models the fusion needs
    rows, _, embedders = prepare(args)
    indexes = {
        name: build_index(embedder, rows, args.cache_dir, verbose=True)
        for name, embedder in embedders.items()
    }

    def crop_loader(query):
        with Image.open(args.out / query["crop"]) as handle:
            return handle.convert("RGB")

    try:
        _, _, stats = street_set.add_fused_pool(
            queries,
            embedders,
            indexes,
            rows,
            crop_loader,
            args.out,
            args.top,
            args.seed,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error
    print(
        f"{fusion.FUSED} pooled for {stats['pooled']} garments: {stats['new_candidates']} new candidates to judge in "
        f"{stats['garments']} garments; judgments.json untouched; reload `just street-judge` (judge them without opening key.json)"
    )


def run_street_extend(args):
    import street_set
    from coolhunter_core.index import build_index
    from PIL import Image

    _need_build(args, "--extend")
    queries = json.loads((args.out / "queries.json").read_text())
    before = len(json.loads((args.out / "pool.json").read_text())["garments"])
    rows, _, embedders = prepare(args)
    indexes = {
        name: build_index(embedder, rows, args.cache_dir, verbose=True)
        for name, embedder in embedders.items()
    }

    def crop_loader(query):
        with Image.open(args.out / query["crop"]) as handle:
            return handle.convert("RGB")

    try:
        pool, _ = street_set.extend_pool(
            queries,
            args.sample,
            embedders,
            indexes,
            rows,
            crop_loader,
            args.out,
            args.top,
            args.seed,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error
    print(
        f"pool extended from {before} to {len(pool['garments'])} garments (pooled with {', '.join(embedders)}); judgments.json "
        f"untouched; reload `just street-judge` (judge them without opening key.json)"
    )


def run_street_build(args):
    if args.add_model:
        return run_street_add_model(args)
    if args.extend:
        return run_street_extend(args)
    if (args.out / "judgments.json").exists():
        raise SystemExit(
            f"{args.out / 'judgments.json'} exists and a rebuild would renumber the candidates it refers to: "
            "use --extend to add garments to this pool, or move the file away first"
        )
    import street_set
    from coolhunter_core.index import build_index
    from PIL import Image
    from ultralytics import YOLO

    photos = Path(args.photos_dir)
    snaps_path = args.snaps or photos.parent / "snaps-mapped.jsonl"
    if not snaps_path.is_file():
        raise SystemExit(f"{snaps_path} not found: run `just oceans-labels` first")
    snaps = [json.loads(line) for line in snaps_path.read_text().splitlines() if line]
    people = people_subsets(args.people or photos.parent / "people.jsonl")

    def load_image(path):
        with Image.open(path) as handle:
            return handle.convert("RGB")

    try:
        queries, stats = street_set.build_queries(
            snaps,
            people,
            YOLO(str(args.segmenter)),
            load_image,
            args.crop_style,
            args.out,
            photos,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error
    check = street_set.segmenter_check(snaps, people, stats["detected"])
    (args.out / "queries.json").write_text(json.dumps(queries, indent=2))
    (args.out / "segmenter-check.json").write_text(json.dumps(check, indent=2))
    counts = Counter((q["split"], q["our_class"]) for q in queries)
    print(
        f"{stats['snaps']} single-person snaps, {len(queries)} queries, {stats['skipped_crops']} skipped crops; "
        f"per split and class: {dict(sorted(counts.items()))}"
    )
    rows, _, embedders = prepare(args)
    indexes = {
        name: build_index(embedder, rows, args.cache_dir, verbose=True)
        for name, embedder in embedders.items()
    }
    sample = street_set.sample_garments(queries, args.sample, args.seed)

    def crop_loader(query):
        return load_image(args.out / query["crop"])

    pool, _ = street_set.build_pool(
        sample, embedders, indexes, rows, crop_loader, args.out, args.top, args.seed
    )
    total = sum(len(g["candidates"]) for g in pool["garments"])
    print(
        f"pooled {len(sample)} garments, {total} candidates to judge; run `just street-judge` "
        f"(judge them without opening key.json)"
    )


def run_street_score(args):
    import street_score
    from coolhunter_core.index import build_index
    from PIL import Image

    queries = json.loads((args.dir / "queries.json").read_text())
    check = json.loads((args.dir / "segmenter-check.json").read_text())
    key_path = args.dir / "key.json"
    key = json.loads(key_path.read_text()) if key_path.is_file() else {}
    # the fusion is scored when the pool has it; its two models must then be loaded, whatever --models says
    fuse = (
        fusion.INPUTS
        if any(
            fusion.FUSED in names
            for names in key.get("_meta", {}).get("pooled", {}).values()
        )
        else None
    )
    args.models = [
        *args.models,
        *(name for name in fuse or () if name not in args.models),
    ]
    rows, _, embedders = prepare(args)
    indexes = {
        name: build_index(embedder, rows, args.cache_dir, verbose=True)
        for name, embedder in embedders.items()
    }

    def crop_loader(query):
        with Image.open(args.dir / query["crop"]) as handle:
            return handle.convert("RGB")

    rankings = street_score.rank_queries(
        queries, embedders, indexes, rows, crop_loader, fuse=fuse
    )
    level1 = street_score.score_fine_type(queries, rankings, rows)
    level2 = None
    if not args.level1_only:
        judged = args.dir / "judgments.json"
        if not judged.is_file():
            raise SystemExit(
                f"{judged} not found: judge the pool with `just street-judge`, or pass --level1-only"
            )
        if not key_path.is_file():
            raise SystemExit(f"{key_path} not found: run `just street-build` first")
        try:
            level2 = street_score.score_judged(
                json.loads(judged.read_text()), key, rankings, queries
            )
        except ValueError as error:
            raise SystemExit(str(error)) from error
    street_score.write_report(level1, level2, check, args.out)
    print(args.out.read_text())
    print(f"wrote {args.out} and {args.out.with_suffix('.json')}")


def run_outfit_extra(args):
    outfit_build.check_extra(args.out, args.extra_photos)  # before loading any model
    from ultralytics import YOLO

    added = outfit_build.build_extra(
        args.extra_photos,
        YOLO(str(args.segmenter)),
        YOLO(str(args.person_weights)),
        args.out,
        args.person_conf,
        proximity=not args.no_proximity,
        strategy=args.strategy,
    )
    data = json.loads((args.out / "data.json").read_text())
    garments = sum(len(s["garments"]) for s in data["snaps"] if s["snap"] in added)
    print(
        f"{len(added)} extra photo(s) appended to {args.out}: {', '.join(added)}; {garments} garments to label"
    )


def run_outfit_build(args):
    if args.extra_photos:
        return run_outfit_extra(args)
    outfit_build.refuse_if_labelled(args.out, args.force)  # before loading any model
    from ultralytics import YOLO

    subsets = (
        {}
        if args.subset == "all"
        else people_subsets(
            args.people or Path(args.photos_dir).parent / "people.jsonl"
        )
    )
    photos = outfit_build.select_snaps(args.photos_dir, subsets, args.subset)
    args.out.mkdir(parents=True, exist_ok=True)
    count = outfit_build.build(
        photos,
        YOLO(str(args.segmenter)),
        YOLO(str(args.person_weights)),
        args.out,
        args.person_conf,
        force=args.force,
        proximity=not args.no_proximity,
        strategy=args.strategy,
    )
    print(
        f"{count} {args.subset} snaps -> {args.out} (label them with `just outfit-assign --dir {args.out}`)"
    )


def run_outfit_score(args):
    data = json.loads((args.dir / "data.json").read_text())
    predictions = json.loads((args.dir / "predictions.json").read_text())
    if args.single:
        result = outfit_score.score_single(data, predictions)
        outfit_score.write_single_report(result, args.out)
    else:
        assignments_path = args.dir / "assignments.json"
        if not assignments_path.is_file():
            raise SystemExit(
                f"{assignments_path} not found: label the garments with `just outfit-assign` first"
            )
        try:
            result = outfit_score.score(
                data, predictions, json.loads(assignments_path.read_text())
            )
        except ValueError as error:  # includes UnfinishedError
            raise SystemExit(str(error)) from error
        outfit_score.write_report(result, args.out)
    print(args.out.read_text())
    print(f"wrote {args.out} and {args.out.with_suffix('.json')}")


def run_strategy_bench(args):
    photos_dir = Path(args.photos_dir)
    report = benchmark.run_benchmark(
        photos_dir=photos_dir,
        snaps_path=args.snaps or photos_dir.parent / "snaps-mapped.jsonl",
        people_path=args.people or photos_dir.parent / "people.jsonl",
        extra_photos=args.extra_photos or [],
        cache_dir=args.cache_dir,
        out=args.out,
        person_conf=args.person_conf,
        seg_conf=args.seg_conf,
        proximity=not args.no_proximity,
        model_key=f"{args.segmenter}|{args.person_weights}",
        get_models=benchmark.model_loader(args.segmenter, args.person_weights),
    )
    print(benchmark.format_report(report))
    print(
        f"wrote {args.out}, {args.out.with_suffix('.json')} and {args.cache_dir / 'disagreement.json'}"
    )


def run_presence_build(args):
    presence_build.refuse_if_labelled(args.out, args.force)  # before loading any model
    people_path = args.people or Path(args.photos_dir).parent / "people.jsonl"
    exclude = presence_build.excluded_snaps(args.exclude_from or [])
    if args.select == "random-singles":
        people = people_subsets(people_path)
        chosen = presence_build.select_random_singles(
            people, args.n, args.seed, exclude
        )
        disagreement = presence_build.strategy_sets(args.cache_dir, chosen)
    else:
        people = people_subsets(people_path) if people_path.is_file() else {}
        path = args.cache_dir / "disagreement.json"
        if not path.is_file():
            raise SystemExit(f"{path} not found: run `just strategy-bench` first")
        disagreement = json.loads(path.read_text())
        chosen = presence_build.select_snaps(disagreement, args.n, args.select, exclude)
    photos = presence_build.find_photos(
        chosen, args.photos_dir, args.extra_photos or []
    )
    extras = {Path(p).parent.name for p in args.extra_photos or []}
    from ultralytics import YOLO

    args.out.mkdir(parents=True, exist_ok=True)
    built = presence_build.build(
        disagreement,
        photos,
        YOLO(str(args.person_weights)),
        args.out,
        args.person_conf,
        force=args.force,
        subsets=presence_build.subsets_for(chosen, people, extras),
    )
    print(
        f"{len(built)} snaps -> {args.out} (label them with `just presence-label --dir {args.out}`)"
    )


def run_presence_score(args):
    batches = []
    for folder in args.dir or [Path(DEFAULT_PRESENCE_DIR)]:
        labels_path = folder / "labels.json"
        if not labels_path.is_file():
            raise SystemExit(
                f"{labels_path} not found: label the snaps with `just presence-label` first"
            )
        batches.append(
            (
                str(folder),
                json.loads((folder / "data.json").read_text()),
                json.loads((folder / "predictions.json").read_text()),
                json.loads(labels_path.read_text()),
            )
        )
    people_path = args.people or Path("ml/datasets/oceans-snaps/people.jsonl")
    people = people_subsets(people_path) if people_path.is_file() else None
    try:
        result = presence_score.score_batches(batches, people)
    except ValueError as error:  # includes UnfinishedError
        raise SystemExit(str(error)) from error
    presence_score.write_report(result, args.out)
    print(args.out.read_text())
    print(f"wrote {args.out} and {args.out.with_suffix('.json')}")


def parse_args(parser, argv=None):
    """Parse the command line and fill the defaults that depend on other options (the outfit folders and report)."""
    args = parser.parse_args(argv)
    if args.command == "outfit-build" and args.out is None:
        args.out = Path(
            DEFAULT_OUTFIT_DIR
            + ("" if args.subset == "multi" else f"-{args.subset}")
            + ("" if args.strategy == "whole" else "-person-first")
        )
    if args.command == "match" and args.strategy != "whole" and not args.outfit:
        parser.error("--strategy needs --outfit")
    if args.command == "outfit-score":
        args.dir = args.dir or Path(
            DEFAULT_OUTFIT_DIR + ("-single" if args.single else "")
        )
        args.out = args.out or OUTFIT_RESULTS / (
            "outfit-single.md" if args.single else "outfit.md"
        )
    return args


def main(argv=None):
    parser = build_parser()
    args = parse_args(parser, argv)
    # argparse does not run `type` on a default, so check the (possibly default) segmenter here, before any loading
    if (
        args.command in ("sheets", "match", "street-build", "outfit-build")
        and not args.segmenter.is_file()
    ):
        parser.error(f"--segmenter: file not found: {args.segmenter}")
    commands = {
        "a": run_a,
        "sheets": run_sheets,
        "match": run_match,
        "score": run_score,
        "street-build": run_street_build,
        "street-score": run_street_score,
        "outfit-build": run_outfit_build,
        "outfit-score": run_outfit_score,
        "strategy-bench": run_strategy_bench,
        "presence-build": run_presence_build,
        "presence-score": run_presence_score,
    }
    commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
