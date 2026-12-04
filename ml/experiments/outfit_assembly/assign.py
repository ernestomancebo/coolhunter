"""A local page for hand-labelling which person wears each garment (standard library only).

Serves the outfit-build directory on 127.0.0.1: the page, data.json (people boxes and garments), assignments.json and
the photos and masks. An assignment is {garment_id: person index | "nobody" | "unsure"}; the server rewrites
assignments.json atomically on every change. predictions.json is never served, so the labelling is blind. The photos
are licence restricted, so nothing is ever bound beyond the loopback address. The server pieces are judge.py's.

    python assign.py --dir ml/datasets/embedder-eval-outfit [--port 8766]
"""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "embedder_eval"))
import judge

PAGE = Path(__file__).with_name("assign.html")
WORDS = ("nobody", "unsure")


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
        elif path == "/api/assignments":
            with self.server.lock:
                self.send_json(200, judge.read_json(directory / "assignments.json", {}))
        elif path.startswith(("/photos/", "/masks/")):
            self.send_image(path)
        else:
            self.not_found()

    def do_POST(self):
        if urlsplit(self.path).path != "/api/assign":
            self.not_found()
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= judge.MAX_BODY:
                raise ValueError("bad length")
            body = json.loads(self.rfile.read(length))
            garment, value = body["garment_id"], body["value"]
            if not isinstance(garment, str):
                raise TypeError("bad garment_id")
        except ValueError, KeyError, TypeError:
            self.send_json(
                400,
                {
                    "error": 'expected {garment_id, value: person index | "nobody" | "unsure" | null}'
                },
            )
            return
        directory = self.server.directory
        with self.server.lock:
            data = judge.read_json(directory / "data.json", {"snaps": []})
            people = {
                g["garment_id"]: len(s["people"])
                for s in data["snaps"]
                for g in s["garments"]
            }
            if garment not in people:
                self.send_json(400, {"error": "unknown garment"})
                return
            person = (
                isinstance(value, int)
                and not isinstance(value, bool)
                and 0 <= value < people[garment]
            )
            if not (
                value is None or value in WORDS and isinstance(value, str) or person
            ):
                self.send_json(
                    400, {"error": "unknown person, nobody, unsure or null expected"}
                )
                return
            assignments = judge.read_json(directory / "assignments.json", {})
            if value is None:
                assignments.pop(garment, None)
            else:
                assignments[garment] = value
            judge.write_atomic(directory / "assignments.json", assignments)
        self.send_json(200, {"ok": True})


def make_server(directory, port=8766):
    """A server for the outfit directory bound to 127.0.0.1 (port 0 picks a free one)."""
    return judge.JudgeServer(directory, port, Handler)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--dir", type=Path, default=Path("ml/datasets/embedder-eval-outfit")
    )
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    if not (args.dir / "data.json").is_file():
        raise SystemExit(
            f"{args.dir}/data.json not found: run `just outfit-build` first"
        )
    server = make_server(args.dir, args.port)
    print(
        f"assign page: http://{judge.HOST}:{server.server_address[1]}/  (Ctrl-C to stop)",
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
