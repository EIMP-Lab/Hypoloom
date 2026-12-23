"""Dispatch must distinguish unfinished scans, service waits and scientific failures."""
from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from hypoloom.agent_budget import agent_attempts_exhausted
from hypoloom.domain import AgentCommand, AttemptTerminalReason
from hypoloom.fake_agent import default_request
from hypoloom.notification_templates import event_text
from hypoloom.observation_api import product_events
from hypoloom.provider_observation import (AGY_SUBSCRIPTION, CODEX_SUBSCRIPTION, compact_retry_history,
    provider_retry_gate, provider_status_text, route_blocked)
from hypoloom.provider_recovery import codex_subscription_failure
from hypoloom.workflow_host import WorkflowHost
from test_submission_recovery import host as host


def idle_driver():
    components = [SimpleNamespace(component_id=role, owner_role=role, tier=SimpleNamespace(value="must"),
                                  dependencies=(), batch_pending=False, proposal_terminal=True)
                  for role in ("ml", "engineer", "math", "language")]
    contract = SimpleNamespace(components=components, document={})
    seen, snapshots, proposed = [], [], []
    driver = SimpleNamespace(
        _batch_cursors={}, request_errors={}, _tick_deadline=0, store=SimpleNamespace(total_changes=0, latest_transition=lambda _: {}),
        interaction=SimpleNamespace(priority_roles=lambda _: (), leader_round=lambda *_: None,
                                    debate=SimpleNamespace(designated_round=lambda *_: None)),
        _research_contract=lambda _: contract,
        _batch_history=lambda _, cid, role: seen.append(cid) or SimpleNamespace(batches=[], latest=None),
        _policy_snapshot=lambda _: snapshots.append(1) or contract,
        _drive_expert_proposal=lambda run, cid, *args, **kw: proposed.append(cid))
    return driver, components, seen, snapshots, proposed


def test_idle_sweep_finishes_even_when_each_slice_starts_over_deadline():
    driver, _, seen, snapshots, _ = idle_driver()
    step = lambda: WorkflowHost._drive_batches(driver, "run")
    assert [step() for _ in range(8)] == [True, True, True, False] * 2
    assert set(seen[:4]) == set(seen[4:]) == {"ml", "engineer", "math", "language"}
    driver._tick_deadline = None
    snapshots.clear()
    assert not step() and len(snapshots) == 1


@pytest.mark.parametrize("change", ["write", "priority"])
def test_partial_idle_sweep_never_skips_new_work(change):
    driver, components, _, _, proposed = idle_driver()
    assert WorkflowHost._drive_batches(driver, "run")
    components[0].proposal_terminal = False
    if change == "write":
        driver.store.total_changes += 1
    else:
        driver.interaction.priority_roles = lambda _: ("math",)
    assert all(WorkflowHost._drive_batches(driver, "run") for _ in range(4))
    assert proposed == ["ml"]


def interrupted(phase="turn_failed", code="nonzero_exit"):
    return {"failure_code": code, "retry_class": "INFRASTRUCTURE",
            "diagnostics": {"runtime_adapter": "codex", "auth_mode": "subscription",
                            "codex_exit": {"phase": phase, "exit_code": 1, "stderr_present": True}}}


def test_only_interrupted_subscription_turns_and_known_transients_defer_node_failure():
    req = SimpleNamespace(required_adapter_version=CODEX_SUBSCRIPTION, command=AgentCommand.LEADER)
    assert codex_subscription_failure(req, interrupted())["code"] == "codex_turn_failed"
    for code in ("subscription_network_error", "subscription_service_unavailable", "subscription_proxy_tunnel_failed"):
        assert codex_subscription_failure(req, interrupted(code=code))["source"] == "codex_subscription"
    for code in ("subscription_quota_exhausted", "subscription_rate_limited", "subscription_access_denied",
                 "invalid_candidate", "timed_out", "subscription_model_unavailable"):
        assert not codex_subscription_failure(req, interrupted(code=code))
    for phase in ("before_turn", "during_turn", "after_completion", "unknown"):
        assert not codex_subscription_failure(req, interrupted(phase))
    assert not codex_subscription_failure(req, dict(interrupted(), retry_class="MODEL"))
    assert not codex_subscription_failure(req, dict(interrupted(), subscription_wait=True))
    req.command = AgentCommand.FINAL_REPORT
    assert not codex_subscription_failure(req, interrupted())
    req.command = AgentCommand.LEADER
    req.required_adapter_version = "codex-api"
    assert not codex_subscription_failure(req, interrupted())


