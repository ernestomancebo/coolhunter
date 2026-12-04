"""Command line workflows used by the Just recipes."""

import argparse
import json
import subprocess
from pathlib import Path

from . import dataset, experiments, screening, training

RAW = Path("data/raw/modanet")
PREPARED = Path("data/prepared/modanet")


def main() -> None:
    parser = argparse.ArgumentParser(prog="coolhunter-vision")
    commands = parser.add_subparsers(dest="command", required=True)
    data = commands.add_parser("dataset", help="acquire and prepare ModaNet")
    actions = data.add_subparsers(dest="action", required=True)
    pull = actions.add_parser("pull", help="fetch verified publisher annotations")
    pull.add_argument("--out", type=Path, default=RAW)
    prepare = actions.add_parser("prepare", help="build a YOLO segmentation dataset")
    prepare.add_argument(
        "--annotations", type=Path, default=RAW / "modanet2018_instances_train.json"
    )
    prepare.add_argument("--images", type=Path, default=RAW / "images")
    prepare.add_argument("--splits", type=Path, default=RAW / "splits.csv")
    prepare.add_argument("--out", type=Path, default=PREPARED)
    group = actions.add_parser(
        "group", help="find exact and visually similar photo groups"
    )
    group.add_argument(
        "--annotations", type=Path, default=RAW / "modanet2018_instances_train.json"
    )
    group.add_argument("--images", type=Path, default=RAW / "images")
    group.add_argument("--out", type=Path, default=RAW / "groups.csv")
    group.add_argument(
        "--report", type=Path, default=Path("data/reports/modanet-groups.json")
    )
    freeze = actions.add_parser(
        "freeze", help="freeze train, val and test from an image grouping inventory"
    )
    freeze.add_argument("--groups", required=True, type=Path)
    freeze.add_argument("--out", type=Path, default=RAW / "splits.csv")
    freeze.add_argument("--seed", type=int, default=0)
    street = actions.add_parser(
        "street", help="import a separately annotated street-photo set"
    )
    for arg in ("annotations", "images", "out"):
        street.add_argument(f"--{arg}", required=True, type=Path)
    street.add_argument("--taxonomy", type=Path, default=PREPARED / "all.masks.json")
    merge = actions.add_parser(
        "merge", help="copy a prepared dataset with several classes merged into one"
    )
    merge.add_argument("--source", type=Path, default=PREPARED)
    merge.add_argument("--out", type=Path, required=True)
    merge.add_argument("--merge", nargs="+", required=True, metavar="CLASS")
    merge.add_argument(
        "--into", required=True, help="name of the merged class; one of --merge"
    )
    merge.add_argument(
        "--masks",
        nargs="*",
        default=[],
        type=Path,
        help="extra mask exports to merge the same way, such as cleaned validation masks",
    )
    gallery = actions.add_parser(
        "gallery", help="render one ground-truth sample per available class"
    )
    gallery.add_argument("--truth", type=Path, default=PREPARED / "all.masks.json")
    gallery.add_argument("--images", type=Path, default=PREPARED)
    gallery.add_argument("--out", type=Path, default=Path("runs/ground-truth"))
    proof = actions.add_parser(
        "prove", help="verify that the mask evaluator penalizes detection errors"
    )
    proof_source = proof.add_mutually_exclusive_group()
    proof_source.add_argument("--truth", type=Path)
    proof_source.add_argument(
        "--annotations", type=Path, help="sample 15 source polygons per class"
    )
    proof.add_argument("--out", type=Path)

    comparison = commands.add_parser(
        "compare", help="compare validation and held-out street metrics"
    )
    for arg in ("baseline", "candidate", "street-baseline", "street-candidate", "out"):
        comparison.add_argument(f"--{arg}", required=True, type=Path)

    for name, help_text in [
        ("train", "fine-tune YOLO11s-seg"),
        ("smoke", "train and validate on a tiny subset"),
        ("evaluate", "evaluate a saved checkpoint"),
    ]:
        cmd = commands.add_parser(name, help=help_text)
        yaml_name = "smoke.yaml" if name == "smoke" else "dataset.yaml"
        cmd.add_argument("--data", type=Path, default=PREPARED / yaml_name)
        cmd.add_argument(
            "--model", required=name == "evaluate", default="yolo11s-seg.pt"
        )
        cmd.add_argument("--device", default="mps")
        cmd.add_argument("--imgsz", type=int, default=640)
        cmd.add_argument("--batch", type=int, default=2 if name == "smoke" else 8)
        cmd.add_argument("--project", type=Path, default=Path("runs"))
        if name == "train":
            cmd.add_argument("--resume", type=Path)
            cmd.add_argument(
                "--save-dir", type=Path, help="output directory for a resumed run"
            )
            cmd.add_argument(
                "--sync-checkpoint",
                action="store_true",
                help="keep an atomic resume checkpoint after each saved epoch",
            )
            cmd.add_argument(
                "--benchmark-epochs",
                type=int,
                help="stop after this many resumed epochs",
            )
            cmd.add_argument(
                "--validation-truth",
                type=Path,
                help="score the final checkpoint against these masks",
            )
            cmd.add_argument(
                "--original-validation-truth",
                type=Path,
                help="also score identical predictions against the original masks",
            )
            cmd.add_argument("--epochs", type=int, default=100)
            cmd.add_argument("--patience", type=int, default=20)
            cmd.add_argument(
                "--fraction",
                type=float,
                default=1.0,
                help="share of training photos, taken in filename order",
            )
            cmd.add_argument(
                "--cls-pw",
                type=float,
                default=0.0,
                help="weight rare classes more: 0 is off, 1 is full inverse frequency",
            )
            cmd.add_argument("--seed", type=int, default=0)
            cmd.add_argument(
                "--close-mosaic",
                type=int,
                help="with --resume, turn mosaic off for the last N epochs",
            )
        elif name == "evaluate":
            cmd.add_argument("--split", choices=("val", "test"), default="val")
            cmd.add_argument(
                "--truth",
                type=Path,
                help="override the prepared split with a street mask export",
            )
            cmd.add_argument(
                "--images", type=Path, help="root directory for filenames in --truth"
            )
            cmd.add_argument(
                "--clahe",
                action="store_true",
                help="apply mild CLAHE to photo lightness before prediction",
            )
            cmd.add_argument(
                "--gamma",
                action="store_true",
                help="brighten only dark photos with gamma before prediction",
            )

    screen = commands.add_parser("screen", help="run one short A/B/C comparison arm")
    screen.add_argument("arm", choices=sorted(screening.ARMS))
    screen.add_argument("--data", type=Path, default=PREPARED / "dataset.yaml")
    screen.add_argument("--device", default="mps")
    screen.add_argument("--project", type=Path, default=Path("runs/screen"))
    screen.add_argument(
        "--validation-truth",
        type=Path,
        required=True,
        help="masks every arm is scored against",
    )
    screen.add_argument("--original-validation-truth", type=Path)

    args = parser.parse_args()
    if args.command == "screen":
        args = parser.parse_args(screening.train_argv(args))
    try:
        if args.command == "compare":
            experiments.compare_runs(args)
        elif args.command != "dataset":
            training.run(args)
        elif args.action == "prepare":
            dataset.prepare(args.annotations, args.images, args.splits, args.out)
        elif args.action == "group":
            from .grouping import group as group_photos

            group_photos(args.annotations, args.images, args.out, args.report)
        elif args.action == "merge":
            dataset.merge_classes(
                args.source,
                args.out,
                merge=args.merge,
                into=args.into,
                extra_masks=args.masks,
            )
        elif args.action == "freeze":
            dataset.freeze(args.groups, args.out, args.seed)
        elif args.action == "street":
            dataset.import_street(
                args.annotations, args.images, args.out, args.taxonomy
            )
        elif args.action == "gallery":
            from .review import gallery as render_gallery

            render_gallery(json.loads(args.truth.read_bytes()), args.images, args.out)
        elif args.action == "prove":
            from .metrics import prove, sample_polygons

            path = args.annotations or args.truth or PREPARED / "val.masks.json"
            truth = json.loads(path.read_bytes())
            results = prove(sample_polygons(truth, 15) if args.annotations else truth)
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                experiments.write_json(args.out, results)
            for name, report in results.items():
                print(
                    f"{name}: {report['mask_map50_95']:.6f} ({report['instances']} instances)"
                )
        else:
            script = Path(__file__).parent / "scripts" / "pull.sh"
            subprocess.run(["sh", str(script), str(args.out.resolve())], check=True)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
