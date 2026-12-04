"""A local page for hand-labelling which garment classes each detected person wears (standard library only).

Serves the presence-build directory on 127.0.0.1: the page, data.json (people boxes and masks, the class list), labels.json
and the photos and masks. A label is {snap: {"people": {"<index>": {"classes", "confirmed", "unsure"}}, "undetected":
{"classes", "confirmed"}}}; the server rewrites labels.json atomically on every change. predictions.json is never
served, so the labelling is blind. GET /api/crops is geometry only: the padded person-first crop boxes. The photos are licence restricted, so nothing is ever bound beyond the loopback
address. The server pieces are judge.py's.

    python presence.py --dir ml/datasets/embedder-eval-presence [--port 8767]
"""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "embedder_eval"))
import judge
from coolhunter_core import person_first

PAGE = Path(__file__).with_name("presence.html")
# the key that toggles each class on the page (n = nothing visible, u = can't tell are taken)
CLASS_KEYS = {
    "bag": "b",
    "belt": "l",
    "footwear": "f",
    "outer": "o",
    "dress": "d",
    "sunglasses": "g",
    "pants": "p",
    "top": "t",
    "shorts": "s",
    "skirt": "k",
    "headwear": "h",
    "scarf/tie": "r",
}


def _flag(value):
    if not isinstance(value, bool):
        raise TypeError("expected a boolean")
    return value


def parse_label(body, data):
    """(snap, key, entry) from a POST body, checked against data.json; ValueError or TypeError when it is not valid."""
    if not isinstance(body, dict):
        raise TypeError("expected an object")
    snap, person, classes = body["snap"], body["person"], body["classes"]
    people = {s["snap"]: len(s["people"]) for s in data["snaps"]}
    if not isinstance(snap, str) or snap not in people:
        raise ValueError("unknown snap")
    if not isinstance(classes, list) or not all(isinstance(c, str) for c in classes):
        raise TypeError("classes must be a list of names")
    if len(set(classes)) != len(classes) or not set(classes) <= set(data["classes"]):
        raise ValueError("unknown or repeated class")
    entry = {"classes": classes, "confirmed": _flag(body["confirmed"])}
    if person == "undetected":
        if "unsure" in body:
            raise ValueError("no unsure flag for undetected")
        return snap, person, entry
    if not (
        isinstance(person, int)
        and not isinstance(person, bool)
        and 0 <= person < people[snap]
    ):
        raise ValueError("unknown person")
    entry["unsure"] = _flag(body["unsure"])
    return snap, str(person), entry


def crop_boxes(data):
    """{snap: {"<person index>": [x1, y1, x2, y2]}}: the padded crop box person-first would cut for each person, from the
    detector's boxes alone. Skipped (too small, beyond the cap) people have no entry. person_first's own rules, not a copy."""
    result = {}
    for snap in data["snaps"]:
        crops = person_first._crops(snap["people"], (snap["height"], snap["width"]), [])
        result[snap["snap"]] = {str(i): list(box) for i, box in crops}
    return result


class Handler(judge.Handler):
    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        directory = self.server.directory
        if path == "/":
            self.send_bytes(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/data":
            data = directory / "data.json"
            if data.is_file():
                self.send_bytes(200, data.read_bytes(), "application/json")
            else:
                self.not_found()
        elif path == "/api/crops":
            data = directory / "data.json"
            if data.is_file():
                self.send_json(200, crop_boxes(json.loads(data.read_bytes())))
            else:
                self.not_found()
        elif path == "/api/labels":
            with self.server.lock:
                self.send_json(200, judge.read_json(directory / "labels.json", {}))
        elif path.startswith(("/photos/", "/masks/")):
            self.send_image(path)
        else:
            self.not_found()

    def do_POST(self):
        if urlsplit(self.path).path != "/api/label":
            self.not_found()
            return
        directory = self.server.directory
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= judge.MAX_BODY:
                raise ValueError("bad length")
            body = json.loads(self.rfile.read(length))
            with self.server.lock:
                snap, person, entry = parse_label(
                    body,
                    judge.read_json(
                        directory / "data.json", {"snaps": [], "classes": []}
                    ),
                )
                labels = judge.read_json(directory / "labels.json", {})
                cell = labels.setdefault(snap, {})
                group = (
                    cell.setdefault("people", {}) if person != "undetected" else cell
                )
                key = person if person != "undetected" else "undetected"
                if entry["classes"] or entry["confirmed"] or entry.get("unsure"):
                    group[key] = entry
                else:
                    group.pop(key, None)
                    if not cell.get("people"):
                        cell.pop("people", None)
                    if not cell:
                        del labels[snap]
                judge.write_atomic(directory / "labels.json", labels)
        except ValueError, KeyError, TypeError:
            self.send_json(
                400,
                {
                    "error": 'expected {snap, person: index | "undetected", classes: [...], confirmed: bool, '
                    "unsure: bool (not for undetected)}"
                },
            )
            return
        self.send_json(200, {"ok": True})


def make_server(directory, port=8767):
    """A server for the presence directory bound to 127.0.0.1 (port 0 picks a free one)."""
    return judge.JudgeServer(directory, port, Handler)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--dir", type=Path, default=Path("ml/datasets/embedder-eval-presence")
    )
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    if not (args.dir / "data.json").is_file():
        raise SystemExit(
            f"{args.dir}/data.json not found: run `just presence-build` first"
        )
    server = make_server(args.dir, args.port)
    print(
        f"presence page: http://{judge.HOST}:{server.server_address[1]}/  (Ctrl-C to stop)",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
