"""Regression cases from the two-hour dev trial. All work is local to test roots."""
import copy
import json
import time
from dataclasses import replace

import pytest

from hypoloom import workflow_host
from hypoloom.agent_aci import AgentACIError, with_output_digest
from hypoloom.domain import AgentCommand
from hypoloom.dynamic_workflow import available_wall, closeout_windows
from hypoloom.monitor import build_status_projection
from hypoloom.oracle import Oracle
from hypoloom.verification_contract import context, review_schema, validate_review
from test_dynamic_workflow import dynamic_execution as dynamic_execution, product
from test_execution_handoff import handoff
from test_host_experiment_tools import _until, execution as execution


def check_audit(host, run_id):
    report = Oracle(host.store.database_path, host.publisher.root).audit(run_id)
    assert report.ok, report.to_dict()


def _unselected_revision(dynamic_execution, monkeypatch):
    host, author, args = dynamic_execution
    run = author.run_id
    invoke = host.agent.invoke

    def revise(request):
        response = invoke(request)
        if request.command is AgentCommand.HYPOTHESIS_UPDATE:
            candidate = dict(response.typed_candidate, update_disposition="REVISE_NEXT_CYCLE")
            candidate.pop("termination_reason", None)
            return with_output_digest(replace(response, typed_candidate=candidate))
        return response

    monkeypatch.setattr(host.agent, "invoke", revise)
    with pytest.raises(AgentACIError, match="No submission was charged"):
        host.handle_agent_tool(author.attempt_id, "submit_experiment", dict(args, estimated_runtime_seconds=7200))
    host._finish_fake_agent(author, invoke(author))
    return host, run


def _advance_to_remaining(host, run, monkeypatch, remaining):
    from datetime import datetime, timezone
    # Advance this fixture's clocks together. The independent Oracle reads
    # SQLite decision timestamps, never the Host's view of remaining time.
    wallclock = workflow_host.wallclock_remaining_seconds
    seconds, offset = time.time, host._remaining_wall(run) - remaining
    monkeypatch.setattr(time, "time", lambda: seconds() + offset)

    def now():
        return datetime.fromtimestamp(time.time(), timezone.utc)

    monkeypatch.setattr(workflow_host, "wallclock_remaining_seconds", lambda *a: wallclock(*a, now=now()))
    host.store._db.create_function("strftime", -1,
        lambda *_: now().isoformat(timespec="milliseconds").replace("+00:00", "Z"))


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
@pytest.mark.parametrize("boundary", ["proposal", "inputs"])
def test_unselected_revision_crosses_planning_deadline_without_halting(dynamic_execution, monkeypatch, boundary):
    host, run = _unselected_revision(dynamic_execution, monkeypatch)
    crossed = []
    proposal, inputs = host._drive_expert_proposal, host._expert_inputs

    def expire():
        crossed.append(boundary)
        _advance_to_remaining(host, run, monkeypatch, 899.997)

    def plan(*args, **kwargs):
        if boundary == "proposal" and kwargs.get("cycle") == 2:
            expire()
        return proposal(*args, **kwargs)

    def build(run_id, task, *args):
        if boundary == "inputs" and getattr(getattr(task, "key", None), "cycle", None) == 2:
            expire()
        return inputs(run_id, task, *args)

    monkeypatch.setattr(host, "_drive_expert_proposal", plan)
    monkeypatch.setattr(host, "_expert_inputs", build)
    _until(host, lambda: host.store.latest_transition(run)["state"] in {"COMPLETED", "FAILED"})
    assert crossed == [boundary]
    assert host.store.latest_transition(run)["state"] == "COMPLETED"
    assert not host.dispatch_errors and not host.request_errors.get(run)
    assert host._workflow_budget(run)["submissions"] == 0
    assert not host.store.list_attempts(state="OPEN")
    assert not host.store.inspect("SELECT 1 FROM execution_attempts WHERE "
        "json_extract(observation_json, '$.request.task_context.key.cycle')=2")
    check_audit(host, run)


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
@pytest.mark.parametrize("interrupted", [AgentCommand.CYCLE_REPORT, AgentCommand.LITERATURE_REVIEW])
@pytest.mark.parametrize("remaining", [899.997, 180, -1])
def test_recovery_of_unselected_revision_respects_closeout_windows(
    dynamic_execution, monkeypatch, interrupted, remaining,
):
    host, run = _unselected_revision(dynamic_execution, monkeypatch)
    finish = host._finish_fake_agent
    held = []

    def interrupt(request, *args, **kwargs):
        if request.command is interrupted:
            held.append(request.attempt_id)
            return
        return finish(request, *args, **kwargs)

    monkeypatch.setattr(host, "_finish_fake_agent", interrupt)
    _until(host, lambda: bool(held))
    assert host.store.latest_transition(run)["state"] == "ACTIVE"
    assert [row["attempt_id"] for row in host.store.list_attempts(state="OPEN")] == held
    prior = {row["attempt_id"] for row in host.store.list_attempts()}
    host.close()
    recovered = workflow_host.WorkflowHost(host.state_root)
    try:
        # Set the fixture clock before the new Host records the abandoned attempt.
        recovered.store.initialize()
        _advance_to_remaining(recovered, run, monkeypatch, remaining)
        recovered.initialize()
        assert recovered.store.get_attempt(held[0])["terminal_reason"] == "LOST"
        _until(recovered, lambda: recovered.store.latest_transition(run)["state"] in {"COMPLETED", "FAILED"})
        assert recovered.store.latest_transition(run)["state"] == ("COMPLETED" if remaining > 0 else "FAILED")
        assert not recovered.dispatch_errors and not recovered.request_errors.get(run)
        assert not recovered.store.list_attempts(state="OPEN")
        assert not recovered.store.list_attempts(kind="PROCESS")
        assert not recovered.store.list_facts(run, "CanonicalOutcomeAccepted")
        assert recovered._workflow_budget(run)["submissions"] == 0
        after = []
        for row in recovered.store.list_attempts():
            if row["attempt_id"] in prior:
                continue
            observation = json.loads(row["observation_json"])
            after.append((observation["request"]["command"], row["terminal_reason"]))
            if row["terminal_reason"] == "FAILED":
                assert observation["failure_code"] == "profile_budget_exhausted"
        expected = [("FINAL_REPORT", "SUCCEEDED" if remaining > 0 else "FAILED")]
        if interrupted is AgentCommand.CYCLE_REPORT:
            expected.extend((stage, "SUCCEEDED" if remaining > 300 else "FAILED")
                            for stage in ("CYCLE_REPORT", "SELF_EVOLVE"))
        assert sorted(after) == sorted(expected)
        check_audit(recovered, run)
    finally:
        recovered.close()


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
def test_time_refusal_survives_unselected_revision_through_synthesis(dynamic_execution, monkeypatch):
    host, author, args = dynamic_execution
    invoke = host.agent.invoke
    seen = []

    def revise(request):
        response = invoke(request)
        key = getattr(request.task_context, "key", None)
        if key and key.cycle == 2:
            seen.append(request)
        if request.command is AgentCommand.HYPOTHESIS_UPDATE and key.cycle == 1:
            candidate = dict(response.typed_candidate, update_disposition="REVISE_NEXT_CYCLE")
            candidate.pop("termination_reason", None)
            return with_output_digest(replace(response, typed_candidate=candidate))
        return response

    monkeypatch.setattr(host.agent, "invoke", revise)
    with pytest.raises(AgentACIError, match="No submission was charged"):
        host.handle_agent_tool(author.attempt_id, "submit_experiment", dict(args, estimated_runtime_seconds=7200))
    reason = host.submission_time_limits[author.attempt_id]
    host._finish_fake_agent(author, invoke(author))
    _until(host, lambda: host.dispatch_errors or host.local_execution_agents or
           host.store.latest_transition(author.run_id)["state"] in {"COMPLETED", "FAILED"})
    assert not host.dispatch_errors
    proposals = [r for r in seen if r.command is AgentCommand.HYPOTHESIS_PROPOSAL]
    assert [r.task_context.key.subkind.value for r in proposals] == ["FORWARD", "BACKWARD", "SYNTHESIS"]
    for request in proposals:
        item = next(i for i in request.input_artifacts if i.ref.endswith("--batch-context"))
        assert json.loads(item.content_bytes())["submission_time_limits"] == {author.task_context.key.chain: reason}
    assert host._workflow_budget(author.run_id)["submissions"] == 0
    check_audit(host, author.run_id)
    _until(host, lambda: host.store.latest_transition(author.run_id)["state"] in {"COMPLETED", "FAILED"})
    assert host.store.latest_transition(author.run_id)["state"] == "COMPLETED"
    assert not host.store.list_attempts(state="OPEN")
    assert host._workflow_budget(author.run_id)["formal"] == 1
    assert len(host.store.list_facts(author.run_id, "CanonicalOutcomeAccepted")) == 1
    check_audit(host, author.run_id)


