"""Attribute labels for the Myntra catalog, read from the per-product style JSONs (metadata only, no images, no models).

One record per style JSON: id, article type, our class (catalog.ARTICLE_TYPE_TO_CLASS), the normalised colour family
and the v1 attributes (pattern, sleeve length, neck, fit, length), each None when missing, 'NA', not in the table, or
not applicable to the class; the raw value used; the product group and its split. Design:
docs/superpowers/specs/2026-12-03-attributes-design.md.

    python attribute_labels.py --root ml/datasets/fashion-product-images-full \
        --out ml/datasets/attribute-labels/labels.jsonl --report ml/experiments/attributes/results/label-stats.md
"""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "embedder_eval"))
from catalog import ARTICLE_TYPE_TO_CLASS

CLASSES = (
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
)
SPLIT_SEED = "attributes-v1"
SPLIT_SHARES = (("train", 0.70), ("val", 0.15), ("test", 0.15))
MISSING = {"", "na", "n/a", "none", "null", "-"}

COLOUR_FAMILY_NAMES = (
    "black",
    "white",
    "grey",
    "navy",
    "blue",
    "green",
    "red",
    "pink",
    "purple",
    "yellow",
    "orange",
    "brown",
    "beige",
    "metallic",
    "multi",
)
COLOUR_FAMILIES = {
    "black": "black",
    "white": "white",
    "off white": "white",
    "cream": "white",
    "grey": "grey",
    "grey melange": "grey",
    "charcoal": "grey",
    "navy blue": "navy",
    "blue": "blue",
    "turquoise blue": "blue",
    "teal": "blue",
    "green": "green",
    "olive": "green",
    "sea green": "green",
    "lime green": "green",
    "fluorescent green": "green",
    "red": "red",
    "maroon": "red",
    "burgundy": "red",
    "pink": "pink",
    "magenta": "pink",
    "rose": "pink",
    "peach": "pink",
    "purple": "purple",
    "lavender": "purple",
    "mauve": "purple",
    "yellow": "yellow",
    "mustard": "yellow",
    "orange": "orange",
    "rust": "orange",
    "brown": "brown",
    "coffee brown": "brown",
    "mushroom brown": "brown",
    "tan": "brown",
    "taupe": "brown",
    "beige": "beige",
    "khaki": "beige",
    "skin": "beige",
    "nude": "beige",
    "silver": "metallic",
    "gold": "metallic",
    "bronze": "metallic",
    "copper": "metallic",
    "steel": "metallic",
    "metallic": "metallic",
    "multi": "multi",
}
PATTERN = {
    "solid": "solid",
    "striped": "striped",
    "checked": "checked",
    "printed": "printed",
    "self design": "other",
    "woven design": "other",
    "embellished": "other",
    "embroidered": "other",
    "washed": "other",
    "colourblocked": "other",
    "dyed": "other",
    "textured": "other",
    "perforations": "other",
}
SLEEVE_LENGTH = {
    "sleeveless": "sleeveless",
    "no sleeves": "sleeveless",
    "short sleeves": "short",
    "three-quarter sleeves": "three_quarter",
    "long sleeves": "long",
}
NECK = {
    "round neck": "round",
    "scoop neck": "round",
    "henley neck": "round",
    "v-neck": "v",
    "polo collar": "collar",
    "shirt collar": "collar",
    "mandarin collar": "collar",
    "spread collar": "collar",
    "slim collar": "collar",
    "cutaway collar": "collar",
    "button-down collar": "collar",
    "stand collar": "collar",
    "shawl collar": "collar",
    "notched lapel": "collar",
    "peter pan collar": "collar",
    "high neck": "high",
    "cowl neck": "high",
    "mock neck": "high",
    "mock collar": "high",
    "strapless": "bare_shoulder",
    "off-shoulder": "bare_shoulder",
    "shoulder straps": "bare_shoulder",
    "halter neck": "bare_shoulder",
    "one shoulder": "bare_shoulder",
    "boat neck": "other",
    "square neck": "other",
    "tie-up neck": "other",
    "keyhole neck": "other",
    "hood": "other",
    "hooded": "other",
}
FIT = {
    "slim fit": "slim",
    "skinny fit": "slim",
    "super skinny fit": "slim",
    "tight fit": "slim",
    "tapered fit": "slim",
    "regular fit": "regular",
    "straight fit": "regular",
    "bootcut": "regular",
    "tailored fit": "regular",
    "loose fit": "loose",
    "loose": "loose",
    "relaxed fit": "loose",
}
LENGTH = {
    "mini": "mini",
    "above knee": "mini",
    "knee length": "knee",
    "midi": "midi",
    "maxi": "maxi",
    "ankle length": "maxi",
}
# attribute -> (raw articleAttributes keys, first present wins; normalisation table)
ATTRIBUTES = {
    "pattern": (("Pattern",), PATTERN),
    "sleeve_length": (("Sleeve Length",), SLEEVE_LENGTH),
    "neck": (("Neck", "Collar"), NECK),
    "fit": (("Fit",), FIT),
    "length": (("Length",), LENGTH),
}
APPLIES = {
    "colour": set(CLASSES),
    "pattern": {"top", "outer", "dress", "pants", "shorts", "skirt"},
    "sleeve_length": {"top", "outer", "dress"},
    "neck": {"top", "dress"},
    "fit": {"pants"},
    "length": {"dress", "skirt"},
}
# raw keys measured for the report's "dropped candidates" table (wherever they are not used above)
CANDIDATE_KEYS = (
    "Pattern",
    "Sleeve Length",
    "Neck",
    "Collar",
    "Fit",
    "Length",
    "Fabric",
    "Material",
    "Print or Pattern Type",
    "Surface Styling",
    "Sleeve Styling",
    "Waist Rise",
    "Ankle Height",
    "Lens Colour",
    "Type",
    "Occasion",
)

