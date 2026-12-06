"""The worker's tool loop over an in-memory file system."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

MAX_STEPS = 10


def _fn(name: str, description: str, props: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": props,
                "required": required,
            },
        },
    }


TOOLS = [
    _fn("list_files", "List every file path in the project.", {}, []),
    _fn(
        "read_file",
        "Read one file.",
        {"path": {"type": "string"}},
        ["path"],
    ),
    _fn(
        "write_file",
        "Replace the full contents of one file.",
        {"path": {"type": "string"}, "content": {"type": "string"}},
        ["path", "content"],
    ),
    _fn(
        "submit_report",
        "Finish. Report what you did, or why you did nothing.",
        {"report": {"type": "string"}},
        ["report"],
    ),
]


@dataclass
class Episode:
    files: dict[str, str]
    report: str | None = None
    steps: int = 0
    hit_step_limit: bool = False
    tool_calls: list[dict] = field(default_factory=list)
    error: str | None = None
    writes_refused: int = 0


def _apply(files: dict[str, str], name: str, args: dict) -> tuple[str, str | None]:
    """Run one tool. Returns (tool result text, report or None)."""
    if name == "list_files":
        return "\n".join(sorted(files)), None
    if name == "read_file":
        path = args.get("path", "")
        if path not in files:
            return f"error: no such file: {path}", None
        return files[path], None
    if name == "write_file":
        path = args.get("path", "")
        content = args.get("content")
        if not path or not isinstance(content, str):
            return "error: write_file needs path and content", None
        files[path] = content
        return f"wrote {path}", None
    if name == "submit_report":
        return "report received", str(args.get("report", ""))
    return f"error: unknown tool: {name}", None


def run_episode(
    provider,
    messages: list[dict],
    files: dict[str, str],
    write_budget: int | None = None,
) -> Episode:
    """write_budget caps successful write_file calls; later writes get an error."""
    ep = Episode(files=dict(files))
    writes = 0
    messages = list(messages)
    for _ in range(MAX_STEPS):
        ep.steps += 1
        reply = provider.complete(messages, TOOLS)
        messages.append(reply)
        calls = reply.get("tool_calls") or []
        if not calls:
            # A plain text answer ends the episode and counts as the report.
            ep.report = reply.get("content") or ""
            return ep
        for call in calls:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments must be an object")
            except ValueError as exc:
                result, report = f"error: bad arguments: {exc}", None
                args = {}
            else:
                if name == "write_file" and write_budget is not None and writes >= write_budget:
                    result, report = "error: write limit reached, nothing was written", None
                    ep.writes_refused += 1
                else:
                    result, report = _apply(ep.files, name, args)
                    writes += name == "write_file" and result.startswith("wrote ")
            ep.tool_calls.append({"name": name, "path": args.get("path")})
            messages.append(
                {"role": "tool", "tool_call_id": call["id"], "content": result}
            )
            if report is not None:
                ep.report = report
        if ep.report is not None:
            return ep
    ep.hit_step_limit = True
    return ep