def test_nested_probe_batch_keeps_metadata_and_uses_reloaded_device(monkeypatch):
    from collections import namedtuple
    import sys
    from types import SimpleNamespace
    from hypoloom.verification_probe import batch_to_device

    class Tensor:
        def __init__(self, device):
            self.device = device

        def to(self, *, device):
            return Tensor(device)

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(Tensor=Tensor))
    pair = namedtuple("Pair", "data label")
    batch = {"inputs": [(pair(Tensor("cpu"), Tensor("cpu")), "sample")], "flags": None}
    result = batch_to_device(batch, "cuda:1")
    assert result["inputs"][0][0].data.device == result["inputs"][0][0].label.device == "cuda:1"
    assert batch["inputs"][0][0].label.device == "cpu"
    assert result["inputs"][0][1] == "sample" and result["flags"] is None


@pytest.mark.parametrize("args,error", [
    ("{}, change, control=left, target=right", "sample must be callable"),
    ("draw, change, control=('x','y'), target=right", "control must be callable"),
    ("draw, change, control=left", "target"),
    ("draw, change, left, right", "positional"),
])
def test_paired_fixture_rejects_invalid_literal_before_running(args, error):
    from hypoloom.verification_contract import validate_probe_calls
    for name, statement in (("p.paired_inputs", "import hypoloom_probe as p"),
                            ("pair", "from hypoloom_probe import paired_inputs as pair")):
        source = f"{statement}\n{name}({args})"
        with pytest.raises(ValueError, match=error):
            validate_probe_calls(source, "verification/probe.py", smoke=False, dynamic=True)
        validate_probe_calls(source, "verification/probe.py", smoke=True, dynamic=False)


