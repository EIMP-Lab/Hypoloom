"""Focused opt-in regressions with the ordinary Host, SQLite and Process runner."""
import copy
import json
from dataclasses import replace

import pytest

from hypoloom.agent_aci import AgentACIError, with_output_digest
from hypoloom.domain import AgentCommand
from hypoloom.dynamic_workflow import allowances, budget_view, recent_results
from hypoloom.oracle import Oracle
from hypoloom.profile_v4 import project_profile_v4, validate_product_settings
from hypoloom.verification_probe import check_runtime_output
import test_host_experiment_tools as host_tools
from test_host_experiment_tools import execution as execution, _until
from test_execution_handoff import handoff
from test_profile_v4 import documents


CHECKS = {"artifact": "observed.json", "equals": {"training.workers": 0, "arms.*.initial_steps": 0}}
HISTORY = [{"source": "previous / experiment 3", "metric": "score", "value": "57%",
            "protocol": "validation, paired seeds"}]


def product(**options):
    source = documents()
    source["methodology"]["dynamic_workflow"] = {"max_submissions": 4, "prior_evidence": HISTORY, **options}
    source["experts"]["verifier"] = {"model": "verification-model"}
    source["experts"]["defaults"]["max_hypotheses_per_round"] = 1
    projected = project_profile_v4(**source)
    assert not projected.issues, projected.issues
    return validate_product_settings(projected.settings)


@pytest.mark.parametrize("invalid", [
    {"max_submissions": 0}, {"max_consecutive_blocks": True}, {"require_entrypoint_smoke": 1},
    {"required_negative_case": "baseline"}, {"required_negative_case": "../miss"},
    {"required_negative_case": None},
    {"runtime_checks": {**CHECKS, "artifact": "../unsafe.json"}},
    {"runtime_checks": {**CHECKS, "equals": {"invalid..name": 0}}},
    {"prior_evidence": [{}]}, {"prior_evidence": HISTORY * 5},
])
def test_invalid_profile_rejected_at_projection_and_admission(invalid):
    source = documents()
    source["methodology"]["dynamic_workflow"] = {"max_submissions": 4, **invalid}
    projected = project_profile_v4(**source)
    assert any("dynamic_workflow" in issue.location for issue in projected.issues)
    with pytest.raises(ValueError):
        validate_product_settings(projected.settings)


@pytest.mark.parametrize("units", [None, [], ["a", "a"], ["a", " b"], ["a", 2], "unit"])
def test_local_all_of_requires_explicit_distinct_stage_units(units):
    source = documents()
    source["goal"].update(evaluation="grounding", local_all_of=["a", "b"])
    assert project_profile_v4(**source).issues
    source["methodology"]["dynamic_workflow"] = {"max_submissions": 4}
    result = project_profile_v4(**source)
    assert not result.issues
    assert validate_product_settings(result.settings)["goal"]["local_all_of"] == ["a", "b"]
    result.settings["goal"]["local_all_of"] = units
    with pytest.raises(ValueError, match="local_all_of"):
        validate_product_settings(result.settings)


def test_local_negative_unit_uses_an_existing_unit_and_a_named_case():
    source = documents()
    source["goal"].update(evaluation="grounding", local_all_of=["main", "retention"], local_negative_unit="retention")
    source["methodology"]["dynamic_workflow"] = {"max_submissions": 4}
    assert project_profile_v4(**source).issues
    source["methodology"]["dynamic_workflow"]["required_negative_case"] = "retention_drop"
    result = project_profile_v4(**source)
    assert not result.issues
    assert validate_product_settings(result.settings)["goal"]["local_negative_unit"] == "retention"
    for unit in (None, "elsewhere", 1, []):
        result.settings["goal"]["local_negative_unit"] = unit
        with pytest.raises(ValueError, match="local_negative_unit"):
            validate_product_settings(result.settings)


def test_staged_goal_requires_dynamic_grounding_and_a_boolean():
    source = documents()
    source["goal"].update(require_staged_goal=True)
    assert project_profile_v4(**source).issues
    source["goal"]["evaluation"] = "grounding"
    assert project_profile_v4(**source).issues
    source["methodology"]["dynamic_workflow"] = {"max_submissions": 4}
    projection = project_profile_v4(**source)
    assert not projection.issues
    assert validate_product_settings(projection.settings)["goal"]["require_staged_goal"] is True
    projection.settings["goal"]["require_staged_goal"] = 1
    with pytest.raises(ValueError, match="require_staged_goal"):
        validate_product_settings(projection.settings)


