"""Score the two segmentation strategies against the owner's presence labels.

Inputs are the files presence-build wrote (data.json, predictions.json) and the owner's labels.json
({snap: {"people": {"0": {"classes", "confirmed", "unsure"}}, "undetected": {"classes", "confirmed"}}}).

With a single folder, the images were chosen where the strategies disagree most, so the numbers compare the strategies on
contested cases; they are not an absolute accuracy. With several folders (batches) that together hold every multi-person
photo, the union is not selected by disagreement, the report adds a per-batch micro table, and the folders' snap ids must
be disjoint. From 15 snaps the paired comparison adds a bootstrap (10,000 resamples over snaps, fixed seed) of the mean F1
difference. When the union holds both single-person and multi-person snaps (or presence-build recorded each snap's
`subset` in predictions.json), a stratified section reports the two strata separately, with no weighting between them.
For each strategy, over (person, class) pairs of the detected people, the prediction
is the class set of garments the strategy assigned to that person (garments it left unassigned count for neither side).
People flagged unsure are left out of every count and counted apart. Classes listed under "not detected" (worn by people
the detector missed) are false negatives for both strategies; they are included in the false negatives and in the support,
and shown apart as `fn_undetected`. A snap's F1 is 2tp / (2tp + fp + fn), taken as 1 when it has no pair at all.
"""

import json
import random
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
STRATEGIES = ("whole", "person_first")
BOOTSTRAP_RESAMPLES = 10000
BOOTSTRAP_SEED = 20261203
BOOTSTRAP_MIN_SNAPS = 15  # the paired bootstrap is reported from this many snaps
SMALL_SAMPLE = (
    10  # classes with fewer labelled (person, class) pairs are marked small-sample
)
_EPS = 1e-9


class UnfinishedError(ValueError):
    """Some people or "not detected" entries have no answer yet."""


def _done(entry, may_be_unsure=True):
    return bool(entry) and (
        bool(entry.get("classes"))
        or bool(entry.get("confirmed"))
        or (may_be_unsure and bool(entry.get("unsure")))
    )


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
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": _rate(tp, tp + fp),
        "recall": _rate(tp, tp + fn),
        "f1": _f1(tp, fp, fn),
    }


def score(data, predictions, labels):
    """The report dict; raises UnfinishedError naming what is unfinished."""
    missing = unfinished(data, labels)
    if missing:
        raise UnfinishedError(
            f"{len(missing)} unfinished, label them first: {', '.join(missing)}"
        )
    classes = list(data["classes"])
    counts = {
        st: {c: {"tp": 0, "fp": 0, "fn": 0, "fn_undetected": 0} for c in classes}
        for st in STRATEGIES
    }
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
                    key = (
                        "tp"
                        if c in predicted and c in truth
                        else "fp"
                        if c in predicted
                        else "fn"
                        if c in truth
                        else None
                    )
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
        cells = {
            c: {
                **_summary(
                    counts[st][c]["tp"], counts[st][c]["fp"], counts[st][c]["fn"]
                ),
                "fn_undetected": counts[st][c]["fn_undetected"],
                "support": support[c],
                "small_sample": support[c] < SMALL_SAMPLE,
            }
            for c in classes
        }
        total = [sum(counts[st][c][k] for c in classes) for k in ("tp", "fp", "fn")]
        strategies[st] = {"classes": cells, "micro": _summary(*total)}
    rows = []
    for snap in data["snaps"]:
        name = snap["snap"]
        f1 = {
            st: 1.0
            if _f1(*snap_counts[st][name]) is None
            else _f1(*snap_counts[st][name])
            for st in STRATEGIES
        }
        difference = f1["person_first"] - f1["whole"]
        winner = (
            "tie"
            if abs(difference) < _EPS
            else "person_first"
            if difference > 0
            else "whole"
        )
        rows.append(
            {
                "snap": name,
                "whole_f1": f1["whole"],
                "person_first_f1": f1["person_first"],
                "difference": difference,
                "winner": winner,
            }
        )
    differences = [r["difference"] for r in rows]
    paired = {
        "snaps": rows,
        "person_first_wins": sum(r["winner"] == "person_first" for r in rows),
        "whole_wins": sum(r["winner"] == "whole" for r in rows),
        "ties": sum(r["winner"] == "tie" for r in rows),
        "mean_difference": sum(differences) / len(rows) if rows else None,
    }
    if len(rows) >= BOOTSTRAP_MIN_SNAPS:
        low, high = bootstrap_interval(differences)
        paired["bootstrap"] = {
            "resamples": BOOTSTRAP_RESAMPLES,
            "seed": BOOTSTRAP_SEED,
            "low": low,
            "high": high,
        }
    return {
        "snaps": len(data["snaps"]),
        "people_scored": scored,
        "unsure_people": unsure,
        "missed_undetected": {
            "total": sum(undetected.values()),
            "by_class": {c: n for c, n in undetected.items() if n},
        },
        "strategies": strategies,
        "paired": paired,
    }


