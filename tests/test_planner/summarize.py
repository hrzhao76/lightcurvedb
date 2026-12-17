"""
Summarize result JSON files as Markdown tables.

    python summarize.py results/<run>/ > summary.md
    python summarize.py results/run1 results/run2 -o summary.md

Reads every read_*.json, write_*.json and cold_*.json under the given folders
(the newest file wins when a scenario and size appear twice) and prints, per
data size: read times before and after the plan switch, the plan the switch
leads to, index sizes, daily write times, and cold-cache reads.
"""

import argparse
import json
import sys
from pathlib import Path

FUNCS = {
    "get_instrument_lightcurve": "instrument",
    "get_frequency_lightcurve": "frequency",
}
MB = 2**20


def load(paths):
    reads, writes, colds = {}, {}, {}
    for root in paths:
        root = Path(root)
        files = [root] if root.is_file() else sorted(root.rglob("*.json"))
        for f in files:
            try:
                d = json.loads(f.read_text())
            except (json.JSONDecodeError, UnicodeDecodeError):
                continue
            if not isinstance(d, dict):
                continue
            stamp = d.get("meta", {}).get("started_at", "")
            if d.get("kind") == "read":
                key = (d["n_object"], d["scenario"])
                if key not in reads or stamp > reads[key]["meta"]["started_at"]:
                    reads[key] = d
            elif d.get("kind") == "write":
                key = d["n_object"]
                if key not in writes or stamp > writes[key]["meta"]["started_at"]:
                    writes[key] = d
            elif d.get("kind") == "cold":
                key = (d["n_object"], d["scenario"])
                if key not in colds or stamp > colds[key]["meta"]["started_at"]:
                    colds[key] = d
    return reads, writes, colds


def walk(node):
    yield node
    for child in node.get("Plans", []):
        yield from walk(child)


def plan_summary(plan):
    """'Index Scan on idx_x' for the node that reads flux_measurements."""
    if not plan:
        return "not prepared"
    root = plan["json"][0]["Plan"]
    for node in walk(root):
        if node.get("Relation Name") == "flux_measurements":
            kind = node["Node Type"]
            if node.get("Parallel Aware"):
                kind = f"Parallel {kind}"
            if node.get("Scan Direction") == "Backward":
                kind += " Backward"
            idx = node.get("Index Name")
            if kind == "Bitmap Heap Scan":
                inner = next(
                    (n.get("Index Name") for n in walk(node) if n.get("Index Name")),
                    None,
                )
                return f"Bitmap on `{inner}`"
            return f"{kind} on `{idx}`" if idx else kind
    return root["Node Type"]


def rows_read(plan):
    if not plan:
        return None
    for node in walk(plan["json"][0]["Plan"]):
        if node.get("Relation Name") == "flux_measurements":
            loops = node.get("Actual Loops", 1)
            removed = node.get("Rows Removed by Filter", 0)
            return round((node.get("Actual Rows", 0) + removed) * loops)
    return None


def read_table(rows, fast):
    out = [
        "| Scenario | instrument 1-{f} | instrument {g}+ | frequency 1-{f} | frequency {g}+ "
        "| generic plans | plan of call {g}+ (instrument / frequency) | rows read (instr / freq) |".format(
            f=fast, g=fast + 1
        ),
        "|---|---:|---:|---:|---:|---|---|---|",
    ]
    for d in rows:
        s = d["summary"]
        cells = []
        for fn in FUNCS:
            before, after = s[fn]["median_before_ms"], s[fn]["median_after_ms"]
            slow = after > 2 * before
            cells += [f"{before:.1f}", f"**{after:.1f}**" if slow else f"{after:.1f}"]
        plans = [d["runs"][0][fn]["plan"] for fn in FUNCS]
        generic = " / ".join(str(s[fn]["generic_plans"]) for fn in FUNCS)
        read = " / ".join(
            f"{r:,}" if r is not None else "-" for r in map(rows_read, plans)
        )
        out.append(
            f"| `{d['scenario']}` | " + " | ".join(cells)
            + f" | {generic} | {plan_summary(plans[0])} / {plan_summary(plans[1])} | {read} |"
        )  # fmt: skip
    return out


