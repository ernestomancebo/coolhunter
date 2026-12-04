"""Politely collect OCEANS street snaps (photos plus the garment list for each) for private evaluation.

Respects robots.txt (the /snap/ pages and the image host are allowed), waits between requests, and stops on the
first server error. Photos are other people's work: keep them local, do not redistribute them.
"""

import argparse
import html
import json
import re
import time
import urllib.request
from pathlib import Path
from urllib.parse import urljoin

BASE = "https://oceans.tokyo.jp"
PAGE_PAUSE = 3
IMAGE_PAUSE = 1.5
LINK = re.compile(
    r'<a[^>]+href="(?:https://oceans\.tokyo\.jp)?(/snap/search\?([a-z_]+)=(\d+))"[^>]*>(.*?)</a>',
    re.DOTALL,
)


def text(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def parse_snap(page, snap_id):
    """Read one snap page: worn items (category with its brand), place, season, tags and photos."""
    prefix = f"https://images.oceans.tokyo.jp/media/snap/{snap_id}/images/"
    images = list(
        dict.fromkeys(re.findall(re.escape(prefix) + r"[^\"'\s]+\?h=1200", page))
    )
    main = [url for url in images if "/main_image_" in url]
    if not main:
        raise ValueError(f"snap {snap_id} has no main image")
    snap = {
        "id": snap_id,
        "place": None,
        "season": None,
        "items": [],
        "tags": [],
        "main_image": main[0],
        "editor_images": [url for url in images if "/editor/" in url],
    }
    title = re.search(r"<title>(.*?)</title>", page, re.DOTALL)
    snap["title"] = text(title.group(1)).split("|")[0].strip() if title else ""
    for _href, kind, number, label in LINK.findall(page):
        name = text(label)
        if kind == "item_id":
            snap["items"].append(
                {
                    "category_id": int(number),
                    "category": name,
                    "brand_id": None,
                    "brand": None,
                }
            )
        elif (
            kind == "brand_id" and snap["items"] and snap["items"][-1]["brand"] is None
        ):
            snap["items"][-1].update(brand_id=int(number), brand=name)
        elif kind == "place_id":
            snap["place"] = name
        elif kind == "season_id":
            snap["season"] = name
        elif kind == "tag_id":
            snap["tags"].append(name)
    return snap


def parse_list(page):
    """Snap ids on a list page, in order without repeats, and the next page address if there is one."""
    ids = list(dict.fromkeys(int(n) for n in re.findall(r"/snap/detail/(\d+)", page)))
    following = re.search(r'href="([^"]*/snap/list\?page=\d+)"', page)
    return ids, urljoin(BASE, following.group(1)) if following else None


def collect(get, pause, *, start, limit, done=()):
    """Walk the list pages and parse up to `limit` new snaps. `get(url)` returns (status, bytes)."""
    collected, seen, pages, waiting = [], set(done), set(), False
    url = start
    while url and url not in pages and len(collected) < limit:
        pages.add(url)
        if waiting:
            pause(PAGE_PAUSE)
        waiting = True
        status, body = get(url)
        if status != 200:
            print(f"stopping: {url} returned HTTP {status}", flush=True)
            return collected
        ids, url_next = parse_list(body.decode("utf-8", "replace"))
        for snap_id in ids:
            if snap_id in seen or len(collected) >= limit:
                continue
            pause(PAGE_PAUSE)
            status, body = get(f"{BASE}/snap/detail/{snap_id}")
            if status != 200:
                print(f"stopping: snap {snap_id} returned HTTP {status}", flush=True)
                return collected
            seen.add(snap_id)
            collected.append(parse_snap(body.decode("utf-8", "replace"), snap_id))
        url = url_next
    return collected


def http_get(url):
    request = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, b""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--limit", type=int, default=30, help="new snaps to download in this run"
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    index = args.out / "snaps.jsonl"
    done = (
        {json.loads(line)["id"] for line in index.read_text().splitlines()}
        if index.exists()
        else set()
    )
    for snap in collect(
        http_get, time.sleep, start=f"{BASE}/snap/list", limit=args.limit, done=done
    ):
        folder = args.out / "images" / str(snap["id"])
        folder.mkdir(parents=True, exist_ok=True)
        photos = [snap["main_image"], *snap["editor_images"]]
        for number, url in enumerate(photos):
            time.sleep(IMAGE_PAUSE)
            status, body = http_get(url)
            if status != 200:
                raise SystemExit(f"stopping: image {url} returned HTTP {status}")
            (
                folder / ("main.jpg" if number == 0 else f"editor{number}.jpg")
            ).write_bytes(body)
        with index.open("a") as handle:
            handle.write(json.dumps(snap, ensure_ascii=False) + "\n")
        print(
            f"snap {snap['id']}: {len(photos)} photos, {len(snap['items'])} items",
            flush=True,
        )


if __name__ == "__main__":
    main()