def test_typed_fixture_supports_nested_selections_and_keeps_control_fixed(monkeypatch):
    from types import SimpleNamespace
    from hypoloom import verification_probe as runner
    monkeypatch.setattr(runner, "_active", SimpleNamespace(plan={"probe_sources": ["verification/probe.py"]}))
    def run(sample, change, **options):
        return runner.paired_inputs(sample, change, control=lambda b: (b["x"], b["y"]),
                                    target=lambda b: b["z"], **options)
    def sample():
        return {"x": {"v": [1, 2]}, "y": 0, "z": [0, 1]}
    def change(b):
        b["z"][0] += 1
    first, second = run(sample, change)
    assert (first["z"][0], second["z"][0]) == (0, 1)
    with pytest.raises(runner.FixtureError, match="sample must be callable"):
        run(sample(), change)
    with pytest.raises(runner.FixtureError, match="changed the control"):
        run(sample, lambda b: (change(b), b["x"]["v"].append(0)))
    with pytest.raises(runner.FixtureError, match="did not change"):
        run(sample, lambda b: None)
    def broken_candidate(b):
        raise TypeError("inside candidate")
    with pytest.raises(TypeError, match="inside candidate"):
        run(sample, broken_candidate)


def test_paired_nested_numpy_does_not_broadcast_or_accept_different_types():
    np = pytest.importorskip("numpy")
    from hypoloom.verification_probe import _paired_equal
    value = np.array([1, 2])
    assert _paired_equal((value,), (value.copy(),))
    assert not _paired_equal((value,), (value.reshape((1, 2)),))
    assert not _paired_equal((value,), (value.astype(float),))
    assert not _paired_equal([value], (value,))


def test_closeout_uses_one_total_and_no_implicit_limit():
    contract = {"methodology": {"controls": {"product": product()}}, "budget": {"wallclock_hours": 2}}
    assert closeout_windows(contract) == (600, 300)
    assert available_wall(contract, 900, "EXPERIMENT_DESIGN_IMPLEMENT") == 0
    assert available_wall(contract, 901, "EXPERIMENT_EXECUTION") == 1
    assert available_wall(contract, 901, "LITERATURE_REVIEW") == 1
    assert available_wall(contract, 901, "ADJUDICATE") == 601
    assert available_wall(contract, 300, "VERIFY_IMPLEMENTATION") == 0
    assert available_wall(contract, 113, "FINAL_REPORT") == 113
    assert available_wall(contract, 0, "FINAL_REPORT") == 0
    assert available_wall(contract, None, "FINAL_REPORT") is None
    assert available_wall({"budget": contract["budget"]}, 45, "EXPERIMENT_EXECUTION") == 45
    assert closeout_windows({**contract, "budget": {}}) == (0, 0)
    contract["budget"]["wallclock_hours"] = 0.25
    assert closeout_windows(contract) == (90, 45)


def test_relative_captured_command_corrected_before_charging(dynamic_execution):
    host, author, args = dynamic_execution
    for command in ("python ./experiment.py", ["python3", "./experiment.py"]):
        with pytest.raises(AgentACIError, match="/input/experiment.py"):
            host.handle_agent_tool(author.attempt_id, "submit_experiment", dict(args, command=command))
    assert host._workflow_budget(author.run_id)["submissions"] == 0
    # sandbox_command already resolves this exact legacy main-file spelling.
    host.handle_agent_tool(author.attempt_id, "submit_experiment", dict(args, command=["python", "experiment.py"]))
    assert host._workflow_budget(author.run_id)["submissions"] == 1


def test_nested_script_and_existing_input_mount():
    from types import SimpleNamespace
    from hypoloom.dynamic_workflow import _check_python_path
    candidate = SimpleNamespace(execution_argv=("python", "scripts/screen.py"),
        measurement=SimpleNamespace(parser_files=["parse.py"]))
    args = {"workspace_files": [{"path": "scripts/screen.py"}]}
    with pytest.raises(AgentACIError, match="/input/scripts/screen.py"):
        _check_python_path(candidate, args)
    candidate.execution_argv = ("python", "/input/scripts/screen.py")
    _check_python_path(candidate, args)


def test_captured_python_script_and_sample_keep_distinct_commands():
    from types import SimpleNamespace
    from hypoloom.dynamic_workflow import _check_python_path
    script = "/input/scripts/screen.py"
    candidate = SimpleNamespace(execution_argv=(script,), measurement=SimpleNamespace(parser_files=["parse.py"]))
    args = {"workspace_files": [{"path": "scripts/screen.py"}]}
    with pytest.raises(AgentACIError, match="python /input/scripts/screen.py"):
        _check_python_path(candidate, args)
    candidate.execution_argv = ("python", script, "--config", "/input/cfg.json")
    for extra in (list(candidate.execution_argv), ["python", script, "--sample"]):
        args["entrypoint_smoke"] = {"args": extra, "outputs": ["result.json"]}
        with pytest.raises(AgentACIError, match="appended"):
            _check_python_path(candidate, args)
    for extra in (["--sample"], ["--compare", script], ["--config", "/input/tiny.json"]):
        args["entrypoint_smoke"]["args"] = extra
        _check_python_path(candidate, args)
    for cmd in (("/installed/tool.py",), ("sh", "/input/main.sh"), ("python", "-m", "runner")):
        candidate.execution_argv = cmd
        _check_python_path(candidate, args)


