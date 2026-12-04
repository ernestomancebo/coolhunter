"""The local judging server: round trip, atomic single-cell updates, bad input, traversal and binding."""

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

sys.path.insert(0, str(Path(__file__).parents[1] / "ml/experiments/embedder_eval"))
import judge

POOL = {
    "garments": [
        {
            "garment_id": "1-top",
            "our_class": "top",
            "crop": "crops/1-top.jpg",
            "candidates": [
                {"cid": "c0001", "image": "candidates/c0001.jpg"},
                {"cid": "c0002", "image": "candidates/c0002.jpg"},
            ],
        },
        {
            "garment_id": "2-pants",
            "our_class": "pants",
            "crop": "crops/2-pants.jpg",
            "candidates": [{"cid": "c0001", "image": "candidates/c0001.jpg"}],
        },
    ]
}


class JudgeServerTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "street"
        for folder in ("crops", "candidates"):
            (self.root / folder).mkdir(parents=True)
        for name in ("crops/1-top.jpg", "candidates/c0001.jpg"):
            Image.new("RGB", (8, 8), (10, 20, 30)).save(self.root / name)
        (self.root / "pool.json").write_text(json.dumps(POOL))
        (self.root / "key.json").write_text('{"secret": 1}')
        (Path(tmp.name) / "outside.jpg").write_bytes(b"outside")
        self.server = judge.make_server(self.root, 0)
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

    def post(self, body, path="/api/judge"):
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

    def judgments(self):
        return json.loads(self.get("/api/judgments")[1])

    def test_binds_to_loopback_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_page_and_pool(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", body)
        self.assertEqual(json.loads(self.get("/api/pool")[1]), POOL)

    def test_judgments_empty_when_absent_and_round_trip(self):
        self.assertEqual(self.judgments(), {})
        self.assertEqual(
            self.post({"garment_id": "1-top", "cid": "c0001", "value": 1}), 200
        )
        self.assertEqual(self.judgments(), {"1-top": {"c0001": 1}})
        self.assertEqual(
            json.loads((self.root / "judgments.json").read_text()),
            {"1-top": {"c0001": 1}},
        )

    def test_update_touches_one_cell_only(self):
        self.post({"garment_id": "1-top", "cid": "c0001", "value": 1})
        self.post({"garment_id": "1-top", "cid": "c0002", "value": 0})
        self.post({"garment_id": "2-pants", "cid": "c0001", "value": 1})
        self.post({"garment_id": "1-top", "cid": "c0001", "value": 0})
        self.assertEqual(
            self.judgments(),
            {"1-top": {"c0001": 0, "c0002": 0}, "2-pants": {"c0001": 1}},
        )
        self.assertEqual(
            list(self.root.glob("*.tmp")), []
        )  # the temp file was renamed away

    def test_null_clears_a_judgment(self):
        self.post({"garment_id": "1-top", "cid": "c0001", "value": 1})
        self.post({"garment_id": "1-top", "cid": "c0002", "value": 1})
        self.post({"garment_id": "1-top", "cid": "c0001", "value": None})
        self.assertEqual(self.judgments(), {"1-top": {"c0002": 1}})

    def test_bad_bodies_are_400_and_leave_the_file_unchanged(self):
        self.post({"garment_id": "1-top", "cid": "c0001", "value": 1})
        before = (self.root / "judgments.json").read_bytes()
        bad = [
            b"not json",
            b"[]",
            b"",
            {"garment_id": "1-top", "cid": "c0001"},
            {"garment_id": "1-top", "cid": "c0001", "value": 2},
            {"garment_id": "1-top", "cid": "c0001", "value": True},
            {"garment_id": "1-top", "cid": "c0001", "value": "1"},
            {"garment_id": 1, "cid": "c0001", "value": 1},
            {"garment_id": "9-top", "cid": "c0001", "value": 1},
            {"garment_id": "2-pants", "cid": "c0002", "value": 1},
        ]
        for body in bad:
            self.assertEqual(self.post(body), 400, body)
        self.assertEqual((self.root / "judgments.json").read_bytes(), before)

    def test_other_paths_are_404(self):
        for path in ("/nope", "/key.json", "/pool.json", "/judgments.json", "/api/key"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.post({}, path="/api/other"), 404)

    def test_images_are_served(self):
        for path in ("/crops/1-top.jpg", "/candidates/c0001.jpg"):
            status, body = self.get(path)
            self.assertEqual(status, 200)
            self.assertTrue(body.startswith(b"\xff\xd8"))
        self.assertEqual(self.get("/candidates/missing.jpg")[0], 404)

    def test_path_traversal_is_404(self):
        for path in (
            "/crops/../key.json",
            "/crops/%2e%2e/key.json",
            "/crops/..%2f..%2foutside.jpg",
            "/candidates/../../outside.jpg",
            "/crops/%2e%2e%2fpool.json",
            "/crops//etc/passwd",
        ):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_judge_html_has_no_external_url(self):
        text = (Path(judge.__file__).with_name("judge.html")).read_text()
        self.assertIsNone(re.search(r"https?://", text))

    def test_page_shows_no_model_name_rank_or_score(self):
        text = (Path(judge.__file__).with_name("judge.html")).read_text().lower()
        for word in ("fashionclip", "dinov2", "openclip", "rank", "score"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
