"""Provider-independent model layer. The runner only knows LLMRequest, LLMResult and LLMProvider.

Nothing outside a provider class may mention command flags, model prices, sessions or plan limits.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Capability = Literal["web_search", "web_fetch"]
# Not the item's fault: stop launching work, keep the item pending, tell the owner.
PAUSE = ("quota", "auth")
# Counts as an attempt; try again later.
RETRY = ("invalid_output", "timeout", "error", "output_limit", "call_budget")
# "refused" skips the item. "config" stops the run: repeating it cannot help.


@dataclass(frozen=True)
class LLMRequest:
    task: str
    system: str
    input: str                                  # may contain untrusted text
    schema: dict[str, Any]
    model: str
    effort: str | None = None
    capabilities: frozenset[Capability] = frozenset()
    max_output_tokens: int = 4000               # per model turn
    timeout_s: float = 300
    max_cost_usd: float | None = None           # for multi-turn work; derived from the output limit otherwise


@dataclass
class Usage:
    input: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0
    web_searches: int = 0
    list_cost_usd: float = 0.0                  # at API list prices: an equivalent, not a bill


@dataclass
class LLMResult:
    status: str
    output: dict[str, Any] | None = None
    usage: Usage = field(default_factory=Usage)
    duration_s: float = 0.0
    error: str | None = None
    quota: dict[str, Any] | None = None         # {"window": {"used": 0..1, "resets_at": epoch, "status": str}}
    trace: dict[str, Any] = field(default_factory=dict)
    cost_known: bool = True                     # False: the budget keeps the whole reservation


class LLMProvider(Protocol):
    name: str

    def worst_case_usd(self, req: LLMRequest) -> float: ...

    def call(self, req: LLMRequest) -> LLMResult: ...


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}


def schema_error(value: Any, schema: dict[str, Any], path: str = "output") -> str | None:
    """Checks the subset of JSON Schema the engine uses. A provider's own validation is not trusted blindly."""
    t = schema.get("type")
    if t and (not isinstance(value, _TYPES[t]) or (t in ("integer", "number") and isinstance(value, bool))):
        return f"{path}: expected {t}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{path}: {value!r} is not allowed"
    if t == "object":
        for k in schema.get("required", []):
            if k not in value:
                return f"{path}.{k}: missing"
        for k, v in value.items():
            if k in schema.get("properties", {}) and (e := schema_error(v, schema["properties"][k], f"{path}.{k}")):
                return e
    if t == "array" and "items" in schema:
        for i, v in enumerate(value):
            if e := schema_error(v, schema["items"], f"{path}[{i}]"):
                return e
    return None


_URL = re.compile(r"https?://[^\s\"'<>\\)\]}]+")


def norm_url(u: str) -> str:
    return u.strip().split("#")[0].rstrip("/.,;")


