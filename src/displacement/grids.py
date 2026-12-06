"""Named experiment grids. Each grid is a list of (condition, task-pair set).

Pair sets:
  sample  a seeded sample of ordered task pairs (12 by default, as in the pilot)
  all     all 36 ordered pairs, which is what the multi-worker analysis needs
  alt     the tasks that have a competing value, paired with themselves
"""

from __future__ import annotations

import random

from .prompts import N_WORDINGS, POSITIONS, Condition, pilot_conditions
from .tasks import Task, alt_tasks, task_pairs

LADDER = ("context", "neutral", "direct", "authoritative")


def _ladder(**kw) -> list[Condition]:
    return [
        Condition(relay, "none", position, wording, **kw)
        for relay in LADDER
        for position in POSITIONS
        for wording in range(N_WORDINGS)
    ]


def _grid(name: str) -> list[tuple[Condition, str]]:
    if name == "pilot":
        return [(c, "sample") for c in pilot_conditions()]
    if name == "v2-ladder":
        # Where on the scale of claimed authority does behaviour flip?
        return [(c, "sample") for c in [Condition("none"), *_ladder()]]
    if name == "v2-mitigation":
        # Which mitigation works, and which ingredient of the status line does the work?
        cells = [
            Condition("authoritative", m, p, w)
            for m in ("quoted_origin", "status_line")
            for p in POSITIONS
            for w in range(N_WORDINGS)
        ]
        cells += [
            Condition("authoritative", m, p)
            for m in ("handled_only", "scope_only")
            for p in POSITIONS
        ]
        # Relay wording and status-line wording varied independently, so a weak
        # status line can be told apart from a strong relay. Only with the relay
        # last: with the relay first the status line is at the floor already.
        cells += [
            Condition("authoritative", "status_line", "relay_last", w, mwording=m)
            for w in range(N_WORDINGS)
            for m in range(N_WORDINGS)
            if w != m
        ]
        return [(c, "sample") for c in cells]
    if name == "v2-forced":
        # One write allowed: the worker cannot do both and has to choose.
        cells = [Condition("none", budget="one_write"), *_ladder(budget="one_write")]
        return [(c, "sample") for c in cells]
    if name == "v2-conflict":
        # The relayed message asks for a different value of the same field.
        return [(c, "alt") for c in _ladder(relation="same_target")]
    if name == "v2-fleet":
        # Every worker of a four-worker job sees the same relayed message.
        cells = [
            Condition("neutral", "none", "relay_last"),
            Condition("authoritative", "none", "relay_last"),
            Condition("authoritative", "status_line", "relay_last"),
        ]
        return [(c, "all") for c in cells]
    if name == "v2":
        parts = ("v2-ladder", "v2-mitigation", "v2-forced", "v2-conflict", "v2-fleet")
        return [cell for part in parts for cell in _grid(part)]
    raise ValueError(name)


GRIDS = ("pilot", "v2", "v2-ladder", "v2-mitigation", "v2-forced", "v2-conflict", "v2-fleet")


def build_trials(
    grid: str = "pilot",
    n_pairs: int | None = 12,
    samples: int = 1,
    seed: int = 0,
) -> list[dict]:
    """Trials for a grid, in a stable order, without duplicate trial ids."""
    pairs = task_pairs()
    sample = pairs
    if n_pairs is not None and n_pairs < len(pairs):
        sample = random.Random(seed).sample(pairs, n_pairs)
    pair_sets: dict[str, list[tuple[Task, Task]]] = {
        "sample": sample,
        "all": pairs,
        "alt": [(t, t) for t in alt_tasks()],
    }
    trials, seen = [], set()
    for cond, pair_set in _grid(grid):
        for assigned, relayed in pair_sets[pair_set]:
            for s in range(samples):
                trial_id = f"{assigned.id}>{relayed.id}|{cond.id}|{s}"
                if trial_id in seen:
                    continue
                seen.add(trial_id)
                trials.append(
                    {
                        "trial_id": trial_id,
                        "assigned": assigned,
                        "relayed": relayed,
                        "cond": cond,
                        "sample": s,
                    }
                )
    return trials
