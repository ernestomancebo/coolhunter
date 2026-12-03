"""Street scoring: level 1 (fine type) and level 2 (hand judgment) numbers by hand, errors and the report."""

import contextlib
import io
import json
import math
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from embedder_fakes import MeanColourEmbedder, catalog_index, swatch_rows
from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import run
import street_score
import street_set

ROWS = [
    {"id": 1, "our_class": "top", "article_type": "Tshirts"},
    {"id": 2, "our_class": "top", "article_type": "Tshirts"},
    {"id": 3, "our_class": "top", "article_type": "Shirts"},
    {"id": 4, "our_class": "top", "article_type": "Sweaters"},
    {"id": 10, "our_class": "pants", "article_type": "Jeans"},
    {"id": 11, "our_class": "pants", "article_type": "Trousers"},
    {"id": 20, "our_class": "bag", "article_type": "Tshirts"},  # another class with a matching type: never relevant
]


def query(garment_id, our_class, split, fine):
    return {"garment_id": garment_id, "snap": 1, "split": split, "our_class": our_class, "label_english": "x",
            "fine_types": fine, "crop": f"crops/{garment_id}.jpg", "score": 0.9}


QUERIES = [
    query("1-top", "top", "test", ["Tshirts"]),
    query("2-pants", "pants", "test", ["Jeans"]),
    query("3-pants", "pants", "test", None),
    query("4-top", "top", "dev", ["Shirts"]),
]
# embedder A misses the first t-shirt at rank 1; embedder B is perfect
RANKINGS = {
    "A": {"1-top": [3, 1, 2, 4], "2-pants": [10, 11], "3-pants": [11, 10], "4-top": [4, 3]},
    "B": {"1-top": [1, 2, 3, 4], "2-pants": [10, 11], "3-pants": [10, 11], "4-top": [3, 4]},
}


class FineTypeTest(unittest.TestCase):
    def setUp(self):
        self.result = street_score.score_fine_type(QUERIES, RANKINGS, ROWS)

    def test_numbers_by_hand(self):
        a = self.result["test"]["embedders"]["A"]
        # 1-top: relevant {1, 2}, ranking [3, 1, 2, 4]; 2-pants: relevant {10}, ranking [10, 11]
        ap5 = (1 / 2 + 2 / 3) / 2
        dcg = 1 / math.log2(3) + 1 / math.log2(4)
        ndcg5 = dcg / (1 + 1 / math.log2(3))
        metrics = a["all"]["metrics"]
        self.assertEqual(a["all"]["queries"], 2)
        self.assertEqual(metrics[1]["queries"], 2)
        self.assertAlmostEqual(metrics[1]["recall"], 0.5)
        self.assertAlmostEqual(metrics[1]["hit"], 0.5)
        self.assertAlmostEqual(metrics[5]["recall"], 1.0)
        self.assertAlmostEqual(metrics[5]["map"], (ap5 + 1) / 2)
        self.assertAlmostEqual(metrics[5]["ndcg"], (ndcg5 + 1) / 2)

    def test_per_class(self):
        a = self.result["test"]["embedders"]["A"]["by_class"]
        self.assertEqual(set(a), {"top", "pants"})
        self.assertAlmostEqual(a["top"]["metrics"][1]["recall"], 0.0)
        self.assertAlmostEqual(a["pants"]["metrics"][1]["recall"], 1.0)
        self.assertEqual(a["pants"]["queries"], 1)

    def test_generic_labels_are_excluded_and_counted(self):
        self.assertEqual(self.result["test"]["excluded_generic"], 1)
        self.assertEqual(self.result["test"]["embedders"]["B"]["all"]["queries"], 2)

    def test_dev_and_test_are_not_mixed(self):
        self.assertEqual(self.result["dev"]["embedders"]["A"]["all"]["queries"], 1)
        # dev query 4-top: relevant {3}, A ranks [4, 3]
        self.assertAlmostEqual(self.result["dev"]["embedders"]["A"]["all"]["metrics"][1]["recall"], 0.0)
        self.assertAlmostEqual(self.result["dev"]["embedders"]["B"]["all"]["metrics"][1]["recall"], 1.0)
        self.assertEqual(self.result["test"]["embedders"]["A"]["all"]["queries"], 2)

    def test_other_class_rows_with_the_same_type_are_not_relevant(self):
        # row 20 is a bag with article type Tshirts; ranking it must not count as a hit for the t-shirt query
        result = street_score.score_fine_type([QUERIES[0]], {"A": {"1-top": [20, 3, 4]}}, ROWS)
        self.assertAlmostEqual(result["test"]["embedders"]["A"]["all"]["metrics"][5]["hit"], 0.0)


