"""Ultralytics training and validation entry points."""

from pathlib import Path
from shutil import copy2
from time import perf_counter

from . import contrast, experiments


def run(args):
    explicit_truth = args.truth if args.command == "evaluate" else None
    if explicit_truth and args.images is None:
        raise ValueError("--truth requires --images")
    if not explicit_truth and not args.data.is_file():
        raise ValueError(
            f"missing dataset {args.data}; run dataset prepare or pass --data"
        )
    import torch
    from ultralytics import YOLO
    from ultralytics.utils.files import increment_path

    if args.device == "mps" and not torch.backends.mps.is_available():
        raise ValueError(
            "MPS is unavailable in this session. Select a working --device."
        )
    resume = args.resume if args.command == "train" else None
    benchmark = args.benchmark_epochs if args.command == "train" else None
    custom_truth = args.validation_truth if args.command == "train" else None
    if args.command == "train":
        if not 0 <= args.cls_pw <= 1:
            raise ValueError("--cls-pw must be between 0 and 1")
        if args.close_mosaic is not None:
            if not resume:
                raise ValueError("--close-mosaic requires --resume")
            if args.close_mosaic < 1:
                raise ValueError("--close-mosaic must be a positive number of epochs")
        if (args.save_dir is not None or benchmark is not None) and not resume:
            raise ValueError("--save-dir and --benchmark-epochs require --resume")
        if benchmark is not None and (benchmark < 1 or args.save_dir is None):
            raise ValueError(
                "a benchmark needs a positive epoch count and a separate --save-dir"
            )
        if args.original_validation_truth and not custom_truth:
            raise ValueError("--original-validation-truth requires --validation-truth")
        for path in (custom_truth, args.original_validation_truth):
            if path and not path.is_file():
                raise ValueError(f"missing validation masks: {path}")
    if resume and not resume.is_file():
        raise ValueError(f"missing resume checkpoint {resume}")
    model = YOLO(str(resume.resolve()) if resume else args.model)
    if model.task != "segment":
        raise ValueError("expected a YOLO instance segmentation model")
    options = {
        "data": str(args.data.resolve()),
        "device": args.device,
        "imgsz": args.imgsz,
        "batch": args.batch,
        "project": str(args.project.resolve()),
        "name": args.command,
        "workers": 0,
    }
    prepared = args.data.resolve().parent
    if args.command == "evaluate":
        truth = explicit_truth or prepared / f"{args.split}.masks.json"
        if truth.is_file() or explicit_truth:
            identify = experiments.checkpoint_identity(
                model.ckpt_path, args.device, args.imgsz
            )
            output = increment_path(args.project.resolve() / "evaluate", mkdir=True)
            experiments.evaluate(
                model,
                truth,
                args.images or prepared,
                output,
                args.device,
                args.imgsz,
                name=identify,
                gallery=True,
                clahe=contrast.DEFAULT if args.clahe else None,
                gamma=args.gamma,
            )
            print(f"Saved evaluation to {output}")
        else:
            if (prepared / "all.masks.json").is_file():
                raise ValueError(f"prepared dataset has no {args.split} mask export")
            model.val(**options, split=args.split, save_json=True)
        return

    smoke = args.command == "smoke"
    if args.command == "train" and args.sync_checkpoint:
        model.add_callback("on_model_save", snapshot_checkpoint)
    start = perf_counter()
    if resume:
        if model.ckpt.get("optimizer") is None or model.ckpt.get("epoch", -1) < 0:
            raise ValueError(
                "resume requires an incomplete checkpoint with optimizer state"
            )
        if args.save_dir:
            options["save_dir"] = str(args.save_dir.resolve())
        options = {
            key: options[key]
            for key in ("data", "device", "save_dir")
            if key in options
        }
        if args.close_mosaic is not None:
            options["close_mosaic"] = args.close_mosaic
        model.train(
            **options,
            resume=True,
            val=True,
            **benchmark_options(model, benchmark),
        )
    else:
        model.train(
            **options,
            epochs=1 if smoke else args.epochs,
            patience=0 if smoke else args.patience,
            fraction=1.0 if smoke else args.fraction,
            seed=0 if smoke else args.seed,
            cls_pw=0.0 if smoke else args.cls_pw,
            val=True,
        )
    seconds = perf_counter() - start
    output = Path(model.trainer.save_dir)
    for name in ("manifest.json", "splits.csv"):
        if (prepared / name).is_file():
            copy2(prepared / name, output / name)
    copy2(args.data, output / "input-dataset.yaml")
    experiments.write_json(
        output / "training.json",
        {
            "seconds": seconds,
            "start_epoch": model.trainer.start_epoch + 1,
            "completed_epoch": model.trainer.epoch + 1,
            "batch": model.trainer.batch_size,
            "output": str(output),
            **options,
        },
    )
    truth = custom_truth or prepared / "val.masks.json"
    if not smoke and (benchmark is None or custom_truth) and truth.is_file():
        checkpoint = model.trainer.best
        if benchmark is not None or not checkpoint.is_file():
            checkpoint = model.trainer.last
        chosen = YOLO(str(checkpoint))
        imgsz = model.trainer.args.imgsz
        identify = experiments.checkpoint_identity(checkpoint, args.device, imgsz)
        experiments.evaluate(
            chosen,
            truth,
            prepared,
            output / "validation",
            args.device,
            imgsz,
            name=identify,
            gallery=benchmark is None,
            original_truth=(
                args.original_validation_truth if args.command == "train" else None
            ),
        )


def snapshot_checkpoint(trainer):
    """Publish the resumable checkpoint once Ultralytics has finished writing it."""
    ready = Path(trainer.save_dir) / "resume.pt"
    partial = ready.with_suffix(".partial")
    copy2(trainer.last, partial)
    partial.replace(ready)
    epoch = ready.with_suffix(".epoch")
    partial_epoch = epoch.with_suffix(".epoch.partial")
    partial_epoch.write_text(f"{trainer.epoch + 1}\n")
    partial_epoch.replace(epoch)


def benchmark_options(model, epochs):
    if epochs is None:
        return {}
    from ultralytics.models.yolo.segment import SegmentationTrainer

    class BenchmarkTrainer(SegmentationTrainer):
        def final_eval(self):
            # Every fit epoch already validates. Leave the optimizer in the checkpoint
            # so the benchmark can become the first epoch of the migrated run.
            pass

    def stop_at_boundary(trainer):
        if trainer.epoch - trainer.start_epoch + 1 >= epochs:
            trainer.stop = True

    model.add_callback("on_fit_epoch_end", stop_at_boundary)
    return {"trainer": BenchmarkTrainer, "plots": False}
