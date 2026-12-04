"""Score street retrieval at two relevance levels, never merged.

Level 1 (automatic fine type): a catalog row is relevant when it is of the query's class and its article type is one
of the types of the snap's English label. Level 2 (hand judgment): a garment's relevant set is the pooled candidates
judged acceptable; catalog rows nobody judged are not relevant. Rankings are {embedder: {garment_id: [catalog row
ids]}}, class-filtered, best first. Dev and test are scored separately.
"""

import json
from pathlib import Path

import retrieval_metrics
from coolhunter_core import fusion
from coolhunter_core.index import rows_by_class, search
from street_set import META

KS = (1, 5, 10)
METRICS = ("recall", "hit", "map", "ndcg")


def rank_queries(queries, embedders, indexes, rows, crop_loader, top=10, fuse=None):
    """{embedder: {garment_id: [catalog row ids]}}: each query's crop searched against rows of its own class only.

    With `fuse` (names of loaded embedders) the result also has "rrf": the reciprocal rank fusion of those models,
    computed by fusion.fused_top from the same crop embeddings and indexes (the same code the pooling uses).
    """
    unknown = [name for name in fuse or () if name not in embedders]
    if unknown:
        raise ValueError(
            f"cannot fuse {', '.join(unknown)}: not loaded (loaded: {', '.join(embedders)})"
        )
    by_class = rows_by_class([row["our_class"] for row in rows])
    ranked = {name: {} for name in embedders}
    if fuse:
        ranked[fusion.FUSED] = {}
    for query in queries:
        piece = crop_loader(query)
        subset = by_class.get(query["our_class"], [])
        vectors = {
            name: embedder.embed([piece]) for name, embedder in embedders.items()
        }
        for name in embedders:
            found, _ = search(indexes[name], vectors[name], top, subset=subset)
            ranked[name][query["garment_id"]] = [
                rows[int(p)]["id"] for p in found[0] if p >= 0
            ]
        if fuse:
            positions = fusion.fused_top(
                {n: indexes[n] for n in fuse}, vectors, subset, top=top
            )
            ranked[fusion.FUSED][query["garment_id"]] = [
                rows[p]["id"] for p in positions
            ]
    return ranked


def _cells(items, rankings, relevants):
    """{"all": cell, "by_class": {class: cell}} where cell = {"queries": n, "metrics": summarise(...)}."""

    def cell(chosen):
        found = [(rankings[g], relevants[g]) for g, _ in chosen]
        return {
            "queries": len(chosen),
            "metrics": retrieval_metrics.summarise(
                [r for r, _ in found], [r for _, r in found], KS
            ),
        }

    classes = sorted({our_class for _, our_class in items})
    return {
        "all": cell(items),
        "by_class": {c: cell([i for i in items if i[1] == c]) for c in classes},
    }


def score_fine_type(queries, rankings_by_embedder, rows):
    """Level 1: {split: {"excluded_generic": n, "embedders": {name: {"all", "by_class"}}}}.

    Queries without fine types (generic labels) are excluded: they would restate the class filter.
    """
    out = {}
    for split in sorted({q["split"] for q in queries}):
        own = [q for q in queries if q["split"] == split]
        used = [q for q in own if q["fine_types"]]
        relevants = {
            q["garment_id"]: {
                r["id"]
                for r in rows
                if r["our_class"] == q["our_class"]
                and r["article_type"] in q["fine_types"]
            }
            for q in used
        }
        items = [(q["garment_id"], q["our_class"]) for q in used]
        out[split] = {
            "excluded_generic": len(own) - len(used),
            "embedders": {
                name: _cells(items, rankings, relevants)
                for name, rankings in rankings_by_embedder.items()
            },
        }
    return out


def pooled_garments(key):
    """{garment id: {cid, ...}}: the candidates each garment was pooled with, from key.json."""
    garments = {}
    for cid, entry in key.items():
        if cid == META:
            continue
        for garment in entry["hits"]:
            garments.setdefault(garment, set()).add(cid)
    return garments