def event(start, end, code=None, adapter=CODEX_SUBSCRIPTION):
    return {"attempt_id": f"attempt-{start}", "started_at": start, "ended_at": end, "code": code,
            "state": "OPEN" if end is None else "CLOSED", "adapter_version": adapter,
            "provider_success": end is not None and code is None}


def retry(rows, now, clear=None):
    return provider_retry_gate(rows, cooldown_seconds=18000, cleared_at=clear, now=now, attempt_limit=3)


def test_bounded_codex_slow_trials_use_real_work_and_keep_manual_clear():
    rows = [dict(event(n, n + 5, "codex_turn_failed"), schema_version=51) for n in (1, 2, 70, 200)]
    legacy = [dict(r, schema_version=50) for r in rows]
    assert retry(legacy, 205)["state"] == "waiting_operator"
    assert retry(rows, 207, clear=206)["state"] == "recovering"
    assert provider_retry_gate(rows, cooldown_seconds=0, cleared_at=None, now=208,
                               attempt_limit=1)["state"] == "waiting_operator"
    for delay in (900, 1800, 3600):
        now = rows[-1]["ended_at"]
        state = retry(rows, now)
        assert state["state"] == "cooldown" and state["slow_retry"]
        assert state["next_retry_at"] == now + delay
        assert "低频" in provider_status_text(state, language="zh-CN")
        trial = now + delay
        assert retry(rows, trial)["state"] == "recovering"
        assert retry(rows + [event(trial, None)], trial + 1)["pending"]
        assert retry(rows + [event(trial, trial + 2)], trial + 3)["state"] == "ready"
        rows.append(dict(event(trial, trial + 5, "codex_turn_failed"), schema_version=51))
    assert retry(rows, trial + 3601)["state"] == "waiting_operator"
    assert retry(rows, trial + 3601)["next_retry_at"] is None


def test_parallel_failures_one_recovery_call_and_independent_routes():
    rows = [event(1, 10, "codex_turn_failed"), event(2, 12, "codex_turn_failed"),
            event(3, 14, "subscription_network_error", AGY_SUBSCRIPTION), event(16, 18, adapter="codex-api")]
    state = retry(rows, 20)
    text = provider_status_text(state, language="zh-CN")
    assert "Codex" in text and "AGY" in text
    assert state["recovery_attempts"] == 1
    assert route_blocked(state, CODEX_SUBSCRIPTION) and route_blocked(state, AGY_SUBSCRIPTION)
    assert not route_blocked(state, "codex-api")
    assert not route_blocked(retry(rows, 72), CODEX_SUBSCRIPTION)
    assert route_blocked(retry(rows, 72), AGY_SUBSCRIPTION)
    assert route_blocked(retry(rows + [event(72, None)], 76), CODEX_SUBSCRIPTION)
    rows.extend([event(72, 78), event(4, 80, "codex_turn_failed")])
    assert retry(rows, 81)["scope"] == "antigravity_login"
    assert not route_blocked(retry(rows, 81), CODEX_SUBSCRIPTION)
    rows.append(event(82, 83, adapter=AGY_SUBSCRIPTION))
    assert retry(rows, 84)["state"] == "ready"
    compact = []
    for i, row in enumerate(rows, 1):
        compact = compact_retry_history([*compact, row], cleared_at=None)
        assert retry(compact, 85) == retry(rows[:i], 85)


def test_subscription_events_confirm_recovery_only_on_the_matching_route():
    from hypoloom.observation_api import _provider_auth_events
    rows = [event(10, 12, "codex_turn_failed"), event(11, 14, "subscription_network_error", AGY_SUBSCRIPTION),
            event(8, 16), event(20, 25, adapter="codex-api"), event(72, 78), event(74, 80, adapter=AGY_SUBSCRIPTION)]
    for row in rows:
        diagnostic = {"provider_failure": {"code": row["code"]}} if row["code"] else {}
        row.update(kind="AGENT", terminal_reason="SUCCEEDED" if row["provider_success"] else "FAILED",
                   observation_json=json.dumps({"request": {"required_adapter_version": row["adapter_version"]},
                                                "diagnostics": diagnostic}))
    facts = [{"fact_type": "GoalDefined", "payload": {"research_contract": {}}}]
    events = _provider_auth_events("r", facts, [], rows)
    assert [(e["created_at"], e["type"], e["payload"]["scope"]) for e in events] == [
        (12, "provider_waiting", "codex_subscription"), (14, "provider_waiting", "antigravity_login"),
        (78, "provider_recovered", "codex_subscription"), (80, "provider_recovered", "antigravity_login")]