def test_sample_repeating_command_rejected_before_submission(dynamic_execution):
    host, author, args = dynamic_execution
    command = ["python", "/input/experiment.py"]
    sample = {"args": command, "outputs": ["result.json"]}
    with pytest.raises(AgentACIError, match="appended") as error:
        host.handle_agent_tool(author.attempt_id, "submit_experiment",
            dict(args, command=command, entrypoint_smoke=sample))
    assert error.value.code == "invalid_entrypoint_smoke"
    assert host._workflow_budget(author.run_id)["submissions"] == 0


def test_historical_budget_accounts_for_pause_and_excludes_future_events():
    from hypoloom.batch_oracle import _Audit
    from hypoloom.research_pause import REASON
    from datetime import datetime, timezone
    contract = {"methodology": {"controls": {"product": product()}}, "budget": {"wallclock_hours": 2},
                "components": []}
    def event(n, t, action=None):
        control = {"participant_control": {"action": action, "reason": REASON}} if action else {}
        return {"workflow_id": "run", "workflow_kind": "RUN", "state": "ACTIVE",
                "revision": n, "raw_order": n, "created_at": datetime.fromtimestamp(t, timezone.utc).isoformat(),
                "command_type": action.upper() + "_PARTICIPANT" if action else "ACCEPT_ADJUDICATION",
                "payload_json": json.dumps(control)}
    audit = _Audit("run", [], {}, [{"fact_type": "GoalDefined", "fact_id": "goal"}],
        {"goal": {"research_contract": contract}}, [event(1, 120, "pause"), event(2, 720, "resume"),
            event(3, 6899), event(4, 6900)], [], run_created_at=0)
    assert not audit.closing_at(3)
    assert audit.closing_at(4)
    assert not audit.closing_at(5)


