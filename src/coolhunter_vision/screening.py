"""Short A/B/C runs that each change one thing from the same baseline."""

SHARED = ["--fraction", "0.25", "--epochs", "20", "--batch", "8"]
ARMS = {
    "A": ["--model", "yolo11s-seg.pt", "--imgsz", "640"],
    "B": ["--model", "yolo11m-seg.pt", "--imgsz", "640"],
    "C": ["--model", "yolo11s-seg.pt", "--imgsz", "960"],
}
PASS_POINTS = 2.0


def train_argv(args):
    """Expand a screen request into the equivalent train command."""
    argv = [
        "train",
        *ARMS[args.arm],
        *SHARED,
        "--device",
        args.device,
        "--data",
        str(args.data),
        "--project",
        str(args.project / args.arm),
        "--validation-truth",
        str(args.validation_truth),
    ]
    if args.original_validation_truth:
        argv += ["--original-validation-truth", str(args.original_validation_truth)]
    return argv


def summarize(reports):
    """Compare each arm's project-scorer report with A."""
    if "A" not in reports:
        raise ValueError("screening needs the A baseline")
    base = reports["A"]
    rows = []
    for arm, report in sorted(reports.items()):
        delta = (report["mask_map50_95"] - base["mask_map50_95"]) * 100
        rows.append(
            {
                "arm": arm,
                "mask_map50_95": report["mask_map50_95"],
                "mask_map75": report["mask_map75"],
                "delta_points": delta,
                "delta75_points": (report["mask_map75"] - base["mask_map75"]) * 100,
                "passes": None if arm == "A" else delta >= PASS_POINTS,
            }
        )
    return rows