def test_repeated_unknown_turns_wait_for_clear_then_one_successful_trial():
    rows = [event(i, i + 1, "codex_turn_failed") for i in (1, 62, 183)]
    state = retry(rows, 200)
    assert state["requires_operator"] and state["next_retry_at"] is None
    assert "原因未明" in provider_status_text(state, language="zh-CN")
    assert retry(rows, 201, clear=200)["state"] == "recovering"
    assert retry(rows + [event(202, None)], 205, clear=200)["pending"]
    assert retry(rows + [event(202, 203)], 205, clear=200)["state"] == "ready"
    known = [event(i, i + 1, "codex_network_error") for i in (1, 62, 183, 424)]
    assert retry(known, 430)["next_retry_at"] == 905


def test_codex_failure_persists_as_provider_wait_and_recovers_across_tasks(host, monkeypatch):
    request = replace(default_request(AgentCommand.LEADER), required_adapter_version=CODEX_SUBSCRIPTION,
                      owner_workflow_id="run-fake")
    contract = SimpleNamespace(document={"budget": {"max_infrastructure_retries": 2}})
    monkeypatch.setattr(host, "_research_contract", lambda _: contract)
    def begin(req, start):
        with host.store.transaction() as tx:
            tx.record_command({"command_id": req.command_id, "run_id": req.run_id, "workflow_id": req.run_id,
                               "command_type": "REQUEST_AUXILIARY", "request": {}})
            tx.open_attempt({"attempt_id": req.attempt_id, "run_id": req.run_id, "workflow_id": req.run_id,
                             "command_id": req.command_id, "kind": "AGENT", "attempt_ordinal": 1,
                             "host_generation": "fixture", "started_at": start, "observation": {"request": req.to_dict()}})
    begin(request, 1)
    host._agent_failure(request, AttemptTerminalReason.FAILED, "nonzero_exit", retryable=True,
                        details={"diagnostics": interrupted()["diagnostics"]})
    rows = host.store.list_attempts(run_id=request.run_id)
    assert not agent_attempts_exhausted({}, rows, model_fallback=1, infrastructure_fallback=1)
    state = host._provider_retry_status(request.run_id)
    assert state["scope"] == "codex_subscription"
    assert not host._expert_final_failures(request.run_id)
    assert not route_blocked(state, AGY_SUBSCRIPTION)
    trial = replace(default_request(AgentCommand.VERIFY_IMPLEMENTATION), required_adapter_version=CODEX_SUBSCRIPTION,
                    owner_workflow_id="run-fake", attempt_id="trial")
    start = state["next_retry_at"]
    monkeypatch.setattr("hypoloom.host_settings.time.time", lambda: start + 3)
    assert not route_blocked(host._provider_retry_status(request.run_id), CODEX_SUBSCRIPTION)
    begin(trial, start)
    assert route_blocked(host._provider_retry_status(request.run_id), CODEX_SUBSCRIPTION)
    with host.store.transaction() as tx:
        tx.close_attempt(trial.attempt_id, terminal_reason="SUCCEEDED", ended_at=start + 1, payload={})
    assert host._provider_retry_status(request.run_id)["state"] == "ready"
    events = product_events(request.run_id, [{"fact_type": "GoalDefined", "payload": {"research_contract": contract.document},
                                             "fact_id": "g", "created_at": 0}], [], host.store.list_attempts())
    service = [e for e in events if e["type"].startswith("provider_")]
    assert [e["type"] for e in service] == ["provider_waiting", "provider_recovered"]
    assert all(e["payload"]["scope"] == "codex_subscription" for e in service)
    assert not any(e["type"] == "error" for e in events)
    assert "Codex 订阅调用暂停" in event_text(service[0], {"run": {"report_language": "zh-CN"}})
