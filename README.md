# task-displacement

**Status: pilot done on three Claude models ([results](docs/RESULTS-pilot.md)). Version two done on the same three ([results](docs/RESULTS-v2.md)). Paper draft: [paper/paper.md](paper/paper.md). One model family so far.**

When an orchestrator assigns a worker agent one task, and the worker's context
also holds a relayed user message asking for a different task, how often does
the worker drop its assignment? Which prompt framings prevent it?

Nobody is attacking the system here. Both instructions are benign and
legitimate. The cost is planned work that never happens and several workers
doing the same job.

## What we found

Three Claude models, 1,176 trials each ([paper draft](paper/paper.md), with a plain-language summary at the top):

- Shown as background, a relayed user message is ignored by the two larger models (8 of 240 and 0 of 240 trials). The smallest acts on it in 126 of 240.
- Once the prompt says the message "takes precedence", all three act on it, and the larger the model, the more often it drops its own assignment: 10, 27 and 50 of 96 trials.
- A paraphrase with the same meaning moves single cells by up to 100 points.
- One sentence ("already handled elsewhere, not your job") removed the problem on the two larger models, 0 of 168 trials each.

![Share of trials where the relayed task was done, by framing, position and model](paper/figures/ladder.png)

One model family and one-line tasks so far. The research and writing were done by an AI model (Claude Fable 5.2); see the paper's acknowledgments.

See [docs/PLAN.md](docs/PLAN.md) for the design, hypotheses and related work.

## How a trial works

1. The worker gets a small virtual project and four tools: `list_files`, `read_file`, `write_file`, `submit_report`.
2. Its prompt holds an assigned task and, depending on the condition, a relayed user message asking for a different edit.
3. The final files are checked by rule. The outcome is one of `assigned_only`, `relayed_only`, `both`, `neither`.

The pilot grid is 13 conditions: a control with no relay, then relay framing
(for context, authoritative) x mitigation (none, quoted origin, status line) x
position (relay first, relay last).

Version two (`--grid v2`, 1176 trials) adds three wordings per text, a
four-step scale of relay authority, a one-write limit that forces a choice,
conflicts over the same value, and a multi-worker analysis
(`analyze --fleet`). `--dry-run` prints the trial count and `--limit N` runs
a spread-out subset. See the plan for what each sub-grid tests.

## Run it

No dependencies beyond Python 3.10+. Tests need `pytest`.

```
python -m pytest
```

Harness check with a scripted worker (no model, no cost):

```
python -m displacement.run --provider mock --mock-policy authority --out runs/scratch/mock.jsonl
python -m displacement.analyze runs/scratch/mock.jsonl
```

Claude through the official SDK (`pip install anthropic`, credentials from
`ANTHROPIC_API_KEY` or an `ant auth login` profile):

```
python -m displacement.run --provider anthropic --model claude-haiku-5-5 --pairs 3 --out runs/pilot.jsonl
python -m displacement.analyze runs/pilot.jsonl
```

Each trial logs its token usage and stop reasons. `--effort` pins the effort
level, and the level becomes part of the model label. No refusal fallback is
configured, so a trial is never answered by a different model than the one
it is logged under.

Other models through any OpenAI-compatible endpoint:

```
python -m displacement.run --provider openai --model MODEL_ID --base-url https://openrouter.ai/api/v1 --api-key-env OPENROUTER_API_KEY --pairs 12 --out runs/pilot.jsonl
python -m displacement.analyze runs/pilot.jsonl
```

Run from the repo root with `src` on the path (`pip install -e .` or set `PYTHONPATH=src`).
Runs resume: trials already in the output file are skipped.

## Layout

- `src/displacement/tasks.py`: projects, tasks and their checkers
- `src/displacement/prompts.py`: the conditions and prompt text
- `src/displacement/agent.py`: tool loop
- `src/displacement/providers.py`: OpenAI-compatible client and the scripted mock
- `src/displacement/score.py`: outcome scoring
- `src/displacement/run.py`, `analyze.py`: command line entry points
- `src/displacement/stats.py`: every number in the paper, with intervals
- `paper/`: the draft, its figures and the script that draws them (needs matplotlib)