_COLOUR_WORDS = re.compile(
    r"\b("
    + "|".join(
        re.escape(c) for c in sorted({*COLOUR_FAMILIES, "navy"}, key=len, reverse=True)
    )
    + r")\b"
)


def is_missing(raw):
    return raw is None or str(raw).strip().lower() in MISSING


def normalise(raw, table):
    """The table's value for raw (case and outer spaces ignored); None when missing or not in the table."""
    if is_missing(raw):
        return None
    return table.get(str(raw).strip().lower())


def colour_family(raw):
    return normalise(raw, COLOUR_FAMILIES)


def name_stem(name):
    """Product name, lower case, with colour words removed, so colour variants of one design share a stem."""
    return " ".join(_COLOUR_WORDS.sub(" ", str(name or "").lower()).split())


def group_key(article_type, name):
    return f"{str(article_type or '').strip().lower()}|{name_stem(name)}"


def split_for(group, seed=SPLIT_SEED):
    """train/val/test for a group, from a hash of the seed and the group key (independent of row order)."""
    digest = hashlib.sha1(f"{seed}:{group}".encode()).hexdigest()
    point = int(digest[:12], 16) / 16**12
    edge = 0.0
    for name, share in SPLIT_SHARES:
        edge += share
        if point < edge:
            return name
    return SPLIT_SHARES[-1][0]


def _article_type(data):
    value = data.get("articleType")
    return value.get("typeName") if isinstance(value, dict) else value


def label_record(data):
    """One labelled record from a style JSON's `data` object."""
    article_type = _article_type(data)
    our_class = ARTICLE_TYPE_TO_CLASS.get(article_type)
    attrs = data.get("articleAttributes") or {}
    raw_colour = None if is_missing(data.get("baseColour")) else data.get("baseColour")
    record = {
        "id": data.get("id"),
        "article_type": article_type,
        "our_class": our_class,
        "colour": colour_family(raw_colour) if our_class in APPLIES["colour"] else None,
    }
    raw = {"colour": raw_colour}
    for name, (keys, table) in ATTRIBUTES.items():
        value = next((attrs[k] for k in keys if not is_missing(attrs.get(k))), None)
        raw[name] = value
        record[name] = normalise(value, table) if our_class in APPLIES[name] else None
    group = group_key(article_type, data.get("productDisplayName"))
    record.update(group=group, split=split_for(group), raw=raw)
    return record