def bootstrap_interval(values, resamples=BOOTSTRAP_RESAMPLES, seed=BOOTSTRAP_SEED):
    """(low, high): the 95% percentile interval of the mean of `values` over `resamples` resamples with replacement,
    from a private seeded generator (the global random state is untouched)."""
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(rng.choices(values, k=n)) / n for _ in range(resamples))
    return means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]


def merge(datas, predictions, labels):
    """One data, predictions and labels from sequences of each (snap ids assumed disjoint)."""
    data = {
        "classes": list(datas[0]["classes"]),
        "snaps": [s for d in datas for s in d["snaps"]],
    }
    return (
        data,
        {k: v for p in predictions for k, v in p.items()},
        {k: v for lab in labels for k, v in lab.items()},
    )


SUBSETS = ("multi", "single")
STRATUM_NAMES = {"multi": "multi-person", "single": "single-person"}


def snap_subsets(predictions, people=None):
    """({snap: "multi"|"single"}, {source: count}): the subset recorded in predictions.json when present, else from
    `people` ({snap id as text: subset}, people.jsonl) when it lists the snap, else by the snap id pattern, which says multi:
    the folders built before the field existed hold only multi-person snaps (numeric OCEANS ids and ern-* extras)."""
    subsets, sources = {}, {}
    for snap, entry in predictions.items():
        if "subset" in entry:
            subsets[snap], source = entry["subset"], "recorded"
        elif people and snap in people:
            subsets[snap], source = people[snap], "people.jsonl"
        else:
            subsets[snap], source = "multi", "snap id pattern"
        if subsets[snap] not in SUBSETS:
            raise ValueError(
                f"snap {snap}: subset {subsets[snap]!r} is neither 'single' nor 'multi'"
            )
        sources[source] = sources.get(source, 0) + 1
    return subsets, sources


def _stratum(data, predictions, labels, snaps):
    part = score(
        {
            "classes": data["classes"],
            "snaps": [s for s in data["snaps"] if s["snap"] in snaps],
        },
        predictions,
        labels,
    )
    return {
        "snaps": part["snaps"],
        **{st: part["strategies"][st]["micro"] for st in STRATEGIES},
        "paired": part["paired"],
    }


def score_batches(batches, people=None):
    """Score the union of [(label, data, predictions, labels), ...]; raises ValueError when a snap id is in two batches.
    More than one batch adds result["batches"]: per batch, the label, snap count and micro summary of each strategy.
    `people` ({snap id: subset}, people.jsonl) is only used for folders without a recorded subset. result["strata"] (when
    both strata are present or a subset was recorded) holds per stratum the snap count, micro summaries and paired
    comparison, and "source": how many snaps had their subset recorded, read from people.jsonl or inferred by id pattern."""
    seen = {}
    for label, data, _, _ in batches:
        for snap in data["snaps"]:
            if snap["snap"] in seen:
                raise ValueError(
                    f"snap {snap['snap']} is in both {seen[snap['snap']]} and {label}: "
                    "the folders must hold different snaps"
                )
            seen[snap["snap"]] = label
    data, predictions, labels = merge(*zip(*(b[1:] for b in batches), strict=True))
    result = score(data, predictions, labels)
    subsets, sources = snap_subsets(predictions, people)
    present = {s for s in subsets.values()}
    if len(present) > 1 or "recorded" in sources:
        result["strata"] = {
            name: _stratum(
                data, predictions, labels, {k for k, v in subsets.items() if v == name}
            )
            for name in SUBSETS
            if name in present
        }
        result["strata"]["source"] = sources
    if len(batches) > 1:
        result["batches"] = []
        for label, data, predictions, labels in batches:
            part = score(data, predictions, labels)
            result["batches"].append(
                {
                    "label": str(label),
                    "snaps": part["snaps"],
                    **{st: part["strategies"][st]["micro"] for st in STRATEGIES},
                }
            )
    return result