def size_table(rows):
    names = sorted(
        {k for d in rows for k in d["relation_sizes"]} - {"flux_measurements"}
    )
    out = [
        "| Scenario | table MB | "
        + " | ".join(f"`{n}`" for n in names)
        + " | all indexes MB |",
        "|---|---:|" + "---:|" * len(names) + "---:|",
    ]
    for d in rows:
        sz = d["relation_sizes"]
        idx = [sz.get(n) for n in names]
        out.append(
            f"| `{d['scenario']}` | {sz['flux_measurements'] / MB:.0f} | "
            + " | ".join(f"{v / MB:.0f}" if v is not None else "" for v in idx)
            + f" | {sum(v for v in idx if v) / MB:.0f} |"
        )
    return out


def write_table(d):
    first = next(iter(d["summary"]))
    out = [
        f"{d['days']} days, mode `{d['mode']}`. Same rows into every copy each day.",
        "",
        f"| Scenario | median ms/day | vs `{first}` | min | max | all indexes after, MB |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, s in d["summary"].items():
        ms = d["ms"][name]
        sizes = d.get("relation_sizes_after", {}).get(name, {})
        idx = sum(v for k, v in sizes.items() if k != "flux_measurements") / MB
        out.append(
            f"| `{name}` | {s['median_ms']:.0f} | {100 * s['vs_first']:+.0f}% "
            f"| {min(ms):.0f} | {max(ms):.0f} | {idx:.0f} |"
        )
    return out


def cold_table(rows):
    out = [
        f"Caches emptied before every timed call; OS page cache: {rows[0]['os_cache']}. "
        "Median of the samples. Pages: read from outside shared buffers.",
        "",
        "| Scenario | Function | call 1: ms | pages | read ms "
        "| call 11: ms | pages | read ms | call 11 plan |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for d in rows:
        for fn, label in FUNCS.items():
            a, b = d["summary"][fn]["first"], d["summary"][fn]["11th"]
            plan = f"{b['generic_plans']}/{b['samples']} generic"
            out.append(
                f"| `{d['scenario']}` | {label} "
                f"| {a['median_ms']:.1f} | {a['median_reads']:,.0f} | {a['median_read_ms']:.1f} "
                f"| {b['median_ms']:.1f} | {b['median_reads']:,.0f} | {b['median_read_ms']:.1f} "
                f"| {plan} |"
            )
    return out


def render(reads, writes, colds=None):
    colds = colds or {}
    out = []
    sizes = sorted({n for n, _ in reads} | set(writes) | {n for n, _ in colds})
    for n in sizes:
        rows = [d for (k, _), d in reads.items() if k == n]
        rows.sort(key=lambda d: d["meta"]["started_at"])  # the order they ran in
        out += [f"## n_object = {n}", ""]
        if rows:
            d0 = rows[0]
            fl = d0["relation_sizes"]["flux_measurements"]
            out += [
                f"{d0['server']['version'].split(',')[0]}. "
                f"{d0['calls']} calls per function per connection, "
                f"{len(d0['runs'])} connections (sources x repeats) per scenario; "
                f"median ms per call. Table: {fl / MB:,.0f} MB. "
                "**Bold**: more than 2x slower after the switch.",
                "",
                "### Reads",
                "",
                *read_table(rows, d0["fast_calls"]),
                "",
                "### Sizes",
                "",
                *size_table(rows),
                "",
            ]
        if n in writes:
            out += ["### Daily writes", "", *write_table(writes[n]), ""]
        crow = [d for (k, _), d in colds.items() if k == n]
        if crow:
            crow.sort(key=lambda d: d["meta"]["started_at"])
            out += ["### Cold cache", "", *cold_table(crow), ""]
    if reads or colds:
        m = next(iter({**reads, **colds}.values()))["meta"]
        out += [
            f"_Data fingerprint `{m['data_fingerprint']}`, git `{m['git_sha']}`, "
            f"host `{m.get('node') or m['host']}`._"
        ]
    return "\n".join(out) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("paths", nargs="+", help="result folders or files")
    p.add_argument("-o", "--output", help="write here instead of stdout")
    args = p.parse_args()
    reads, writes, colds = load(args.paths)
    if not reads and not writes and not colds:
        sys.exit(f"no result JSON found in {args.paths}")
    text = render(reads, writes, colds)
    if args.output:
        Path(args.output).write_text(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
