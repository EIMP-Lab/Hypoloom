"""Test the scheduling clock against historical decisions with pauses and concurrent work."""
from datetime import datetime, timezone
import json
import sqlite3
from types import SimpleNamespace as NS

import pytest

from hypoloom.batch_oracle import _Audit
from hypoloom.dynamic_workflow import new_cycle_too_late, prelaunch_delay
from hypoloom.research_pause import REASON, ResearchPause


def stamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def test_submit_to_first_dispatch_excludes_probes_retries_training_and_pauses():
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE workflow_transitions (run_id,workflow_id,workflow_kind,revision,created_at);
            CREATE TABLE execution_attempts (run_id,experiment_id,kind,execution_id,attempt_ordinal,
                state,started_at,ended_at,process_group_id,observation_json);
        """)
        def submit(name, start, duration, failure=None):
            db.execute("INSERT INTO workflow_transitions VALUES ('run',?,'EXPERIMENT',1,?)", (name, stamp(start)))
            for suffix, ordinal, delay, group in (("--implementation-probe", 1, 1, 22),
                    ("--formal", 1, duration, 50 if not failure else None), ("--formal", 2, 2000, 51)):
                db.execute("INSERT INTO execution_attempts VALUES ('run',?,'PROCESS',?,?,'CLOSED',?,?,?,?)",
                           (name, name+suffix, ordinal, start+delay, start+delay+4000, group,
                            json.dumps({"synthetic_before_spawn": bool(failure), "failure_class": failure})))
        pause = ResearchPause(intervals=((10, 40),))
        assert prelaunch_delay(db.execute, "run", pause) == 0
        submit("one", 0, 50)
        assert prelaunch_delay(db.execute, "run", pause) == 20
        submit("two", 100, 31, "implementation_not_verified")
        assert prelaunch_delay(db.execute, "run", pause) == 26
        submit("three", 200, 300, "insufficient_wall_time")
        submit("ignored", 500, 800, "unrelated")
        assert prelaunch_delay(db.execute, "run", pause) == 31
        for i in range(5):
            submit(f"fast-{i}", 1500+i, 4)
        assert prelaunch_delay(db.execute, "run", pause) == 4


def test_confirmation_deadline_replay_and_audit_reject_invented_delay(monkeypatch):
    """Replay the last dev refusal relative to its own run clock."""
    from hypoloom import dynamic_workflow, stage_progress
    from hypoloom.agent_aci import AgentACIError
    contract = {"methodology": {"controls": {"product": {"methodology": {"dynamic_workflow": {}}}}},
                "budget": {"wallclock_hours": 2}, "components": []}
    flow = {"time_budget": {}, "stage_transition": {"next_stage": "CONFIRMATION",
            "timing": {"projected_seconds": 82}}}
    monkeypatch.setattr(stage_progress, "request_flow", lambda request: flow)
    clock = NS(remaining=962)
    host = NS(submission_time_limits={}, _batch_enabled=lambda rid: True,
              _research_contract=lambda rid: NS(document=contract), _remaining_wall=lambda rid: clock.remaining,
              store=NS(cached_read=lambda key, fn: 317))
    node = NS(run_id="run", attempt_id="author")
    def check(seconds, **details):
        dynamic_workflow.check_runtime_window(host, node, {"estimated_runtime_seconds": seconds, **details}, None)
    check(82)
    with pytest.raises(AgentACIError, match="runtime_estimate_basis"):
        check(200)
    assert not host.submission_time_limits
    check(200, runtime_estimate_basis="Extra paired validation on measured hardware")
    with monkeypatch.context() as patch:
        patch.setattr(dynamic_workflow.time, "time", lambda: 6238)
        with pytest.raises(AgentACIError, match="500s but only 345s.*317s"):
            check(500)
    reason = host.submission_time_limits["author"]
    assert reason["training_seconds"] == 345 and reason["submit_seconds"] == 62
    with pytest.raises(AgentACIError, match="runtime_estimate_basis"):
        check(82)
    rows = [dict(workflow_id="screen", workflow_kind="EXPERIMENT", revision=1,
                 created_at=stamp(3600), command_type="CREATE_EXPERIMENT", payload_json="{}")]
    attempts = [dict(attempt_id="parent", attempt_ordinal=1, kind="PROCESS", experiment_id="screen",
                     execution_id="formal", process_group_id=123, started_at=3917),
                dict(attempt_id="author", state="CLOSED", kind="AGENT", experiment_id=None,
                     started_at=6000, ended_at=6240, terminal_reason="SUCCEEDED")]
    request = {"command_id": "node", "command": "EXPERIMENT_EXECUTION", "task_context": {"key": {
        "component_id": "component", "expert_slot": "owner", "cycle": 2, "chain": "confirm",
        "experiment_ordinal": 1, "node_kind": "EXPERIMENT_EXECUTION"}}}
    def replay(limit):
        return _Audit("run", attempts, {"author": {"request": request, "submission_time_limit": limit}, "parent": {}},
                      [{"fact_type": "GoalDefined", "fact_id": "goal"}], {"goal": {"research_contract": contract}},
                      rows, [], run_created_at=0)
    assert replay(reason).time_limits[("component", "owner", 2, "confirm")][2] == reason
    for forged in ({"prelaunch_seconds": 620, "training_seconds": 42},
                   {"estimated_runtime_seconds": 82}, {"observed_at": 5900}):
        with pytest.raises(ValueError, match="time limit"):
            replay({**reason, **forged})


def test_design_projects_a_ceiling_for_every_required_observation():
    from hypoloom.dynamic_workflow import plan_observations
    flow = {"time_budget": {"training_seconds": 4231, "prelaunch_seconds": 171}}
    evidence = NS(units=("meld", "iemocap"), replicates=("0", "1"))
    plan_observations(flow, evidence)
    assert flow["observation_budget"]["observations"] == 4
    assert flow["observation_budget"]["max_average_seconds"] == 1057
    other = {}
    plan_observations(other, evidence)
    assert other == {}


@pytest.mark.parametrize("submitted", [True, False])
def test_cycle_prediction_is_scoped_honors_directed_work_and_replays_at_decision_time(submitted):
    contract = {"methodology": {"controls": {"product": {"methodology": {"dynamic_workflow": {}}}}},
                "budget": {"wallclock_hours": 2}, "components": []}
    identity = ("primary", "expert", 1)
    rows = []
    def event(at, command, **payload):
        rows.append(dict(workflow_id="run", workflow_kind="RUN", revision=len(rows)+1, raw_order=len(rows)+1,
                         command_type=command, created_at=stamp(at), state="ACTIVE", payload_json=json.dumps(payload)))
    def proposal(at, cycle, role):
        event(at, "REQUEST_RESEARCH_NODE", task_context={"key": {"component_id": "primary", "expert_slot": role,
             "cycle": cycle, "node_kind": "LITERATURE_REVIEW", "subkind": "QUERY_PLAN"}})
    proposal(10, 1, "another")
    proposal(100, 1, "expert")
    event(150, "PAUSE_PARTICIPANT", participant_control={"reason": REASON, "action": "pause"})
    event(250, "RESUME_PARTICIPANT", participant_control={"reason": REASON, "action": "resume"})
    if submitted:
        event(500, "CREATE_EXPERIMENT", component_id="primary", role="expert", expert_cycle=1)
    else:
        event(500, "REQUEST_RESEARCH_NODE", task_context={"key": {"component_id": "primary",
             "expert_slot": "expert", "cycle": 1, "node_kind": "EXPERIMENT_EXECUTION"}})
    event(6100, "ACCEPT_ADJUDICATION")
    event(6101, "ACCEPT_ADJUDICATION")
    store = NS(cached_read=lambda key, read: read(), inspect=lambda sql, args:
        [r for r in rows if r["command_type"].endswith("_PARTICIPANT")] if "PAUSE_PARTICIPANT" in sql else rows)
    clock = NS(remaining=1200, directed=False)
    host = NS(store=store, _research_contract=lambda _: NS(document=contract), _remaining_wall=lambda _: clock.remaining,
              interaction=NS(directed_round=lambda *_: clock.directed))
    assert not new_cycle_too_late(host, "run", *identity)
    clock.remaining -= 1
    assert new_cycle_too_late(host, "run", *identity)
    clock.directed = True
    assert not new_cycle_too_late(host, "run", *identity)
    clock.directed = False
    proposal(6102, 2, "expert")
    assert not new_cycle_too_late(host, "run", *identity)
    event(6103, "ACCEPT_ADJUDICATION")
    audit = _Audit("run", [], {}, [{"fact_type": "GoalDefined", "fact_id": "goal"}],
                   {"goal": {"research_contract": contract}}, rows, [], run_created_at=0)
    assert not audit.closing_at(6, optional_cycle=identity)
    assert audit.closing_at(7, optional_cycle=identity)
    assert not audit.closing_at(7)
    assert not audit.closing_at(9, optional_cycle=identity)
