"""Score the two segmentation strategies against the owner's presence labels.

Inputs are the files presence-build wrote (data.json, predictions.json) and the owner's labels.json
({snap: {"people": {"0": {"classes", "confirmed", "unsure"}}, "undetected": {"classes", "confirmed"}}}).

The 11 images were chosen where the strategies disagree most, so the numbers compare the strategies on contested cases;
they are not an absolute accuracy. For each strategy, over (person, class) pairs of the detected people, the prediction
is the class set of garments the strategy assigned to that person (garments it left unassigned count for neither side).
People flagged unsure are left out of every count and counted apart. Classes listed under "not detected" (worn by people
the detector missed) are false negatives for both strategies; they are included in the false negatives and in the support,
and shown apart as `fn_undetected`. A snap's F1 is 2tp / (2tp + fp + fn), taken as 1 when it has no pair at all.
"""

import json
from pathlib import Path

CLASS_ORDER = ("headwear", "sunglasses", "scarf/tie", "top", "outer", "dress", "bag", "belt", "pants", "skirt",
               "shorts", "footwear")
STRATEGIES = ("whole", "person_first")
SMALL_SAMPLE = 10  # classes with fewer labelled (person, class) pairs are marked small-sample
_EPS = 1e-9


class UnfinishedError(ValueError):
    """Some people or "not detected" entries have no answer yet."""


def _done(entry, may_be_unsure=True):
    return bool(entry) and (bool(entry.get("classes")) or bool(entry.get("confirmed"))
                            or (may_be_unsure and bool(entry.get("unsure"))))


def unfinished(data, labels):
    """["snap 7 person 1", "snap 7 not detected", ...] for what has no answer: a person is finished when confirmed, with
    at least one class or flagged unsure; "not detected" when confirmed or with at least one class."""
    missing = []
    for snap in data["snaps"]:
        given = labels.get(snap["snap"], {})
        for person in snap["people"]:
            if not _done(given.get("people", {}).get(str(person["index"]))):
                missing.append(f"snap {snap['snap']} person {person['index']}")
        if not _done(given.get("undetected"), may_be_unsure=False):
            missing.append(f"snap {snap['snap']} not detected")
    return missing


def _rate(numerator, denominator):
    return numerator / denominator if denominator else None


def _f1(tp, fp, fn):
    return 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None


def _summary(tp, fp, fn):
    return {"tp": tp, "fp": fp, "fn": fn, "precision": _rate(tp, tp + fp), "recall": _rate(tp, tp + fn), "f1": _f1(tp, fp, fn)}


def score(data, predictions, labels):
    """The report dict; raises UnfinishedError naming what is unfinished."""
    missing = unfinished(data, labels)
    if missing:
        raise UnfinishedError(f"{len(missing)} unfinished, label them first: {', '.join(missing)}")
    classes = list(data["classes"])
    counts = {st: {c: {"tp": 0, "fp": 0, "fn": 0, "fn_undetected": 0} for c in classes} for st in STRATEGIES}
    snap_counts = {st: {} for st in STRATEGIES}
    support = dict.fromkeys(classes, 0)
    undetected = dict.fromkeys(classes, 0)
    scored = unsure = 0
    for snap in data["snaps"]:
        name = snap["snap"]
        given = labels[name]
        for st in STRATEGIES:
            snap_counts[st][name] = [0, 0, 0]
        for person in snap["people"]:
            entry = given["people"][str(person["index"])]
            if entry.get("unsure"):
                unsure += 1
                continue
            scored += 1
            truth = set(entry["classes"])
            for c in truth:
                support[c] += 1
            for st in STRATEGIES:
                predicted = set(predictions[name][st].get(str(person["index"]), []))
                for c in classes:
                    key = "tp" if c in predicted and c in truth else "fp" if c in predicted else "fn" if c in truth else None
                    if key:
                        counts[st][c][key] += 1
                        snap_counts[st][name][["tp", "fp", "fn"].index(key)] += 1
        for c in given["undetected"]["classes"]:
            support[c] += 1
            undetected[c] += 1
            for st in STRATEGIES:
                counts[st][c]["fn"] += 1
                counts[st][c]["fn_undetected"] += 1
                snap_counts[st][name][2] += 1
    strategies = {}
    for st in STRATEGIES:
        cells = {c: {**_summary(counts[st][c]["tp"], counts[st][c]["fp"], counts[st][c]["fn"]),
                     "fn_undetected": counts[st][c]["fn_undetected"], "support": support[c],
                     "small_sample": support[c] < SMALL_SAMPLE} for c in classes}
        total = [sum(counts[st][c][k] for c in classes) for k in ("tp", "fp", "fn")]
        strategies[st] = {"classes": cells, "micro": _summary(*total)}
    rows = []
    for snap in data["snaps"]:
        name = snap["snap"]
        f1 = {st: 1.0 if _f1(*snap_counts[st][name]) is None else _f1(*snap_counts[st][name]) for st in STRATEGIES}
        difference = f1["person_first"] - f1["whole"]
        winner = "tie" if abs(difference) < _EPS else "person_first" if difference > 0 else "whole"
        rows.append({"snap": name, "whole_f1": f1["whole"], "person_first_f1": f1["person_first"],
                     "difference": difference, "winner": winner})
    paired = {"snaps": rows, "person_first_wins": sum(r["winner"] == "person_first" for r in rows),
              "whole_wins": sum(r["winner"] == "whole" for r in rows), "ties": sum(r["winner"] == "tie" for r in rows),
              "mean_difference": sum(r["difference"] for r in rows) / len(rows) if rows else None}
    return {"snaps": len(data["snaps"]), "people_scored": scored, "unsure_people": unsure,
            "missed_undetected": {"total": sum(undetected.values()),
                                  "by_class": {c: n for c, n in undetected.items() if n}},
            "strategies": strategies, "paired": paired}