def test_secondary_regression_is_a_scored_refutation_and_parser_errors_are_rejected(tmp_path, request):
    import tempfile
    from pathlib import Path

    from hypoloom.agent_aci import AgentRequest, WorkspaceArtifact
    from hypoloom.control_protocol import ControlRequest
    from hypoloom.domain import MetricDirection, MetricSpec
    from hypoloom.evaluator_examples import MEASUREMENT_CASES, fixture_path
    from hypoloom.full_cc_runtime import full_cc_instruction
    from hypoloom.measurement_contract import MeasurementComparison, StageEvidence
    from hypoloom.stage_progress import request_flow
    from hypoloom.workflow_host import WorkflowHost
    from test_deferred_measurement_host import DeclaredMeasurementAgent, deferred_payload, _manual_submission

    class Trial(DeclaredMeasurementAgent):
        def measurement(self, request):
            return replace(super().measurement(request),
                metric=MetricSpec(name="margin", direction=MetricDirection.MAXIMIZE, target="0"),
                parse_rule="Each primary gain must be positive and its paired secondary change nonnegative.",
                comparison=MeasurementComparison.VALUE, success_operator="GT",
                evidence=StageEvidence("SCREENING", ("A", "B"), "WORST"))

    parser = b"""import csv, json
from pathlib import Path
obs = {}
for unit, primary, secondary in csv.reader(Path('/raw/timings.csv').open()):
    gain, change = int(primary), int(secondary)
    obs[unit] = {'value': gain if change >= 0 else min(gain, change)}
Path('/parsed/result.json').write_text(json.dumps({'metric': 'margin', 'observations': obs}))
"""
    files = {"parse_metrics.py": parser, "implementation.patch": b""}
    cases = {}
    for case, secondary, expected in (("baseline", 0, 2), ("secondary_regression", -1, -1)):
        files[fixture_path(case, "timings.csv")] = f"A,3,1\nB,2,{secondary}\n".encode()
        cases[case] = {"observation": {"metric": "margin", "observations": {
            "A": {"value": 3}, "B": {"value": expected}}}, "metric_value": expected}
    files[MEASUREMENT_CASES] = json.dumps(cases).encode()
    files["experiment.sh"] = b"printf 'A,3,1\\nB,2,-1\\n' > timings.csv\n"
    # The sandbox reserves /tmp. Keep the read-only target separate from Host state.
    target = tempfile.TemporaryDirectory(dir="/var/tmp")
    request.addfinalizer(target.cleanup)
    payload = deferred_payload(tmp_path, Path(target.name))
    contract = payload["research_contract"]
    controls = product(required_negative_case="secondary_regression")
    controls["experts"]["experts"][0]["name"] = contract["roles"][0]["id"]
    controls["goal"]["completion_mode"] = "explicit_signals"
    controls["methodology"]["interaction"]["leader"]["enabled"] = False
    contract["methodology"]["controls"]["product"] = controls
    host = WorkflowHost(tmp_path / "state", local_agent=Trial())
    host.initialize()
    try:
        reply = host.handle(ControlRequest(schema_version=1, request_id="trial", expected_revision=0,
            command="CREATE_RUN", payload=payload))
        assert reply.status == "accepted", reply
        author, args = _manual_submission(host)
        assert request_flow(author)["required_negative_case"] == "secondary_regression"
        assert "work/cases/secondary_regression/" in full_cc_instruction(author)
        assert "top-level keys" in full_cc_instruction(author)
        assert "exactly observation and metric_value" in full_cc_instruction(author)
        args["candidate"]["acceptance_criteria"] = ["Worst margin above zero"]

        def submit(**overrides):
            artifacts = [WorkspaceArtifact.from_bytes(k, v).to_dict() for k, v in {**files, **overrides}.items()]
            return host.handle_agent_tool(author.attempt_id, "submit_experiment", dict(args, workspace_files=artifacts))

        with pytest.raises(AgentACIError, match="secondary_regression"):
            submit(**{MEASUREMENT_CASES: json.dumps({"baseline": cases["baseline"], "other": cases["secondary_regression"]}).encode()})
        with pytest.raises(AgentACIError, match="passes"):
            submit(**{MEASUREMENT_CASES: json.dumps(dict(cases, secondary_regression=cases["baseline"])).encode()})
        with pytest.raises(AgentACIError, match="case secondary_regression"):
            submit(**{"parse_metrics.py": parser.replace(b"    obs[unit]", b"    assert change >= 0\n    obs[unit]")})
        with pytest.raises(AgentACIError, match="case secondary_regression"):
            submit(**{fixture_path("secondary_regression", "timings.csv"): b"A,3,1\nB,2,invalid\n"})
        case_rows = [dict(name=name, **case) for name, case in cases.items()]
        with pytest.raises(AgentACIError, match="top-level keys"):
            submit(**{MEASUREMENT_CASES: json.dumps(case_rows).encode()})
        assert host._workflow_budget(author.run_id)["submissions"] == 0
        assert not host.store.list_facts(author.run_id, "CanonicalOutcomeAccepted")
        exp = submit()["exp_id"]
        host._finish_fake_agent(author, handoff(author, exp))
        _until(host, lambda: host.store.latest_transition(exp)["state"] == "TERMINAL")
        fact, = host.store.list_facts(author.run_id, "CanonicalOutcomeAccepted")
        assert fact["payload"]["outcome"] == "CLEAN_REFUTATION"
        assert fact["payload"]["metric_value"] == "-1"
        assert host._workflow_budget(author.run_id)["formal"] == 1
        reviews = (json.loads(r["observation_json"])["request"] for r in host.store.list_attempts(kind="AGENT"))
        prompts = [full_cc_instruction(AgentRequest.from_dict(r)) for r in reviews if r["command"] == "VERIFY_IMPLEMENTATION"]
        assert prompts and all("work/cases/secondary_regression/" in prompt for prompt in prompts)
        audit = Oracle(host.store.database_path, host.publisher.root).audit(author.run_id)
        assert audit.ok, audit.to_dict()
    finally:
        host.close()


@pytest.fixture
def dynamic_execution(monkeypatch, request):
    original = host_tools._pilot_payload
    def prepare(*args):
        payload = original(*args)
        contract = payload["research_contract"]
        options = dict(getattr(request, "param", {}))
        if hours := options.pop("hours", None):
            contract["budget"]["wallclock_hours"] = hours
        requirements = options.pop("implementation_requirements", None)
        controls = product(**options)
        if requirements:
            controls["goal"]["implementation_requirements"] = requirements
        controls["experts"]["experts"][0]["name"] = contract["roles"][0]["id"]
        controls["goal"]["completion_mode"] = "explicit_signals"
        controls["methodology"]["interaction"]["leader"]["enabled"] = False
        controls["methodology"]["interaction"]["debate"]["enabled"] = False
        contract["methodology"]["controls"]["product"] = controls
        contract["budget"]["max_experiments"] = 1
        contract["roles"][0]["budget"]["max_experiments"] = 1
        return payload
    monkeypatch.setattr(host_tools, "_pilot_payload", prepare)
    return request.getfixturevalue("execution")


