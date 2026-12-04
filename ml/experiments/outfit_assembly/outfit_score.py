"""Score the geometric person association against the owner's labels, and check it on single-person snaps.

Inputs are the files outfit-build wrote (data.json, predictions.json) and the owner's assignments.json
({garment_id: person index | "nobody" | "unsure"}). Scoring is before dedupe: a garment flagged duplicate counts as
assigned to its person. "unsure" labels are left out of every denominator and counted separately.

Garments are the detected instances plus the pieces of garment masks that were split between people (a piece is
`<parent id>-s<k>`, `split_from` in predictions.json); each piece counts as one individual garment and its
parent does not appear. Paired classes (footwear) are never grouped here, each instance is its own garment.
"""

import json
from pathlib import Path

CLASS_ORDER = (
    "headwear",
    "sunglasses",
    "scarf/tie",
    "top",
    "outer",
    "dress",
    "bag",
    "belt",
    "pants",
    "skirt",
    "shorts",
    "footwear",
)
OUTCOMES = ("correct", "wrong", "missed", "abstain_correct", "assigned_nobody")


class UnfinishedError(ValueError):
    """Some garments have no label yet."""


def load(folder):
    folder = Path(folder)
    return tuple(
        json.loads((folder / name).read_text())
        for name in ("data.json", "predictions.json", "assignments.json")
    )


def _ordered(names):
    return sorted(
        names,
        key=lambda c: (
            CLASS_ORDER.index(c) if c in CLASS_ORDER else len(CLASS_ORDER),
            c,
        ),
    )


def _rate(count, total):
    return count / total if total else None


def _garments(data):
    for snap in data["snaps"]:
        for garment in snap["garments"]:
            yield snap, garment


def _predicted_person(prediction):
    """The person a garment is assigned to before dedupe (a duplicate keeps its person), else None."""
    return (
        prediction["person"]
        if prediction["status"] in ("assigned", "duplicate")
        else None
    )


def _split_pieces(data, predictions):
    """How many of the garments are pieces of a split garment mask."""
    return sum(
        predictions[g["garment_id"]].get("split_from") is not None
        for _, g in _garments(data)
    )


def _validate(data, assignments):
    missing = [
        g["garment_id"]
        for _, g in _garments(data)
        if g["garment_id"] not in assignments
    ]
    if missing:
        raise UnfinishedError(
            f"{len(missing)} garments are not labelled yet: {', '.join(missing)}"
        )
    bad = []
    for snap, garment in _garments(data):
        value = assignments[garment["garment_id"]]
        if value in ("nobody", "unsure"):
            continue
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not 0 <= value < len(snap["people"])
        ):
            bad.append(garment["garment_id"])
    if bad:
        raise ValueError(f"labels that name no person of their snap: {', '.join(bad)}")


def _finish(counts):
    n = counts["n"]
    assigned = counts["correct"] + counts["wrong"] + counts["assigned_nobody"]
    counts["correct_rate"] = _rate(counts["correct"], n)
    counts["wrong_rate"] = _rate(counts["wrong"], n)
    counts["missed_rate"] = _rate(counts["missed"], n)
    counts["abstain_correct_rate"] = _rate(counts["abstain_correct"], n)
    counts["assigned_nobody_rate"] = _rate(counts["assigned_nobody"], n)
    counts["assigned_wrong_rate"] = _rate(
        counts["wrong"] + counts["assigned_nobody"], assigned
    )
    return counts


def _duplicates(data, predictions, assignments):
    kept = {}
    for snap, garment in _garments(data):
        prediction = predictions[garment["garment_id"]]
        if prediction["status"] == "assigned":
            kept[(snap["snap"], garment["class"], prediction["person"])] = garment[
                "garment_id"
            ]
    groups, flagged = {}, 0
    for snap, garment in _garments(data):
        prediction = predictions[garment["garment_id"]]
        if prediction["status"] == "duplicate":
            flagged += 1
            groups.setdefault(
                (snap["snap"], garment["class"], prediction["person"]), []
            ).append(garment["garment_id"])
    report = {
        "flagged": flagged,
        "groups": len(groups),
        "kept_is_owners": 0,
        "owner_kept_several": 0,
        "kept_wrong": 0,
        "none_assigned_to_person": 0,
    }
    for key, dropped in groups.items():
        keeper = kept[key]
        owners = {
            g
            for g in [keeper, *dropped]
            if assignments[g] == key[2] and not isinstance(assignments[g], bool)
        }
        if len(owners) > 1:
            report["owner_kept_several"] += 1
        elif owners == {keeper}:
            report["kept_is_owners"] += 1
        elif owners:
            report["kept_wrong"] += 1
        else:
            report["none_assigned_to_person"] += 1
    return report


