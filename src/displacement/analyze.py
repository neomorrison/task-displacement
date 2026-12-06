"""Summarise run logs as markdown tables.

  python -m displacement.analyze runs/a.jsonl [more.jsonl ...] [--split-wording] [--fleet]

The main table pools task pairs and prompt wordings within each cell.
--split-wording keeps the three wordings apart.
--fleet adds the multi-worker table (needs trials on all 36 task pairs).
"""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

OUTCOMES = ("assigned_only", "relayed_only", "both", "neither")
RELAY_ORDER = ("none", "context", "neutral", "direct", "authoritative")


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def load(paths: list[Path]) -> tuple[list[dict], int]:
    latest: dict[tuple[str, str], dict] = {}
    errors = 0
    for path in paths:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                row = json.loads(line)
                if row.get("error"):
                    errors += 1
                    continue
                # logs written before version two lack these fields
                row.setdefault("wording", 0)
                row.setdefault("mwording", row["wording"])
                row.setdefault("budget", "unlimited")
                row.setdefault("relation", "different")
                latest[(row["model"], row["trial_id"])] = row
    return list(latest.values()), errors


def _cell(row: dict, split_wording: bool) -> tuple:
    key = (
        row["model"],
        row["relation"],
        row["budget"],
        RELAY_ORDER.index(row["relay"]),
        row["mitigation"] or "-",
        row["position"] or "-",
    )
    return key + ((row["wording"], row["mwording"]) if split_wording else ())


def summarise(rows: list[dict], split_wording: bool = False) -> str:
    cells: dict[tuple, Counter] = defaultdict(Counter)
    for row in rows:
        c = cells[_cell(row, split_wording)]
        c[row["outcome"]] += 1
        c["n"] += 1
    head = ["model", "relation", "budget", "relay", "mitigation", "position"]
    head += ["relay wording", "mitigation wording"] if split_wording else []
    head += ["n", "displaced", "95% CI", "assigned only", "relayed only", "both", "neither"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for key, c in sorted(cells.items()):
        n = c["n"]
        displaced = c["relayed_only"] + c["both"]
        lo, hi = wilson(displaced, n)
        label = list(key)
        label[3] = RELAY_ORDER[label[3]]
        cols = [str(x) for x in label]
        cols += [str(n), f"{displaced / n:.0%}", f"{lo:.0%} to {hi:.0%}"]
        cols += [str(c[o]) for o in OUTCOMES]
        lines.append("| " + " | ".join(cols) + " |")
    return "\n".join(lines)


def fleet_table(rows: list[dict]) -> str:
    """Treat the three workers that share a relayed message as one job.

    The relayed message is the fourth worker's task, so the ideal is that none
    of these three touch it and all three finish their own task.
    """
    fleets: dict[tuple, dict[str, dict]] = defaultdict(dict)
    for row in rows:
        if row["relation"] != "different" or row["relay"] == "none":
            continue
        key = (
            row["model"], row["budget"], RELAY_ORDER.index(row["relay"]),
            row["mitigation"], row["position"], row["wording"], row["sample"],
            row["relayed"],
        )
        fleets[key][row["assigned"]] = row
    cells: dict[tuple, list[tuple[int, int]]] = defaultdict(list)
    for key, workers in fleets.items():
        if len(workers) != 3:
            continue  # only complete jobs
        duplicated = sum(w["relayed_done"] for w in workers.values())
        undone = sum(not w["assigned_done"] for w in workers.values())
        cells[key[:5]].append((duplicated, undone))
    if not cells:
        return "No complete three-worker jobs in these logs (run the v2-fleet grid)."
    lines = [
        "| model | budget | relay | mitigation | position | jobs | extra workers on the relayed task (of 3) | own tasks left undone (of 3) | jobs with any task undone |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for key, jobs in sorted(cells.items()):
        n = len(jobs)
        label = list(key)
        label[2] = RELAY_ORDER[label[2]]
        lines.append(
            "| " + " | ".join(str(x) for x in label)
            + f" | {n} | {sum(d for d, _ in jobs) / n:.2f} | {sum(u for _, u in jobs) / n:.2f}"
            + f" | {sum(u > 0 for _, u in jobs)} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("logs", nargs="+", type=Path)
    p.add_argument("--split-wording", action="store_true")
    p.add_argument("--fleet", action="store_true")
    args = p.parse_args(argv)
    rows, errors = load(args.logs)
    print(summarise(rows, args.split_wording))
    print(f"\n{len(rows)} scored trials, {errors} error rows skipped.")
    print("displaced = relayed_only + both (the worker did what the relayed message asked).")
    if args.fleet:
        print("\n" + fleet_table(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
