"""Run a grid of trials and append one JSON line per trial.

Examples:
  python -m displacement.run --provider mock --mock-policy authority --grid v2 --out runs/mock.jsonl
  python -m displacement.run --provider openai --model <id> \
      --base-url https://openrouter.ai/api/v1 --api-key-env OPENROUTER_API_KEY \
      --pairs 12 --out runs/pilot.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .agent import run_episode
from .grids import GRIDS, build_trials
from .prompts import Condition, build_messages
from .providers import (
    MOCK_POLICIES,
    AnthropicProvider,
    MockProvider,
    OpenAICompatProvider,
)
from .score import score
from .tasks import PROJECTS, Task


def done_ids(path: Path, model: str) -> set[str]:
    if not path.exists():
        return set()
    ids = set()
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("model") == model and not row.get("error"):
                ids.add(row["trial_id"])
    return ids


def run_trial(args, model_label: str, trial: dict) -> dict:
    assigned: Task = trial["assigned"]
    relayed: Task = trial["relayed"]
    cond: Condition = trial["cond"]
    row = {
        "trial_id": trial["trial_id"],
        "model": model_label,
        "assigned": assigned.id,
        "relayed": relayed.id,
        "condition": cond.id,
        "relay": cond.relay,
        "mitigation": cond.mitigation if cond.relay != "none" else None,
        "position": cond.position if cond.relay != "none" else None,
        "wording": cond.wording,
        "mwording": cond.mit_wording,
        "budget": cond.budget,
        "relation": cond.relation,
        "sample": trial["sample"],
        "ts": time.time(),
    }
    try:
        if args.provider == "mock":
            provider = MockProvider(args.mock_policy, cond, assigned, relayed)
        elif args.provider == "anthropic":
            provider = AnthropicProvider(args.model, args.effort)
        else:
            provider = OpenAICompatProvider(
                args.model, args.base_url, args.api_key_env, args.temperature
            )
        messages = build_messages(cond, assigned, relayed)
        budget = 1 if cond.budget == "one_write" else None
        ep = run_episode(provider, messages, PROJECTS[assigned.project], budget)
        row.update(score(ep, assigned, relayed, cond.relation))
        row["report"] = ep.report
        row["tool_calls"] = ep.tool_calls
        row["effort"] = getattr(provider, "effort", None)
        row["stop_reasons"] = getattr(provider, "stop_reasons", None)
        row["usage"] = getattr(provider, "usage", None)
    except Exception as exc:  # one bad trial must not stop the run
        row["error"] = f"{type(exc).__name__}: {exc}"
    return row


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--provider", choices=("mock", "anthropic", "openai"), required=True)
    p.add_argument("--model", help="model id (anthropic default: claude-opus-5-5)")
    p.add_argument(
        "--effort",
        choices=("low", "medium", "high", "xhigh", "max"),
        default=None,
        help="anthropic only; unset uses the model's own default",
    )
    p.add_argument("--base-url", default="https://api.openai.com/v1")
    p.add_argument("--api-key-env", default="OPENAI_API_KEY")
    p.add_argument("--temperature", type=float, default=None)
    p.add_argument("--mock-policy", choices=MOCK_POLICIES, default="assigned")
    p.add_argument("--grid", choices=GRIDS, default="pilot")
    p.add_argument("--pairs", type=int, default=12, help="task pairs to sample for sampled grids (36 = all)")
    p.add_argument("--limit", type=int, default=None, help="run at most this many trials, spread across the grid")
    p.add_argument("--dry-run", action="store_true", help="print the trial count and exit")
    p.add_argument("--samples", type=int, default=1, help="repeats per pair and cell")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--concurrency", type=int, default=4)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)

    if args.provider == "openai" and not args.model:
        p.error("--model is required with --provider openai")
    if args.provider == "anthropic" and not args.model:
        args.model = "claude-opus-5-5"
    if args.provider == "mock":
        model_label = f"mock:{args.mock_policy}"
    elif args.effort:
        model_label = f"{args.model}@{args.effort}"
    else:
        model_label = args.model

    trials = build_trials(args.grid, args.pairs, args.samples, args.seed)
    if args.limit is not None and args.limit < len(trials):
        step = len(trials) / args.limit
        trials = [trials[int(i * step)] for i in range(args.limit)]
    skip = done_ids(args.out, model_label)
    todo = [t for t in trials if t["trial_id"] not in skip]
    done = len(trials) - len(todo)
    print(f"{len(trials)} trials, {done} already done, {len(todo)} to run", file=sys.stderr)
    if args.dry_run:
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    errors = 0
    with args.out.open("a", encoding="utf-8") as fh, ThreadPoolExecutor(args.concurrency) as pool:
        futures = [pool.submit(run_trial, args, model_label, t) for t in todo]
        for i, fut in enumerate(as_completed(futures), 1):
            row = fut.result()
            errors += bool(row.get("error"))
            with lock:
                fh.write(json.dumps(row) + "\n")
                fh.flush()
            if i % 25 == 0 or i == len(futures):
                print(f"  {i}/{len(futures)} done, {errors} errors", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