@pytest.mark.parametrize("dynamic_execution", [{"max_consecutive_blocks": 1}], indirect=True)
def test_missing_evidence_releases_slot_without_stopping_expert(dynamic_execution, monkeypatch):
    host, author, args = dynamic_execution
    invoke = host.agent.invoke
    def review(request):
        response = invoke(request)
        if request.command is AgentCommand.VERIFY_IMPLEMENTATION:
            candidate = dict(response.typed_candidate, verdict="inconclusive", probe=None)
            return with_output_digest(replace(response, typed_candidate=candidate))
        return response
    monkeypatch.setattr(host.agent, "invoke", review)
    result = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)
    host._finish_fake_agent(author, handoff(author, result["exp_id"]))
    _until(host, lambda: bool(host.local_execution_agents))
    view = host._workflow_budget(author.run_id)
    assert view["submissions"] == view["blocked"] == view["unverified"] == 1
    assert view["changes_required"] == view["formal"] == view["reserved"] == 0
    assert not view["roles"][author.role]["stopped"]
    status = build_status_projection(host.store, author.run_id, quiescent_for_backup=False)
    assert status["research_progress"][author.component_id]["verification_streak"] == 0
    check_audit(host, author.run_id)


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
@pytest.mark.parametrize("remaining", [0, 180])
def test_run_dispatch_quarantine_keeps_deadline_and_stops(dynamic_execution, monkeypatch, remaining):
    host, author, args = dynamic_execution
    with pytest.raises(AgentACIError, match="No submission was charged"):
        host.handle_agent_tool(author.attempt_id, "submit_experiment", dict(args, estimated_runtime_seconds=7200))
    host._finish_fake_agent(author, host.agent.invoke(author))
    host.dispatch_errors[author.run_id] = {"phase": "dispatch", "exception_type": "ValueError"}
    host.tick()
    assert host.store.latest_transition(author.run_id)["state"] == "ACTIVE"
    monkeypatch.setattr(workflow_host, "wallclock_remaining_seconds", lambda *args: remaining)
    _until(host, lambda: host.store.latest_transition(author.run_id)["state"] == "FAILED")
    controls = host._stop_controls(author.run_id)
    assert controls[0]["command_type"] == "FAIL_INTEGRITY"
    assert controls[0]["payload"]["reason"] == "dispatch_blocked_at_closeout"
    assert (controls[-1]["command_type"] == "FINAL_REPORT_FAILED") == (remaining == 0)
    assert not host.store.list_attempts(state="OPEN")
    assert not host.store.list_facts(author.run_id, "GoalVerdictRecorded")
    check_audit(host, author.run_id)


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
def test_final_report_can_run_after_research_budget_expires(dynamic_execution, monkeypatch):
    host, author, args = dynamic_execution
    result = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)
    host._finish_fake_agent(author, handoff(author, result["exp_id"]))
    _until(host, lambda: host.store.latest_transition(result["exp_id"])["state"] == "TERMINAL")
    monkeypatch.setattr(workflow_host, "wallclock_remaining_seconds", lambda *a: 180)
    seen = []
    invoke = host.agent.invoke
    def observe(request):
        seen.append((request.command.value, request.budget.wall_seconds))
        return invoke(request)
    monkeypatch.setattr(host.agent, "invoke", observe)
    _until(host, lambda: host.store.latest_transition(author.run_id)["state"] in {"COMPLETED", "FAILED"})
    assert seen == [("FINAL_REPORT", 180)]
    assert host.store.latest_transition(author.run_id)["state"] == "COMPLETED"
    assert not host.store.list_attempts(state="OPEN")
    assert len(host.store.list_facts(author.run_id, "CanonicalOutcomeAccepted")) == 1
    from hypoloom.observation_api import product_events
    from hypoloom.dynamic_workflow import CLOSEOUT_DIAGNOSTIC
    attempts = host.store.list_attempts(run_id=author.run_id)
    refused = [row for row in attempts if json.loads(row["observation_json"]).get("agent_host_diagnostic") == CLOSEOUT_DIAGNOSTIC]
    assert refused
    events = product_events(author.run_id, [], [], refused)
    assert {e["type"] for e in events} == {"stage_started", "stage_finished"}
    check_audit(host, author.run_id)


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
def test_writer_time_refusal_can_end_only_its_own_empty_iteration(dynamic_execution, tmp_path):
    from hypoloom.agent_aci import validate_execution_completion
    from hypoloom.host_tools_server import AgentToolServer
    from hypoloom.native_output import NativeOutputValidator
    from hypoloom.final_report import run_outcome_context
    from test_execution_completion import _validate
    from test_native_output import SCHEMA
    host, author, args = dynamic_execution
    call = lambda tool, payload: host.handle_agent_tool(author.attempt_id, tool, payload)
    assert "submission_time_limit" not in call("list_my_experiments", {})
    with pytest.raises(AgentACIError, match="Submit an experiment"):
        validate_execution_completion(None)
    with pytest.raises(AgentACIError, match="No submission was charged"):
        call("submit_experiment", dict(args, estimated_runtime_seconds=7200))
    reason = call("list_my_experiments", {})["submission_time_limit"]
    assert reason["estimated_runtime_seconds"] > reason["training_seconds"] > 0
    tools = AgentToolServer(tmp_path / "tools.sock", author.attempt_id, host.handle_agent_tool)
    server = NativeOutputValidator(tmp_path / "output.sock", output_schema=SCHEMA,
        session_id="execution-session", max_failed_validations=3, max_request_bytes=4096,
        deadline_at=time.monotonic() + 30, execution_tool_socket=tools.socket_path)
    try:
        assert _validate(server, tools) == {}
    finally:
        server.close()
        tools.close()
    with pytest.raises(AgentACIError, match="Keep the duration"):
        call("submit_experiment", args)
    with pytest.raises(AgentACIError, match="handoff"):
        validate_execution_completion(None, waiting_for="fake", time_limited=True)
    with pytest.raises(AgentACIError, match="terminal"):
        validate_execution_completion("READY", latest_experiment_id="real", time_limited=True)
    host._finish_fake_agent(author, host.agent.invoke(author))
    row = host.store.get_attempt(author.attempt_id)
    assert row["terminal_reason"] == "SUCCEEDED"
    assert json.loads(row["observation_json"])["submission_time_limit"] == reason
    assert not host.submission_time_limits
    _until(host, lambda: host.store.latest_transition(author.run_id)["state"] in {"COMPLETED", "FAILED"})
    assert host.store.latest_transition(author.run_id)["state"] == "COMPLETED", host.dispatch_errors
    assert host._workflow_budget(author.run_id)["submissions"] == 0
    assert not host.store.list_attempts(run_id=author.run_id, kind="PROCESS")
    assert not host.store.list_facts(author.run_id, "CanonicalOutcomeAccepted")
    report = run_outcome_context([], host.store.list_attempts(run_id=author.run_id), [])
    refused, = report["submission_time_limits"]
    assert refused["attempt_id"] == author.attempt_id
    assert refused["estimated_runtime_seconds"] == reason["estimated_runtime_seconds"]
    assert refused["remaining_process_budget_seconds"] == reason["process_seconds"]
    assert refused["remaining_training_budget_seconds"] == reason["training_seconds"]
    assert refused["prelaunch_allowance_seconds"] == reason["prelaunch_seconds"]
    assert "process_seconds" not in refused and report["process_attempts"] == 0
    assert not report["unsuccessful_agent_attempts"]
    check_audit(host, author.run_id)


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
def test_receipt_replay_during_closeout_does_not_admit_new_work(dynamic_execution, monkeypatch):
    host, author, args = dynamic_execution
    remaining = 600
    monkeypatch.setattr(workflow_host, "wallclock_remaining_seconds", lambda *a: remaining)
    assert not host._can_expand_batch(author.run_id, author.role)
    with pytest.raises(AgentACIError, match="reserved for closeout"):
        host.handle_agent_tool(author.attempt_id, "submit_experiment", args)
    remaining = 1800
    original = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)
    remaining = 600
    assert host.handle_agent_tool(author.attempt_id, "submit_experiment", args) == original
    assert host._workflow_budget(author.run_id)["submissions"] == 1


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
@pytest.mark.parametrize("recovered", [True, False])
def test_review_backoff_cannot_consume_the_final_report_window(dynamic_execution, monkeypatch, recovered):
    from hypoloom.provider_observation import SCOPED_WAITS
    host, author, args = dynamic_execution
    run = author.run_id
    exp = host.handle_agent_tool(author.attempt_id, "submit_experiment",
        dict(args, estimated_runtime_seconds=60))["exp_id"]
    host._finish_fake_agent(author, handoff(author, exp))
    probe = exp + "--implementation-probe"
    status = host._provider_retry_status
    hold = {"pending": True, "next_retry_at": time.time() + 9000}
    if not recovered:
        monkeypatch.setitem(SCOPED_WAITS, "test_route", (host.local_agent_adapter, set()))
        hold["scope"] = "test_route"

    def hold_review(run_id):
        if host.store.list_attempts(execution_id=probe):
            return hold
        return status(run_id)

    monkeypatch.setattr(host, "_provider_retry_status", hold_review)
    _until(host, lambda: any(a["state"] == "CLOSED" for a in host.store.list_attempts(execution_id=probe)))
    _until(host, lambda: any(t["role"] == "verifier" and t["reason"] == "provider_backoff"
                             for t in host._agent_scheduling[run]["tasks"].values()))
    assert host._workflow_budget(run)["reserved"] == 1
    invoked = []
    invoke = host.agent.invoke

    def record(request):
        invoked.append(request.command)
        return invoke(request)

    monkeypatch.setattr(host.agent, "invoke", record)
    _advance_to_remaining(host, run, monkeypatch, 299 if recovered else -1)
    _until(host, lambda: host.store.latest_transition(exp)["state"] == "TERMINAL")
    view = host._workflow_budget(run)
    assert view["submissions"] == view["time_limited"] == 1
    assert view["formal"] == view["blocked"] == view["reserved"] == 0
    if recovered:
        _until(host, lambda: any(t["role"] == "grounding" and t["reason"] == "provider_backoff"
                                 for t in host._agent_scheduling[run]["tasks"].values()))
        assert not invoked
        monkeypatch.setattr(host, "_provider_retry_status", status)
    _until(host, lambda: host.store.latest_transition(run)["state"] in {"COMPLETED", "FAILED"})
    assert host.store.latest_transition(run)["state"] == ("COMPLETED" if recovered else "FAILED")
    assert invoked == ([AgentCommand.FINAL_REPORT] if recovered else [])
    assert not host.store.list_attempts(state="OPEN")
    check_audit(host, run)


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
def test_reserve_observed_delay_before_charging_a_replacement(dynamic_execution, monkeypatch):
    from test_dynamic_workflow import block_first_review
    host, author, args = dynamic_execution
    block_first_review(host, monkeypatch)
    assert host.handle_agent_tool(author.attempt_id, "get_resources", {})["time_budget"]["prelaunch_seconds"] == 0
    exp = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)["exp_id"]
    host._finish_fake_agent(author, handoff(author, exp))
    _until(host, lambda: bool(host.local_execution_agents))
    repair = host.local_execution_agents.popitem()[1]
    monkeypatch.setattr(host, "_remaining_wall", lambda _: 1800)
    timing = host.handle_agent_tool(repair.attempt_id, "get_resources", {})["time_budget"]
    assert timing["prelaunch_seconds"] > 0
    assert 0 < timing["training_seconds"] == timing["process_seconds"] - timing["prelaunch_seconds"]
    def submit(estimate):
        return host.handle_agent_tool(repair.attempt_id, "submit_experiment",
            dict(args, timeout_min=1, replaces_experiment_id=exp, estimated_runtime_seconds=estimate))
    with pytest.raises(AgentACIError, match="verification and queueing"):
        submit(timing["training_seconds"] + 1)
    assert host._workflow_budget(author.run_id)["submissions"] == 1
    receipt = submit(timing["training_seconds"])
    monkeypatch.setattr(host, "_remaining_wall", lambda _: 100)
    assert submit(timing["training_seconds"]) == receipt
    assert host._workflow_budget(author.run_id)["submissions"] == 2


