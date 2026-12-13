"""Reproduce AGY subscription preflight failures without a real account."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from hypoloom import notification_tailer, subscription_cli
from hypoloom.agent_budget import agent_attempts_exhausted
from hypoloom.agent_context import agent_retry_class
from hypoloom.notification_templates import event_text
from hypoloom.observation_api import product_events
from hypoloom.provider_observation import (
    AGY_SUBSCRIPTION,
    compact_retry_history,
    provider_retry_gate,
    provider_status_text,
)
from hypoloom.subscription_runtime import subscription_failure


@pytest.mark.parametrize(
    "message,code",
    [
        (None, "subscription_login_timeout"),
        (b"context deadline exceeded", "subscription_login_timeout"),
        (b"authentication expired", "subscription_login_required"),
        (b"HTTP 401", "subscription_login_required"),
        (b"HTTP 403", "subscription_access_denied"),
        (b"HTTP 429", "subscription_rate_limited"),
        (b"HTTP 503", "subscription_service_unavailable"),
        (b"connection refused", "subscription_network_error"),
        (b"Unknown status", "subscription_login_unavailable"),
        (
            b'AGY_ERROR: {"status":"UNAUTHENTICATED","error_id":"sensitive"}',
            "subscription_login_required",
        ),
        (
            (
                b'AGY_ERROR: {"short_error":"User location is not supported for the API use","error_code":400,'
                b'"code_kind":"http"}'
            ),
            "subscription_region_unsupported",
        ),
    ],
)
def test_login_leaves_only_bounded_failure_evidence(monkeypatch, message, code):
    def call(command, **kw):
        assert command == ["/runtime/agy", "login", "--status"] and kw["timeout"] == 45
        if message is None:
            raise subprocess.TimeoutExpired(command, 45, output=b"sensitive")
        return subprocess.CompletedProcess(command, 1, b"sensitive@example.com", b"sensitive\n" + message)

    monkeypatch.setattr(subprocess, "run", call)
    with pytest.raises(subscription_cli.SubscriptionLoginError) as exc:
        subscription_cli.check_account("antigravity", {})
    packet = {"subscription_failure": "sign_in", **exc.value.detail}
    assert "sensitive" not in json.dumps(packet)
    diagnostics = subscription_failure(json.dumps(packet), SimpleNamespace(adapter="antigravity"))
    assert diagnostics["subscription_client_error"]["code"] == code
    assert "sensitive" not in json.dumps(diagnostics)
    if code in subscription_cli.SUBSCRIPTION_TERMINAL_ERRORS:
        assert "provider_failure" not in diagnostics
    else:
        assert diagnostics["provider_failure"]["code"] == code
        assert agent_retry_class(code, {"diagnostics": diagnostics}, retryable=True) == "INFRASTRUCTURE"


def entry(start, end, code="subscription_network_error", adapter=AGY_SUBSCRIPTION):
    return {
        "attempt_id": f"a{start}",
        "started_at": start,
        "ended_at": end,
        "state": "CLOSED" if end else "OPEN",
        "code": code,
        "adapter_version": adapter,
        "provider_success": code is None and end is not None,
    }


def gate(history, now, cleared=None):
    return provider_retry_gate(history, cooldown_seconds=18000, cleared_at=cleared, now=now, attempt_limit=3)


def test_login_waves_back_off_and_admit_only_one_eligible_task():
    entries = [entry(1, 10), entry(3, 14)]
    status = gate(entries, 16)
    assert status["state"] == "cooldown" and status["scope"] == "antigravity_login"
    assert status["next_retry_at"] == 74 and status["recovery_attempts"] == 1
    assert "其他服务" in provider_status_text(status, language="zh-CN")
    entries += [
        entry(16, 28, None, "codex-subscription-bwrap/1"),
        entry(21, 49, None, "antigravity-api"),
    ]
    assert gate(entries, 73)["pending"]
    assert not gate(entries, 74)["pending"]
    opened = entry(74, None, None)
    assert gate(entries + [opened], 76)["pending"]
    for start, delay in [(74, 120), (195, 240), (436, 480), (917, 900), (1818, 900)]:
        entries.append(entry(start, start + 1))
        status = gate(entries, start + 1)
        assert status["next_retry_at"] == start + 1 + delay and not status["requires_operator"]
    entries.append(entry(2719, 2720, None))
    assert gate(entries, 2721)["state"] == "ready"


def test_unclassified_login_exhaustion_and_expired_login_wait_for_operator():
    failures = [entry(i, i + 1, "subscription_login_unavailable") for i in (1, 62, 183)]
    assert gate(failures[:2], 64)["next_retry_at"] == 183
    assert gate([*failures[:2], entry(183, 184)], 185)["state"] == "cooldown"
    for rows in (failures, [entry(1, 2, "subscription_login_required")]):
        status = gate(rows, 200)
        assert status["state"] == "waiting_operator" and status["next_retry_at"] is None
        assert "agy login --status" in provider_status_text(status)
        rows.append(entry(202, 203, None, "codex-subscription-bwrap/1"))
        assert gate(rows, 204, 201)["state"] == "recovering"
        assert gate(rows + [entry(204, 205, None)], 206, 201)["state"] == "ready"


def test_compaction_preserves_login_failures_across_other_success_and_late_close():
    history, compact = [], []
    for row in (
        entry(1, 4),
        entry(5, 7, None, "codex"),
        entry(65, 69, None),
        entry(72, 74, None, "codex"),
        entry(2, 75),
    ):
        history.append(row)
        compact = compact_retry_history([*compact, row], cleared_at=None)
        assert gate(compact, 80) == gate(history, 80)
    assert gate(compact, 80)["state"] == "ready"


def test_late_pre_clear_result_cannot_reopen_an_older_login_wait():
    rows = [entry(26, 39), entry(29, 37, None), entry(30, 36, None, "codex")]
    compact = []
    for row in sorted(rows, key=lambda r: r["ended_at"]):
        compact = compact_retry_history([*compact, row], cleared_at=37)
    status = gate(compact, 40, 37)
    assert status == gate(rows, 40, 37)
    assert status["state"] == "recovering" and "scope" not in status


def test_login_check_does_not_pause_codex_after_manual_retry():
    compact = [entry(1, 2, "subscription_login_required")]
    for row in (entry(4, 5, None, "codex"), entry(6, 7, None, "codex")):
        compact = compact_retry_history([*compact, row], cleared_at=3)
        assert gate(compact, 10, 3)["scope"] == "antigravity_login"
    assert gate(compact + [entry(11, 12, None)], 13, 3)["state"] == "ready"


def attempt(row, command="HYPOTHESIS_PROPOSAL"):
    request = {
        "role": "engineer",
        "command": command,
        "component_id": "primary.engineer",
        "required_adapter_version": row["adapter_version"],
        "task_context": {"key": {"chain": "branch-two"}},
    }
    diagnostics = {}
    if row["code"]:
        diagnostics = subscription_failure(
            json.dumps({"subscription_failure": "sign_in", "code": row["code"]}),
            SimpleNamespace(adapter="antigravity"),
        )
    return {
        **row,
        "kind": "AGENT",
        "attempt_ordinal": row["started_at"],
        "terminal_reason": "SUCCEEDED" if row["provider_success"] else "FAILED",
        "observation_json": json.dumps(
            {
                "request": request,
                "diagnostics": diagnostics,
                "failure_code": row["code"],
                "retry_class": "INFRASTRUCTURE",
            }
        ),
    }


def test_deferred_login_never_consumes_node_retries_or_exempts_final_report():
    def exhausted(rows):
        return agent_attempts_exhausted({}, rows, model_fallback=2, infrastructure_fallback=2)

    failures = [entry(i, i + 1) for i in (1, 62, 183, 424)]
    assert not exhausted([attempt(row) for row in failures])
    assert exhausted([attempt(row, "FINAL_REPORT") for row in failures])
    assert "provider_failure" not in subscription_failure(
        '{"subscription_failure":"client_exit","code":"subscription_network_error","exit_code":1}',
        SimpleNamespace(adapter="antigravity"),
    )


def test_error_subscription_delivers_login_wait_recovery_and_final_node_once(tmp_path, monkeypatch):
    facts = [
        {
            "fact_type": "GoalDefined",
            "payload": {"research_contract": {}},
            "fact_id": "g",
            "created_at": 0,
        }
    ]
    rows = [
        attempt(entry(1, 10)),
        attempt(entry(2, 12)),
        attempt(entry(20, 30, None, "codex")),
        attempt(entry(74, 90, None)),
        attempt(entry(95, 110, "subscription_region_unsupported")),
    ]
    transitions = [
        {
            "workflow_kind": "RUN",
            "workflow_id": "run",
            "revision": 3,
            "created_at": 110,
            "payload": {"agent_final_failure": True, "attempt_id": "a95"},
        }
    ]
    events = product_events("run", facts, transitions, rows)
    observation = {"run": {"report_language": "zh-CN"}, "events": events}
    config = {
        "sinks": {"telegram": {"enabled": True}},
        "events": {"telegram": ["error"]},
    }
    monkeypatch.setattr(notification_tailer, "load_notification_config", lambda *args: config)
    tailer = notification_tailer.NotificationTailer(
        tmp_path / "state",
        "run",
        tmp_path / "notifications",
        environ={},
        observation_reader=lambda: observation,
    )
    delivered = []
    monkeypatch.setattr(tailer, "_remote", lambda sink: None)
    monkeypatch.setattr(tailer, "_deliver", lambda sink, event, *args: delivered.append(event))
    assert tailer.poll_once().delivered["telegram"] == 3
    assert tailer.poll_once().delivered["telegram"] == 0
    messages = {e["type"]: event_text(e, observation) for e in delivered}
    assert "登录检查受阻" in messages["provider_waiting"] and "engineer" in messages["provider_waiting"]
    assert "AGY 订阅已恢复" in messages["provider_recovered"] and "a74" in messages["provider_recovered"]
    assert "专家节点已停止重试" in messages["error"] and "branch-two" in messages["error"]
