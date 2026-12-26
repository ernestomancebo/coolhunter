"""Compare ways to cut one garment out of its photo: u2netp, GrabCut (two seeds) and GrabCut seeded by u2netp.

Each variant runs in its own process, so its peak memory is its own. The parent then compares the masks and draws
the sheets that are graded by eye. See README.md for how to run it.
"""

import argparse
import csv
import itertools
import json
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

VARIANTS = ("u2netp", "grabcut_rect", "grabcut_border", "u2netp_grabcut")
LONG_SIDE = 1024
THREADS = 2
ITERATIONS = 5
RECT_INSET = 0.05  # of each side, assumed background by grabcut_rect
BORDER = 0.03  # of the short side, the strip that seeds grabcut_border
BORDER_MIN_DISTANCE = (
    12.0  # Lab (8-bit) distance below which a pixel always looks like the border
)
GREY = (128, 128, 128)
CELL = (300, 360)
PER_SHEET = 8
DEFAULT_PHOTOS = Path("ml/datasets/closet-cutout/images")


def load(path):
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise SystemExit(f"unreadable image: {path.name}")
    scale = LONG_SIDE / max(image.shape[:2])
    interpolation = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=interpolation)


def u2netp_session(model):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = THREADS
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])


def u2netp(image, session):
    """rembg's preprocessing: resize, divide by the image max, ImageNet mean/std; min-max normalised output."""
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    x = cv2.resize(rgb, (320, 320), interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
    x /= max(float(x.max()), 1e-6)
    x = (x - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    y = session.run(None, {session.get_inputs()[0].name: x})[0][0, 0]
    y = (y - y.min()) / max(float(y.max() - y.min()), 1e-6)
    y = cv2.resize(y, (image.shape[1], image.shape[0]), interpolation=cv2.INTER_LINEAR)
    return y > 0.5


def run_grabcut(image, mask, rect=None):
    cv2.setRNGSeed(0)
    mode = cv2.GC_INIT_WITH_MASK if rect is None else cv2.GC_INIT_WITH_RECT
    background, foreground = np.zeros((1, 65)), np.zeros((1, 65))
    cv2.grabCut(image, mask, rect, background, foreground, ITERATIONS, mode)
    return (mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)


def grabcut_rect(image):
    height, width = image.shape[:2]
    dx, dy = round(width * RECT_INSET), round(height * RECT_INSET)
    mask = np.zeros((height, width), np.uint8)
    return run_grabcut(image, mask, (dx, dy, width - 2 * dx, height - 2 * dy))


def grabcut_border(image):
    """Seed from colour: pixels unlike the photo's border strip start as probable foreground."""
    height, width = image.shape[:2]
    strip = max(2, round(min(height, width) * BORDER))
    border = np.ones((height, width), bool)
    border[strip:-strip, strip:-strip] = False
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(np.float32)
    cv2.setRNGSeed(0)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    _, _, centres = cv2.kmeans(lab[border], 3, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    distance = np.min([np.linalg.norm(lab - c, axis=2) for c in centres], axis=0)
    threshold = max(BORDER_MIN_DISTANCE, float(np.percentile(distance[border], 90)))
    mask = np.where(distance > threshold, cv2.GC_PR_FGD, cv2.GC_PR_BGD).astype(np.uint8)
    mask[border] = cv2.GC_BGD
    if (mask == cv2.GC_PR_FGD).mean() < 0.01:  # nothing differs: seed the middle
        mask[height // 4 : 3 * height // 4, width // 4 : 3 * width // 4] = cv2.GC_PR_FGD
    return run_grabcut(image, mask)


def u2netp_grabcut(image, session):
    """Refinement: u2netp's mask seeds GrabCut; its eroded core is sure foreground, far outside is sure background."""
    seed = u2netp(image, session).astype(np.uint8)
    size = max(3, round(min(image.shape[:2]) * 0.03)) | 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    mask = np.full(seed.shape, cv2.GC_BGD, np.uint8)
    mask[cv2.dilate(seed, kernel) > 0] = cv2.GC_PR_BGD
    mask[seed > 0] = cv2.GC_PR_FGD
    mask[cv2.erode(seed, kernel) > 0] = cv2.GC_FGD
    if not seed.any() or seed.all():
        return seed > 0
    return run_grabcut(image, mask)


def peak_mb():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024 if sys.platform == "darwin" else 1024)


def work(variant, photos, model, out):
    """Child process: cut every photo with one variant; save masks, times and peak memory."""
    cv2.setNumThreads(THREADS)
    masks = out / "masks" / variant
    masks.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    if variant == "u2netp":
        session = u2netp_session(model)
        cut = lambda image: u2netp(image, session)
    elif variant == "u2netp_grabcut":
        session = u2netp_session(model)
        cut = lambda image: u2netp_grabcut(image, session)
    else:
        cut = {"grabcut_rect": grabcut_rect, "grabcut_border": grabcut_border}[variant]
    setup = time.perf_counter() - started
    seconds = {}
    for path in photos:
        image = load(path)
        started = time.perf_counter()
        mask = cut(image)
        seconds[path.stem] = time.perf_counter() - started
        cv2.imwrite(str(masks / f"{path.stem}.png"), mask.astype(np.uint8) * 255)
    report = {"setup_s": setup, "peak_mb": peak_mb(), "seconds": seconds}
    (out / f"{variant}.json").write_text(json.dumps(report))


def read_mask(out, variant, stem):
    path = out / "masks" / variant / f"{stem}.png"
    return cv2.imread(str(path), cv2.IMREAD_GRAYSCALE) > 0


def fit(image):
    """Letterbox an image into one sheet cell."""
    width, height = CELL
    scale = min(width / image.shape[1], height / image.shape[0])
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    cell = np.full((height, width, 3), 255, np.uint8)
    top, left = (height - small.shape[0]) // 2, (width - small.shape[1]) // 2
    cell[top : top + small.shape[0], left : left + small.shape[1]] = small
    return cell


def label(cell, text):
    for colour, thickness in (((255, 255, 255), 4), ((0, 0, 0), 1)):
        cv2.putText(
            cell, text, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, colour, thickness
        )
    return cell


def sheets(photos, out):
    """One column per photo; rows are the original and each variant's cutout on grey."""
    folder = out / "sheets"
    folder.mkdir(parents=True, exist_ok=True)
    for number, batch in enumerate(itertools.batched(photos, PER_SHEET), 1):
        columns = []
        for path in batch:
            image = load(path)
            cells = [label(fit(image), path.stem)]
            for variant in VARIANTS:
                cutout = image.copy()
                cutout[~read_mask(out, variant, path.stem)] = GREY
                cells.append(label(fit(cutout), f"{path.stem[:2]} {variant}"))
            columns.append(
                np.vstack(
                    [
                        cv2.copyMakeBorder(c, 2, 2, 2, 2, 0, value=(0, 0, 255))
                        for c in cells
                    ]
                )
            )
        cv2.imwrite(str(folder / f"sheet-{number}.jpg"), np.hstack(columns))


def iou(a, b):
    union = (a | b).sum()
    return float((a & b).sum() / union) if union else 1.0


def summarise(photos, out):
    reports = {v: json.loads((out / f"{v}.json").read_text()) for v in VARIANTS}
    rows = []
    for path in photos:
        masks = {v: read_mask(out, v, path.stem) for v in VARIANTS}
        row = {"photo": path.stem}
        for v in VARIANTS:
            coverage = float(masks[v].mean())
            row[f"{v}_s"] = round(reports[v]["seconds"][path.stem], 3)
            row[f"{v}_coverage"] = round(coverage, 3)
            row[f"{v}_in_range"] = int(0.05 <= coverage <= 0.95)
        for a, b in itertools.combinations(VARIANTS, 2):
            row[f"iou_{a}__{b}"] = round(iou(masks[a], masks[b]), 3)
        rows.append(row)
    with (out / "per_photo.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    print(f"{platform.machine()} {platform.system()}, {len(rows)} photos")
    for v in VARIANTS:
        seconds = [r[f"{v}_s"] for r in rows]
        print(
            f"{v}: median {np.median(seconds):.3f}s p95 {np.percentile(seconds, 95):.3f}s "
            f"max {max(seconds):.3f}s setup {reports[v]['setup_s']:.3f}s "
            f"peak {reports[v]['peak_mb']:.0f}MB "
            f"coverage in 5-95% {sum(r[f'{v}_in_range'] for r in rows)}/{len(rows)}"
        )
    for key in rows[0]:
        if key.startswith("iou_"):
            values = [r[key] for r in rows]
            print(
                f"{key}: median {np.median(values):.3f} min {min(values):.3f} "
                f"below 0.8: {sum(x < 0.8 for x in values)}"
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--photos",
        type=Path,
        default=DEFAULT_PHOTOS,
        help="folder of jpgs (default: %(default)s)",
    )
    parser.add_argument("--model", type=Path, required=True, help="u2netp.onnx")
    parser.add_argument("--out", type=Path, required=True, help="folder for outputs")
    parser.add_argument("--variant", choices=VARIANTS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    photos = sorted(args.photos.glob("*.jpg"))
    if not photos:
        raise SystemExit(f"no jpgs in {args.photos}")
    args.out.mkdir(parents=True, exist_ok=True)
    if args.variant:
        work(args.variant, photos, args.model, args.out)
        return
    for variant in VARIANTS:
        print(f"running {variant}", flush=True)
        command = [sys.executable, "-I", __file__, "--variant", variant]
        for name in ("photos", "model", "out"):
            command += [f"--{name}", str(getattr(args, name))]
        subprocess.run(command, check=True)
    sheets(photos, args.out)
    summarise(photos, args.out)


if __name__ == "__main__":
    main()