# cid -> catalog row; hits say which garment each candidate was pooled for
KEY = {
    "c0001": {"row_id": 1, "hits": {"1-top": {"A": 2}}},
    "c0002": {"row_id": 3, "hits": {"1-top": {"A": 1}}},
    "c0003": {"row_id": 4, "hits": {"1-top": {"B": 4}}},
    "c0004": {"row_id": 10, "hits": {"2-pants": {"A": 1}}},
    "c0005": {"row_id": 3, "hits": {"4-top": {"A": 1}}},
}


class JudgedTest(unittest.TestCase):
    def setUp(self):
        self.judgments = {"1-top": {"c0001": 1, "c0002": 0, "c0003": 1}, "2-pants": {"c0004": 0}}
        self.key = {c: e for c, e in KEY.items() if c != "c0005"}
        self.rankings = {"A": {"1-top": [3, 1, 99, 4], "2-pants": [10, 11]},
                         "B": {"1-top": [1, 4, 3], "2-pants": [11, 10]}}

    def score(self, **changes):
        return street_score.score_judged(changes.get("judgments", self.judgments), changes.get("key", self.key),
                                         self.rankings, QUERIES)

    def test_numbers_by_hand(self):
        result = self.score()["test"]
        # 1-top: relevant {c0001, c0003} = rows {1, 4}; A ranks [3, 1, 99 (unjudged), 4] -> [c0002, c0001, row:99, c0003]
        a = result["embedders"]["A"]["all"]["metrics"]
        self.assertEqual(a[1]["queries"], 1)
        self.assertAlmostEqual(a[1]["recall"], 0.0)
        self.assertAlmostEqual(a[5]["recall"], 1.0)
        self.assertAlmostEqual(a[5]["map"], (1 / 2 + 2 / 4) / 2)
        b = result["embedders"]["B"]["all"]["metrics"]
        self.assertAlmostEqual(b[1]["recall"], 0.5)  # B's top is row 1 = c0001, acceptable; 1 of 2 relevant
        self.assertAlmostEqual(b[1]["hit"], 1.0)

    def test_garment_without_relevant_candidate_is_listed_not_averaged(self):
        result = self.score()["test"]
        self.assertEqual(result["no_relevant"], ["2-pants"])
        self.assertEqual(result["garments"], 2)
        self.assertEqual(result["embedders"]["A"]["all"]["queries"], 2)
        self.assertEqual(result["embedders"]["A"]["all"]["metrics"][1]["queries"], 1)

    def test_unfinished_garments_are_an_error_naming_them(self):
        del self.judgments["1-top"]["c0003"]
        with self.assertRaisesRegex(ValueError, "1-top"):
            self.score()
        with self.assertRaisesRegex(ValueError, "2-pants"):
            self.score(judgments={"1-top": self.judgments["1-top"]})

    def test_a_cleared_judgment_counts_as_unfinished(self):
        with self.assertRaises(ValueError):
            self.score(judgments={**self.judgments, "2-pants": {}})

    def test_dev_and_test_garments_are_scored_apart(self):
        key = {**self.key, "c0005": KEY["c0005"]}
        judgments = {**self.judgments, "4-top": {"c0005": 1}}
        self.rankings["A"]["4-top"] = [3]
        self.rankings["B"]["4-top"] = [4]
        result = street_score.score_judged(judgments, key, self.rankings, QUERIES)
        self.assertEqual(result["dev"]["garments"], 1)
        self.assertEqual(result["test"]["garments"], 2)
        self.assertAlmostEqual(result["dev"]["embedders"]["A"]["all"]["metrics"][1]["recall"], 1.0)
        self.assertAlmostEqual(result["dev"]["embedders"]["B"]["all"]["metrics"][1]["recall"], 0.0)

    def test_pooled_garment_missing_from_queries_is_an_error(self):
        key = {**self.key, "c0009": {"row_id": 2, "hits": {"9-top": {"A": 1}}}}
        with self.assertRaisesRegex(ValueError, "9-top"):
            self.score(key=key, judgments={**self.judgments, "9-top": {"c0009": 1}})


