"""Blind outfit judging for the embedder evaluation: sheets that hide the model, and scoring of the ratings.

For each (photo, model) one sheet shows the street photo and the catalog item the model retrieved per slot.
Sheet ids are "<photo number>_<letter>"; the letters are shuffled per photo so the judge cannot tell the models apart.
"""

import csv
import json
import random
from itertools import combinations
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

PHOTO_HEIGHT = 600
TILE = 200
LABEL_HEIGHT = 16
BACKGROUND = (220, 220, 220)
RATINGS = {0, 1, 2}
OUTFIT = "outfit"


def tile_for(path: Path | None) -> Image.Image:
    tile = Image.new("RGB", (TILE, TILE), BACKGROUND)
    if path is None:
        ImageDraw.Draw(tile).text(
            (TILE // 2, TILE // 2),
            "no result",
            fill=(90, 90, 90),
            font=ImageFont.load_default(),
            anchor="mm",
        )
        return tile
    with Image.open(path) as source:
        item = source.convert("RGB")
    item.thumbnail((TILE, TILE))
    tile.paste(item, ((TILE - item.width) // 2, (TILE - item.height) // 2))
    return tile


def render_sheet(photo: Path, slots: dict[str, Path | None]) -> Image.Image:
    with Image.open(photo) as source:
        image = source.convert("RGB")
    width = max(1, round(image.width * PHOTO_HEIGHT / image.height))
    image = image.resize((width, PHOTO_HEIGHT))
    sheet = Image.new("RGB", (width + TILE * len(slots), PHOTO_HEIGHT), (255, 255, 255))
    sheet.paste(image, (0, 0))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    for index, (slot, path) in enumerate(slots.items()):
        left = width + index * TILE
        sheet.paste(tile_for(path), (left, LABEL_HEIGHT))
        draw.text((left + 4, 2), slot, fill=(0, 0, 0), font=font)
    return sheet


def build_sheets(
    photos: list[Path],
    retrieved: dict[str, dict[str, dict[str, Path | None]]],
    out_dir: Path,
    seed: int = 0,
) -> dict[str, str]:
    """Write one blind sheet per (photo, model), the rating template judgments.csv and the key key.json."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    key: dict[str, str] = {}
    rows: list[tuple[str, str]] = []
    for number, photo in enumerate(photos, start=1):
        per_model = retrieved[str(photo)]
        models = list(per_model)
        rng.shuffle(models)
        for letter, model in zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", models, strict=False):
            sheet_id = f"{number}_{letter}"
            key[sheet_id] = model
            slots = per_model[model]
            render_sheet(Path(photo), slots).save(
                out_dir / f"sheet_{sheet_id}.jpg", quality=90
            )
            rows.append((sheet_id, OUTFIT))
            rows.extend(
                (sheet_id, slot) for slot, path in slots.items() if path is not None
            )
    with (out_dir / "judgments.csv").open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["sheet", "slot", "rating"])
        writer.writerows((sheet, slot, "") for sheet, slot in rows)
    (out_dir / "key.json").write_text(json.dumps(key, indent=2))
    return key


def parse_rating(text: str) -> int:
    try:
        rating = int(text)
    except ValueError:
        raise ValueError(f"rating must be 0, 1 or 2, got {text!r}") from None
    if rating not in RATINGS:
        raise ValueError(f"rating must be 0, 1 or 2, got {text!r}")
    return rating


def mean(values: list[int]) -> float | None:
    return sum(values) / len(values) if values else None


def score(judgments: Path, key: dict[str, str]) -> dict:
    """Mean outfit and slot ratings per model, and the share of photos where one model's outfit beats another's."""
    outfit: dict[str, dict[str, int]] = {model: {} for model in set(key.values())}
    slot_ratings: dict[str, list[int]] = {model: [] for model in outfit}
    seen: dict[tuple[str, str], int] = {}
    with Path(judgments).open(newline="", encoding="utf-8-sig") as handle:
        header = handle.readline()
        delimiter = max(",;\t", key=header.count)
        handle.seek(0)
        reader = csv.DictReader(handle, delimiter=delimiter)
        names = [name.strip() for name in reader.fieldnames or []]
        if not {"sheet", "slot", "rating"} <= set(names):
            raise ValueError(
                f"judgments need the columns sheet, slot and rating; found {names}"
            )
        reader.fieldnames = names
        for row in reader:
            sheet = row["sheet"]
            position = (sheet, row["slot"])
            if position in seen:
                raise ValueError(
                    f"line {reader.line_num} repeats (sheet, slot) {position} from line {seen[position]}"
                )
            seen[position] = reader.line_num
            if sheet not in key:
                raise ValueError(f"sheet {sheet!r} is not in the key")
            text = (row["rating"] or "").strip()
            if not text:
                continue
            rating = parse_rating(text)
            model = key[sheet]
            if row["slot"] == OUTFIT:
                outfit[model][sheet.split("_")[0]] = rating
            else:
                slot_ratings[model].append(rating)
    win_rate: dict[str, float | None] = {}
    for first, second in combinations(sorted(outfit), 2):
        shared = outfit[first].keys() & outfit[second].keys()
        wins = sum(
            (outfit[first][n] > outfit[second][n])
            + 0.5 * (outfit[first][n] == outfit[second][n])
            for n in shared
        )
        win_rate[f"{first}|{second}"] = wins / len(shared) if shared else None
    return {
        "mean_outfit": {
            model: mean(list(by_photo.values())) for model, by_photo in outfit.items()
        },
        "mean_slot": {model: mean(values) for model, values in slot_ratings.items()},
        "win_rate": win_rate,
    }
