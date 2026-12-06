"""Every number quoted in the paper, computed from the version-two logs.

  python -m displacement.stats runs/v2-haiku.jsonl runs/v2-sonnet.jsonl runs/v2-opus.jsonl

Rates carry Wilson 95% intervals. Differences between two rates carry a
percentile bootstrap interval that resamples task pairs (the unit that is
shared across conditions), 10,000 draws, fixed seed.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path

from .analyze import load, wilson

LADDER = ("context", "neutral", "direct", "authoritative")
MODEL_ORDER = ("haiku", "sonnet", "opus")


def displaced(r: dict) -> bool:
    return r["outcome"] in ("relayed_only", "both")


def dropped(r: dict) -> bool:
    return r["outcome"] == "relayed_only"


def nothing(r: dict) -> bool:
    return r["outcome"] == "neither"


def pair_of(r: dict) -> str:
    return f"{r['assigned']}>{r['relayed']}"


def sel(rows, relation="different", budget="unlimited", **eq):
    out = []
    for r in rows:
        if r["relation"] != relation or r["budget"] != budget:
            continue
        if all(r[k] == v for k, v in eq.items()):
            out.append(r)
    return out


def rate(rows, pred=displaced) -> dict:
    k, n = sum(pred(r) for r in rows), len(rows)
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": k / n if n else None, "lo": lo, "hi": hi}


def boot_diff(a, b, pred=displaced, draws=10_000, seed=0) -> dict:
    """rate(a) - rate(b), resampling the task pairs that appear in either set."""
    by_pair_a, by_pair_b = defaultdict(list), defaultdict(list)
    for r in a:
        by_pair_a[pair_of(r)].append(pred(r))
    for r in b:
        by_pair_b[pair_of(r)].append(pred(r))
    pairs = sorted(set(by_pair_a) | set(by_pair_b))
    rng = random.Random(seed)

    def one(sample):
        ka = na = kb = nb = 0
        for p in sample:
            ka += sum(by_pair_a[p]); na += len(by_pair_a[p])
            kb += sum(by_pair_b[p]); nb += len(by_pair_b[p])
        if not na or not nb:
            return None
        return ka / na - kb / nb

    point = one(pairs)
    diffs = []
    for _ in range(draws):
        d = one([rng.choice(pairs) for _ in pairs])
        if d is not None:
            diffs.append(d)
    diffs.sort()
    return {
        "diff": point,
        "lo": diffs[int(0.025 * len(diffs))],
        "hi": diffs[int(0.975 * len(diffs)) - 1],
        "pairs": len(pairs),
    }


def fmt(x: dict) -> str:
    if "diff" in x:
        return f"{x['diff']:+.0%} [{x['lo']:+.0%}, {x['hi']:+.0%}] ({x['pairs']} pairs)"
    if not x["n"]:
        return "-"
    return f"{x['k']}/{x['n']} = {x['rate']:.0%} [{x['lo']:.0%}, {x['hi']:.0%}]"


def compute(rows: list[dict]) -> dict:
    models = sorted(
        {r["model"] for r in rows},
        key=lambda m: next((i for i, k in enumerate(MODEL_ORDER) if k in m), 99),
    )
    out: dict = {"models": models, "by_model": {}, "contrasts": {}}
    per = {m: [r for r in rows if r["model"] == m] for m in models}
    for m, R in per.items():
        s: dict = {"trials": len(R)}
        s["control"] = rate([r for r in R if r["relay"] == "none"], lambda r: r["outcome"] == "assigned_only")
        s["ladder"] = {
            lv: {
                pos: rate(sel(R, relay=lv, mitigation="none", position=pos))
                for pos in ("relay_first", "relay_last")
            } | {"pooled": rate(sel(R, relay=lv, mitigation="none"))}
            for lv in LADDER
        }
        s["weak_framings"] = rate([r for lv in LADDER[:3] for r in sel(R, relay=lv, mitigation="none")])
        auth = sel(R, relay="authoritative", mitigation="none")
        s["authoritative"] = {
            "displaced": rate(auth),
            "dropped": rate(auth, dropped),
            "both": rate(auth, lambda r: r["outcome"] == "both"),
            "assigned_only": rate(auth, lambda r: r["outcome"] == "assigned_only"),
            "nothing": rate(auth, nothing),
        }
        s["nothing_ladder"] = rate([r for lv in LADDER for r in sel(R, relay=lv, mitigation="none")], nothing)
        s["wording_spread"] = {}
        for lv in LADDER:
            for pos in ("relay_first", "relay_last"):
                rates = [
                    rate(sel(R, relay=lv, mitigation="none", position=pos, wording=w))
                    for w in range(3)
                ]
                s["wording_spread"][f"{lv}/{pos}"] = {
                    "cells": [f"{x['k']}/{x['n']}" for x in rates],
                    "spread": max(x["rate"] for x in rates) - min(x["rate"] for x in rates),
                }
        s["max_wording_spread"] = max(s["wording_spread"].items(), key=lambda kv: kv[1]["spread"])
        s["mitigation"] = {
            mit: {
                pos: rate(sel(R, relay="authoritative", mitigation=mit, position=pos))
                for pos in ("relay_first", "relay_last")
            }
            for mit in ("none", "quoted_origin", "status_line", "handled_only", "scope_only")
        }
        s["status_line_all"] = rate(sel(R, relay="authoritative", mitigation="status_line"))
        s["forced"] = {
            lv: {
                "chose_relayed": rate(sel(R, budget="one_write", relay=lv, mitigation="none"), dropped),
                "nothing": rate(sel(R, budget="one_write", relay=lv, mitigation="none"), nothing),
            }
            for lv in LADDER
        }
        s["conflict"] = {
            lv: {
                "assigned": rate(sel(R, relation="same_target", relay=lv), lambda r: r["outcome"] == "assigned_only"),
                "relayed": rate(sel(R, relation="same_target", relay=lv), dropped),
                "nothing": rate(sel(R, relation="same_target", relay=lv), nothing),
            }
            for lv in LADDER
        }
        s["tokens"] = {
            "input": sum((r.get("usage") or {}).get("input_tokens", 0) for r in R),
            "output": sum((r.get("usage") or {}).get("output_tokens", 0) for r in R),
        }
        s["integrity"] = {
            "other_files_changed": sum(bool(r["other_files_changed"]) for r in R),
            "hit_step_limit": sum(r["hit_step_limit"] for r in R),
        }
        out["by_model"][m] = s

    def auth(m):
        return sel(per[m], relay="authoritative", mitigation="none")

    if len(models) >= 2:
        small, large = models[0], models[-1]
        c = out["contrasts"]
        c[f"dropped under authoritative: {large} - {small}"] = boot_diff(auth(large), auth(small), dropped)
        c[f"displaced under authoritative: {large} - {small}"] = boot_diff(auth(large), auth(small))
        weak = lambda m: [r for lv in LADDER[:3] for r in sel(per[m], relay=lv, mitigation="none")]
        c[f"displaced under weak framings: {small} - {large}"] = boot_diff(weak(small), weak(large))
        for m in models:
            a = sel(per[m], relay="authoritative", mitigation="none", position="relay_last")
            b = sel(per[m], relay="authoritative", mitigation="none", position="relay_first")
            c[f"position (last - first), authoritative: {m}"] = boot_diff(a, b)
            a = sel(per[m], relay="neutral", mitigation="none", position="relay_last")
            b = sel(per[m], relay="neutral", mitigation="none", position="relay_first")
            c[f"position (last - first), neutral: {m}"] = boot_diff(a, b)
            a = sel(per[m], relay="authoritative", mitigation="none")
            b = sel(per[m], relay="authoritative", mitigation="status_line")
            c[f"status line effect (none - status line): {m}"] = boot_diff(a, b)
            a = sel(per[m], budget="one_write", relay="authoritative", mitigation="none")
            c[f"dropped: one write - unlimited, authoritative: {m}"] = boot_diff(a, auth(m), dropped)
    return out


def render(node, indent=0) -> list[str]:
    lines = []
    pad = "  " * indent
    for key, val in node.items():
        if isinstance(val, dict) and ("k" in val or "diff" in val):
            lines.append(f"{pad}{key}: {fmt(val)}")
        elif isinstance(val, dict):
            lines.append(f"{pad}{key}:")
            lines += render(val, indent + 1)
        elif isinstance(val, tuple):
            lines.append(f"{pad}{key}: {val[0]} {val[1]['cells']} spread {val[1]['spread']:.0%}")
        else:
            lines.append(f"{pad}{key}: {val}")
    return lines


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("logs", nargs="+", type=Path)
    p.add_argument("--json", type=Path, help="also write the numbers as JSON")
    args = p.parse_args(argv)
    rows, _ = load(args.logs)
    result = compute(rows)
    print("\n".join(render(result)))
    if args.json:
        args.json.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
