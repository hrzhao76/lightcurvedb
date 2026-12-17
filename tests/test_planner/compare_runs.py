"""
Compare repeats of the same benchmark: how much do results move between runs?

    python compare_runs.py results/local/run1 results/local/run2 ... [-o out.md]

Each folder is one run (as written by entrypoint.sh or run.sh). For every data size,
scenario and function it shows the median time of calls 11+ in each run and the
spread (largest / smallest - 1); then the same for each scenario's time relative to
`baseline` of the same run, which is what the conclusions use. Writes are compared
by their cost relative to the first scenario of each run.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

FUNCS = {
    "get_instrument_lightcurve": "instrument",
    "get_frequency_lightcurve": "frequency",
}


def load(run: Path):
    reads, writes = {}, {}
    for f in sorted(run.glob("*.json")):  # sorted by time stamp: newest wins
        d = json.loads(f.read_text())
        if d.get("kind") == "write":
            writes[d["n_object"]] = d
        elif d.get("kind") == "read":
            reads[(d["n_object"], d["scenario"])] = d
    return reads, writes


def spread(values):
    values = [v for v in values if v is not None]
    if len(values) < 2:
        return ""
    return f"{max(values) / min(values) - 1:.0%}"


def cell(v, fmt):
    return "–" if v is None else fmt.format(v)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("runs", nargs="+", type=Path)
    p.add_argument("-o", "--out")
    args = p.parse_args()

    runs = {r.name: load(r) for r in args.runs}
    names = list(runs)
    sizes = sorted({n for reads, _ in runs.values() for n, _ in reads})
    out = [f"# Run-to-run spread: {', '.join(names)}", ""]
    head = "| Scenario | Function | " + " | ".join(names) + " | Spread |"
    rule = "|---|---|" + "---:|" * (len(names) + 1)

    for n in sizes:
        scenarios = []
        for reads, _ in runs.values():
            for m, s in reads:
                if m == n and s not in scenarios:
                    scenarios.append(s)
        scenarios.sort(key=lambda s: s != "baseline")  # baseline first, rest as found
        ms = defaultdict(dict)  # (scenario, func) -> run -> ms
        for run, (reads, _) in runs.items():
            for s in scenarios:
                d = reads.get((n, s))
                for f in FUNCS:
                    ms[(s, f)][run] = d["summary"][f]["median_after_ms"] if d else None

        out += [f"## n_object = {n}", "", "### Reads, calls 11+ (ms)", "", head, rule]
        for (s, f), by_run in ms.items():
            vals = [by_run.get(r) for r in names]
            out.append(f"| {s} | {FUNCS[f]} | " + " | ".join(cell(v, "{:.1f}") for v in vals)
                       + f" | {spread(vals)} |")  # fmt: skip

        out += ["", "### Reads relative to baseline of the same run", "", head, rule]
        for (s, f), by_run in ms.items():
            if s == "baseline":
                continue
            vals = []
            for r in names:
                base = ms[("baseline", f)].get(r)
                v = by_run.get(r)
                vals.append(v / base if v is not None and base else None)
            out.append(f"| {s} | {FUNCS[f]} | " + " | ".join(cell(v, "{:.2f}x") for v in vals)
                       + f" | {spread(vals)} |")  # fmt: skip

        if any(n in w for _, w in runs.values()):
            out += ["", "### Daily writes", "",
                    "| Scenario | " + " | ".join(names) + " |",
                    "|---|" + "---:|" * len(names)]  # fmt: skip
            wscen = []
            for _, w in runs.values():
                for s in w.get(n, {}).get("summary", {}):
                    if s not in wscen:
                        wscen.append(s)
            for s in wscen:
                cells = []
                for r in names:
                    summ = runs[r][1].get(n, {}).get("summary", {}).get(s)
                    if not summ:
                        cells.append("–")
                    elif summ["vs_first"] == 0:
                        cells.append(f"{summ['median_ms']:,.0f} ms")
                    else:
                        cells.append(f"{summ['vs_first']:+.0%}")
                out.append(f"| {s} | " + " | ".join(cells) + " |")
        out.append("")

    text = "\n".join(out)
    if args.out:
        Path(args.out).write_text(text)
    print(text)


if __name__ == "__main__":
    main()