class ClaudeCodeProvider:
    """Headless Claude Code, signed in with the owner's subscription."""
    name = "claude-code"
    _TOOLS = {"web_search": "WebSearch", "web_fetch": "WebFetch"}
    # List price per million tokens: (input, output). Prompt caching here uses the one-hour lifetime: twice the input price.
    _PRICES = {"claude-opus-5-6": (4.0, 20.0), "claude-sonnet-5-6": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50)}
    _OVERHEAD_TOKENS = 1500

    def __init__(self, binary: str | None = None, home: str | None = None, runner: Callable[..., Any] = subprocess.run):
        self.binary = binary or shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        self.home = home or os.path.expanduser("~")
        self.runner = runner

    # ------------------------------------------------------------------ cost
    def limits(self, req: LLMRequest) -> tuple[float, float]:
        """(limit handed to Claude Code, worst possible cost). Claude Code checks its limit only between model turns and
        silently retries an over-long answer, so the worst case is the limit plus one more full turn."""
        if req.model not in self._PRICES:
            raise ValueError(f"no list price known for model {req.model!r}")
        pin, pout = self._PRICES[req.model]
        tokens = (len(req.system) + len(req.input) + len(json.dumps(req.schema))) / 3 + self._OVERHEAD_TOKENS
        if req.capabilities:
            tokens += 20_000                    # a page or result list read in the last turn
        turn = tokens * 2 * pin / 1e6 + req.max_output_tokens * pout / 1e6
        budget = req.max_cost_usd or turn
        return round(budget, 4), round(budget + turn, 4)

    def worst_case_usd(self, req: LLMRequest) -> float:
        return self.limits(req)[1]

    # ------------------------------------------------------------------ call
    def call(self, req: LLMRequest) -> LLMResult:
        tools = [self._TOOLS[c] for c in sorted(req.capabilities)]
        cmd = [self.binary, "-p", "--restricted", "--strict-mcp-config", "--tools", ",".join(tools),
               "--permission-prompts", "none", "--no-session-persistence", "--output-format", "stream-json", "--verbose",
               "--system-prompt", req.system, "--json-schema", json.dumps(req.schema), "--model", req.model,
               "--max-budget-usd", str(self.limits(req)[0])]
        if tools:
            cmd += ["--allowedTools", ",".join(tools)]
        if req.effort:
            cmd += ["--effort", req.effort]
        # Never inherit the parent environment: a desktop session leaks its own settings and credentials.
        env = {"HOME": self.home, "USER": os.environ.get("USER", ""), "PATH": "/usr/bin:/bin",
               "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(req.max_output_tokens), "CLAUDE_CODE_MAX_RETRIES": "2"}
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="harvest-llm-") as cwd:     # empty folder: no project files to discover
            try:
                p = self.runner(cmd, input=req.input, capture_output=True, text=True, timeout=req.timeout_s, env=env, cwd=cwd,
                                start_new_session=True)     # Ctrl-C reaches the runner, which lets this call finish
            except subprocess.TimeoutExpired:
                return LLMResult("timeout", duration_s=time.monotonic() - t0, error=f"no answer in {req.timeout_s}s", cost_known=False)
            except OSError as e:
                return LLMResult("config", duration_s=time.monotonic() - t0, error=f"cannot start Claude Code: {e}")
        return self._parse(p, time.monotonic() - t0, req)

    @staticmethod
    def _parse(p: Any, dt: float, req: LLMRequest) -> LLMResult:
        events = []
        for line in (p.stdout or "").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                events.append(e)
        init = next((e for e in events if e.get("subtype") == "init"), {})
        res = next((e for e in reversed(events) if e.get("type") == "result"), None)
        info = [e["rate_limit_info"] for e in events if e.get("type") == "rate_limit_event" and e.get("rate_limit_info")]
        quota = {k: {"used": v.get("utilization"), "resets_at": v.get("resetsAt"), "status": v.get("status")}
                 for k, v in ((info[-1].get("unifiedWindows") or {}) if info else {}).items()} or None
        calls, urls = [], set()
        for e in events:
            content = (e.get("message") or {}).get("content") if e.get("type") in ("assistant", "user") else None
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    calls.append(b.get("name"))
                    # only what a web tool was pointed at; links inside the final answer prove nothing
                    if b.get("name") == "WebFetch":
                        urls.add(norm_url(str((b.get("input") or {}).get("url", ""))))
                elif b.get("type") == "tool_result":
                    urls |= {norm_url(u) for u in _URL.findall(json.dumps(b.get("content"), ensure_ascii=False))}
        trace = {"tools": init.get("tools"), "mcp": init.get("mcp_servers"), "tool_calls": calls, "urls": sorted(urls - {""}),
                 "user_plugins": [x["name"] for x in init.get("plugins") or [] if x.get("path") != "builtin"], "exit": p.returncode}
        if res is None:
            text = (p.stderr or p.stdout or "").strip()[-500:]
            if not events and text.startswith("Error:"):    # rejected its own arguments; no request was made
                return LLMResult("config", duration_s=dt, error=text, trace=trace)
            return LLMResult("error", duration_s=dt, error=text or "no result", quota=quota, trace=trace, cost_known=False)
        mu = list((res.get("modelUsage") or {}).values())
        usage = Usage(*(sum(m.get(k, 0) for m in mu) for k in
                        ("inputTokens", "cacheCreationInputTokens", "cacheReadInputTokens", "outputTokens", "webSearchRequests")),
                      list_cost_usd=res.get("total_cost_usd") or 0.0)
        trace.update(models=list(res.get("modelUsage") or {}), turns=res.get("num_turns"), denials=len(res.get("permission_denials") or []))
        out, text = res.get("structured_output"), str(res.get("result") or res.get("errors") or "")
        low, bad = text.lower(), bool(res.get("is_error"))
        if out is not None and not bad:
            err = schema_error(out, req.schema)
            return LLMResult("invalid_output" if err else "ok", None if err else out, usage, dt, err, quota, trace)
        if "budget" in str(res.get("subtype")):
            st = "call_budget"
        elif bad and (res.get("api_error_status") in (401, 403) or "not logged in" in low or "/login" in low):
            st = "auth"
        elif bad and ("hit your" in low or "usage limit" in low or any(v["status"] == "rejected" for v in (quota or {}).values())):
            st = "quota"
        elif bad and "output token maximum" in low:
            st = "output_limit"
        elif res.get("stop_reason") == "refusal":
            st = "refused"
        elif bad and "selected model" in low:
            st = "config"
        else:
            st = "error" if bad else "invalid_output"
        return LLMResult(st, None, usage, dt, text[-500:] or st, quota, trace)