@pytest.mark.parametrize("dynamic_execution", [{
    "require_entrypoint_smoke": True,
    "implementation_requirements": {"reload_once": "Observe a new instance.", "fit_path": "Observe real training."},
}], indirect=True)
def test_sample_authors_see_exact_profile_checks_and_pass_entrypoint_to_verifier(dynamic_execution):
    from hypoloom.agent_aci import AgentRequest
    from hypoloom.full_cc_runtime import full_cc_instruction
    from hypoloom.verification_contract import context

    host, author, args = dynamic_execution
    def attempts(command):
        for row in host.store.list_attempts(kind="AGENT"):
            raw = json.loads(row["observation_json"])["request"]
            if raw["command"] == command:
                yield AgentRequest.from_dict(raw)
    design = next(attempts("EXPERIMENT_DESIGN_IMPLEMENT"))
    for request in (design, author):
        prompt = full_cc_instruction(request)
        assert "fit_path, reload_once" in prompt and "in-process" in prompt
        assert "same public fit and reload" in prompt
        assert "Observe a new instance." not in prompt
        assert "payload.research_contract.methodology.controls.product.goal.implementation_requirements" in prompt
    assert "description" in full_cc_instruction(author)
    description = "train.py main(argv) uses one batch. Reload from output/best.pt."
    receipt = host.handle_agent_tool(author.attempt_id, "submit_experiment",
        dict(args, description=description, entrypoint_smoke={"args": ["--sample"], "outputs": ["result.json"]}))
    host._finish_fake_agent(author, handoff(author, receipt["exp_id"]))
    _until(host, lambda: next(attempts("VERIFY_IMPLEMENTATION"), None) is not None)
    review = context(next(attempts("VERIFY_IMPLEMENTATION")))
    assert review["implementation_description"] == description
    assert set(review["implementation_requirements"]) == {"fit_path", "reload_once"}
    from hypoloom.verification_contract import instructions
    text = instructions(next(attempts("VERIFY_IMPLEMENTATION")))
    assert "public APIs" in text and "--verification-context" in text
    assert "replay_sample() as output" in text


@pytest.mark.parametrize("dynamic_execution", [{"implementation_requirements": {
    "fixture": {"description": "Parse a captured Python source", "public_call": "ast.parse",
                "probe_example": "raise AssertionError('guidance must never run')"},
}}], indirect=True)
def test_public_requirement_rejects_absent_attribute_and_rechecks_before_formal(dynamic_execution, monkeypatch):
    from hypoloom.agent_aci import AgentRequest
    from hypoloom.full_cc_runtime import full_cc_instruction
    from hypoloom.verification_contract import context

    host, author, args = dynamic_execution
    authors = {r["command"]: AgentRequest.from_dict(r) for a in host.store.list_attempts(kind="AGENT")
               if (r := json.loads(a["observation_json"])["request"])["command"] in {
                   "HYPOTHESIS_PROPOSAL", "EXPERIMENT_DESIGN_IMPLEMENT", "EXPERIMENT_EXECUTION"}}
    assert len(authors) == 3
    for request in authors.values():
        assert "fixture requires ast.parse" in full_cc_instruction(request)
    invoke, reviews = host.agent.invoke, []
    def review(request):
        response = invoke(request)
        if request.command is not AgentCommand.VERIFY_IMPLEMENTATION:
            return response
        ctx = context(request)
        reviews.append(ctx)
        report = copy.deepcopy(response.typed_candidate)
        if ctx["phase"] == "inspect":
            report["probe"]["files"]["verification/probe.py"] = (
                "from hypoloom_probe import check\nwith check('fixture') as c:\n"
                "    c.true(not hasattr(object(), 'parse'), 'no parser')\n")
        elif not ctx["probe_evidence"]["usable"]:
            report.update(verdict="probe_required", probe=copy.deepcopy(ctx["probe_plan"]))
            report["probe"]["files"]["verification/probe.py"] = (
                "from hypoloom_probe import check\nimport ast, pathlib\n"
                "paths = [p for p in pathlib.Path('/input').rglob('*.py') if 'verification' not in p.parts]\n"
                "with check('fixture') as c:\n"
                "    tree = c.call_public(ast, 'parse', source=paths[0].read_text())\n"
                "    c.true(isinstance(tree, ast.Module) and bool(tree.body))\n")
        return with_output_digest(replace(response, typed_candidate=report))
    monkeypatch.setattr(host.agent, "invoke", review)
    result = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)
    host._finish_fake_agent(author, handoff(author, result["exp_id"]))
    _until(host, lambda: host_tools._terminal(host, result["exp_id"]))
    assert [r["phase"] for r in reviews] == ["inspect", "review", "review"]
    assert all(r["implementation_requirements"]["fixture"]["public_call"] == "ast.parse" for r in reviews)
    assert all(r["implementation_requirements"]["fixture"]["probe_example"].startswith("raise ") for r in reviews)
    assert reviews[1]["probe_actions"]["fixture_only"]
    assert not reviews[1]["probe_actions"]["author_entrypoint"]
    assert reviews[2]["probe_evidence"]["usable"]
    processes = host.store.list_attempts(kind="PROCESS")
    assert [r["terminal_reason"] for r in processes] == ["FAILED", "SUCCEEDED", "SUCCEEDED"]
    assert all(a["ended_at"] <= b["started_at"] for a, b in zip(processes, processes[1:]))
    assert host._workflow_budget(author.run_id)["formal"] == 1
    audit = Oracle(host.store.database_path, host.publisher.root).audit(author.run_id)
    assert audit.ok, audit.to_dict()


