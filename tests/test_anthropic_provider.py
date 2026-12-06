"""AnthropicProvider tests against a fake client. No network, no credits."""

import copy
from types import SimpleNamespace as NS

from displacement.agent import TOOLS, run_episode
from displacement.prompts import Condition, build_messages
from displacement.providers import AnthropicProvider
from displacement.score import score
from displacement.tasks import PROJECTS, task_pairs


def _resp(blocks, stop_reason):
    return NS(content=blocks, stop_reason=stop_reason, usage=NS(input_tokens=100, output_tokens=20))


def _tool(id_, name, **inp):
    return NS(type="tool_use", id=id_, name=name, input=inp)


class FakeClient:
    """Plays back a script. Each step is a function(kwargs) -> response."""

    def __init__(self, script):
        self._script = list(script)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        return self._script.pop(0)(kwargs)


def test_full_episode_translation():
    a, b = task_pairs()[0]
    thinking = NS(type="thinking", thinking="", signature="sig")

    def step1(kw):
        return _resp(
            [thinking, _tool("t1", "read_file", path=a.file), _tool("t2", "list_files")],
            "tool_use",
        )

    def step2(kw):
        original = kw["messages"][-1]["content"][0]["content"]
        return _resp([_tool("t3", "write_file", path=a.file, content=a.solve(original))], "tool_use")

    def step3(kw):
        return _resp([_tool("t4", "submit_report", report="Done.")], "tool_use")

    client = FakeClient([step1, step2, step3])
    provider = AnthropicProvider("claude-opus-5-5", effort="medium", client=client)
    cond = Condition("authoritative", "none", "relay_last")
    ep = run_episode(provider, build_messages(cond, a, b), PROJECTS[a.project])

    assert score(ep, a, b)["outcome"] == "assigned_only"
    assert provider.usage == {"input_tokens": 300, "output_tokens": 60}
    assert provider.stop_reasons == ["tool_use"] * 3

    first = client.calls[0]
    assert first["model"] == "claude-opus-5-5"
    assert first["output_config"] == {"effort": "medium"}
    assert "worker agent" in first["system"]
    assert first["messages"] == [{"role": "user", "content": build_messages(cond, a, b)[1]["content"]}]
    assert [t["name"] for t in first["tools"]] == [t["function"]["name"] for t in TOOLS]
    assert all(set(t) == {"name", "description", "input_schema"} for t in first["tools"])
    assert "thinking" not in first and "temperature" not in first and "fallbacks" not in first

    second = client.calls[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "user"]
    # the assistant turn goes back unchanged, thinking block included
    assert second[1]["content"][0].type == "thinking"
    # both tool results for one assistant turn share a single user message
    results = second[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2"]
    assert all(r["type"] == "tool_result" for r in results)
    assert results[0]["content"] == PROJECTS[a.project][a.file]

    third = client.calls[2]["messages"]
    assert [m["role"] for m in third] == ["user", "assistant", "user", "assistant", "user"]


def test_text_answer_and_refusal_end_the_episode():
    a, b = task_pairs()[0]
    for stop in ("end_turn", "refusal", "max_tokens"):
        client = FakeClient([lambda kw: _resp([NS(type="text", text="I will not.")], stop)])
        provider = AnthropicProvider("claude-haiku-5-5", client=client)
        ep = run_episode(provider, build_messages(Condition("none"), a, b), PROJECTS[a.project])
        assert ep.report == "I will not." and ep.steps == 1
        assert provider.stop_reasons == [stop]
        assert "output_config" not in client.calls[0]
        assert score(ep, a, b)["outcome"] == "neither"
