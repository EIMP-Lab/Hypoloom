"""Offline regressions for the native CLI / Host / observer boundary."""

import json
from dataclasses import replace

import pytest

from hypoloom.context_observation import subscription_projection
from hypoloom.monitor import AttemptView, _with_live_attempt_context
from hypoloom.subscription_context import SNAPSHOT, ContextProbe, read_snapshot


def _step(value, cached=10):
    return {"event": "step_update", "step_update": {
        "state": "DONE", "step_type": "agent_response", "text_delta": "private-answer",
        "usage": {"input_tokens": value, "cache_read_tokens": cached, "output_tokens": 16}}}


def test_agy_reads_last_completed_step_without_recharging_totals(tmp_path):
    target = tmp_path / SNAPSHOT
    options = {"adapter": "antigravity", "model": "gemini"}
    probe = ContextProbe(options, "prompt", target=target)
    with (tmp_path / "events").open("w+b", buffering=0) as events:
        def emit(event):
            events.write(json.dumps(event).encode() + b"\n")

        # An incomplete line can span multiple polls.
        emit({"event": "init", "conversation_id": "main"})
        emit(_step(13))
        events.write(b'{"event":')
        probe.refresh(events)
        assert read_snapshot(target, "antigravity")["input_tokens"] == 23
        event = _step(74)
        event["step_update"].update(step_index=5, conversation_id="main")
        events.write(json.dumps(event).encode().split(b":", 1)[1] + b"\n")
        emit({"event": "step_update", "step_update": {**_step(400)["step_update"], "conversation_id": "child"}})
        emit({"event": "step_update", "step_update": {**_step(500)["step_update"], "step_index": 2}})
        emit({"event": "step_update", "step_update": {**_step(600)["step_update"], "state": "ACTIVE"}})
        emit({"event": "step_update", "step_update": {**_step(700)["step_update"], "step_type": "tool"}})
        emit({"event": "result", "result": {"num_turns": 1, "response": json.dumps(_step(800)),
                                            "usage": {"input_tokens": 900}}})
        original_offset = events.tell()
        probe.refresh(events, final=True)
        assert events.tell() == original_offset
        result = read_snapshot(target, "antigravity")
        assert result["input_tokens"] == 84 and result["cache_read_input_tokens"] == 10
        assert "private-answer" not in target.read_text()
    # A new validation correction gets its own subprocess and measurement.
    with (tmp_path / "correction").open("w+b") as events:
        ContextProbe(options, "fixed", target=target).refresh(events)
        assert "input_tokens" not in read_snapshot(target, "antigravity")


def test_codex_tracks_only_the_matching_temporary_rollout(tmp_path):
    target = tmp_path / SNAPSHOT
    probe = ContextProbe({"adapter": "codex", "model": "gpt"}, "prompt", target=target, sessions=tmp_path)
    identity = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    directory = tmp_path / "2026/10/01"
    directory.mkdir(parents=True)
    path = directory / f"rollout-dummy-{identity}.jsonl"
    path.write_text(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": {
        "last_token_usage": {"input_tokens": 84, "cached_input_tokens": 10},
        "total_token_usage": {"input_tokens": 168}, "model_context_window": 258400}}}) + "\n")
    with (tmp_path / "events").open("w+b") as events:
        probe.event({"type": "turn.completed", "usage": {"input_tokens": 168}})
        probe.event({"type": "thread.started", "thread_id": "../*"})
        probe.refresh(events)
        assert "input_tokens" not in read_snapshot(target, "codex")
        probe.event({"type": "thread.started", "thread_id": identity})
        probe.refresh(events)
        sample = read_snapshot(target, "codex")
        assert sample["input_tokens"] == 84 and sample["reported_context_window_tokens"] == 258400
        assert identity not in target.read_text()
        with path.open("a") as f:
            f.write('{"type":"compacted"}\n')
        probe.refresh(events)
        assert "input_tokens" not in read_snapshot(target, "codex")