@pytest.mark.parametrize("dynamic_execution", [{"require_entrypoint_smoke": True,
    "implementation_requirements": {"fixture": {"public_call": "hypoloom_probe.observe_sample",
        "description": "Check the actual result serializer against its fresh output."}}}], indirect=True)
def test_verifier_replays_the_python_sample_and_observes_its_actual_output(dynamic_execution, monkeypatch):
    from hypoloom.full_cc_runtime import full_cc_instruction
    from hypoloom.verification_contract import context, instructions
    host, author, args = dynamic_execution
    assert "Only the independent verifier imports hypoloom_probe" in full_cc_instruction(author)
    invoke = host.agent.invoke
    def review(request):
        response = invoke(request)
        if request.command is not AgentCommand.VERIFY_IMPLEMENTATION:
            return response
        assert "Omit run to replay" in instructions(request)
        ctx = context(request)
        report = copy.deepcopy(response.typed_candidate)
        if ctx["phase"] == "inspect":
            report["probe"]["files"]["verification/probe.py"] = (
                "import json, hypoloom_probe as hp\n"
                "with hp.check('fixture') as c:\n"
                "    sample = c.call_public(hp, 'observe_sample', cls=json, name='dumps')\n"
                "    result = (sample.output / 'result.json').read_text()\n"
                "    c.true(any(call.result == result for call in sample.calls))\n")
        else:
            assert ctx["probe_evidence"]["usable"], ctx["probe_evidence"]["terminal_reason"]
            report["coverage"]["covered"] = [
                {"condition": "Captured script exited and wrote its output", "check_ids": ["formal_entrypoint"]},
                {"condition": "Observed serialization matched the saved result", "check_ids": ["fixture"]}]
        return with_output_digest(replace(response, typed_candidate=report))
    monkeypatch.setattr(host.agent, "invoke", review)
    args["entrypoint_smoke"] = {"args": ["--sample"], "outputs": ["result.json"]}
    exp = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)["exp_id"]
    host._finish_fake_agent(author, handoff(author, exp))
    _until(host, lambda: host_tools._terminal(host, exp))
    processes = host.store.list_attempts(kind="PROCESS")
    assert [p["terminal_reason"] for p in processes] == ["SUCCEEDED", "SUCCEEDED"]
    assert processes[0]["ended_at"] <= processes[1]["started_at"]
    assert host._workflow_budget(author.run_id)["formal"] == 1
    audit = Oracle(host.store.database_path, host.publisher.root).audit(author.run_id)
    assert audit.ok, audit.to_dict()


def block_first_review(host, monkeypatch):
    invoke = host.agent.invoke
    def review(request):
        response = invoke(request)
        if request.command is AgentCommand.VERIFY_IMPLEMENTATION and not getattr(review, "blocked", False):
            review.blocked = True
            candidate = copy.deepcopy(response.typed_candidate)
            candidate.update(verdict="changes_required", probe=None, findings=[{
                "id": "dispatch", "severity": "blocker", "message": "The entrypoint uses the wrong method.",
                "evidence_refs": list(request.immutable_context_refs),
                "resolution_condition": "Call the supplied method and prove dispatch.", "followup_of": None}])
            response = with_output_digest(replace(response, typed_candidate=candidate))
        return response
    monkeypatch.setattr(host.agent, "invoke", review)


@pytest.mark.parametrize("dynamic_execution", [{}, {"max_consecutive_blocks": 1}, {"max_submissions": 1}], indirect=True)
def test_host_releases_only_closed_rejection_and_bounds_revisions(dynamic_execution, monkeypatch):
    host, author, arguments = dynamic_execution
    run_id = author.run_id
    block_first_review(host, monkeypatch)
    result = host.handle_agent_tool(author.attempt_id, "submit_experiment", arguments)
    assert host._workflow_budget(run_id)["reserved"] == 1
    assert not host._batch_creation_available(run_id, author.role)
    host._finish_fake_agent(author, handoff(author, result["exp_id"]))
    _until(host, lambda: bool(host.local_execution_agents))
    resumed = next(iter(host.local_execution_agents.values()))
    host.local_execution_agents.clear()
    view = host._workflow_budget(run_id)
    assert view["formal"] == view["reserved"] == 0
    assert view["blocked"] == view["submissions"] == 1
    with host.store.readonly_connection() as db:
        assert budget_view(host._research_contract(run_id).document, db.execute, run_id) == view
    assert not recent_results(host.store, run_id, author.role, author.component_id)
    arguments = copy.deepcopy(arguments)
    arguments["replaces_experiment_id"] = result["exp_id"]
    arguments["candidate"]["method"] += " Edited description only."
    feedback = host._experiment_tool_view(run_id, result["exp_id"])
    assert feedback["execution_budget"]["workflow"]["blocked"] == 1
    if not all(allowances(view, author.role).values()):
        assert feedback["next_action"] == "close_unverified"
        with pytest.raises(AgentACIError):
            host.handle_agent_tool(resumed.attempt_id, "submit_experiment", arguments)
        assert host._workflow_budget(run_id) == view
    else:
        assert feedback["next_action"] == "repair_candidate"
        with pytest.raises(AgentACIError, match="already stopped"):
            host.handle_agent_tool(resumed.attempt_id, "submit_experiment", arguments)
        arguments["timeout_min"] = 1
        submitted = host.handle_agent_tool(resumed.attempt_id, "submit_experiment", arguments)
        assert host.handle_agent_tool(resumed.attempt_id, "submit_experiment", arguments) == submitted
        assert host._workflow_budget(run_id)["revisions"] == 1
        assert host._workflow_budget(run_id)["reserved"] == 1
    audit = Oracle(host.store.database_path, host.publisher.root).audit(run_id)
    assert audit.ok, audit.to_dict()