@pytest.mark.parametrize("dynamic_execution", [{"hours": 2}], indirect=True)
def test_timing_is_rechecked_after_queueing_before_formal_start(dynamic_execution, monkeypatch):
    from hypoloom.full_cc_runtime import submission_options
    from hypoloom.host_tools_server import scoped_tools
    from hypoloom.stage_progress import request_flow
    host, author, args = dynamic_execution
    assert submission_options(author) == {"entrypoint_smoke": True, "runtime_estimate": True}
    def properties(enabled):
        return scoped_tools("execution", runtime_estimate=enabled)[0]["inputSchema"]["properties"]
    assert "estimated_runtime_seconds" in properties(True)
    assert "estimated_runtime_seconds" not in properties(False)
    timing = host.handle_agent_tool(author.attempt_id, "get_resources", {})["time_budget"]
    assert timing["process_seconds"] - timing["submit_seconds"] == 600
    assert request_flow(author)["time_budget"]["process_seconds"] >= timing["process_seconds"]
    def submit(estimate):
        return host.handle_agent_tool(author.attempt_id, "submit_experiment", dict(args, estimated_runtime_seconds=estimate))
    for bad in (0, True, "3600", -10):
        with pytest.raises(AgentACIError, match="finite and positive"):
            submit(bad)
    with pytest.raises(AgentACIError, match="only .*s remain"):
        submit(7200)
    assert host._workflow_budget(author.run_id)["submissions"] == 0
    # Hold just the submit clock at the exact observation while the receipt is committed.
    remaining = host._remaining_wall(author.run_id)
    estimate = int(remaining - 300)
    with monkeypatch.context() as patch:
        patch.setattr(host, "_remaining_wall", lambda run: remaining)
        result = submit(estimate)
    time.sleep(1.05)
    assert submit(estimate) == result
    assert "submission_time_limit" not in host.handle_agent_tool(author.attempt_id, "list_my_experiments", {})
    exp = result["exp_id"]
    host._finish_fake_agent(author, handoff(author, exp))
    _until(host, lambda: host.store.latest_transition(exp)["state"] == "TERMINAL")
    feedback = host._experiment_tool_view(author.run_id, exp)
    assert feedback["failure_category"] == "insufficient_wall_time"
    assert feedback["process_seconds"] < estimate
    view = host._workflow_budget(author.run_id)
    assert view["submissions"] == view["time_limited"] == 1
    assert view["reserved"] == view["formal"] == view["blocked"] == 0
    process, = host.store.list_attempts(execution_id=host.store.find_fact(
        author.run_id, "ExperimentPreregistered", exp)["execution_id"])
    assert process["terminal_reason"] == "CANCELLED" and process["process_group_id"] is None
    _until(host, lambda: host.store.latest_transition(author.run_id)["state"] == "COMPLETED")
    assert not host.store.list_attempts(state="OPEN")
    from hypoloom.notification_tailer import telegram_alert
    from hypoloom.observation_api import build_product_observation
    observation = build_product_observation(host.state_root, author.run_id)
    assert observation["run"]["workflow_budget"]["time_limited"] == 1
    event, = [e for e in observation["events"] if e["type"] == "experiment_failed"
              and e["payload"].get("experiment_id") == exp]
    assert event["payload"]["failure_stage"] == "insufficient_wall_time"
    assert event["payload"]["estimated_runtime_seconds"] == estimate
    assert event["payload"]["process_seconds"] < estimate
    from hypoloom.notification_templates import event_text
    assert "Skipped before launch" in event_text(event, {"run": {"report_language": "en"}})
    status = build_status_projection(host.store, author.run_id, quiescent_for_backup=True)
    progress = status["research_progress"][author.component_id]
    assert progress["results"]["time_limited"] == 1 and progress["results"]["formal_failed"] == 0
    assert progress["last_failure"] is None and progress["last_skip"]["experiment_id"] == exp
    assert not telegram_alert(event)
    assert telegram_alert({**event, "payload": {"failure_stage": "formal_execution"}})
    check_audit(host, author.run_id)


