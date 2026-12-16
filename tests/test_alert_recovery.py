"""Check delivery against the immutable events, including delayed Host decisions."""
from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from hypoloom import notification_tailer as tailer
from hypoloom.artifacts import ArtifactKey
from hypoloom.domain import AgentCommand
from hypoloom.fake_agent import default_request
from hypoloom.notification_templates import event_text
from hypoloom.observation_api import product_events
from hypoloom.observer_progress import research_progress, result_producers


def test_retry_does_not_consume_the_delivery_id_of_a_later_final_failure(tmp_path, monkeypatch):
    row = {"kind": "AGENT", "state": "CLOSED", "terminal_reason": "FAILED", "started_at": 1, "ended_at": 2,
        "attempt_id": "a1", "observation": {"retry_class": "MODEL", "failure_code": "invalid_candidate",
        "request": {"command": "FINAL_REPORT", "task_context": {"kind": "AUXILIARY"}}}}
    observation = {"run": {"report_language": "zh-CN"}, "events": product_events("r", [], [], [row])}
    raw = next(e for e in observation["events"] if e["type"] == "error")
    assert raw["payload"]["retryable"]
    config = {"sinks": {"telegram": {"enabled": True}}, "events": {"telegram": ["error"]}}
    monkeypatch.setattr(tailer, "load_notification_config", lambda *_: config)
    client = tailer.NotificationTailer(tmp_path / "state", "r", tmp_path / "log", environ={},
        observation_reader=lambda: observation)
    sent = []
    monkeypatch.setattr(client, "_remote", lambda sink: None)
    monkeypatch.setattr(client, "_deliver", lambda sink, event, *args: sent.append(event))
    assert client.poll_once().delivered["telegram"] == 0
    final = {"workflow_kind": "RUN", "workflow_id": "r", "revision": 2, "created_at": 3,
             "payload": {"agent_final_failure": True, "attempt_id": "a1"}}
    observation["events"] = product_events("r", [], [final], [row])
    assert client.poll_once().delivered["telegram"] == 1
    assert client.poll_once().delivered["telegram"] == 0
    assert sent[0]["event_id"] == raw["event_id"]
    assert "最终报告生成失败" in event_text(sent[0], observation)
    assert tailer.telegram_alert({"type": "error", "payload": {}})


def test_only_formal_starts_reset_each_experts_block_sequence():
    owners = {"left": "a", "right": "a", "independent": "b"}
    facts = [{"fact_id": "g", "created_at": 0, "fact_type": "GoalDefined",
              "payload": {"research_contract": {"components": [{"id": k, "owner": v} for k, v in owners.items()]}}}]
    attempts = []

    def add(n, component="left", kind="block", *, end=None):
        experiment = f"e{n}"
        key = ArtifactKey(run_id="r", experiment_id=experiment, execution_id=experiment,
                          attempt_id=f"a{n}", artifact_kind="result")
        obs = {"returncode": 70} if kind == "formal" else {"synthetic_before_spawn": True}
        if kind == "block":
            obs.update(failure_class="implementation_not_verified",
                implementation_verification={"report": {"verdict": "inconclusive"}})
        attempts.append({"kind": "PROCESS", "run_id": "r", "experiment_id": experiment, "execution_id": experiment,
            "attempt_id": key.attempt_id, "started_at": n, "terminal_reason": "CANCELLED" if kind == "cancel" else "FAILED",
            "observation_json": json.dumps(obs)})
        facts.append({"fact_id": f"f{n}", "experiment_id": experiment, "created_at": end or n,
            "fact_type": "CanonicalOutcomeAccepted", "payload": {"component_id": component, "experiment_id": experiment,
                "outcome": "EXECUTION_FAILURE", "artifact_id": key.artifact_id}})

    add(1)
    add(2, "independent")
    add(3, "right")
    attempts.append({**attempts[-1], "attempt_id": "probe", "execution_id": "e3--implementation-probe",
                     "observation_json": '{"returncode": 0}'})
    add(4)
    add(5)
    add(6, kind="formal", end=12)
    add(7)
    add(8)
    add(9, "right")
    add(11, kind="cancel")
    add(13, kind="cancel")
    # Closed independently before the run-level CANCEL, collected afterwards.
    attempts[-1]["ended_at"] = 9.5
    cancel = {"workflow_kind": "RUN", "workflow_id": "r", "command_type": "CANCEL",
              "created_at": 10, "revision": 5, "payload": {"stop_disposition": "CANCELLED"}}
    events = product_events("r", list(reversed(facts)), [cancel], attempts)
    errors = [ev for ev in events if ev["type"] == "experiment_failed"]
    assert len(errors) == 11
    selected = [ev for ev in errors if tailer.telegram_alert(ev)]
    assert [e["payload"]["experiment_id"] for e in selected] == ["e4", "e9", "e6", "e13"]
    view = {"run": {"report_language": "zh-CN"}}
    assert "连续 3 次" in event_text(selected[0], view)
    assert "正式实验执行失败" in event_text(selected[2], view)
    progress = research_progress(facts, result_producers("r", attempts), owners)
    assert progress["left"]["verification_streak"] == 3
    assert progress["independent"]["verification_streak"] == 1
    assert progress["left"]["results"] == dict(measured=0, verification=5, formal_failed=1, cancelled=2, other=0)
    assert progress["left"]["last_failure"]["experiment_id"] == "e6"
    assert tailer.telegram_alert({"type": "experiment_failed", "payload": {"failure_stage": "cancelled"}})