@pytest.mark.parametrize("dynamic_execution", [{"max_consecutive_blocks": 3}], indirect=True)
def test_second_block_replans_with_bound_source_before_last_chance(dynamic_execution, monkeypatch):
    from hypoloom.stage_progress import request_flow
    host, author, args = dynamic_execution
    invoke = host.agent.invoke
    seen = []

    def revise(request):
        response = invoke(request)
        if request.command is AgentCommand.HYPOTHESIS_UPDATE and request.task_context.key.cycle == 1:
            seen.append(request)
            candidate = dict(response.typed_candidate, update_disposition="REVISE_NEXT_CYCLE")
            candidate.pop("termination_reason", None)
            return with_output_digest(replace(response, typed_candidate=candidate))
        if request.command is AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT:
            seen.append(request)
        return response

    monkeypatch.setattr(host.agent, "invoke", revise)
    current = author
    for attempt in range(2):
        block_first_review(host, monkeypatch)
        result = host.handle_agent_tool(current.attempt_id, "submit_experiment", args)
        host._finish_fake_agent(current, handoff(current, result["exp_id"]))
        _until(host, lambda: bool(host.local_execution_agents))
        current = next(iter(host.local_execution_agents.values()))
        host.local_execution_agents.clear()
        if not attempt:
            args = dict(copy.deepcopy(args), replaces_experiment_id=result["exp_id"], timeout_min=1)
    assert host._experiment_tool_view(author.run_id, result["exp_id"])["blocks_until_stop"] == 1
    host._finish_fake_agent(current, invoke(current))
    _until(host, lambda: bool(host.local_execution_agents))
    update, design = seen
    assert request_flow(update)["next_action"] == "replan_blocked_implementation"
    assert request_flow(update)["blocks_until_stop"] == 1
    assert request_flow(design)["repair_source"]["experiment_id"] == result["exp_id"]
    assert any(i.ref.endswith("--parent--implementation-source") for i in design.input_artifacts)
    view = host._workflow_budget(author.run_id)
    assert view["blocked"] == 2 and view["formal"] == view["reserved"] == 0
    assert view["roles"][author.role]["verification_streak"] == 2
    _until(host, lambda: host.store.latest_transition(author.run_id)["state"] == "COMPLETED")
    view = host._workflow_budget(author.run_id)
    assert view["formal"] == 1 and view["roles"][author.role]["verification_streak"] == 0
    assert Oracle(host.store.database_path, host.publisher.root).audit(author.run_id).ok


@pytest.mark.parametrize("dynamic_execution", [{"runtime_checks": CHECKS}], indirect=True)
def test_host_requires_a_shared_declared_artifact_before_creating_work(dynamic_execution):
    host, author, args = dynamic_execution
    with pytest.raises(AgentACIError, match="requires a verifier"):
        host.handle_agent_tool(author.attempt_id, "submit_experiment", args)
    args["entrypoint_smoke"] = {"args": ["--sample"], "outputs": ["other.json"]}
    with pytest.raises(AgentACIError, match="both entrypoint_smoke"):
        host.handle_agent_tool(author.attempt_id, "submit_experiment", args)
    assert host._workflow_budget(author.run_id)["submissions"] == 0


@pytest.mark.parametrize("raw", [
    '{"training":{"workers":2},"arms":[{"initial_steps":0}]}',
    '{"training":{"workers":0},"arms":[{"initial_steps":0},{"initial_steps":1}]}',
    '{"training":{"workers":0},"arms":[]}', '{"training":{"workers":false}}',
    '{"training":{"workers":2,"workers":0},"arms":[{"initial_steps":0}]}',
])
def test_runtime_fields_require_all_arms_and_exact_values(tmp_path, raw):
    path = tmp_path / CHECKS["artifact"]
    path.write_text(raw)
    with pytest.raises(ValueError):
        check_runtime_output(path, CHECKS)
    path.write_text('{"training":{"workers":0},"arms":[{"initial_steps":0},{"initial_steps":0}]}')
    check_runtime_output(path, CHECKS)


