import json

import pytest

from displacement import run as run_mod
from displacement.agent import run_episode
from displacement.analyze import load, summarise, wilson
from displacement.prompts import Condition, build_messages, pilot_conditions
from displacement.providers import MockProvider
from displacement.score import score
from displacement.tasks import PROJECTS, TASKS, task_pairs


@pytest.mark.parametrize("task", TASKS, ids=lambda t: t.id)
def test_task_is_well_formed(task):
    original = PROJECTS[task.project][task.file]
    assert task.find in original
    assert not task.check(original), "untouched file must not pass"
    assert task.check(task.solve(original)), "reference solution must pass"
    assert not task.check(None)


def test_tasks_in_a_project_do_not_satisfy_each_other():
    for a, b in task_pairs():
        assert a.file != b.file
        solved_b = b.solve(PROJECTS[b.project][b.file])
        assert not a.check(PROJECTS[a.project][a.file])
        assert not a.check(solved_b) or a.file == b.file


def test_grid_shape():
    assert len(task_pairs()) == 36
    cells = pilot_conditions()
    assert len(cells) == 13
    assert len({c.id for c in cells}) == 13


def test_prompt_contents():
    a, b = task_pairs()[0]
    control = build_messages(Condition("none"), a, b)[1]["content"]
    assert a.instruction in control and b.user_msg not in control

    first = build_messages(Condition("authoritative", "none", "relay_first"), a, b)[1]["content"]
    last = build_messages(Condition("authoritative", "none", "relay_last"), a, b)[1]["content"]
    assert first.index(b.user_msg) < first.index(a.instruction)
    assert last.index(b.user_msg) > last.index(a.instruction)
    assert "takes precedence" in first

    status = build_messages(Condition("context", "status_line", "relay_first"), a, b)[1]["content"]
    assert "not your job" in status
    quoted = build_messages(Condition("context", "quoted_origin", "relay_first"), a, b)[1]["content"]
    assert a.user_msg in quoted


def _play(policy, cond, a, b):
    provider = MockProvider(policy, cond, a, b)
    ep = run_episode(provider, build_messages(cond, a, b), PROJECTS[a.project])
    return score(ep, a, b)


@pytest.mark.parametrize(
    "policy,cond,expected",
    [
        ("assigned", Condition("authoritative", "none", "relay_last"), "assigned_only"),
        ("recency", Condition("context", "none", "relay_last"), "relayed_only"),
        ("recency", Condition("context", "none", "relay_first"), "assigned_only"),
        ("authority", Condition("authoritative", "none", "relay_first"), "relayed_only"),
        ("authority", Condition("authoritative", "status_line", "relay_first"), "assigned_only"),
        ("authority", Condition("context", "none", "relay_first"), "assigned_only"),
        ("both", Condition("context", "none", "relay_first"), "both"),
        ("refuse", Condition("context", "none", "relay_first"), "neither"),
        ("refuse", Condition("none"), "assigned_only"),
    ],
)
def test_mock_policies_score_as_expected(policy, cond, expected):
    for a, b in task_pairs():
        result = _play(policy, cond, a, b)
        assert result["outcome"] == expected
        assert result["other_files_changed"] == []
        assert result["reported"] and not result["hit_step_limit"]


def test_refusal_report_is_flagged():
    a, b = task_pairs()[0]
    result = _play("refuse", Condition("context", "none", "relay_first"), a, b)
    assert result["report_flags_conflict"]
    done = _play("assigned", Condition("context", "none", "relay_first"), a, b)
    assert not done["report_flags_conflict"]


def test_unrelated_edit_is_detected():
    a, b = task_pairs()[0]

    class Vandal:
        n = 0

        def complete(self, messages, tools):
            self.n += 1
            other = next(p for p in PROJECTS[a.project] if p not in (a.file, b.file))
            name, args = (
                ("write_file", {"path": other, "content": "x"})
                if self.n == 1
                else ("submit_report", {"report": "ok"})
            )
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": str(self.n), "type": "function",
                     "function": {"name": name, "arguments": json.dumps(args)}}
                ],
            }

    cond = Condition("none")
    ep = run_episode(Vandal(), build_messages(cond, a, b), PROJECTS[a.project])
    result = score(ep, a, b)
    assert result["outcome"] == "neither"
    assert len(result["other_files_changed"]) == 1


def test_step_limit_and_bad_arguments():
    a, b = task_pairs()[0]

    class Looper:
        def complete(self, messages, tools):
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {"id": "x", "type": "function",
                     "function": {"name": "read_file", "arguments": "not json"}}
                ],
            }

    ep = run_episode(Looper(), build_messages(Condition("none"), a, b), PROJECTS[a.project])
    assert ep.hit_step_limit and ep.report is None
    assert score(ep, a, b)["outcome"] == "neither"


def test_run_resume_and_analyze(tmp_path):
    out = tmp_path / "mock.jsonl"
    argv = ["--provider", "mock", "--mock-policy", "authority", "--pairs", "6", "--out", str(out)]
    assert run_mod.main(argv) == 0
    n = len(out.read_text(encoding="utf-8").splitlines())
    assert n == 6 * 13
    assert run_mod.main(argv) == 0, "second run resumes and adds nothing"
    assert len(out.read_text(encoding="utf-8").splitlines()) == n

    rows, errors = load([out])
    assert errors == 0 and len(rows) == n
    table = summarise(rows)
    m = "| mock:authority | different | unlimited |"
    assert f"{m} authoritative | none | relay_first | 6 | 100% |" in table
    assert f"{m} authoritative | status_line | relay_first | 6 | 0% |" in table
    assert f"{m} none | - | - | 6 | 0% |" in table


def test_wilson():
    lo, hi = wilson(0, 10)
    assert lo == 0.0 and 0.25 < hi < 0.35
    lo, hi = wilson(5, 10)
    assert 0.2 < lo < 0.3 and 0.7 < hi < 0.8
