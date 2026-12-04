"""The click-to-assign server: round trip, validation, no predictions served, traversal, binding."""

import json
import re
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

ROOT = Path(__file__).parents[1] / "ml/experiments"
sys.path[:0] = [str(ROOT / "embedder_eval"), str(ROOT / "outfit_assembly")]
import assign

DATA = {
    "snaps": [
        {
            "snap": "7",
            "photo": "photos/7.jpg",
            "width": 8,
            "height": 8,
            "people": [
                {"index": 0, "box": [0, 0, 4, 8]},
                {"index": 1, "box": [4, 0, 8, 8]},
            ],
            "garments": [
                {
                    "garment_id": "7-0",
                    "class": "top",
                    "mask": "masks/7-0.png",
                    "box": [0, 0, 2, 2],
                },
                {
                    "garment_id": "7-1",
                    "class": "bag",
                    "mask": "masks/7-1.png",
                    "box": [5, 5, 7, 7],
                },
            ],
        },
        {
            "snap": "9",
            "photo": "photos/9.jpg",
            "width": 8,
            "height": 8,
            "people": [{"index": 0, "box": [0, 0, 8, 8]}],
            "garments": [
                {
                    "garment_id": "9-0",
                    "class": "pants",
                    "mask": "masks/9-0.png",
                    "box": [0, 0, 2, 2],
                }
            ],
        },
    ]
}


class AssignServerTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "outfit"
        for folder in ("photos", "masks"):
            (self.root / folder).mkdir(parents=True)
        Image.new("RGB", (8, 8), (10, 20, 30)).save(self.root / "photos/7.jpg")
        Image.new("RGBA", (8, 8), (255, 0, 0, 100)).save(self.root / "masks/7-0.png")
        (self.root / "data.json").write_text(json.dumps(DATA))
        (self.root / "predictions.json").write_text(
            '{"7-0": {"person": 1, "status": "assigned", "share": 1.0}}'
        )
        (Path(tmp.name) / "outside.jpg").write_bytes(b"outside")
        self.server = assign.make_server(self.root, 0)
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

    def post(self, body, path="/api/assign"):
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

    def assignments(self):
        return json.loads(self.get("/api/assignments")[1])

    def test_binds_to_loopback_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_page_and_data(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", body)
        self.assertEqual(json.loads(self.get("/api/data")[1]), DATA)

    def test_round_trip_all_value_kinds(self):
        self.assertEqual(self.assignments(), {})
        for garment, value in (("7-0", 1), ("7-1", "nobody"), ("9-0", "unsure")):
            self.assertEqual(self.post({"garment_id": garment, "value": value}), 200)
        expected = {"7-0": 1, "7-1": "nobody", "9-0": "unsure"}
        self.assertEqual(self.assignments(), expected)
        self.assertEqual(
            json.loads((self.root / "assignments.json").read_text()), expected
        )
        self.assertEqual(list(self.root.glob("*.tmp")), [])
        self.assertEqual(
            self.post({"garment_id": "7-0", "value": 0}), 200
        )  # person index 0 is not falsy-dropped
        self.assertEqual(self.assignments()["7-0"], 0)

    def test_null_clears(self):
        self.post({"garment_id": "7-0", "value": 1})
        self.post({"garment_id": "7-1", "value": 0})
        self.post({"garment_id": "7-0", "value": None})
        self.assertEqual(self.assignments(), {"7-1": 0})

    def test_bad_bodies_are_400_and_leave_the_file_unchanged(self):
        self.post({"garment_id": "7-0", "value": 1})
        before = (self.root / "assignments.json").read_bytes()
        bad = [
            b"not json",
            b"[]",
            b"",
            {"garment_id": "7-0"},
            {"value": 1},
            {"garment_id": 7, "value": 1},
            {"garment_id": "7-0", "value": True},
            {"garment_id": "7-0", "value": "1"},
            {"garment_id": "7-0", "value": "maybe"},
            {"garment_id": "7-0", "value": 2},  # snap 7 has people 0 and 1
            {"garment_id": "7-0", "value": -1},
            {"garment_id": "7-0", "value": 0.5},
            {"garment_id": "9-0", "value": 1},
            {"garment_id": "nope", "value": 0},
        ]
        for body in bad:
            self.assertEqual(self.post(body), 400, body)
        self.assertEqual((self.root / "assignments.json").read_bytes(), before)

    def test_predictions_and_other_files_are_never_served(self):
        for path in (
            "/predictions.json",
            "/data.json",
            "/assignments.json",
            "/api/predictions",
            "/api/key",
            "/photos/../predictions.json",
            "/photos/%2e%2e/predictions.json",
            "/nope",
        ):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.post({}, path="/api/other"), 404)

    def test_images_are_served(self):
        status, body = self.get("/photos/7.jpg")
        self.assertEqual((status, body[:2]), (200, b"\xff\xd8"))
        status, body = self.get("/masks/7-0.png")
        self.assertEqual((status, body[:4]), (200, b"\x89PNG"))
        self.assertEqual(self.get("/masks/missing.png")[0], 404)

    def test_path_traversal_is_404(self):
        for path in (
            "/photos/../../outside.jpg",
            "/photos/..%2f..%2foutside.jpg",
            "/photos/%2e%2e%2fpredictions.json",
            "/masks//etc/passwd",
        ):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_page_has_no_external_url_no_rank_and_never_asks_for_predictions(self):
        text = assign.PAGE.read_text()
        self.assertIsNone(re.search(r"https?://", text))
        for word in ("rank", "predict", "score"):
            self.assertNotIn(word, text.lower())

    def test_page_keys_and_controls(self):
        text = assign.PAGE.read_text()
        for needle in (
            '"n"',
            '"t"',
            '"u"',
            '"["',
            '"]"',
            "ArrowLeft",
            "ArrowRight",
            "unfinished",
            "sort by selection",
            "sort by person",
            "nobody",
            "can't tell",
            "/api/assign",
        ):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