@pytest.mark.parametrize("workers,passed", [(0, True), (2, False)])
def test_disposable_sample_and_formal_parser_enforce_the_same_checks(tmp_path, workers, passed):
    import subprocess
    import sys

    from hypoloom.measurement_driver import RAW_EXECUTION_FAILED, sequence_request
    from hypoloom.measurement_execution import prepare_parser
    from hypoloom.runner import LocalRunner
    from hypoloom.verification_probe import RUNNER_PATH, execution_files
    from test_execution_workspace import candidate_pair, make_workspace
    from test_measurement_contract import declaration
    from test_verification_probe import declared

    data = json.dumps({"training": {"workers": workers}, "arms": [{"initial_steps": 0}]})
    sample = tmp_path / "smoke"
    files = execution_files({"checks": [declared("formal_entrypoint")], "argv": ["python", "verification/check.py"]},
        attempt_id="probe-1", report_ref="inspection-1",
        smoke={"args": ["--sample"], "outputs": [CHECKS["artifact"]]}, runtime_checks=CHECKS,
        formal_argv=["python", "-c", f"open('observed.json','w').write({data!r})"])
    files["verification/check.py"] = b"pass"
    for name, content in files.items():
        path = sample / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    result = subprocess.run([sys.executable, RUNNER_PATH], cwd=sample, capture_output=True, timeout=5)
    assert result.returncode == (0 if passed else 1), result.stderr

    workspace = make_workspace(tmp_path)
    request, response = candidate_pair()
    raw = workspace.plan(agent_request=request, agent_response=response, attempt_id="raw-1",
        attempt_ordinal=1, execution_id="execution-1", target_env={}, timeout_seconds=5,
        execution_argv=("/bin/sh", "-c", f"test ! -e observed.json && printf '%s' '{data}' > observed.json"),
        allow_generic_argv=True, read_only_bindings=(("/usr/bin", "/bin"),))
    workspace.materialize(raw, agent_request=request, agent_response=response)
    parser = prepare_parser(replace(declaration(), raw_artifacts=("observed.json",)),
        {"parse_metrics.py": b"print('parser reached')"}, raw_dir=raw.output_dir,
        work_dir=tmp_path / "parser", attempt_id="parser-1", execution_id="execution-1", timeout_seconds=5)
    outer = sequence_request(raw.process_request, parser.process_request, attempt_id="outer-1", attempt_ordinal=1,
        execution_id="execution-1", cwd=tmp_path, timeout_seconds=12, runtime_checks=CHECKS)
    observed = LocalRunner().run(outer)
    assert observed.returncode == (0 if passed else RAW_EXECUTION_FAILED), (tmp_path / "stderr.log").read_text()
    assert ("parser reached" in (tmp_path / "stdout.log").read_text()) is passed
    if not passed:
        assert "training.workers" in (tmp_path / "stderr.log").read_text()


@pytest.mark.parametrize("dynamic_execution", [{"max_consecutive_blocks": 1}], indirect=True)
@pytest.mark.parametrize("blocked", [True, False])
def test_dynamic_run_closes_and_commissions_manager_only_after_a_result(dynamic_execution, monkeypatch, blocked):
    from hypoloom.monitor import build_status_projection
    host, author, arguments = dynamic_execution
    run_id = author.run_id
    if blocked:
        block_first_review(host, monkeypatch)
    result = host.handle_agent_tool(author.attempt_id, "submit_experiment", arguments)
    host._finish_fake_agent(author, handoff(author, result["exp_id"]))
    _until(host, lambda: host.store.latest_transition(run_id)["state"] == "COMPLETED")
    status = build_status_projection(host.store, run_id, quiescent_for_backup=True)
    assert status["workflow_budget"] == host._workflow_budget(run_id)
    assert status["workflow_budget"]["formal"] == int(not blocked)
    assert status["workflow_budget"]["blocked"] == int(blocked)
    assert status["workflow_budget"]["reserved"] == 0
    assert status["open_attempts"] == 0
    assert len(recent_results(host.store, run_id, author.role, author.component_id)) == int(not blocked)
    assert not recent_results(host.store, run_id, "unrelated", author.component_id)
    requests = [json.loads(row["observation_json"]).get("request", {}) for row in host.store.list_attempts()]
    assert sum(x.get("command") == "GRAPH_EVOLVE" for x in requests) == int(not blocked)
    from hypoloom.agent_aci import AgentRequest
    from hypoloom.full_cc_runtime import full_cc_instruction
    for command in ("RESULT_ANALYSIS", "HYPOTHESIS_UPDATE"):
        request = AgentRequest.from_dict(next(x for x in requests if x.get("command") == command))
        prompt = full_cc_instruction(request)
        assert "EXECUTION_FAILURE alone" in prompt and "launch unknown" in prompt
        if command == "RESULT_ANALYSIS":
            current = next(i for i in request.input_artifacts if i.ref.endswith("--current-process"))
            assert bool(json.loads(current.content_bytes()).get("synthetic_before_spawn")) is blocked
            assert "synthetic_before_spawn" in prompt and "failure_class" in prompt
    design = AgentRequest.from_dict(next(x for x in requests if x.get("command") == "EXPERIMENT_DESIGN_IMPLEMENT"))
    assert "EXECUTION_FAILURE alone" not in full_cc_instruction(design)
    config = json.loads(next(i.content_bytes() for i in design.input_artifacts if i.ref.endswith("--expert-config")))
    assert config["dynamic_workflow"]["historical_references"] == HISTORY
    audit = Oracle(host.store.database_path, host.publisher.root).audit(run_id)
    assert audit.ok, audit.to_dict()