def build_labels(root):
    """(records sorted by id, stats) for every style JSON under root/fashion-dataset/styles."""
    base = Path(root) / "fashion-dataset"
    records = []
    stats = {
        "styles": 0,
        "unreadable": 0,
        "class_items": Counter(),
        "candidates": defaultdict(Counter),
        "candidate_values": defaultdict(lambda: defaultdict(Counter)),
    }
    for path in sorted((base / "styles").glob("*.json")):
        stats["styles"] += 1
        try:
            data = json.loads(path.read_text(encoding="utf-8")).get("data") or {}
        except ValueError, OSError:
            stats["unreadable"] += 1
            continue
        if data.get("id") is None:
            data["id"] = int(path.stem) if path.stem.isdigit() else path.stem
        record = label_record(data)
        record["has_image"] = (base / "images" / f"{record['id']}.jpg").is_file()
        records.append(record)
        cls = record["our_class"]
        if cls:
            stats["class_items"][cls] += 1
            attrs = data.get("articleAttributes") or {}
            for key in CANDIDATE_KEYS:
                if not is_missing(attrs.get(key)):
                    stats["candidates"][cls][key] += 1
                    stats["candidate_values"][cls][key][str(attrs[key]).strip()] += 1
    records.sort(key=lambda r: (str(type(r["id"])), r["id"]))
    return records, stats


def _pct(part, whole):
    return f"{100 * part / whole:.1f}%" if whole else "-"


def _top(counter, n=8):
    return (
        ", ".join(f"{value} {count}" for value, count in counter.most_common(n)) or "-"
    )


def _attribute_section(records, name, raw_keys):
    lines = [
        f"## {name}",
        "",
        (
            f"Applies to: {', '.join(c for c in CLASSES if c in APPLIES[name])}. "
            f"Raw key(s): {', '.join(raw_keys)}."
        ),
        "",
        (
            "| class | items | labelled | coverage | raw values | normalised values | majority | majority share "
            "| labelled train/val/test |"
        ),
        "|---|---|---|---|---|---|---|---|---|",
    ]
    tops, unmapped, not_applicable = [], Counter(), Counter()
    for cls in CLASSES:
        rows = [r for r in records if r["our_class"] == cls]
        if cls not in APPLIES[name]:
            dropped = sum(1 for r in rows if r["raw"][name] is not None)
            if dropped:
                not_applicable[cls] = dropped
            continue
        labelled = [r for r in rows if r[name] is not None]
        raw_values = Counter(r["raw"][name] for r in rows if r["raw"][name] is not None)
        values = Counter(r[name] for r in labelled)
        unmapped.update(
            r["raw"][name]
            for r in rows
            if r["raw"][name] is not None and r[name] is None
        )
        majority, top_count = values.most_common(1)[0] if values else ("-", 0)
        by_split = Counter(r["split"] for r in labelled)
        lines.append(
            f"| {cls} | {len(rows)} | {len(labelled)} | {_pct(len(labelled), len(rows))} | {len(raw_values)} "
            f"| {len(values)} | {majority} | {_pct(top_count, len(labelled))} "
            f"| {by_split['train']}/{by_split['val']}/{by_split['test']} |"
        )
        tops.append(f"| {cls} | {_top(values)} | {_top(raw_values, 6)} |")
    lines += [
        "",
        "| class | normalised values | top raw values |",
        "|---|---|---|",
        *tops,
        "",
    ]
    lines.append(
        "Raw values with no family (left unlabelled): "
        + (_top(unmapped, 20) if unmapped else "none")
        + "."
    )
    if name != "colour":
        lines.append(
            "Raw labels on classes where the attribute does not apply (dropped): "
            + (", ".join(f"{c} {n}" for c, n in not_applicable.most_common()) or "none")
            + "."
        )
    return lines + [""]