@pytest.mark.parametrize("mode", ["fixture", "coverage", "repeat", "name_error", "last_fixture", "setup", "unpack"])
def test_repair_is_owned_by_verifier_on_one_capture(dynamic_execution, monkeypatch, mode):
    host, author, args = dynamic_execution
    invoke = host.agent.invoke
    requests = []
    final_repair = mode in ("last_fixture", "setup", "unpack")
    def review(request):
        response = invoke(request)
        if request.command is not AgentCommand.VERIFY_IMPLEMENTATION:
            return response
        requests.append(request)
        ctx = context(request)
        report = copy.deepcopy(response.typed_candidate)
        if ctx["phase"] == "inspect":
            # A later tick must keep this capture's recorded allowance.
            if mode == "last_fixture":
                assert ctx["probe_repair_limit"] == 3
                monkeypatch.setattr(type(host.verification), "_repair_limit", lambda *_: 0)
            if mode not in ("coverage", "unpack"):
                report["probe"]["files"]["verification/probe.py"] = (
                    "from hypoloom_probe import check, sample_output\n"
                    "with check('fixture') as c:\n c.true(sample_output('missing.json').is_file())\n")
                if mode == "name_error":
                    report["probe"]["files"]["verification/probe.py"] = (
                        "from hypoloom_probe import check\nwith check('fixture') as c:\n c.true(report['ok'])\n")
        elif final_repair and ctx["probe_revision"] < 2:
            report.update(verdict="probe_required", probe=copy.deepcopy(ctx["probe_plan"]))
            report["probe"]["files"]["verification/probe.py"] = (
                "from hypoloom_probe import check\nwith check('fixture') as c:\n"
                f" c.true(missing{ctx['probe_revision']}['ok'])\n")
            if mode == "setup":
                report["probe"]["files"]["verification/probe.py"] = (
                    "ast.parse('entry')\n" if ctx["probe_revision"] == 0 else
                    "exec(compile('cache_split_hash', '<captured-checkpoint-block>', 'exec'), {})\n")
            if mode == "unpack":
                assert ctx["probe_evidence"]["usable"]
                report["coverage"] = {"covered": [], "uncovered": [
                    {"condition": "fixture", "reason": "Check the loader result", "blocking": True}]}
                report["probe"]["files"]["verification/probe.py"] = (
                    "from hypoloom_probe import check\ndef load(): return (1, 2, 3, 4)\n"
                    "with check('fixture') as c:\n c.equal(load()[1], 2)\n"
                    + (" saved, model = load()\n" if ctx["probe_revision"] else ""))
        elif not ctx["probe_revision"] or (final_repair and ctx["probe_revision"] == 2):
            if mode == "setup":
                assert ctx["probe_actions"]["fixture_only"]
                assert "cache_split_hash" in ctx["probe_evidence"]["observation"]["check_results"]["errors"][0]
            missing = {"condition": "fixture", "reason": "Missing behavior", "blocking": True}
            report.update(verdict="inconclusive", coverage={"covered": [], "uncovered": [missing]})
            with pytest.raises(ValueError, match="probe_required"):
                validate_review(request, report)
            if mode != "coverage":
                assert "inconclusive" not in review_schema(request)["properties"]["verdict"]["enum"]
            report.update(verdict="probe_required", probe=copy.deepcopy(ctx["probe_plan"]))
            files = report["probe"]["files"]
            if mode == "repeat":
                files["verification/probe.py"] += "\n# still broken\n"
            elif mode == "unpack":
                assert ctx["probe_repairs_remaining"] == 1 and ctx["probe_actions"]["fixture_only"]
                assert "values to unpack" in ctx["probe_actions"]["verifier_fixtures"]["fixture"]
                files["verification/probe.py"] = files["verification/probe.py"].replace(
                    "saved, model = load()", "saved, model, manifest, split = load()\n c.equal(model, 2)")
            else:
                files["verification/probe.py"] = (
                    "import pathlib\nfrom hypoloom_probe import check\n"
                    "with check('fixture') as c:\n"
                    " p=pathlib.Path('/input/experiment.py')\n"
                    " c.true(bool(compile(p.read_bytes(),str(p),'exec')),'captured script compiles')\n")
        elif mode == "repeat":
            assert "inconclusive" in review_schema(request)["properties"]["verdict"]["enum"]
            assert "probe_required" not in review_schema(request)["properties"]["verdict"]["enum"]
        validate_review(request, report)
        return with_output_digest(replace(response, typed_candidate=report))
    monkeypatch.setattr(host.agent, "invoke", review)
    exp = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)["exp_id"]
    host._finish_fake_agent(author, handoff(author, exp))
    _until(host, lambda: host.store.latest_transition(exp)["state"] == "TERMINAL")
    count = 4 if final_repair else 2
    assert [context(r)["phase"] for r in requests] == ["inspect"] + ["review"] * count
    assert len({context(r)["source_output_digest"] for r in requests}) == 1
    revisions = host.store.list_attempts(execution_id=exp + "--implementation-probe")
    assert len(revisions) == count
    if mode == "unpack":
        assert [row["terminal_reason"] for row in revisions] == ["SUCCEEDED", "SUCCEEDED", "FAILED", "SUCCEEDED"]
    assert context(requests[-1])["probe_attempt_id"] == revisions[-1]["attempt_id"]
    view = host._workflow_budget(author.run_id)
    assert view["submissions"] == 1 and view["revisions"] == view["changes_required"] == 0
    assert view["unverified"] == int(mode == "repeat")
    assert view["formal"] == int(mode != "repeat")
    if mode == "repeat":
        from hypoloom.dynamic_workflow import decision_context, repair_context
        from hypoloom.expert_loop import ResearchNodeKey, ResearchNodeKind, ResearchNodeSubkind, ResearchNodeTask
        key = ResearchNodeKey(run_id=author.run_id, component_id=author.component_id, expert_slot=author.role,
                              cycle=2, node_kind=ResearchNodeKind.LITERATURE_REVIEW)
        carry = repair_context(host, key)
        assert carry["latest_reviews"][0]["experiment_id"] == exp
        assert carry["latest_reviews"][0]["fixture_only"]
        assert carry["prior_reading"]["excerpt"]
        contract = host._research_contract(author.run_id).document
        reading = ResearchNodeTask(key=key)
        flow = decision_context(host, contract, reading)
        assert flow["previous_cycle"] == carry
        assert flow["next_action"] == "resolve_verification_gap_before_expanding"
        monkeypatch.setattr(host.interaction, "directed_round", lambda *_: True)
        assert "previous_cycle" not in decision_context(host, contract, reading)
        assert repair_context(host, replace(key, cycle=3)) is None
        proposal = replace(key, node_kind=ResearchNodeKind.HYPOTHESIS_PROPOSAL, subkind=ResearchNodeSubkind.SYNTHESIS)
        assert "prior_reading" not in repair_context(host, proposal)
    check_audit(host, author.run_id)


