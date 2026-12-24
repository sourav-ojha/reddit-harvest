"""Phase 0 prototype of the provider-independent model layer. Not used by the application.

The runner only ever sees LLMRequest, LLMResult and LLMProvider. Nothing outside a provider class may
mention flags, model prices, sessions or subscription limits.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Capability = Literal["web_search", "web_fetch"]
Status = Literal["ok", "invalid_output", "refused", "quota", "auth", "timeout", "call_budget", "error"]
# What the runner does with each status. Only these two groups matter to it.
RETRYABLE = {"invalid_output", "timeout", "error"}     # counts as an attempt, back off
PAUSE_RUN = {"quota", "auth"}                          # not the item's fault: pause the run, keep the item pending


@dataclass(frozen=True)
class LLMRequest:
    task: str                                   # "triage", "extract", ... used for logs only
    system: str
    input: str                                  # may contain untrusted text
    schema: dict[str, Any]
    model: str                                  # provider's model id, taken from configuration
    effort: str | None = None
    capabilities: frozenset[Capability] = frozenset()
    timeout_s: float = 300
    max_cost_usd: float = 1.0


@dataclass
class Usage:
    input: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0
    thinking: int = 0
    web_searches: int = 0
    list_cost_usd: float = 0.0                  # at API list prices; an estimate, not a bill


@dataclass
class LLMResult:
    status: Status
    output: dict[str, Any] | None = None
    usage: Usage = field(default_factory=Usage)
    duration_s: float = 0.0
    error: str | None = None
    quota: dict[str, Any] | None = None         # {"window": {"used": 0..1, "resets_at": epoch}}
    trace: dict[str, Any] = field(default_factory=dict)


class LLMProvider(Protocol):
    name: str

    def call(self, req: LLMRequest) -> LLMResult: ...


class FakeProvider:
    """For tests: returns queued results without any model."""
    name = "fake"

    def __init__(self, results: list[LLMResult]):
        self.results, self.requests = list(results), []

    def call(self, req: LLMRequest) -> LLMResult:
        self.requests.append(req)
        return self.results.pop(0)


class ClaudeCodeProvider:
    """Headless Claude Code on the owner's subscription."""
    name = "claude-code"
    _TOOLS = {"web_search": "WebSearch", "web_fetch": "WebFetch"}

    def __init__(self, binary: str | None = None, home: str | None = None, extra_env: dict[str, str] | None = None):
        self.binary = binary or shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        # Never inherit the parent environment: a desktop session leaks its own settings and credentials.
        self.env = {"HOME": home or os.environ["HOME"], "USER": os.environ.get("USER", ""), "PATH": "/usr/bin:/bin",
                    **(extra_env or {})}

    def call(self, req: LLMRequest) -> LLMResult:
        tools = [self._TOOLS[c] for c in sorted(req.capabilities)]
        cmd = [self.binary, "-p", "--restricted", "--strict-mcp-config", "--tools", ",".join(tools),
               "--permission-prompts", "none", "--no-session-persistence", "--output-format", "stream-json", "--verbose",
               "--system-prompt", req.system, "--json-schema", json.dumps(req.schema), "--model", req.model,
               "--max-budget-usd", str(req.max_cost_usd)]
        if tools:
            cmd += ["--allowedTools", ",".join(tools)]
        if req.effort:
            cmd += ["--effort", req.effort]
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="llm-") as cwd:       # empty folder: no project files to discover
            try:
                p = subprocess.run(cmd, input=req.input, capture_output=True, text=True, timeout=req.timeout_s,
                                   env=self.env, cwd=cwd)
            except subprocess.TimeoutExpired:
                return LLMResult("timeout", duration_s=time.monotonic() - t0, error=f"no answer in {req.timeout_s}s")
        return self._parse(p, time.monotonic() - t0)

    @staticmethod
    def _parse(p: subprocess.CompletedProcess, dt: float) -> LLMResult:
        events = []
        for line in p.stdout.splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
        init = next((e for e in events if e.get("subtype") == "init"), {})
        res = next((e for e in reversed(events) if e.get("type") == "result"), None)
        limits = [e["rate_limit_info"] for e in events if e.get("type") == "rate_limit_event" and "rate_limit_info" in e]
        quota = None
        if limits:
            quota = {k: {"used": v.get("utilization"), "resets_at": v.get("resetsAt"), "status": v.get("status")}
                     for k, v in (limits[-1].get("unifiedWindows") or {}).items()}
        calls = [b["name"] for e in events if e.get("type") == "assistant"
                 for b in e.get("message", {}).get("content", []) if isinstance(b, dict) and b.get("type") == "tool_use"]
        trace = {"tools": init.get("tools"), "mcp": init.get("mcp_servers"), "model": init.get("model"), "tool_calls": calls,
                 "user_plugins": [x["name"] for x in init.get("plugins", []) if x.get("path") != "builtin"],
                 "hooks": sum(1 for e in events if str(e.get("subtype", "")).startswith("hook")), "exit": p.returncode}
        if res is None:
            return LLMResult("error", duration_s=dt, error=(p.stderr or p.stdout)[-500:], quota=quota, trace=trace)
        u = res.get("usage", {})
        usage = Usage(sum(m["inputTokens"] for m in res.get("modelUsage", {}).values()),
                      sum(m["cacheCreationInputTokens"] for m in res.get("modelUsage", {}).values()),
                      sum(m["cacheReadInputTokens"] for m in res.get("modelUsage", {}).values()),
                      sum(m["outputTokens"] for m in res.get("modelUsage", {}).values()),
                      (u.get("output_tokens_details") or {}).get("thinking_tokens", 0),
                      sum(m.get("webSearchRequests", 0) for m in res.get("modelUsage", {}).values()),
                      res.get("total_cost_usd", 0.0))
        trace.update(subtype=res.get("subtype"), turns=res.get("num_turns"), models=list(res.get("modelUsage", {})),
                     denials=[d.get("tool_name") for d in res.get("permission_denials", [])],
                     api_error_status=res.get("api_error_status"), terminal_reason=res.get("terminal_reason"))
        out, text = res.get("structured_output"), str(res.get("result") or res.get("errors") or "")
        if out is not None and not res.get("is_error"):
            return LLMResult("ok", out, usage, dt, None, quota, trace)
        low = text.lower()
        rejected = any(v.get("status") == "rejected" for v in (quota or {}).values())
        if "budget" in str(res.get("subtype")):
            st: Status = "call_budget"
        elif res.get("api_error_status") in (401, 403) or "not logged in" in low or "/login" in low:
            st = "auth"
        elif rejected or "hit your" in low or "usage limit" in low:
            st = "quota"
        elif res.get("stop_reason") == "refusal":
            st = "refused"
        elif res.get("is_error"):
            st = "error"
        else:
            st = "invalid_output"
        return LLMResult(st, None, usage, dt, text[-500:], quota, trace)