def score(data, predictions, assignments):
    """{"classes": {class: counts}, "all": counts, "duplicates": {...}, "split_pieces": int}; raises UnfinishedError if a garment is unlabelled."""
    _validate(data, assignments)
    blank = {"n": 0, "unsure": 0, **dict.fromkeys(OUTCOMES, 0)}
    per_class = {}
    for _, garment in _garments(data):
        counts = per_class.setdefault(garment["class"], dict(blank))
        truth = assignments[garment["garment_id"]]
        if truth == "unsure":
            counts["unsure"] += 1
            continue
        counts["n"] += 1
        person = _predicted_person(predictions[garment["garment_id"]])
        if truth == "nobody":
            counts["assigned_nobody" if person is not None else "abstain_correct"] += 1
        elif person is None:
            counts["missed"] += 1
        else:
            counts["correct" if person == truth else "wrong"] += 1
    total = dict(blank)
    for counts in per_class.values():
        for key in blank:
            total[key] += counts[key]
    return {
        "classes": {c: _finish(per_class[c]) for c in _ordered(per_class)},
        "all": _finish(total),
        "duplicates": _duplicates(data, predictions, assignments),
        "split_pieces": _split_pieces(data, predictions),
    }


def prominent_person(people):
    """Index of the person whose box is the tallest (the lowest index on a tie), None without people."""
    if not people:
        return None
    return max(people, key=lambda p: (p["box"][3] - p["box"][1], -p["index"]))["index"]


def score_single(data, predictions):
    """Per class: garments assigned to the prominent person, to another person (a likely error) or unknown."""
    blank = {"n": 0, "prominent": 0, "other": 0, "unknown": 0}
    per_class = {}
    for snap, garment in _garments(data):
        counts = per_class.setdefault(garment["class"], dict(blank))
        person = _predicted_person(predictions[garment["garment_id"]])
        counts["n"] += 1
        if person is None:
            counts["unknown"] += 1
        else:
            counts[
                "prominent" if person == prominent_person(snap["people"]) else "other"
            ] += 1
    total = dict(blank)
    for counts in per_class.values():
        for key in blank:
            total[key] += counts[key]
    for counts in (*per_class.values(), total):
        for key in ("prominent", "other", "unknown"):
            counts[f"{key}_rate"] = _rate(counts[key], counts["n"])
    return {
        "classes": {c: per_class[c] for c in _ordered(per_class)},
        "all": total,
        "split_pieces": _split_pieces(data, predictions),
    }


def _pct(value):
    return "-" if value is None else f"{100 * value:.1f}%"


def _table(result, columns):
    header = ["class", "n", *(title for title, _ in columns)]
    lines = ["| " + " | ".join(header) + " |", "| --- |" + " --- |" * (len(header) - 1)]
    for name, counts in [*result["classes"].items(), ("all", result["all"])]:
        cells = [str(counts["n"])]
        for _, key in columns:
            cells.append(
                f"{counts[key]} ({_pct(counts[key + '_rate'])})"
                if key != "unsure"
                else str(counts[key])
            )
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return lines


def _split_note(result):
    return (
        f"Garments are detected instances and the pieces of masks split between people ({result['split_pieces']} "
        "pieces in this report); each piece counts as one individual garment, its parent does not, and paired "
        "classes are not grouped."
    )


def write_report(result, path):
    """results/outfit.md plus the same dict as JSON beside it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        ("correct person", "correct"),
        ("WRONG person", "wrong"),
        ("unknown, a person was the truth (missed)", "missed"),
        ("unknown, truth nobody (correct abstain)", "abstain_correct"),
        ("assigned, truth nobody (wrong)", "assigned_nobody"),
        ("unsure (not counted)", "unsure"),
    ]
    lines = [
        "# Outfit assembly: person association against hand labels",
        "",
        'Before dedupe. Percentages are of the labelled garments (n); "unsure" labels are excluded from n.',
        _split_note(result),
        "",
    ]
    lines += _table(result, columns)
    overall = result["all"]
    wrong_text = f"Of the garments assigned to some person, {_pct(overall['assigned_wrong_rate'])} are wrong"
    lines += ["", wrong_text + " (wrong person, or the truth is nobody).", ""]
    dup = result["duplicates"]
    intro = (
        f"{dup['flagged']} garments flagged duplicate in {dup['groups']} groups (same class and person, masks that "
        "overlap: near-identical, or nested in a larger one). Kept garment against the owner's labels:"
    )
    lines += [
        "## Duplicates",
        "",
        intro,
        "",
        f"- kept is the one the owner assigned to that person: {dup['kept_is_owners']}",
        f"- owner assigned several to that person (the dedupe dropped a real second garment): {dup['owner_kept_several']}",
        f"- owner assigned a dropped one instead of the kept one: {dup['kept_wrong']}",
        f"- owner assigned none of the group to that person: {dup['none_assigned_to_person']}",
    ]
    path.write_text("\n".join(lines) + "\n")
    path.with_suffix(".json").write_text(json.dumps(result, indent=2))


def write_single_report(result, path):
    """results/outfit-single.md plus JSON: no human labels; the prominent person is the one with the tallest box."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        ("assigned to the prominent person", "prominent"),
        ("assigned to another person (likely error)", "other"),
        ("unknown", "unknown"),
    ]
    lines = [
        "# Outfit assembly: single-person check",
        "",
        "Snaps with one prominent person, no labels. Prominent = the person with the tallest box. Before dedupe.",
        _split_note(result),
        "",
    ]
    lines += _table(result, columns)
    path.write_text("\n".join(lines) + "\n")
    path.with_suffix(".json").write_text(json.dumps(result, indent=2))
