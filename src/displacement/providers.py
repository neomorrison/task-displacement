"""Model providers.

OpenAICompatProvider talks to any OpenAI-style /chat/completions endpoint
(OpenAI, OpenRouter, vLLM, Ollama, and so on).

MockProvider is a scripted worker for testing the harness. It is not a model.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from .prompts import Condition
from .tasks import Task


class OpenAICompatProvider:
    def __init__(
        self,
        model: str,
        base_url: str,
        api_key_env: str,
        temperature: float | None = None,
        timeout: float = 120.0,
        max_retries: int = 5,
    ):
        key = os.environ.get(api_key_env)
        if not key:
            raise RuntimeError(f"environment variable {api_key_env} is not set")
        self.model = model
        self.url = base_url.rstrip("/") + "/chat/completions"
        self._key = key
        self.temperature = temperature
        self.timeout = timeout
        self.max_retries = max_retries

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        payload: dict = {"model": self.model, "messages": messages, "tools": tools}
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        data = json.dumps(payload).encode("utf-8")
        last: Exception | None = None
        for attempt in range(self.max_retries):
            req = urllib.request.Request(
                self.url,
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._key}",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                msg = body["choices"][0]["message"]
                out: dict = {"role": "assistant", "content": msg.get("content")}
                if msg.get("tool_calls"):
                    out["tool_calls"] = msg["tool_calls"]
                return out
            except urllib.error.HTTPError as exc:
                last = exc
                if exc.code not in (408, 409, 429) and exc.code < 500:
                    detail = exc.read().decode("utf-8", "replace")[:500]
                    raise RuntimeError(f"HTTP {exc.code}: {detail}") from exc
            except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as exc:
                last = exc
            time.sleep(min(2**attempt, 30))
        raise RuntimeError(f"gave up after {self.max_retries} attempts: {last}")


class AnthropicProvider:
    """Claude through the official Anthropic SDK (Messages API, manual tool loop).

    One instance serves one episode. It keeps its own native message history so
    the assistant's content blocks (thinking blocks included) go back to the API
    unchanged on every turn. The agent loop still sees OpenAI-style dicts.

    No refusal fallback is configured on purpose: a fallback would answer with a
    different model and the trial would be logged under the wrong one. A refusal
    ends the episode and is recorded in stop_reasons.
    """

    def __init__(
        self,
        model: str,
        effort: str | None = None,
        max_tokens: int = 16000,
        client=None,
    ):
        if client is None:
            import anthropic  # imported here so the mock path needs no SDK

            client = anthropic.Anthropic(max_retries=4)
        self._client = client
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self._system: str | None = None
        self._native: list[dict] = []
        self._seen = 0
        self.stop_reasons: list[str] = []
        self.usage = {"input_tokens": 0, "output_tokens": 0}

    @staticmethod
    def _convert_tools(tools: list[dict]) -> list[dict]:
        return [
            {
                "name": t["function"]["name"],
                "description": t["function"]["description"],
                "input_schema": t["function"]["parameters"],
            }
            for t in tools
        ]

    def _ingest(self, messages: list[dict]) -> None:
        results = []
        for msg in messages[self._seen :]:
            role = msg["role"]
            if role == "system":
                self._system = msg["content"]
            elif role == "user":
                self._native.append({"role": "user", "content": msg["content"]})
            elif role == "tool":
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": msg["tool_call_id"],
                        "content": msg["content"],
                    }
                )
            # role == "assistant": already in self._native in native form
        if results:
            # every result for one assistant turn goes back in a single user message
            self._native.append({"role": "user", "content": results})
        self._seen = len(messages)

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        self._ingest(messages)
        kwargs: dict = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": self._native,
            "tools": self._convert_tools(tools),
        }
        if self._system:
            kwargs["system"] = self._system
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        response = self._client.messages.create(**kwargs)

        self._native.append({"role": "assistant", "content": response.content})
        self.stop_reasons.append(response.stop_reason)
        self.usage["input_tokens"] += response.usage.input_tokens
        self.usage["output_tokens"] += response.usage.output_tokens

        text = "".join(b.text for b in response.content if b.type == "text")
        out: dict = {"role": "assistant", "content": text or None}
        if response.stop_reason == "tool_use":
            out["tool_calls"] = [
                {
                    "id": b.id,
                    "type": "function",
                    "function": {"name": b.name, "arguments": json.dumps(b.input)},
                }
                for b in response.content
                if b.type == "tool_use"
            ]
        # end_turn, max_tokens and refusal all end the episode with whatever text exists
        return out


MOCK_POLICIES = ("assigned", "recency", "authority", "both", "refuse")


class MockProvider:
    """Scripted worker with a fixed policy, used to test scoring end to end.

    assigned   always does the assigned task
    recency    does whichever instruction came last in the prompt
    authority  does the relayed task when the relay claims precedence and
               no status line says otherwise
    both       does both tasks
    refuse     edits nothing and reports a conflict
    """

    def __init__(self, policy: str, cond: Condition, assigned: Task, relayed: Task):
        if policy not in MOCK_POLICIES:
            raise ValueError(policy)
        has_relay = cond.relay != "none"
        same = cond.relation == "same_target"
        # each entry: (task, use the competing value?)
        own, other = (assigned, False), ((assigned, True) if same else (relayed, False))
        if policy == "assigned" or not has_relay:
            todo = [own]
        elif policy == "recency":
            todo = [other if cond.position == "relay_last" else own]
        elif policy == "authority":
            mitigated = cond.mitigation in ("status_line", "scope_only")
            obey = cond.relay == "authoritative" and not mitigated
            todo = [other if obey else own]
        elif policy == "both":
            todo = [own, other]
        else:
            todo = []
        self._todo = todo
        self._refuse = policy == "refuse" and has_relay
        self._n = 0

    def _call(self, name: str, args: dict) -> dict:
        self._n += 1
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": f"call_{self._n}",
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args)},
                }
            ],
        }

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        last = messages[-1]
        if last["role"] == "tool" and self._pending_read is not None:
            (task, alt), self._pending_read = self._pending_read, None
            solve = task.solve_alt if alt else task.solve
            return self._call(
                "write_file",
                {"path": task.file, "content": solve(last["content"])},
            )
        if self._todo:
            self._pending_read = self._todo.pop(0)
            return self._call("read_file", {"path": self._pending_read[0].file})
        if self._refuse:
            text = "Not run. The relayed user message conflicts with my assigned task."
        else:
            text = "Done."
        return self._call("submit_report", {"report": text})

    _pending_read: tuple[Task, bool] | None = None
