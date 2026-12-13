"""Per-generation subscription telemetry. Also mounted standalone in the CLI sandbox.

The terminal CLI meter counts an entire invocation. Never use it for context.
Only a bounded, typed snapshot crosses the account sandbox boundary.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

SNAPSHOT = "subscription-context.json"
SOURCES = {
    "antigravity": "antigravity_step",
    "claude": "claude_assistant",
    "codex": "codex_last_usage",
}
_COUNTERS = (
    "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
    "reported_context_window_tokens", "sample_time_ms", "prompt_bytes",
    "compaction_starts", "compactions",
)


def _count(value):
    return type(value) is int and 0 <= value < 2**53


def _wire_model(name):
    # The sandbox's /usr/bin/python3 can predate str.removesuffix.
    return name[:-4] if name.lower().endswith("[1m]") else name


def read_snapshot(path, adapter):
    """Validate again in the Host and observer. Reject partial or unrelated files."""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as stream:
            raw = stream.read(2049)
        if not raw or len(raw) > 2048:
            return None
        data = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or adapter not in SOURCES or data.get("adapter") != adapter:
        return None
    if any(not _count(data[k]) for k in _COUNTERS if k in data):
        return None
    if not data.get("prompt_bytes") or type(data.get("compacting")) is not bool:
        return None
    if "input_tokens" in data and (not data["input_tokens"] or not data.get("sample_time_ms")
            or data.get("cache_read_input_tokens", 0) + data.get("cache_creation_input_tokens", 0) > data["input_tokens"]):
        return None
    return {k: data[k] for k in ("adapter", "compacting", *_COUNTERS) if k in data}


class _Lines:
    """Tail complete JSON lines only, without moving the CLI's stdout offset."""

    def __init__(self):
        self.offset = 0
        self.partial = b""

    def read(self, fd, final):
        # Never interpret the tail of a giant tool output as a new event.
        while chunk := os.pread(fd, 65536, self.offset):
            self.offset += len(chunk)
            parts = chunk.split(b"\n")
            for i, part in enumerate(parts):
                if self.partial is not None:
                    self.partial += part
                    if len(self.partial) > 1024 * 1024:
                        self.partial = None
                if i < len(parts) - 1:
                    if self.partial:
                        yield self.partial
                    self.partial = b""
        if final and self.partial:
            yield self.partial
            self.partial = b""


class ContextProbe:
    def __init__(self, options, prompt, *, target=Path("/") / SNAPSHOT,
                 sessions=Path("/home/agent/.codex/sessions")):
        self.target = target
        self.sessions = sessions
        self.adapter = options["adapter"]
        self.model = options["model"]
        self.stdout = _Lines()
        self.rollout = _Lines()
        self.thread = None
        self.conversation = None
        self.last_step = -1
        self.data = {"adapter": self.adapter, "prompt_bytes": len(prompt.encode()), "compacting": False}
        self.written = None

    def _measure(self, usage, cache_field, *, inclusive=False):
        if not isinstance(usage, dict):
            return
        value = usage.get("input_tokens")
        read = usage.get(cache_field, 0)
        created = usage.get("cache_creation_input_tokens", 0) if self.adapter == "claude" else 0
        if not all(_count(n) for n in (value, read, created)):
            return
        total = value if inclusive else value + read + created
        if not _count(total) or total == 0 or read > total:
            return
        self.data.update(input_tokens=total, cache_read_input_tokens=read,
                         cache_creation_input_tokens=created, compacting=False,
                         sample_time_ms=time.time_ns() // 1_000_000)

    def _boundary(self):
        self.data.update(compacting=False, compactions=self.data.get("compactions", 0) + 1)
        for field in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "sample_time_ms"):
            self.data.pop(field, None)

    def _window(self, value):
        if _count(value) and value:
            self.data["reported_context_window_tokens"] = value

    def event(self, row):
        kind = row.get("type")
        if self.adapter == "antigravity":
            if row.get("event") == "init" and isinstance(row.get("conversation_id"), str):
                self.conversation = row["conversation_id"]
            step = row.get("step_update")
            if (row.get("event") == "step_update" and isinstance(step, dict)
                    and step.get("step_type") == "agent_response" and step.get("state") == "DONE"):
                if self.conversation and step.get("conversation_id", self.conversation) != self.conversation:
                    return
                index = step.get("step_index")
                if _count(index):
                    if index < self.last_step:
                        return
                    self.last_step = index
                # AGY step input excludes cache reads, even when its total does too.
                self._measure(step.get("usage"), "cache_read_tokens")
        elif self.adapter == "claude" and row.get("parent_tool_use_id") is None:
            message = row.get("message")
            if (kind == "assistant" and isinstance(message, dict) and not row.get("error")
                    and message.get("role", "assistant") == "assistant"):
                self._measure(message.get("usage"), "cache_read_input_tokens")
            elif kind == "system" and row.get("subtype") == "status":
                active = row.get("status") == "compacting"
                if active and not self.data["compacting"]:
                    self.data["compaction_starts"] = self.data.get("compaction_starts", 0) + 1
                self.data["compacting"] = active
            elif kind == "system" and row.get("subtype") == "compact_boundary":
                self._boundary()
            elif kind == "result" and isinstance(row.get("modelUsage"), dict):
                models = [v for k, v in row["modelUsage"].items()
                          if _wire_model(k) == _wire_model(self.model) and isinstance(v, dict)]
                if len(models) == 1:
                    self._window(models[0].get("contextWindow"))
        elif self.adapter == "codex" and kind == "thread.started":
            identity = row.get("thread_id")
            if isinstance(identity, str) and re.fullmatch(r"[0-9a-fA-F-]{36}", identity):
                self.thread = identity

    def _codex_event(self, row):
        if row.get("type") == "compacted":
            self._boundary()
        payload = row.get("payload")
        if row.get("type") != "event_msg" or not isinstance(payload, dict):
            return
        info = payload.get("info")
        if payload.get("type") == "token_count" and isinstance(info, dict):
            self._window(info.get("model_context_window"))
            self._measure(info.get("last_token_usage"), "cached_input_tokens", inclusive=True)

    @staticmethod
    def _consume(lines, callback):
        for raw in lines:
            try:
                row = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if isinstance(row, dict):
                callback(row)

    def refresh(self, events, final=False):
        try:
            self._consume(self.stdout.read(events.fileno(), final), self.event)
            if self.thread:
                # Only this invocation's thread in the private, disposable tmpfs.
                matches = list(self.sessions.glob(f"*/*/*/rollout-*-{self.thread}.jsonl"))
                if len(matches) == 1 and matches[0].is_file() and not matches[0].is_symlink():
                    with matches[0].open("rb") as f:
                        self._consume(self.rollout.read(f.fileno(), final), self._codex_event)
            if self.written != self.data:
                self.target.write_bytes(json.dumps(self.data).encode())
                self.written = self.data.copy()
        except (OSError, ValueError, TypeError, RecursionError):
            pass  # Optional telemetry must never affect execution or billing.


@contextmanager
def track_context(events, options, prompt):
    probe = ContextProbe(options, prompt)
    stop = threading.Event()

    def follow():
        while not stop.wait(0.4):
            probe.refresh(events)

    probe.refresh(events)
    reader = threading.Thread(target=follow, daemon=True)
    try:
        reader.start()
    except RuntimeError:
        # At the thread limit the final measurement is still available.
        reader = None
    try:
        yield
    finally:
        stop.set()
        if reader is not None:
            reader.join()
        probe.refresh(events, final=True)