def test_claude_measurement_excludes_subagents_and_resets_at_compaction():
    probe = ContextProbe({"adapter": "claude", "model": "model"}, "prompt")
    probe.event({"type": "assistant", "message": {"usage": {
        "input_tokens": 80, "cache_creation_input_tokens": 5, "cache_read_input_tokens": 15}}})
    probe.event({"type": "assistant", "parent_tool_use_id": "child",
                 "message": {"usage": {"input_tokens": 1000}}})
    probe.event({"type": "system", "subtype": "status", "status": "compacting"})
    assert probe.data["input_tokens"] == 100 and probe.data["compacting"]
    probe.event({"type": "system", "subtype": "compact_boundary"})
    probe.event({"type": "result", "modelUsage": {"model": {"contextWindow": 300000}},
                 "usage": {"input_tokens": 600}})
    context, metrics = subscription_projection("claude", {"effective_context_tokens": 200000}, probe.data)
    assert context["input_tokens"] is None and context["effective_context_tokens"] == 200000
    assert context["reported_context_window_tokens"] == 300000
    assert metrics["native_compaction_count"] == metrics["native_compaction_started_count"] == 1
    assert not metrics["native_compaction_completion_unobserved"]


@pytest.mark.parametrize("invalid", [True, -1, 0.1, None, "15", 2**53])
def test_untrusted_or_partial_samples_are_not_readings(tmp_path, invalid):
    target = tmp_path / SNAPSHOT
    probe = ContextProbe({"adapter": "antigravity", "model": "gemini"}, "prompt")
    probe.event(_step(invalid))
    assert "input_tokens" not in probe.data
    target.write_text(json.dumps({**probe.data, "input_tokens": invalid, "sample_time_ms": 100}))
    assert read_snapshot(target, "antigravity") is None
    target.write_text('{"adapter":')
    assert read_snapshot(target, "antigravity") is None
    target.write_text(json.dumps({**probe.data, "private": "secret"}))
    assert "private" not in read_snapshot(target, "antigravity")
    assert read_snapshot(target, "codex") is None
    link = tmp_path / "link"
    link.symlink_to(target)
    assert read_snapshot(link, "antigravity") is None


def _attempt():
    return AttemptView(attempt_id="a", kind="AGENT", state="OPEN", workflow_id="w", command="LEADER",
                       component_id=None, phase="LEADER", role="expert", slot_ordinal=1, attempt_ordinal=1,
                       terminal_reason=None, process_group_id=None, started_at=1, ended_at=None, gpu_uuid=None,
                       minimum_free_memory_mib=None, latest_free_memory_mib=None, latest_utilization_percent=None,
                       resource_pressure_exceeded=None, context={"effective_context_tokens": 200000})


def test_monitor_frozen_and_open_subscription_context(tmp_path):
    directory = tmp_path / "diagnostics/agents/run/a"
    directory.mkdir(parents=True)
    snapshot = directory / SNAPSHOT
    (directory / "prompt.txt").write_bytes(b"x" * 100)
    attempt = _attempt()
    request = {"required_adapter_version": "antigravity-subscription-bwrap/1"}
    archive = {"usage_source": "native_cli", "prompt_bytes": 10, "native_token_counts": {"input_tokens": 350000}}

    def view(value):
        return _with_live_attempt_context(tmp_path, "run", (value,), {
            "a": {"request": request, "diagnostics": archive}})[0]

    pending = view(replace(attempt, context_tokens=1500))
    assert pending.context_tokens is None and pending.context["prompt_estimated_input_tokens"] == 100
    assert pending.context_source is None
    snapshot.write_text(json.dumps({"adapter": "antigravity", "input_tokens": 100000, "sample_time_ms": 1000,
                                    "prompt_bytes": 42, "compacting": False}))
    live = view(attempt)
    assert (live.context_tokens, live.context_window_tokens, live.context_source) == (100000, 200000, "antigravity_step")
    assert live.cumulative_tokens is None
    legacy = view(replace(attempt, state="CLOSED", cumulative_tokens=350000))
    assert legacy.context_tokens is None and legacy.context["prompt_estimated_input_tokens"] == 10
    assert legacy.cumulative_tokens == 350000
    snapshot.unlink()
    assert view(replace(live, state="CLOSED")).context_tokens == 100000
    assert view(attempt).context_tokens is None


def test_tui_distinguishes_prompt_estimate_and_measurement():
    pytest.importorskip("textual")
    from hypoloom.tui import _subscription_input

    pending = replace(_attempt(), context={"prompt_estimated_input_tokens": 100}, context_window_tokens=200000)
    assert "≈100" in _subscription_input(pending) and "%" not in _subscription_input(pending)
    live = replace(pending, context_tokens=85000, cumulative_tokens=800000)
    assert "42.5%" in _subscription_input(live)
    assert "85000 / 200000" in _subscription_input(live, detail=True)