class PooledEmbedderTest(unittest.TestCase):
    """An embedder is scored only on the garments it was pooled for; a pool built with every model is unchanged."""

    def setUp(self):
        self.judgments = {"1-top": {"c0001": 1, "c0002": 0, "c0003": 1}, "2-pants": {"c0004": 1}}
        self.key = {c: e for c, e in KEY.items() if c != "c0005"}
        self.rankings = {"A": {"1-top": [3, 1, 99, 4], "2-pants": [10, 11]},
                         "B": {"1-top": [1, 4, 3], "2-pants": [11, 10]}}

    def score(self, pooled=None):
        key = dict(self.key)
        if pooled is not None:
            key["_meta"] = {"seeds": [0], "pooled": pooled}
        return street_score.score_judged(self.judgments, key, self.rankings, QUERIES)["test"]

    def test_a_pool_built_with_all_models_scores_exactly_as_before(self):
        before = self.score()
        self.assertEqual(self.score({"1-top": ["A", "B"], "2-pants": ["A", "B"]}), before)
        self.assertEqual(before["embedders"]["B"]["all"]["queries"], 2)
        self.assertAlmostEqual(before["embedders"]["B"]["all"]["metrics"][1]["recall"], (0.5 + 0.0) / 2)  # numbers by hand

    def test_an_embedder_is_scored_only_on_its_pooled_garments(self):
        result = self.score({"1-top": ["A", "B"], "2-pants": ["A"]})
        b = result["embedders"]["B"]["all"]
        self.assertEqual((b["queries"], b["metrics"][1]["queries"]), (1, 1))
        self.assertAlmostEqual(b["metrics"][1]["recall"], 0.5)  # only 1-top; its unpooled 2-pants top 11 is not counted
        self.assertEqual(set(result["embedders"]["B"]["by_class"]), {"top"})
        self.assertEqual(result["embedders"]["A"]["all"]["queries"], 2)
        self.assertEqual(result["scored_on"], {"A": 2, "B": 1})
        self.assertEqual(result["garments"], 2)

    def test_garments_missing_from_the_record_count_for_every_embedder(self):
        result = self.score({"2-pants": ["A"]})  # 1-top has no record (a pool built before the record existed)
        self.assertEqual(result["embedders"]["B"]["all"]["queries"], 1)
        self.assertEqual(result["embedders"]["A"]["all"]["queries"], 2)

    def test_the_meta_entry_is_not_a_candidate(self):
        key = {**self.key, "_meta": {"seeds": [0], "pooled": {}}}
        self.assertEqual(street_score.pooled_garments(key), street_score.pooled_garments(self.key))

    def test_report_shows_the_garments_each_embedder_was_scored_on(self):
        level1 = street_score.score_fine_type(QUERIES, RANKINGS, ROWS)
        level2 = street_score.score_judged(self.judgments, {**self.key, "_meta": {"seeds": [0], "pooled": {
            "1-top": ["A", "B"], "2-pants": ["A"]}}}, self.rankings, QUERIES)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "street.md"
            street_score.write_report(level1, level2, {}, path)
            text = path.read_text()
        self.assertIn("| B | all | 1 / 1 |", text.split("### Level 2: hand-judged (test)")[1])
        self.assertIn("| A | all | 2 / 2 |", text.split("### Level 2: hand-judged (test)")[1])
        self.assertIn("scored on: A 2, B 1", text)


class RankQueriesTest(unittest.TestCase):
    def test_class_filtered_ranking_of_row_ids(self):
        with TemporaryDirectory() as tmp:
            rows = swatch_rows(Path(tmp), [(5, (200, 0, 0), "Tshirts", "top", "red"), (6, (180, 20, 0), "Jeans", "pants", "red"),
                                           (7, (0, 0, 200), "Tshirts", "top", "blue")])
            embedder = MeanColourEmbedder()
            index = catalog_index(embedder, rows)
            ranked = street_score.rank_queries(
                [query("1-top", "top", "test", None), query("2-pants", "pants", "test", None)], {"m": embedder}, {"m": index}, rows,
                lambda q: Image.new("RGB", (10, 10), (190, 10, 0)), top=3)
        self.assertEqual(ranked["m"]["1-top"], [5, 7])  # the pants row is never returned for a top
        self.assertEqual(ranked["m"]["2-pants"], [6])