def test_recovery_context_is_bounded_and_does_not_replay_untrusted_output():
    from hypoloom.verification import _repeated_blocks
    from hypoloom.verification_contract import _probe_recovery_hints
    rows = [{"experiment_id": f"e{i}", "report": {"verdict": "inconclusive"}} for i in range(5)]
    rows.append({"experiment_id": "e6", "report": {"verdict": "probe_required"}})
    hint = _repeated_blocks(rows)["repeated_blocks"]
    assert hint["blocked_in_recent_history"] == 5 and len(hint["recent"]) == 2
    rows[2]["report"]["verdict"] = "passed"
    assert not _repeated_blocks(rows)
    hint = _probe_recovery_hints({"observation": {"check_results": {"errors": [
        "ModuleNotFoundError: private_value", "FileNotFoundError", "Tensor device mismatch CPU CUDA"]}}})
    assert all(k in hint for k in ("PYTHONPATH", "read roots", "granted device"))
    assert "private_value" not in hint and not _probe_recovery_hints(None)


def test_retrieval_dates_and_declared_effect_bounds():
    from hypoloom.claude_agent_host import _output_schema
    from hypoloom.literature import query_coverage_guidance
    template = SimpleNamespace(latest_as_of="2026-12-16", filters=SimpleNamespace(year_from=1997, year_to=2026))
    guidance = query_coverage_guidance(template)
    assert "FOUNDATIONAL 1997–2006" in guidance and "2017–2026" in guidance
    request = replace(default_request(AgentCommand.EXPERIMENT_EXECUTION), schema_version=51)
    field = _output_schema(request)["properties"]["declared_effects"]
    assert field["minItems"] == field["maxItems"] == 1
    old = _output_schema(replace(request, schema_version=50))["properties"]["declared_effects"]
    assert "minItems" not in old
    from hypoloom.native_output import decode_output
    schema = {"type": "object", "properties": {"declared_effects": field}}
    effect = {"effect": request.effect_requirements[0]}
    for invalid in ([], [effect, effect]):
        with pytest.raises(ValueError, match="declared_effects"):
            decode_output(json.dumps({"declared_effects": invalid}), schema)
    assert decode_output(json.dumps({"declared_effects": [effect]}), schema)["declared_effects"] == [effect]


def test_json_flush_is_rejected_only_for_direct_misuse():
    from hypoloom.entrypoint_validation import validate_entrypoint
    from hypoloom.execution_workspace import execution_target_environment

    def validate(code, enabled=True):
        validate_entrypoint(["python", "/input/scripts/run.py"], {"scripts/run.py": "import json\n" + code},
                            check_json_print=enabled)

    bad = "print(json.dumps({'phase': 'started'}, flush=True))"
    with pytest.raises(ValueError, match="passes flush to json.dumps"):
        validate(bad)
    validate(bad, False)
    validate("print(json.dumps({}), flush=True)")
    validate("print(json.dumps({}, cls=CustomEncoder, flush=True))")
    validate("def custom(json): " + bad)
    assert not execution_target_environment({"target": None}, 51)
    assert "PYTHONPATH" not in execution_target_environment({"target": {"checkout": "/p:/q"}}, 51)


def test_local_cancellation_requires_explicit_control_and_closed_effects_at_stop():
    from hypoloom.final_report_oracle import _audit_stop_reports

    payload = json.dumps({"stop_disposition": "CANCELLED"})
    cancel = {"command_type": "CANCEL", "workflow_kind": "RUN", "workflow_id": "r",
              "revision": 2, "created_at": 2, "payload_json": payload}
    finished = {**cancel, "command_type": "FINISH_STOP", "revision": 3, "state": "CANCELLED", "created_at": 4}
    process = {"attempt_id": "p", "state": "CLOSED", "ended_at": 3}

    def audit(version, rows, control=cancel):
        return _audit_stop_reports("r", rows, {}, [control, finished], [], aci_version=version)

    assert not audit(51, [process])
    assert audit(50, [process])
    assert audit(51, [dict(process, ended_at=5)])
    assert audit(51, [dict(process, state="OPEN")])
    assert audit(51, [process], dict(cancel, revision=4))
    assert audit(51, [process], dict(cancel, command_type="RESOLVE_CANCEL"))
