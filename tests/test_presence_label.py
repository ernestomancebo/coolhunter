"""The presence labelling server: round trip, validation, atomic saves, no predictions served, the page's contents."""

import json
import re
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from PIL import Image

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [str(ROOT / "embedder_eval"), str(ROOT / "outfit_assembly")]
import judge
import presence
from coolhunter_core import person_first

CLASSES = [
    "bag",
    "belt",
    "footwear",
    "outer",
    "dress",
    "sunglasses",
    "pants",
    "top",
    "shorts",
    "skirt",
    "headwear",
    "scarf/tie",
]
DATA = {
    "classes": CLASSES,
    "snaps": [
        {
            "snap": "7",
            "photo": "photos/7.jpg",
            "width": 8,
            "height": 8,
            "people": [
                {"index": 0, "box": [0, 0, 4, 8], "mask": "masks/7-person0.png"},
                {"index": 1, "box": [4, 0, 8, 8], "mask": "masks/7-person1.png"},
            ],
        },
        {"snap": "9", "photo": "photos/9.jpg", "width": 8, "height": 8, "people": []},
    ],
}


class PresenceServerTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "presence"
        for folder in ("photos", "masks"):
            (self.root / folder).mkdir(parents=True)
        Image.new("RGB", (8, 8), (10, 20, 30)).save(self.root / "photos/7.jpg")
        Image.new("RGBA", (8, 8), (255, 255, 255, 255)).save(
            self.root / "masks/7-person0.png"
        )
        (self.root / "data.json").write_text(json.dumps(DATA))
        (self.root / "predictions.json").write_text(
            '{"7": {"whole": {"0": ["top"]}, "person_first": {"0": []}}}'
        )
        (Path(tmp.name) / "outside.jpg").write_bytes(b"outside")
        self.server = presence.make_server(self.root, 0)
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        )
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read()

    def post(self, body, path="/api/label"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request) as reply:
                return reply.status
        except urllib.error.HTTPError as error:
            error.close()
            return error.code

    def labels(self):
        return json.loads(self.get("/api/labels")[1])

    def test_binds_to_loopback_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_page_and_data(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", body)
        self.assertEqual(json.loads(self.get("/api/data")[1]), DATA)

    def test_round_trip_in_the_documented_format(self):
        self.assertEqual(self.labels(), {})
        self.assertEqual(
            self.post(
                {
                    "snap": "7",
                    "person": 0,
                    "classes": ["top", "bag"],
                    "confirmed": False,
                    "unsure": False,
                }
            ),
            200,
        )
        self.assertEqual(
            self.post(
                {
                    "snap": "7",
                    "person": 1,
                    "classes": [],
                    "confirmed": True,
                    "unsure": False,
                }
            ),
            200,
        )
        self.assertEqual(
            self.post(
                {
                    "snap": "7",
                    "person": "undetected",
                    "classes": ["sunglasses"],
                    "confirmed": True,
                }
            ),
            200,
        )
        self.assertEqual(
            self.post(
                {
                    "snap": "7",
                    "person": 0,
                    "classes": ["top", "bag"],
                    "confirmed": False,
                    "unsure": True,
                }
            ),
            200,
        )
        expected = {
            "7": {
                "people": {
                    "0": {
                        "classes": ["top", "bag"],
                        "confirmed": False,
                        "unsure": True,
                    },
                    "1": {"classes": [], "confirmed": True, "unsure": False},
                },
                "undetected": {"classes": ["sunglasses"], "confirmed": True},
            }
        }
        self.assertEqual(self.labels(), expected)
        self.assertEqual(json.loads((self.root / "labels.json").read_text()), expected)

    def test_saves_are_atomic_through_a_temp_file_and_leave_none_behind(self):
        with mock.patch.object(judge.os, "replace", wraps=judge.os.replace) as replace:
            self.post(
                {
                    "snap": "7",
                    "person": 0,
                    "classes": ["top"],
                    "confirmed": False,
                    "unsure": False,
                }
            )
        self.assertEqual(replace.call_count, 1)
        source, target = (Path(p) for p in replace.call_args.args)
        self.assertEqual(target.resolve(), (self.root / "labels.json").resolve())
        self.assertEqual(source.parent.resolve(), self.root.resolve())
        self.assertEqual(list(self.root.glob("*.tmp")), [])

    def test_a_blank_entry_is_removed(self):
        self.post(
            {
                "snap": "7",
                "person": 0,
                "classes": ["top"],
                "confirmed": False,
                "unsure": False,
            }
        )
        self.post(
            {
                "snap": "7",
                "person": 0,
                "classes": [],
                "confirmed": False,
                "unsure": False,
            }
        )
        self.assertEqual(self.labels(), {})

    def test_bad_bodies_are_400_and_leave_the_file_unchanged(self):
        good = {
            "snap": "7",
            "person": 0,
            "classes": ["top"],
            "confirmed": False,
            "unsure": False,
        }
        self.post(good)
        before = (self.root / "labels.json").read_bytes()
        bad = [
            b"not json",
            b"[]",
            b"",
            {**good, "snap": "nope"},
            {**good, "snap": 7},
            {**good, "person": 2},
            {**good, "person": -1},
            {**good, "person": True},
            {**good, "person": "1"},
            {**good, "person": "other"},
            {**good, "snap": "9"},
            {**good, "classes": ["top", "top"]},
            {**good, "classes": ["hat"]},
            {**good, "classes": "top"},
            {**good, "classes": [1]},
            {**good, "confirmed": "yes"},
            {**good, "unsure": 1},
            {k: v for k, v in good.items() if k != "classes"},
            {k: v for k, v in good.items() if k != "confirmed"},
            {k: v for k, v in good.items() if k != "unsure"},
            {
                "snap": "7",
                "person": "undetected",
                "classes": [],
                "confirmed": True,
                "unsure": True,
            },
            {"snap": "7", "person": "undetected", "classes": ["top"]},
        ]
        for body in bad:
            self.assertEqual(self.post(body), 400, body)
        self.assertEqual((self.root / "labels.json").read_bytes(), before)

    def test_predictions_and_other_files_are_never_served(self):
        for path in (
            "/predictions.json",
            "/data.json",
            "/labels.json",
            "/api/predictions",
            "/api/key",
            "/photos/../predictions.json",
            "/photos/%2e%2e/predictions.json",
            "/nope",
        ):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.post({}, path="/api/other"), 404)
        for path in ("/", "/api/data", "/api/labels"):
            self.assertNotIn(b"whole", self.get(path)[1] if path != "/" else b"")

    def test_images_are_served_and_traversal_is_404(self):
        status, body = self.get("/photos/7.jpg")
        self.assertEqual((status, body[:2]), (200, b"\xff\xd8"))
        status, body = self.get("/masks/7-person0.png")
        self.assertEqual((status, body[:4]), (200, b"\x89PNG"))
        for path in (
            "/masks/missing.png",
            "/photos/../../outside.jpg",
            "/photos/..%2f..%2foutside.jpg",
            "/photos/%2e%2e%2fpredictions.json",
            "/masks//etc/passwd",
        ):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_the_page_never_mentions_predictions_ranks_or_urls(self):
        text = presence.PAGE.read_text()
        self.assertIsNone(re.search(r"https?://", text))
        for word in ("rank", "predict", "score", "strateg", "whole", "person_first"):
            self.assertNotIn(word, text.lower())

    def test_page_controls_and_keys(self):
        text = presence.PAGE.read_text()
        for needle in (
            '"["',
            '"]"',
            "ArrowLeft",
            "ArrowRight",
            "unfinished only",
            "sort by selection",
            "show person masks",
            "nothing visible",
            "can't tell",
            "not detected",
            "/api/label",
            "/api/labels",
            "/api/data",
        ):
            self.assertIn(needle, text)

    def test_crops_endpoint_returns_the_padded_boxes_person_first_uses(self):
        def person(i, box):
            return {"index": i, "box": box, "mask": f"masks/5-person{i}.png"}

        # photo 1000 wide, 800 high; person 0 touches the left edge, person 1 is tiny, person 2 is ordinary
        small = [
            person(0, [0, 100, 200, 500]),
            person(1, [10, 10, 50, 50]),
            person(2, [400.5, 100, 700, 700.2]),
        ]
        # 10 people, widths 100..190 (areas grow with the index): the 8 largest (indices 2..9) get a crop
        crowd = [person(i, [10, 10, 110 + 10 * i, 110 + 10 * i]) for i in range(10)]
        data = {
            **DATA,
            "snaps": [
                {
                    "snap": "5",
                    "photo": "photos/5.jpg",
                    "width": 1000,
                    "height": 800,
                    "people": small,
                },
                {
                    "snap": "6",
                    "photo": "photos/6.jpg",
                    "width": 1000,
                    "height": 800,
                    "people": crowd,
                },
                *DATA["snaps"],
            ],
        }
        (self.root / "data.json").write_text(json.dumps(data))
        status, body = self.get("/api/crops")
        self.assertEqual(status, 200)
        crops = json.loads(body)
        self.assertEqual(crops["5"], {"0": [0, 60, 220, 540], "2": [370, 39, 730, 761]})
        for snap in data["snaps"]:
            shape = (snap["height"], snap["width"])
            want = {
                str(p["index"]): list(
                    person_first.crop_box(p["box"], person_first.PERSON_PAD, shape)
                )
                for p in snap["people"]
                if p["index"] in {int(k) for k in crops[snap["snap"]]}
            }
            self.assertEqual(crops[snap["snap"]], want)
        self.assertEqual(sorted(crops["6"], key=int), [str(i) for i in range(2, 10)])
        self.assertEqual(len(crops["6"]), person_first.MAX_PEOPLE)
        self.assertEqual(crops["9"], {})

    def test_crops_endpoint_is_read_only_and_reveals_nothing_else(self):
        status, body = self.get("/api/crops")
        self.assertEqual(status, 200)
        self.assertEqual(set(json.loads(body)), {"7", "9"})
        self.assertNotIn(b"whole", body)
        self.assertNotIn(b"top", body)
        self.assertEqual(self.post({}, path="/api/crops"), 404)
        self.assertEqual(self.get("/api/crops/x")[0], 404)
        self.assertEqual(self.get("/predictions.json")[0], 404)

    def test_crops_without_data_json_is_404(self):
        (self.root / "data.json").unlink()
        self.assertEqual(self.get("/api/crops")[0], 404)

    def test_page_has_an_unchecked_diagnostic_crop_checkbox(self):
        text = presence.PAGE.read_text()
        self.assertIn("show padded crop (diagnostic)", text)
        tag = re.search(r'<input[^>]*id="pcrops"[^>]*>', text)
        self.assertIsNotNone(tag)
        self.assertNotIn("checked", tag.group(0))
        self.assertIn("/api/crops", text)

    def test_every_class_has_a_distinct_single_letter_key(self):
        keys = presence.CLASS_KEYS
        self.assertEqual(set(keys), set(CLASSES))
        self.assertEqual(len(set(keys.values())), 12)
        self.assertTrue(all(len(k) == 1 and k.isalpha() for k in keys.values()))
        self.assertFalse(
            set(keys.values()) & {"n", "u"}
        )  # n = nothing visible, u = can't tell
        text = presence.PAGE.read_text()
        for klass, key in keys.items():
            self.assertIn(f'"{klass}": "{key}"', text.replace("'", '"'))


if __name__ == "__main__":
    unittest.main()