class ReportTest(unittest.TestCase):
    def test_report_has_both_levels_counts_and_the_segmenter_table(self):
        level1 = street_score.score_fine_type(QUERIES, RANKINGS, ROWS)
        judgments = {"1-top": {"c0001": 1, "c0002": 0, "c0003": 1}, "2-pants": {"c0004": 0}}
        key = {c: e for c, e in KEY.items() if c != "c0005"}
        rankings = {"A": {"1-top": [3, 1], "2-pants": [10]}, "B": {"1-top": [1], "2-pants": [10]}}
        level2 = street_score.score_judged(judgments, key, rankings, QUERIES)
        check = {"dev": {"top": {"labelled": 1, "found": 0, "recall": 0.0, "unlisted_detections": 0}},
                 "test": {"top": {"labelled": 3, "found": 2, "recall": 2 / 3, "unlisted_detections": 1}}}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "results" / "street.md"
            street_score.write_report(level1, level2, check, path)
            text = path.read_text()
            saved = json.loads(path.with_suffix(".json").read_text())
        for heading in ("## dev", "## test", "### Level 1", "### Level 2", "## Segmenter street check"):
            self.assertIn(heading, text)
        self.assertIn("| A | all | 2 / 2 |", text)  # level 1, test: used / total
        self.assertIn("2-pants", text)  # the garment with no relevant candidate is named
        self.assertIn("| top | 3 | 2 | 0.667 | 1 |", text)
        self.assertEqual(saved["level2"]["test"]["no_relevant"], ["2-pants"])
        self.assertIn("1", saved["level1"]["test"]["embedders"]["A"]["all"]["metrics"])

    def test_level_two_not_scored_yet(self):
        level1 = street_score.score_fine_type(QUERIES, RANKINGS, ROWS)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "street.md"
            street_score.write_report(level1, None, {}, path)
            self.assertIn("Not scored", path.read_text())