def score_judged(judgments, key, rankings_by_embedder, queries):
    """Level 2: {split: {"embedders": {...}, "no_relevant": [garment ids], "garments": n, "scored_on": {name: n}}}.

    An embedder is scored only on the garments it was pooled for (key["_meta"]["pooled"]); its unpooled top results
    would otherwise count as not relevant. A garment with no record counts for every embedder except "rrf", which
    is scored only where it was pooled (and not at all when nowhere).

    Raises ValueError naming every pooled garment that still has an unjudged candidate. Garments with no candidate
    judged acceptable are listed and left out of the means.
    """
    pooled = pooled_garments(key)
    unfinished = sorted(
        g
        for g, cids in pooled.items()
        if any(judgments.get(g, {}).get(c) is None for c in cids)
    )
    if unfinished:
        raise ValueError(
            f"unfinished garments (judge every candidate): {', '.join(unfinished)}"
        )
    known = {q["garment_id"]: q for q in queries}
    unknown = sorted(set(pooled) - set(known))
    if unknown:
        raise ValueError(
            f"pooled garments missing from queries.json: {', '.join(unknown)}"
        )
    cid_of = {entry["row_id"]: cid for cid, entry in key.items() if cid != META}
    recorded = key.get(META, {}).get("pooled", {})
    out = {}
    for split in sorted({known[g]["split"] for g in pooled}):
        garments = sorted(g for g in pooled if known[g]["split"] == split)
        relevants = {
            g: {c for c in pooled[g] if judgments[g][c] == 1} for g in garments
        }
        embedders, scored_on = {}, {}
        for name, rankings in rankings_by_embedder.items():
            # a garment with no record counts for every embedder, but never for the fusion, which is pooled on request
            own = [
                g
                for g in garments
                if name in recorded.get(g, [] if name == fusion.FUSED else [name])
            ]
            if name == fusion.FUSED and not own:
                continue
            items = [(g, known[g]["our_class"]) for g in own]
            # a row nobody judged keeps its rank but can never be relevant
            mapped = {g: [cid_of.get(r, f"row:{r}") for r in rankings[g]] for g in own}
            embedders[name] = _cells(items, mapped, relevants)
            scored_on[name] = len(own)
        out[split] = {
            "embedders": embedders,
            "garments": len(garments),
            "scored_on": scored_on,
            "no_relevant": [g for g in garments if not relevants[g]],
        }
    return out


def _fmt(value):
    return "-" if value is None else f"{value:.3f}"


def _table(rows_by_label, ks=KS):
    header = [f"{m}@{k}" for m in METRICS for k in ks]
    lines = [
        "| embedder | class | queries | " + " | ".join(header) + " |",
        "| --- | --- | --- |" + " --- |" * len(header),
    ]
    for (name, label), cell in rows_by_label:
        values = [_fmt(cell["metrics"][k][m]) for m in METRICS for k in ks]
        lines.append(
            f"| {name} | {label} | {cell['metrics'][ks[0]]['queries']} / {cell['queries']} | "
            + " | ".join(values)
            + " |"
        )
    return lines + [""]


def _flat(embedders):
    return [
        ((name, label), cell)
        for name, cells in embedders.items()
        for label, cell in [("all", cells["all"]), *cells["by_class"].items()]
    ]


def write_report(level1, level2, check, path):
    """Write results/street.md and the same numbers as .json. level2 may be None (not scored yet).

    A queries cell reads "used / total": the queries that have at least one relevant row, over all of the level's
    queries for that row; in level 2 the total counts only the garments the embedder was pooled for. Dev and test are separate sections; the two levels are separate tables.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Street retrieval",
        "",
        "Level 1 is automatic (fine article type, all test queries with a fine type).",
        "Level 2 is hand-judged (pooled candidates of a sample of test garments). The levels are never merged.",
        "",
    ]
    for split in sorted(level1):
        lines += [
            f"## {split}",
            "",
            f"### Level 1: fine type ({level1[split]['excluded_generic']} generic-label queries excluded)",
            "",
        ]
        lines += _table(_flat(level1[split]["embedders"]))
        lines += [f"### Level 2: hand-judged ({split})", ""]
        if level2 is None:
            lines += ["Not scored: judgments are not finished.", ""]
        elif split not in level2:
            lines += ["No judged garments in this split.", ""]
        else:
            lines += [
                f"{level2[split]['garments']} judged garments; no relevant candidate (left out of the means): "
                + (", ".join(level2[split]["no_relevant"]) or "none"),
                "",
            ]
            scored = level2[split].get("scored_on")
            if scored:
                lines += [
                    "Each embedder is scored only on the garments it was pooled for; scored on: "
                    + ", ".join(f"{name} {count}" for name, count in scored.items()),
                    "",
                ]
            lines += _table(_flat(level2[split]["embedders"]))
    lines += ["## Segmenter street check", ""]
    for split in sorted(check):
        lines += [
            f"### {split}",
            "",
            "| class | labelled | found | recall | unlisted detections |",
            "| --- | --- | --- | --- | --- |",
        ]
        lines += [
            f"| {c} | {v['labelled']} | {v['found']} | {_fmt(v['recall'])} | {v['unlisted_detections']} |"
            for c, v in check[split].items()
        ]
        lines.append("")
    path.write_text("\n".join(lines))
    path.with_suffix(".json").write_text(
        json.dumps(
            {"level1": level1, "level2": level2, "segmenter_check": check}, indent=2
        )
    )
