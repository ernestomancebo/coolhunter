"""A local page for hand-judging street candidates (standard library only).

Serves the street directory on 127.0.0.1: the page, pool.json, judgments.json and the crop and candidate images. A
judgment is {garment_id: {cid: 0 | 1}}; the server rewrites judgments.json atomically on every change. The photos are
licence restricted, so nothing is ever bound beyond the loopback address. key.json is never served.

    python judge.py --dir ml/datasets/embedder-eval-street [--port 8765]
"""

import argparse
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

HOST = "127.0.0.1"
PAGE = Path(__file__).with_name("judge.html")
IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
MAX_BODY = 4096


class JudgeServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, directory, port=8765, handler=None):
        self.directory = Path(directory).resolve()
        self.lock = threading.Lock()
        super().__init__((HOST, port), handler or Handler)


def make_server(directory, port=8765):
    """A server for the street directory bound to 127.0.0.1 (port 0 picks a free one)."""
    return JudgeServer(directory, port)


def read_json(path, default):
    return json.loads(path.read_text()) if path.is_file() else default


def write_atomic(path, data):
    """Write the JSON to a temp file in the same directory and rename it over the target."""
    handle, temp = tempfile.mkstemp(
        dir=path.parent, prefix=path.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(handle, "w") as out:
            json.dump(data, out, indent=2)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_bytes(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data):
        self.send_bytes(status, json.dumps(data).encode(), "application/json")

    def not_found(self):
        self.send_json(404, {"error": "not found"})

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        directory = self.server.directory
        if path == "/":
            self.send_bytes(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/pool":
            pool = directory / "pool.json"
            if pool.is_file():
                self.send_bytes(200, pool.read_bytes(), "application/json")
            else:
                self.not_found()
        elif path == "/api/judgments":
            with self.server.lock:
                self.send_json(200, read_json(directory / "judgments.json", {}))
        elif path.startswith(("/crops/", "/candidates/")):
            self.send_image(path)
        else:
            self.not_found()

    def send_image(self, path):
        directory = self.server.directory
        target = (directory / path.lstrip("/")).resolve()
        folder = path.split("/")[1]
        if (
            ".." in path.split("/")
            or not target.is_relative_to(directory / folder)
            or target.suffix.lower() not in IMAGE_TYPES
            or not target.is_file()
        ):
            self.not_found()
            return
        self.send_bytes(200, target.read_bytes(), IMAGE_TYPES[target.suffix.lower()])

    def do_POST(self):
        if urlsplit(self.path).path != "/api/judge":
            self.not_found()
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 < length <= MAX_BODY:
                raise ValueError("bad length")
            body = json.loads(self.rfile.read(length))
            garment, cid, value = body["garment_id"], body["cid"], body["value"]
            if not (
                isinstance(body, dict)
                and isinstance(garment, str)
                and isinstance(cid, str)
            ):
                raise TypeError("bad fields")
            if value not in (0, 1, None) or isinstance(value, bool):
                raise ValueError("bad value")
        except ValueError, KeyError, TypeError:
            self.send_json(
                400, {"error": "expected {garment_id, cid, value: 0 | 1 | null}"}
            )
            return
        directory = self.server.directory
        with self.server.lock:
            pool = read_json(directory / "pool.json", {"garments": []})
            known = {
                g["garment_id"]: {c["cid"] for c in g["candidates"]}
                for g in pool["garments"]
            }
            if cid not in known.get(garment, ()):
                self.send_json(400, {"error": "unknown garment or candidate"})
                return
            judgments = read_json(directory / "judgments.json", {})
            cell = judgments.setdefault(garment, {})
            if value is None:
                cell.pop(cid, None)
                if not cell:
                    del judgments[garment]
            else:
                cell[cid] = value
            write_atomic(directory / "judgments.json", judgments)
        self.send_json(200, {"ok": True})


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--dir", type=Path, default=Path("ml/datasets/embedder-eval-street")
    )
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not (args.dir / "pool.json").is_file():
        raise SystemExit(
            f"{args.dir}/pool.json not found: run `just street-build` first"
        )
    server = make_server(args.dir, args.port)
    print(
        f"judging page: http://{HOST}:{server.server_address[1]}/  (Ctrl-C to stop)",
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