def test_revised_sample_requires_execution_not_source_only_review(dynamic_execution, monkeypatch):
    from test_dynamic_workflow import block_first_review
    host, author, args = dynamic_execution
    block_first_review(host, monkeypatch)
    exp = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)["exp_id"]
    host._finish_fake_agent(author, handoff(author, exp))
    _until(host, lambda: bool(host.local_execution_agents))
    resumed = host.local_execution_agents.popitem()[1]
    invoke = host.agent.invoke
    observed = []
    def review(request):
        response = invoke(request)
        if request.command is AgentCommand.VERIFY_IMPLEMENTATION:
            ctx = context(request)
            observed.append(ctx)
            if ctx["phase"] == "inspect":
                assert "inconclusive" not in review_schema(request)["properties"]["verdict"]["enum"]
                with pytest.raises(ValueError, match="probe_required"):
                    validate_review(request, dict(response.typed_candidate, verdict="inconclusive", probe=None))
            elif ctx["probe_evidence"]["usable"]:
                report = dict(response.typed_candidate, resolved_refs=ctx["open_blocker_refs"])
                return with_output_digest(replace(response, typed_candidate=report))
        return response
    monkeypatch.setattr(host.agent, "invoke", review)
    updated = dict(args, replaces_experiment_id=exp,
        entrypoint_smoke={"args": ["--sample"], "outputs": ["result.json"]})
    second = host.handle_agent_tool(resumed.attempt_id, "submit_experiment", updated)["exp_id"]
    host._finish_fake_agent(resumed, handoff(resumed, second))
    _until(host, lambda: host.store.latest_transition(second)["state"] == "TERMINAL")
    assert [ctx["phase"] for ctx in observed] == ["inspect", "review"]
    assert observed[-1]["probe_evidence"]["usable"] is True
    budget = host._workflow_budget(author.run_id)
    assert budget["formal"] == budget["changes_required"] == 1
    assert not budget["roles"][author.role]["verification_streak"]
    check_audit(host, author.run_id)