def report(records, stats):
    """Markdown statistics of the labels (aggregate numbers only)."""
    mapped = [r for r in records if r["our_class"]]
    groups = defaultdict(set)
    group_sizes = Counter()
    for r in records:
        groups[r["group"]].add(r["split"])
        group_sizes[r["group"]] += 1
    spanning = sum(1 for s in groups.values() if len(s) > 1)
    lines = [
        "# Attribute labels: Myntra catalog statistics",
        "",
        (
            "Written by `ml/experiments/attributes/attribute_labels.py` from the style JSONs (metadata only). "
            "Design: `docs/superpowers/specs/2026-12-03-attributes-design.md`."
        ),
        "",
        (
            f"Style JSONs: {stats['styles']}; unreadable: {stats['unreadable']}; records: {len(records)}; "
            f"in our 12 classes: {len(mapped)} (with an image file: {sum(r.get('has_image', False) for r in mapped)})."
        ),
        "",
        "## Splits",
        "",
        (
            f"Seed `{SPLIT_SEED}`, shares {', '.join(f'{n} {s:.0%}' for n, s in SPLIT_SHARES)} by group "
            "(article type + product name without colour words)."
        ),
        "",
        "| split | items | items in our classes | groups | groups in our classes |",
        "|---|---|---|---|---|",
    ]
    mapped_groups = {r["group"] for r in mapped}
    for split, _ in SPLIT_SHARES:
        in_split = [r for r in records if r["split"] == split]
        lines.append(
            f"| {split} | {len(in_split)} | {sum(1 for r in in_split if r['our_class'])} "
            f"| {len({r['group'] for r in in_split})} "
            f"| {len({r['group'] for r in in_split if r['group'] in mapped_groups})} |"
        )
    singles = sum(1 for n in group_sizes.values() if n == 1)
    lines += [
        "",
        (
            f"Groups: {len(groups)} ({len(mapped_groups)} in our classes); single-item groups: {singles}; "
            f"largest: {', '.join(str(n) for _, n in group_sizes.most_common(5))}; "
            f"groups spanning more than one split: {spanning}."
        ),
        "",
        "| class | items | train | val | test | groups |",
        "|---|---|---|---|---|---|",
    ]
    for cls in CLASSES:
        rows = [r for r in records if r["our_class"] == cls]
        by_split = Counter(r["split"] for r in rows)
        lines.append(
            f"| {cls} | {len(rows)} | {by_split['train']} | {by_split['val']} | {by_split['test']} "
            f"| {len({r['group'] for r in rows})} |"
        )
    families = Counter(r["colour"] for r in mapped if r["colour"])
    raw_by_family = defaultdict(Counter)
    for r in mapped:
        if r["colour"]:
            raw_by_family[r["colour"]][r["raw"]["colour"]] += 1
    lines += [
        "",
        "## Colour families",
        "",
        (
            f"Items in our classes with a family: {sum(families.values())} of "
            f"{len(mapped)}."
        ),
        "",
        "| family | items | share | raw values |",
        "|---|---|---|---|",
    ]
    for family in COLOUR_FAMILY_NAMES:
        lines.append(
            f"| {family} | {families[family]} | {_pct(families[family], sum(families.values()))} "
            f"| {_top(raw_by_family[family], 10)} |"
        )
    lines += ["", "### Colour per class"] + _attribute_section(
        records, "colour", ("baseColour",)
    )[1:]
    for name, (keys, _) in ATTRIBUTES.items():
        lines += _attribute_section(records, name, keys)
    used = {
        (key, cls)
        for name, (keys, _) in ATTRIBUTES.items()
        for key in keys
        for cls in APPLIES[name]
    }
    lines += [
        "## Dropped candidates",
        "",
        "Raw attribute keys not used for a class (outside the v1 scope), with their coverage in that class.",
        "",
        "| key | class | labelled | coverage | top raw values |",
        "|---|---|---|---|---|",
    ]
    class_items = stats.get("class_items", {})
    for key in CANDIDATE_KEYS:
        for cls in CLASSES:
            count = stats.get("candidates", {}).get(cls, {}).get(key, 0)
            if count and (key, cls) not in used:
                values = (
                    stats.get("candidate_values", {}).get(cls, {}).get(key, Counter())
                )
                lines.append(
                    f"| {key} | {cls} | {count} | {_pct(count, class_items.get(cls, 0))} | {_top(values, 5)} |"
                )
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", required=True, help="dataset folder holding fashion-dataset/styles"
    )
    parser.add_argument("--out", required=True, help="labels.jsonl to write")
    parser.add_argument("--report", required=True, help="markdown statistics to write")
    args = parser.parse_args(argv)
    records, stats = build_labels(args.root)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        handle.writelines(
            json.dumps(record, ensure_ascii=False) + "\n" for record in records
        )
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report(records, stats), encoding="utf-8")
    print(f"{len(records)} records -> {out}; report -> {report_path}")


if __name__ == "__main__":
    main()
