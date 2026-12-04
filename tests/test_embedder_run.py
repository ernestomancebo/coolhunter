"""The embedder evaluation runner: report table, command line, catalog cache and slot selection."""

import argparse
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import pytest
import run
from coolhunter_core import catalog
from coolhunter_core.testing import fake_catalog_rows


class WriteReportTest(unittest.TestCase):
    def test_table_and_json(self):
        results = {
            "dinov2": {"A1 type@5": 0.5, "A2 colour@5": None},
            "openclip": {"A1 type@5": 0.123456, "A2 colour@5": 0.9},
        }
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.md"
            run.write_report(results, path)
            lines = path.read_text().strip().splitlines()
            self.assertEqual(json.loads(path.with_suffix(".json").read_text()), results)
        self.assertEqual(lines[0], "| model | A1 type@5 | A2 colour@5 |")
        self.assertEqual(lines[1], "| --- | --- | --- |")
        self.assertEqual(lines[2], "| dinov2 | 0.500 | - |")
        self.assertEqual(lines[3], "| openclip | 0.123 | 0.900 |")

    def test_retrieval_section_is_appended_after_the_existing_table(self):
        found = {"recall": 0.5, "hit": 1.0, "map": 0.25, "ndcg": None, "queries": 7}
        retrieval = {"dinov2": {d: {1: found, 5: found} for d in ("exact", "style")}}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.md"
            run.write_report({"dinov2": {"A1 type@5": 0.5}}, path)
            before = path.read_text()
            run.write_retrieval_section(retrieval, path, ks=(1, 5))
            text = path.read_text()
            saved = json.loads((Path(tmp) / "a-retrieval.json").read_text())
        self.assertTrue(text.startswith(before))
        self.assertIn("## Retrieval (perturbed catalog images)", text)
        self.assertIn("### exact", text)
        self.assertIn("### style", text)
        self.assertIn(
            "| model | queries | recall@1 | recall@5 | hit@1 | hit@5 | map@1 | map@5 | ndcg@1 | ndcg@5 |",
            text,
        )
        self.assertIn(
            "| dinov2 | 7 | 0.500 | 0.500 | 1.000 | 1.000 | 0.250 | 0.250 | - | - |",
            text,
        )
        self.assertEqual(saved["dinov2"]["exact"]["1"]["queries"], 7)

    def test_metrics_in_order_of_first_appearance(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.md"
            run.write_report({"x": {"b": 1.0}, "y": {"a": 2.0, "b": 3.0}}, path)
            header = path.read_text().splitlines()[0]
        self.assertEqual(header, "| model | b | a |")

    def test_missing_metric_is_a_dash(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "r.md"
            run.write_report({"x": {"b": 1.0}, "y": {"a": 2.0}}, path)
            self.assertIn("| x | 1.000 | - |", path.read_text())


class WriteByClassReportTest(unittest.TestCase):
    def test_one_table_per_style_with_counts_and_json(self):
        by_class = {
            "m1": {
                "masked": {"top": {5: 0.5}, "pants": {5: None}},
                "rect": {"top": {5: 0.25}, "pants": {5: 1.0}},
            },
            "m2": {
                "masked": {"top": {5: 0.75}, "pants": {5: 0.0}},
                "rect": {"top": {5: 0.5}, "pants": {5: 0.5}},
            },
        }
        counts = {"masked": {"top": 4, "pants": 2}, "rect": {"top": 5, "pants": 3}}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "a-by-class.md"
            run.write_by_class_report(by_class, counts, path)
            text = path.read_text()
            self.assertIn("## masked", text)
            self.assertIn("## rect", text)
            self.assertIn("| class | queries | m1 | m2 |", text)
            self.assertIn("| pants | 2 | - | 0.000 |", text)
            self.assertIn("| top | 5 | 0.250 | 0.500 |", text)
            data = json.loads(path.with_suffix(".json").read_text())
            self.assertEqual(data["counts"], counts)
            self.assertEqual(data["type@5"]["m1"]["masked"]["top"], 0.5)


class ParserTest(unittest.TestCase):
    def parse(self, argv):
        with contextlib.redirect_stderr(io.StringIO()):
            return run.build_parser().parse_args(argv)

    def test_unknown_subcommand_is_rejected(self):
        with self.assertRaises(SystemExit):
            self.parse(["frobnicate"])

    def test_a_defaults(self):
        args = self.parse(["a"])
        self.assertEqual(args.models, ["fashionclip", "dinov2", "openclip"])
        self.assertEqual(
            (args.per_class, args.perturb_n, args.device), (20, 500, "mps")
        )
        self.assertFalse(args.refresh_catalog)

    def test_sheets_default_segmenter_is_shown_in_help(self):
        sub = run.build_parser()._subparsers._group_actions[0].choices["sheets"]
        self.assertIn("runs/vast-full-shoes-2/best.pt", sub.format_help())

    def test_sheets_rejects_missing_segmenter_file(self):
        with TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            self.parse(["sheets", "--segmenter", str(Path(tmp) / "nope.pt")])

    def test_sheets_accepts_existing_segmenter(self):
        with TemporaryDirectory() as tmp:
            weights = Path(tmp) / "w.pt"
            weights.write_bytes(b"x")
            args = self.parse(["sheets", "--segmenter", str(weights)])
        self.assertEqual(args.segmenter, weights)
        self.assertEqual(args.style, "masked")


class MatchCommandTest(unittest.TestCase):
    def test_prints_the_matcher_result_as_json(self):
        result = {"photo": "p.jpg", "garments": [{"class": "top", "items": []}]}
        with TemporaryDirectory() as tmp:
            photo, weights = Path(tmp) / "p.jpg", Path(tmp) / "w.pt"
            photo.write_bytes(b"x")
            weights.write_bytes(b"x")
            matcher = mock.Mock()
            matcher.match.return_value = result
            out = io.StringIO()
            with (
                mock.patch(
                    "coolhunter_core.matcher.Matcher.from_paths", return_value=matcher
                ) as from_paths,
                contextlib.redirect_stdout(out),
            ):
                run.main(
                    [
                        "match",
                        "--photo",
                        str(photo),
                        "--k",
                        "3",
                        "--segmenter",
                        str(weights),
                    ]
                )
        self.assertEqual(json.loads(out.getvalue()), result)
        matcher.match.assert_called_once_with(photo, 3)
        self.assertEqual(from_paths.call_args.args[1], "rrf")

    def test_defaults_and_required_photo(self):
        parser = run.build_parser()
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["match"])
        with TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"
            photo.write_bytes(b"x")
            args = parser.parse_args(["match", "--photo", str(photo)])
        self.assertEqual(
            (args.k, args.model, args.style, args.device), (5, "rrf", "masked", "mps")
        )

    def test_model_choices_and_the_models_alias(self):
        parser = run.build_parser()
        with TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"
            photo.write_bytes(b"x")
            for name in ("rrf", "dinov2", "fashionclip", "openclip"):
                self.assertEqual(
                    parser.parse_args(
                        ["match", "--photo", str(photo), "--model", name]
                    ).model,
                    name,
                )
            self.assertEqual(
                parser.parse_args(
                    ["match", "--photo", str(photo), "--models", "dinov2"]
                ).model,
                "dinov2",
            )
            with (
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                parser.parse_args(["match", "--photo", str(photo), "--model", "nope"])

    def test_missing_default_segmenter_fails_before_any_loading(self):
        with TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"
            photo.write_bytes(b"x")
            with (
                mock.patch.object(
                    run, "DEFAULT_SEGMENTER", str(Path(tmp) / "absent.pt")
                ),
                mock.patch("coolhunter_core.matcher.Matcher.from_paths") as from_paths,
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                run.main(["match", "--photo", str(photo)])
        from_paths.assert_not_called()


class DefaultSegmenterTest(unittest.TestCase):
    def test_missing_default_segmenter_fails_before_any_loading(self):
        with (
            TemporaryDirectory() as tmp,
            mock.patch.object(run, "DEFAULT_SEGMENTER", str(Path(tmp) / "absent.pt")),
            mock.patch.object(run, "prepare") as prepare,
            mock.patch.object(run, "run_sheets") as run_sheets,
            contextlib.redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit),
        ):
            run.main(["sheets"])
        self.assertIn("absent.pt", err.getvalue())
        prepare.assert_not_called()
        run_sheets.assert_not_called()


class StreetPhotosSubsetTest(unittest.TestCase):
    def make(self, tmp, tags):
        photos = Path(tmp) / "photos"
        for snap in tags:
            (photos / str(snap)).mkdir(parents=True)
            (photos / str(snap) / "main.jpg").write_bytes(b"x")
        (Path(tmp) / "people.jsonl").write_text(
            "".join(
                json.dumps({"id": snap, "subset": subset}) + "\n"
                for snap, subset in tags.items()
            )
        )
        return photos

    def args(self, photos, subset, people=None):
        return argparse.Namespace(
            photos_dir=photos,
            limit=None,
            modanet_photos=0,
            seed=0,
            subset=subset,
            people=people,
        )

    def names(self, photos):
        return [path.parent.name for path in photos]

    def test_single_keeps_only_single_person_snaps_by_default_people_file(self):
        with TemporaryDirectory() as tmp:
            photos = self.make(tmp, {1: "single", 2: "multi", 3: "single", 4: "none"})
            found = run.street_photos(self.args(photos, "single"))
        self.assertEqual(self.names(found), ["1", "3"])

    def test_multi_and_all(self):
        with TemporaryDirectory() as tmp:
            photos = self.make(tmp, {1: "single", 2: "multi"})
            self.assertEqual(
                self.names(run.street_photos(self.args(photos, "multi"))), ["2"]
            )
            self.assertEqual(
                self.names(run.street_photos(self.args(photos, "all"))), ["1", "2"]
            )

    def test_a_snap_missing_from_the_people_file_is_an_error_not_a_silent_skip(self):
        with TemporaryDirectory() as tmp:
            photos = self.make(tmp, {1: "single"})
            (photos / "9").mkdir()
            (photos / "9" / "main.jpg").write_bytes(b"x")
            with self.assertRaises(SystemExit) as raised:
                run.street_photos(self.args(photos, "single"))
        self.assertIn("people.jsonl", str(raised.exception))

    def test_missing_people_file_is_an_error_unless_all(self):
        with TemporaryDirectory() as tmp:
            photos = Path(tmp) / "photos"
            (photos / "1").mkdir(parents=True)
            (photos / "1" / "main.jpg").write_bytes(b"x")
            with self.assertRaises(SystemExit):
                run.street_photos(self.args(photos, "single"))
            self.assertEqual(len(run.street_photos(self.args(photos, "all"))), 1)


class RunSheetsTest(unittest.TestCase):
    def args(self, tmp, **extra):
        values = {
            "photos_dir": Path(tmp) / "photos",
            "limit": None,
            "modanet_photos": 0,
            "seed": 0,
            "segmenter": Path(tmp) / "w.pt",
            "cache_dir": Path(tmp),
            "style": "masked",
            "out": Path(tmp) / "out",
            "subset": "all",
            "people": None,
        }
        return argparse.Namespace(**{**values, **extra})

    def test_no_photos_fails_before_loading_anything(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "photos").mkdir()
            with (
                mock.patch.object(run, "prepare") as prepare,
                self.assertRaises(SystemExit) as raised,
            ):
                run.run_sheets(self.args(tmp))
        self.assertIn("no photos", str(raised.exception))
        prepare.assert_not_called()

    def test_photos_without_detections_are_skipped_and_counted(self):
        import numpy as np
        from PIL import Image

        class Embedder:
            name = "m"

            def embed(self, images):
                return np.ones((len(images), 2), dtype=np.float32)

        with TemporaryDirectory() as tmp:
            for name in ("a", "b"):
                (Path(tmp) / "photos" / name).mkdir(parents=True)
                Image.new("RGB", (8, 8)).save(Path(tmp) / "photos" / name / "main.jpg")
            rows = [{"our_class": "top", "path": Path(tmp) / "item.jpg"}]

            def fake_segmenter_queries(_model, photos):
                if photos[0].parent.name == "a":
                    return [
                        {
                            "photo": str(photos[0]),
                            "our_class": "top",
                            "score": 0.9,
                            "mask": "m",
                        }
                    ]
                return []

            out = io.StringIO()
            with (
                mock.patch.object(
                    run, "prepare", return_value=(rows, {}, {"m": Embedder()})
                ),
                mock.patch("coolhunter_core.index.build_index", return_value=object()),
                mock.patch(
                    "coolhunter_core.index.search",
                    return_value=(np.array([[0]]), np.array([[1.0]])),
                ),
                mock.patch(
                    "coolhunter_core.segmentation.segmenter_queries",
                    fake_segmenter_queries,
                ),
                mock.patch.object(run, "crop", return_value=Image.new("RGB", (4, 4))),
                mock.patch("ultralytics.YOLO"),
                mock.patch("judging.build_sheets") as build_sheets,
                contextlib.redirect_stdout(out),
            ):
                run.run_sheets(self.args(tmp))
        built_photos = build_sheets.call_args.args[0]
        self.assertEqual([photo.parent.name for photo in built_photos], ["a"])
        self.assertIn("1 photos without detections skipped", out.getvalue())


class CropQueriesTest(unittest.TestCase):
    def test_skipped_crops_are_counted_per_style_and_dropped(self):
        queries = [
            {"photo": "p", "our_class": name, "mask": mask}
            for name, mask in (
                ("top", "ok"),
                ("pants", "tiny"),
                ("footwear", "rect-tiny"),
            )
        ]

        def fake_crop(image, mask, style):
            if mask == "tiny" or (mask == "rect-tiny" and style == "rect"):
                return None
            return f"{mask}/{style}"

        with mock.patch.object(run, "crop", fake_crop):
            crops, classes, skipped = run.crop_queries(
                queries, lambda photo: "image", ("masked", "rect")
            )
        self.assertEqual(skipped, {"masked": 1, "rect": 2})
        self.assertEqual(crops["masked"], ["ok/masked", "rect-tiny/masked"])
        self.assertEqual(classes["masked"], ["top", "footwear"])
        self.assertEqual(crops["rect"], ["ok/rect"])
        self.assertEqual(classes["rect"], ["top"])

    def test_each_photo_is_loaded_once(self):
        queries = [{"photo": "p", "our_class": "top", "mask": "m"}] * 3
        loaded = []
        with mock.patch.object(run, "crop", lambda image, mask, style: image):
            run.crop_queries(
                queries, lambda photo: loaded.append(photo) or "img", ("masked", "rect")
            )
        self.assertEqual(loaded, ["p"])


STATS = {
    "rows": 3,
    "missing_image": 0,
    "unreadable_image": 0,
    "unmapped_types": 0,
}


@pytest.fixture
def catalog_rows(fake):
    return fake_catalog_rows(fake, 3)


def test_catalog_second_call_reads_the_cache(tmp_path, catalog_rows):
    catalog_rows[0]["path"] = tmp_path / "images" / "abs.jpg"
    with mock.patch.object(
        catalog, "load_catalog", return_value=(catalog_rows, STATS)
    ) as loader:
        first = run.cached_catalog(Path("root"), tmp_path)
        second = run.cached_catalog(Path("root"), tmp_path)
    assert loader.call_count == 1
    cached = json.loads((tmp_path / "catalog.json").read_text())["rows"]
    assert all(isinstance(row["path"], str) for row in cached)
    assert first == second
    assert [row["path"] for row in second[0]] == [row["path"] for row in catalog_rows]
    assert all(isinstance(row["path"], Path) for row in second[0])
    assert second[1] == STATS


def test_catalog_refresh_reloads(tmp_path, catalog_rows):
    with mock.patch.object(
        catalog, "load_catalog", return_value=(catalog_rows, STATS)
    ) as loader:
        run.cached_catalog(Path("root"), tmp_path)
        run.cached_catalog(Path("root"), tmp_path, refresh=True)
    assert loader.call_count == 2


class BestPerSlotTest(unittest.TestCase):
    def test_keeps_highest_confidence_per_class(self):
        queries = [
            {"photo": "p", "our_class": "footwear", "mask": "a", "score": 0.4},
            {"photo": "p", "our_class": "top", "mask": "b", "score": 0.6},
            {"photo": "p", "our_class": "footwear", "mask": "c", "score": 0.9},
            {"photo": "p", "our_class": "footwear", "mask": "d", "score": 0.5},
        ]
        best = run.best_per_slot(queries)
        self.assertEqual({q["mask"] for q in best}, {"c", "b"})
        self.assertEqual(len(best), 2)

    def test_empty(self):
        self.assertEqual(run.best_per_slot([]), [])


class OutfitCommandTest(unittest.TestCase):
    def test_outfit_flag_prints_the_outfit_and_plain_match_is_untouched(self):
        result = {
            "photo": "p.jpg",
            "people": [],
            "unassigned": [],
            "notes": ["no person detected"],
        }
        with TemporaryDirectory() as tmp:
            photo, weights = Path(tmp) / "p.jpg", Path(tmp) / "w.pt"
            photo.write_bytes(b"x")
            weights.write_bytes(b"x")
            outfit = mock.Mock()
            outfit.match.return_value = result
            out = io.StringIO()
            with (
                mock.patch(
                    "coolhunter_core.matcher.OutfitMatcher.from_paths",
                    return_value=outfit,
                ) as from_paths,
                mock.patch("coolhunter_core.matcher.Matcher.from_paths") as plain,
                contextlib.redirect_stdout(out),
            ):
                run.main(
                    [
                        "match",
                        "--photo",
                        str(photo),
                        "--k",
                        "3",
                        "--segmenter",
                        str(weights),
                        "--outfit",
                    ]
                )
        self.assertEqual(json.loads(out.getvalue()), result)
        outfit.match.assert_called_once_with(photo, 3)
        plain.assert_not_called()
        self.assertEqual(from_paths.call_args.args[4], "yolo11n-seg.pt")

    def test_strategy_is_passed_to_the_outfit_matcher_and_defaults_to_whole(self):
        for extra, expected in (
            ([], "whole"),
            (["--strategy", "person_first"], "person_first"),
        ):
            with TemporaryDirectory() as tmp:
                photo, weights = Path(tmp) / "p.jpg", Path(tmp) / "w.pt"
                photo.write_bytes(b"x")
                weights.write_bytes(b"x")
                outfit = mock.Mock()
                outfit.match.return_value = {}
                with (
                    mock.patch(
                        "coolhunter_core.matcher.OutfitMatcher.from_paths",
                        return_value=outfit,
                    ) as from_paths,
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    run.main(
                        [
                            "match",
                            "--photo",
                            str(photo),
                            "--segmenter",
                            str(weights),
                            "--outfit",
                            *extra,
                        ]
                    )
            self.assertEqual(from_paths.call_args.kwargs["strategy"], expected)

    def test_strategy_needs_outfit(self):
        with TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"
            photo.write_bytes(b"x")
            with (
                self.assertRaises(SystemExit),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                run.parse_args(
                    run.build_parser(),
                    ["match", "--photo", str(photo), "--strategy", "person_first"],
                )

    def test_flag_defaults_off(self):
        with TemporaryDirectory() as tmp:
            photo = Path(tmp) / "p.jpg"
            photo.write_bytes(b"x")
            args = run.build_parser().parse_args(["match", "--photo", str(photo)])
        self.assertFalse(args.outfit)


if __name__ == "__main__":
    unittest.main()