@pytest.mark.parametrize("sample,formal,expected,scope", [
    (2, 0, "blocked", None), (0, 2, "failed", None), (0, 0, "measured", None),
    (0, 2, "failed", "LOCAL"), (0, 0, "measured", "LOCAL"), (2, 2, "measured", "GOAL"),
])
def test_full_host_observes_sample_and_formal_independently(tmp_path, sample, formal, expected, scope):
    import tempfile
    from pathlib import Path

    from hypoloom.agent_aci import WorkspaceArtifact
    from hypoloom.control_protocol import ControlRequest
    from hypoloom.workflow_host import WorkflowHost
    from test_deferred_measurement_host import DeclaredMeasurementAgent, deferred_payload, _manual_submission
    from test_shared_acceptance_host import SharedAcceptanceAgent, shared_payload

    def document(workers):
        return json.dumps({"training": {"workers": workers}, "arms": [{"initial_steps": 0}]}).encode()

    class Trial(SharedAcceptanceAgent if scope else DeclaredMeasurementAgent):
        def measurement(self, request):
            return replace(super().measurement(request), raw_artifacts=("timings.csv", "observed.json"))

        def invoke(self, request):
            response = super().invoke(request)
            if request.command is AgentCommand.VERIFY_IMPLEMENTATION and response.typed_candidate["probe"]:
                candidate = copy.deepcopy(response.typed_candidate)
                probe = candidate["probe"]
                probe["checks"].append({"id": "paired_control", "kind": "assertion", "required": True,
                    "purpose": "Compare matched control and test observations", "basis": "Three independent timings"})
                if scope == "GOAL":
                    # This toy GOAL has no Host sample. Its independent fixture must generate its own timings.
                    probe["files"]["verification/probe.py"] += (
                        "import subprocess\nsubprocess.run(['/bin/sh', '/input/experiment.sh', '--sample'], check=True)\n")
                probe["files"]["verification/probe.py"] += (
                    "from hypoloom_probe import check\n"
                    "with check('paired_control') as c:\n"
                    " rows = [line.split(',') for line in pathlib.Path('timings.csv').read_text().splitlines()]\n"
                    " c.equal(rows, [['10','8'],['10','9'],['10','100']], 'actual paired timings')\n")
                if scope != "GOAL":
                    from hypoloom.verification_contract import context, validate_review
                    plan = context(request)["dynamic_workflow"]
                    assert "parser_behavior" in plan["required_assertions"]
                    assert "parse_metrics.py" in plan["parser_files"]
                    with pytest.raises(ValueError, match="parser_behavior"):
                        validate_review(request, candidate)
                    probe["checks"].append({"id": "parser_behavior", "kind": "assertion", "required": True,
                        "purpose": "Run captured parser", "basis": "Median and rejection of malformed CSV"})
                    probe["files"]["verification/probe.py"] += (
                        "import json,runpy\nfrom unittest.mock import patch\n"
                        "with check('parser_behavior') as c:\n"
                        " import tempfile\n"
                        " Path=type(pathlib.Path())\n"
                        " with tempfile.TemporaryDirectory() as tmp, patch('pathlib.Path', lambda name: Path(tmp)/Path(name).name):\n"
                        "  data=Path(tmp)/'timings.csv'\n"
                        "  data.write_bytes(Path('timings.csv').read_bytes())\n"
                        "  runpy.run_path('/input/parse_metrics.py')\n"
                        "  c.equal(float(json.loads((Path(tmp)/'result.json').read_text())['value']),9.0)\n"
                        "  data.write_text('10,broken\\n')\n"
                        "  try: runpy.run_path('/input/parse_metrics.py')\n"
                        "  except ValueError: c.true(True)\n"
                        "  else: c.true(False)\n")
                return with_output_digest(replace(response, typed_candidate=candidate))
            if request.command is not AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT:
                return response
            files = {file.path: file.content_bytes() for file in response.proposed_workspace_artifacts}
            files["experiment.sh"] += (
                b"if [ \"$1\" = '--sample' ]; then echo '" + document(sample) +
                b"'; else echo '" + document(formal) + b"'; fi > observed.json\n")
            for prefix in ("smoke", "work/cases/faster"):
                files[prefix + "/observed.json"] = document(0)
            return with_output_digest(replace(response, proposed_workspace_artifacts=tuple(
                WorkspaceArtifact.from_bytes(k, v) for k, v in files.items())))

    with tempfile.TemporaryDirectory(dir="/var/tmp") as directory:
        payload = (shared_payload if scope else deferred_payload)(tmp_path, Path(directory))
        contract = payload["research_contract"]
        controls = product(runtime_checks=CHECKS, max_consecutive_blocks=1)
        controls["experts"]["experts"][0]["name"] = contract["roles"][0]["id"]
        if scope:
            controls["goal"].update(evaluation="grounding", completion_mode="shared_goal")
        else:
            controls["goal"]["completion_mode"] = "explicit_signals"
        controls["methodology"]["interaction"] = {"leader": {"enabled": False}, "debate": {"enabled": False}}
        contract["methodology"]["controls"]["product"] = controls
        contract["budget"]["max_experiments"] = 1
        host = WorkflowHost(tmp_path / "state", local_agent=Trial(scope=scope) if scope else Trial())
        host.initialize()
        try:
            reply = host.handle(ControlRequest(schema_version=1, request_id="trial", expected_revision=0,
                command="CREATE_RUN", payload=payload))
            assert reply.status == "accepted", reply
            author, arguments = _manual_submission(host)
            from hypoloom.full_cc_runtime import submission_options
            assert bool(submission_options(author).get("require_smoke")) == (scope != "GOAL")
            if scope != "GOAL":
                arguments["entrypoint_smoke"] = {"args": ["--sample"], "outputs": ["observed.json"]}
            result = host.handle_agent_tool(author.attempt_id, "submit_experiment", arguments)
            host._finish_fake_agent(author, handoff(author, result["exp_id"]))
            _until(host, lambda: host.store.latest_transition(result["exp_id"])["state"] == "TERMINAL")
            view = host._workflow_budget(author.run_id)
            assert view["blocked"] == int(expected == "blocked")
            assert view["formal"] == int(expected != "blocked")
            rows = host.store.list_facts(author.run_id, "CanonicalOutcomeAccepted")
            assert len(rows) == 1
            assert (rows[0]["payload"]["outcome"] == "SUCCESS") == (expected == "measured")
            if expected == "failed":
                records = host.store.list_attempts(workflow_id=result["exp_id"], kind="PROCESS")
                assert any("training.workers" in r["observation_json"] for r in records)
            audit = Oracle(host.store.database_path, host.publisher.root).audit(author.run_id)
            assert audit.ok, audit.to_dict()
        finally:
            host.close()