def _num(value, digits=3):
    return "-" if value is None else f"{value:.{digits}f}"


def _ordered(names):
    return sorted(names, key=lambda c: (CLASS_ORDER.index(c) if c in CLASS_ORDER else len(CLASS_ORDER), c))


def format_report(result):
    a, b = (result["strategies"][st] for st in STRATEGIES)
    paired, missed = result["paired"], result["missed_undetected"]
    lines = [
        "# Presence labels: whole (A) against person_first (B)", "",
        (f"The {result['snaps']} images were chosen where the strategies disagree most, so these numbers compare the "
         "strategies on contested cases; they are not an absolute accuracy."), "",
        (f"{result['people_scored']} detected people scored; {result['unsure_people']} flagged \"can't tell\" and left out "
         "of every count. A (person, class) pair is a true positive when the person wears the class and the strategy assigned "
         "it to them; garments a strategy left unassigned count for neither side."), "",
        (f"Classes worn by people the detector missed ({missed['total']}, "
         f"{', '.join(f'{c} {n}' for c, n in missed['by_class'].items()) or 'none'}) were missed because the person was not "
         "detected: they are false negatives for both strategies and are included in the fn column."), "",
        "## Per class", "",
        ("| class | labelled pairs | A tp | A fp | A fn | A prec | A rec | A F1 | B tp | B fp | B fn | B prec | B rec | B F1 | "
         "fn, not detected |"),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for c in _ordered(a["classes"]):
        ca, cb = a["classes"][c], b["classes"][c]
        mark = " (small sample)" if ca["small_sample"] else ""
        lines.append(f"| {c}{mark} | {ca['support']} | {ca['tp']} | {ca['fp']} | {ca['fn']} | {_num(ca['precision'])} | "
                     f"{_num(ca['recall'])} | {_num(ca['f1'])} | {cb['tp']} | {cb['fp']} | {cb['fn']} | "
                     f"{_num(cb['precision'])} | {_num(cb['recall'])} | {_num(cb['f1'])} | {ca['fn_undetected']} |")
    lines += ["", f"Small sample: fewer than {SMALL_SAMPLE} labelled pairs.", "", "## Overall (micro)", "",
              "| strategy | tp | fp | fn | precision | recall | F1 |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for label, m in (("A whole", a["micro"]), ("B person_first", b["micro"])):
        lines.append(f"| {label} | {m['tp']} | {m['fp']} | {m['fn']} | {_num(m['precision'])} | {_num(m['recall'])} | "
                     f"{_num(m['f1'])} |")
    lines += ["", "## Paired comparison over snaps", "",
              "| snap | A F1 | B F1 | B minus A | winner |", "| --- | --- | --- | --- | --- |"]
    for r in paired["snaps"]:
        winner = {"whole": "A", "person_first": "B", "tie": "tie"}[r["winner"]]
        lines.append(f"| {r['snap']} | {_num(r['whole_f1'])} | {_num(r['person_first_f1'])} | {r['difference']:+.3f} | {winner} |")
    lines += ["", (f"B wins {paired['person_first_wins']}, A wins {paired['whole_wins']}, ties {paired['ties']}; "
                   f"mean F1 difference (B minus A) {_num(paired['mean_difference'])}.")]
    return "\n".join(lines) + "\n"


def write_report(result, out):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(format_report(result))
    out.with_suffix(".json").write_text(json.dumps(result, indent=2))
