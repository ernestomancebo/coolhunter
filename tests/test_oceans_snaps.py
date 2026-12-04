"""The OCEANS snap fetcher must read garment lists correctly and stay polite."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/oceans_snaps"))
import snaps

SNAP_HTML = """
<html><head><title>Jacket coordinate | 261105-1101-27 | OCEANS</title></head><body>
<img src="https://images.oceans.tokyo.jp/media/snap/12956/images/main_image_aaa.jpg?h=1200">
<img src="https://images.oceans.tokyo.jp/media/snap/12956/images/editor/bbb.jpg?h=1200">
<img src="https://images.oceans.tokyo.jp/media/snap/12956/images/main_image_aaa.jpg?d=100x100">
<img src="https://images.oceans.tokyo.jp/media/snap/12956/images/editor/bbb.jpg?d=100x100">
<img src="https://images.oceans.tokyo.jp/media/snap/99999/images/editor/other-snap.jpg?h=1200">
<a href="/snap/search?place_id=7">Fukuoka</a><a href="/snap/search?season_id=2">Autumn</a>
<a href="/snap/search?item_id=189">Hat</a><a href="/snap/search?brand_id=203">New Era</a>
<a href="/snap/search?item_id=153">Jacket</a><a href="/snap/search?brand_id=839">Buzz</a>
<a href="/snap/search?item_id=185">Shoes</a>
<a href="/snap/search?item_id=162">Pants</a><a href="/snap/search?brand_id=243">Porter</a>
<a href="/snap/search?tag_id=62">#40s</a><a href="/snap/search?tag_id=109">#slipon</a>
</body></html>
"""

LIST_HTML = """
<a href="/snap/detail/12956">x</a><a href="/snap/detail/13050">y</a><a href="/snap/detail/12956">dup</a>
<a href="https://oceans.tokyo.jp/snap/list?page=2">next</a>
"""


class ParseSnapTest(unittest.TestCase):
    def setUp(self):
        self.snap = snaps.parse_snap(SNAP_HTML, 12956)

    def test_items_pair_each_category_with_its_own_brand(self):
        pairs = [(i["category"], i["brand"]) for i in self.snap["items"]]
        self.assertEqual(
            pairs,
            [
                ("Hat", "New Era"),
                ("Jacket", "Buzz"),
                ("Shoes", None),
                ("Pants", "Porter"),
            ],
        )

    def test_an_item_without_a_brand_does_not_steal_the_next_ones(self):
        shoes, pants = self.snap["items"][2], self.snap["items"][3]
        self.assertIsNone(shoes["brand"])
        self.assertEqual(pants["brand"], "Porter")

    def test_place_season_and_tags_are_read(self):
        self.assertEqual(
            (self.snap["place"], self.snap["season"]), ("Fukuoka", "Autumn")
        )
        self.assertEqual(self.snap["tags"], ["#40s", "#slipon"])

    def test_only_full_size_images_of_this_snap_are_kept(self):
        self.assertEqual(
            self.snap["main_image"],
            "https://images.oceans.tokyo.jp/media/snap/12956/images/main_image_aaa.jpg?h=1200",
        )
        self.assertEqual(
            self.snap["editor_images"],
            [
                "https://images.oceans.tokyo.jp/media/snap/12956/images/editor/bbb.jpg?h=1200"
            ],
        )

    def test_a_page_without_a_main_image_is_rejected(self):
        with self.assertRaises(ValueError):
            snaps.parse_snap("<html></html>", 1)


class ParseListTest(unittest.TestCase):
    def test_ids_are_unique_and_in_order_and_next_page_found(self):
        ids, next_page = snaps.parse_list(LIST_HTML)
        self.assertEqual(ids, [12956, 13050])
        self.assertEqual(next_page, "https://oceans.tokyo.jp/snap/list?page=2")

    def test_last_page_has_no_next(self):
        self.assertIsNone(snaps.parse_list('<a href="/snap/detail/1">x</a>')[1])


class FetchLoopTest(unittest.TestCase):
    def run_loop(self, statuses, **limits):
        calls, pauses = [], []

        def get(url):
            calls.append(url)
            status = statuses.get(url, 200)
            if "list" in url:
                return status, LIST_HTML.encode()
            return status, SNAP_HTML.replace("12956", url.rsplit("/", 1)[1]).encode()

        result = snaps.collect(
            get,
            pauses.append,
            start="https://oceans.tokyo.jp/snap/list",
            limit=limits.get("limit", 2),
            done=limits.get("done", set()),
        )
        return result, calls, pauses

    def test_stops_at_the_limit_and_pauses_between_requests(self):
        result, calls, pauses = self.run_loop({})
        self.assertEqual([s["id"] for s in result], [12956, 13050])
        self.assertTrue(all(pause >= 2 for pause in pauses))
        self.assertEqual(len(pauses), len(calls) - 1)

    def test_skips_snaps_already_downloaded(self):
        result, calls, _ = self.run_loop({}, done={12956})
        self.assertEqual([s["id"] for s in result], [13050])
        self.assertNotIn("https://oceans.tokyo.jp/snap/detail/12956", calls)

    def test_stops_on_the_first_server_error(self):
        statuses = {"https://oceans.tokyo.jp/snap/detail/12956": 500}
        result, calls, _ = self.run_loop(statuses)
        self.assertEqual(result, [])
        self.assertEqual(calls.count("https://oceans.tokyo.jp/snap/detail/12956"), 1)
        self.assertNotIn("https://oceans.tokyo.jp/snap/detail/13050", calls)


if __name__ == "__main__":
    unittest.main()