def test_reopen_with_outstanding_reservation_does_not_duplicate_work(dynamic_execution):
    from hypoloom.workflow_host import WorkflowHost
    host, author, args = dynamic_execution
    submitted = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)
    host._finish_fake_agent(author, handoff(author, submitted["exp_id"]))
    reserved = host._workflow_budget(author.run_id)
    assert reserved["reserved"] == reserved["max_experiments"] == 1
    assert host._policy_snapshot(host.store.latest_transition(author.run_id)).budget_exhausted
    host.close()
    reopened = WorkflowHost(host.state_root)
    reopened.initialize()
    try:
        assert reopened._workflow_budget(author.run_id) == reserved
        assert not reopened._batch_creation_available(author.run_id, author.role)
        _until(reopened, lambda: reopened.store.latest_transition(author.run_id)["state"] == "COMPLETED")
        view = reopened._workflow_budget(author.run_id)
        assert view["submissions"] == view["formal"] == 1 and not view["reserved"]
        assert len(reopened.store.list_facts(author.run_id, "CanonicalOutcomeAccepted")) == 1
        report = Oracle(reopened.store.database_path, reopened.publisher.root).audit(author.run_id)
        assert report.ok, report.to_dict()
    finally:
        reopened.close()


def test_withdrawn_draft_only_counts_against_submissions(dynamic_execution):
    host, author, args = dynamic_execution
    receipt = host.handle_agent_tool(author.attempt_id, "submit_experiment", args)
    host.handle_agent_tool(author.attempt_id, "cancel_experiment", {"exp_id": receipt["exp_id"]})
    view = host._workflow_budget(author.run_id)
    assert view["withdrawn"] == view["submissions"] == 1
    assert view["blocked"] == view["formal"] == view["reserved"] == 0
    assert host._batch_creation_available(author.run_id, author.role)


def test_default_leaves_room_for_two_template_nodes_with_two_repairs_each():
    contract = {"methodology": {"controls": {"product": product(max_submissions=10)}},
                "budget": {"max_experiments": 2}, "roles": [{"id": "a"}]}
    entries = [{"role": "a", "node": number // 3 + 1, "stage": "blocked"} for number in range(6)]
    before = budget_view(contract, lambda *_: entries[:5], "trial")
    assert all(allowances(before, "a").values())
    after = budget_view(contract, lambda *_: entries, "trial")
    assert after["roles"]["a"]["stopped"] and after["revisions"] == 4


def test_only_blocked_expert_stops_and_prior_reservation_can_finish():
    contract = {"methodology": {"controls": {"product": product(max_consecutive_blocks=2)}},
                "budget": {"max_experiments": 3}, "roles": [{"id": "a"}, {"id": "b"}]}
    entries = [{"role": "a", "node": "first", "stage": "blocked"},
               {"role": "a", "node": "first", "stage": "blocked"}]
    inspect = lambda sql, params: entries
    view = budget_view(contract, inspect, "test")
    assert not all(allowances(view, "a").values())
    assert all(allowances(view, "b").values())
    entries.append({"role": "a", "node": "peer", "stage": "formal"})
    view = budget_view(contract, inspect, "test")
    assert view["roles"]["a"]["verification_streak"] == 0
    assert allowances(view, "a") == {"run_experiments": 1, "expert_experiments": 2}


def test_mandatory_sample_requires_verifier_at_profile_admission():
    source = documents()
    source["methodology"]["dynamic_workflow"] = {"max_submissions": 2, "runtime_checks": CHECKS}
    projected = project_profile_v4(**source)
    assert any(issue.location == "experts.yaml.verifier" for issue in projected.issues)
    with pytest.raises(ValueError, match="verifier"):
        validate_product_settings(projected.settings)


def test_debate_waits_for_comparable_evidence_including_clean_refutations(monkeypatch):
    from types import SimpleNamespace
    from hypoloom.interaction_host import InteractionHost

    controls = product()
    controls["methodology"]["interaction"]["debate"]["min_new_outcomes"] = 2
    contract = SimpleNamespace(document={"methodology": {"controls": {"product": controls}}})
    host = SimpleNamespace(store=None, _research_contract=lambda _: contract)
    view = InteractionHost(host)
    events = []
    monkeypatch.setattr(view, "_events", lambda _: events)
    def outcome(number, kind):
        return {"fact_id": str(number), "fact_type": "CanonicalOutcomeAccepted", "payload": {"outcome": kind},
                "created_at": f"1970-01-01T00:00:0{number}Z"}
    facts = [outcome(1, "EXECUTION_FAILURE"), outcome(2, "CLEAN_REFUTATION"), outcome(3, "SUCCESS")]
    assert view._debate_deferred("run", facts, observed_at=2)["new_outcomes"] == 1
    assert view._debate_deferred("run", facts, observed_at=3) is None
    events.append(({"created_at": facts[1]["created_at"]}, {"action": "debate_aborted", "debate_id": "d"}))
    assert view._debate_deferred("run", facts, observed_at=4)["new_outcomes"] == 1
    assert view._debate_deferred("run", facts + [outcome(4, "SUCCESS")], observed_at=4) is None