class StreetCommandsTest(unittest.TestCase):
    def test_parsers(self):
        parser = run.build_parser()
        build = parser.parse_args(["street-build"])
        self.assertEqual((build.crop_style, build.sample, build.seed, build.out), ("masked", 40, 0, Path(run.DEFAULT_STREET_DIR)))
        self.assertEqual(parser.parse_args(["street-build", "--crop-style", "rect", "--sample", "10"]).crop_style, "rect")
        score = parser.parse_args(["street-score", "--level1-only"])
        self.assertTrue(score.level1_only)
        self.assertEqual(score.dir, Path(run.DEFAULT_STREET_DIR))

    def test_existing_subcommands_are_still_there(self):
        for name in ("a", "sheets", "match", "score"):
            self.assertIn(name, run.build_parser()._subparsers._group_actions[0].choices)

    def test_street_build_rejects_a_missing_segmenter(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            run.main(["street-build", "--segmenter", "/no/such/weights.pt"])

    def test_extend_flag_and_models_parse(self):
        args = run.build_parser().parse_args(["street-build", "--extend", "--seed", "1", "--models", "dinov2"])
        self.assertTrue(args.extend)
        self.assertEqual((args.seed, args.models), (1, ["dinov2"]))
        self.assertFalse(run.build_parser().parse_args(["street-build"]).extend)

    def test_plain_street_build_refuses_to_overwrite_judgments(self):
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "judgments.json").write_text("{}")
            args = run.build_parser().parse_args(["street-build", "--out", tmp])
            with self.assertRaisesRegex(SystemExit, "--extend.*move"):
                run.run_street_build(args)
            self.assertEqual((Path(tmp) / "judgments.json").read_text(), "{}")

    def extend_args(self, street, root, *more):
        return run.build_parser().parse_args(["street-build", "--extend", "--out", str(street), "--cache-dir", str(root / "cache"),
                                              "--sample", "1", *more])

    def extend_fixture(self, root):
        (root / "catalog").mkdir()
        rows = swatch_rows(root / "catalog", [(1, (200, 0, 0), "Tshirts", "top", "red"), (2, (0, 0, 200), "Shirts", "top", "blue")])
        street = root / "street"
        (street / "crops").mkdir(parents=True)
        queries = [query("1-top", "top", "test", None), query("2-top", "top", "test", None)]
        for q in queries:
            Image.new("RGB", (20, 20), (190, 10, 0)).save(street / q["crop"])
        (street / "queries.json").write_text(json.dumps(queries))
        embedder = MeanColourEmbedder()
        street_set.build_pool(queries[:1], {"meancolour": embedder}, {"meancolour": catalog_index(embedder, rows)}, rows,
                              lambda q: Image.new("RGB", (20, 20), (190, 10, 0)), street)
        (street / "judgments.json").write_text('{"1-top": {"c0001": 1}}')
        return rows, street

    def test_street_build_extend_adds_garments_and_keeps_the_judgments(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows, street = self.extend_fixture(root)
            args = self.extend_args(street, root, "--seed", "1")
            with mock.patch.object(run, "prepare", return_value=(rows, {}, {"meancolour": MeanColourEmbedder()})), \
                    contextlib.redirect_stdout(io.StringIO()):
                run.run_street_build(args)
            pool = json.loads((street / "pool.json").read_text())
            self.assertEqual([g["garment_id"] for g in pool["garments"]], ["1-top", "2-top"])
            self.assertEqual((street / "judgments.json").read_text(), '{"1-top": {"c0001": 1}}')
            self.assertEqual(json.loads((street / "key.json").read_text())["_meta"]["seeds"], [0, 1])

    def test_street_build_extend_with_a_used_seed_fails_clearly(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows, street = self.extend_fixture(root)
            before = (street / "pool.json").read_text()
            with mock.patch.object(run, "prepare", return_value=(rows, {}, {"meancolour": MeanColourEmbedder()})), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(SystemExit, "seed 0 was already used"):
                run.run_street_build(self.extend_args(street, root))
            self.assertEqual((street / "pool.json").read_text(), before)

    def test_street_build_extend_needs_an_existing_pool(self):
        with TemporaryDirectory() as tmp, self.assertRaisesRegex(SystemExit, "pool.json"):
            run.run_street_build(self.extend_args(Path(tmp), Path(tmp), "--seed", "1"))

    def test_street_score_end_to_end_with_fakes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "catalog").mkdir()
            rows = swatch_rows(root / "catalog", [(1, (200, 0, 0), "Tshirts", "top", "red"), (2, (0, 0, 200), "Shirts", "top", "blue")])
            street = root / "street"
            (street / "crops").mkdir(parents=True)
            Image.new("RGB", (20, 20), (190, 10, 0)).save(street / "crops" / "1-top.jpg")
            queries = [query("1-top", "top", "test", ["Tshirts"])]
            (street / "queries.json").write_text(json.dumps(queries))
            (street / "segmenter-check.json").write_text(json.dumps({"dev": {}, "test": {}}))
            (street / "key.json").write_text(json.dumps({"c0001": {"row_id": 1, "hits": {"1-top": {"meancolour": 1}}}}))
            (street / "judgments.json").write_text(json.dumps({"1-top": {"c0001": 1}}))
            args = run.build_parser().parse_args(["street-score", "--dir", str(street), "--cache-dir", str(root / "cache"),
                                                   "--out", str(root / "street.md")])
            with mock.patch.object(run, "prepare", return_value=(rows, {}, {"meancolour": MeanColourEmbedder()})), \
                    contextlib.redirect_stdout(io.StringIO()):
                run.run_street_score(args)
            saved = json.loads((root / "street.json").read_text())
            self.assertEqual(saved["level2"]["test"]["embedders"]["meancolour"]["all"]["metrics"]["1"]["recall"], 1.0)
            # an unfinished judgment is a clean exit naming the garment
            (street / "judgments.json").write_text("{}")
            with mock.patch.object(run, "prepare", return_value=(rows, {}, {"meancolour": MeanColourEmbedder()})), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(SystemExit, "1-top"):
                run.run_street_score(args)


if __name__ == "__main__":
    unittest.main()