def _num(value, digits=3):
    return "-" if value is None else f"{value:.{digits}f}"


def _ordered(names):
    return sorted(
        names,
        key=lambda c: (
            CLASS_ORDER.index(c) if c in CLASS_ORDER else len(CLASS_ORDER),
            c,
        ),
    )


def _stratified_lines(result):
    strata = result["strata"]
    origin = {
        "recorded": "recorded by presence-build",
        "people.jsonl": "inferred from people.jsonl",
        "snap id pattern": "inferred from the snap id pattern (the older folders hold only multi-person snaps: "
        "numeric OCEANS ids and ern-* extras)",
    }
    lines = [
        "",
        "## Stratified: multi-person and single-person snaps",
        "",
        (
            "The strata are reported separately and no weighting between them is applied: the union row is the plain pooled "
            "count over all snaps, so it depends on how many snaps each stratum holds."
        ),
        "",
        "Subset of each snap: "
        + "; ".join(f"{n} {origin[k]}" for k, n in strata["source"].items())
        + ".",
    ]
    for name in SUBSETS:
        if name not in strata:
            continue
        stratum, paired = strata[name], strata[name]["paired"]
        lines += [
            "",
            f"### {STRATUM_NAMES[name].capitalize()} snaps ({stratum['snaps']})",
            "",
            "| strategy | tp | fp | fn | precision | recall | F1 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for label, st in (("A whole", "whole"), ("B person_first", "person_first")):
            m = stratum[st]
            lines.append(
                f"| {label} | {m['tp']} | {m['fp']} | {m['fn']} | {_num(m['precision'])} | {_num(m['recall'])} | "
                f"{_num(m['f1'])} |"
            )
        lines += [
            "",
            (
                f"B wins {paired['person_first_wins']}, A wins {paired['whole_wins']}, ties {paired['ties']}; "
                f"mean F1 difference (B minus A) {_num(paired['mean_difference'])}."
            ),
        ]
        if "bootstrap" in paired:
            boot = paired["bootstrap"]
            lines += [
                (
                    f"Bootstrap 95% interval [{boot['low']:+.3f}, {boot['high']:+.3f}] "
                    f"({boot['resamples']:,} resamples, seed {boot['seed']})."
                )
            ]
        else:
            lines += [
                f"Bootstrap not reported: fewer than {BOOTSTRAP_MIN_SNAPS} snaps."
            ]
    lines += [
        "",
        f"### Union ({result['snaps']} snaps)",
        "",
        "| strategy | tp | fp | fn | precision | recall | F1 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for label, st in (("A whole", "whole"), ("B person_first", "person_first")):
        m = result["strategies"][st]["micro"]
        lines.append(
            f"| {label} | {m['tp']} | {m['fp']} | {m['fn']} | {_num(m['precision'])} | {_num(m['recall'])} | "
            f"{_num(m['f1'])} |"
        )
    return lines


def format_report(result):
    a, b = (result["strategies"][st] for st in STRATEGIES)
    paired, missed = result["paired"], result["missed_undetected"]
    batches = result.get("batches")
    chosen = (
        f"The {result['snaps']} images were chosen where the strategies disagree most, so these numbers compare the "
        "strategies on contested cases; they are not an absolute accuracy."
    )
    if batches:
        chosen = (
            f"The {result['snaps']} images come from {len(batches)} batches; the batches together cover every "
            "multi-person photo we have, so the union is not selected by disagreement."
        )
    if "single" in result.get("strata", {}):
        chosen = (
            f"The {result['snaps']} images are the multi-person photos we have (if any) and a random draw of "
            "single-person photos, reported separately below; none is selected by disagreement."
        )
    lines = [
        "# Presence labels: whole (A) against person_first (B)",
        "",
        chosen,
        "",
        (
            f'{result["people_scored"]} detected people scored; {result["unsure_people"]} flagged "can\'t tell" and left out '
            "of every count. A (person, class) pair is a true positive when the person wears the class and the strategy assigned "
            "it to them; garments a strategy left unassigned count for neither side."
        ),
        "",
        (
            f"Classes worn by people the detector missed ({missed['total']}, "
            f"{', '.join(f'{c} {n}' for c, n in missed['by_class'].items()) or 'none'}) were missed because the person was not "
            "detected: they are false negatives for both strategies and are included in the fn column."
        ),
        "",
        "## Per class",
        "",
        (
            "| class | labelled pairs | A tp | A fp | A fn | A prec | A rec | A F1 | B tp | B fp | B fn | B prec | B rec | B F1 | "
            "fn, not detected |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for c in _ordered(a["classes"]):
        ca, cb = a["classes"][c], b["classes"][c]
        mark = " (small sample)" if ca["small_sample"] else ""
        lines.append(
            f"| {c}{mark} | {ca['support']} | {ca['tp']} | {ca['fp']} | {ca['fn']} | {_num(ca['precision'])} | "
            f"{_num(ca['recall'])} | {_num(ca['f1'])} | {cb['tp']} | {cb['fp']} | {cb['fn']} | "
            f"{_num(cb['precision'])} | {_num(cb['recall'])} | {_num(cb['f1'])} | {ca['fn_undetected']} |"
        )
    lines += [
        "",
        f"Small sample: fewer than {SMALL_SAMPLE} labelled pairs.",
        "",
        "## Overall (micro)",
        "",
        "| strategy | tp | fp | fn | precision | recall | F1 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for label, m in (("A whole", a["micro"]), ("B person_first", b["micro"])):
        lines.append(
            f"| {label} | {m['tp']} | {m['fp']} | {m['fn']} | {_num(m['precision'])} | {_num(m['recall'])} | "
            f"{_num(m['f1'])} |"
        )
    lines += [
        "",
        "## Paired comparison over snaps",
        "",
        "| snap | A F1 | B F1 | B minus A | winner |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in paired["snaps"]:
        winner = {"whole": "A", "person_first": "B", "tie": "tie"}[r["winner"]]
        lines.append(
            f"| {r['snap']} | {_num(r['whole_f1'])} | {_num(r['person_first_f1'])} | {r['difference']:+.3f} | {winner} |"
        )
    lines += [
        "",
        (
            f"B wins {paired['person_first_wins']}, A wins {paired['whole_wins']}, ties {paired['ties']}; "
            f"mean F1 difference (B minus A) {_num(paired['mean_difference'])}."
        ),
    ]
    if "bootstrap" in paired:
        boot = paired["bootstrap"]
        lines += [
            "",
            (
                f"Bootstrap over snaps ({boot['resamples']:,} resamples, seed {boot['seed']}): mean F1 difference "
                f"(B minus A) {_num(paired['mean_difference'])}, 95% interval [{boot['low']:+.3f}, {boot['high']:+.3f}]."
            ),
        ]
    if "strata" in result:
        lines += _stratified_lines(result)
    if batches:
        lines += [
            "",
            "## Per batch",
            "",
            "| batch | snaps | A precision | A recall | A F1 | B precision | B recall | B F1 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for b in batches:
            a_, b_ = b["whole"], b["person_first"]
            lines.append(
                f"| {b['label']} | {b['snaps']} | {_num(a_['precision'])} | {_num(a_['recall'])} | "
                f"{_num(a_['f1'])} | {_num(b_['precision'])} | {_num(b_['recall'])} | {_num(b_['f1'])} |"
            )
    return "\n".join(lines) + "\n"


def write_report(result, out):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(format_report(result))
    out.with_suffix(".json").write_text(json.dumps(result, indent=2))
