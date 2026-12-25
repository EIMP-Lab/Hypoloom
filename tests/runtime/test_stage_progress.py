"""Staged local validation and separate shared acceptance through a real CPU Host."""
from dataclasses import replace
import copy
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace

import pytest

from hypoloom.agent_aci import AgentACIError, AgentRequest, WorkspaceArtifact, validate_postflight, with_output_digest
from hypoloom.control_protocol import ControlRequest
from hypoloom.domain import AgentCommand
from hypoloom.measurement_contract import StageEvidence
from hypoloom.stage_progress import request_flow, project_seconds, prioritize_followups, validate_successor
from hypoloom.verification_contract import context
from hypoloom.workflow_host import WorkflowHost
from test_dynamic_workflow import product
from test_shared_acceptance_host import SharedAcceptanceAgent, shared_payload, assert_oracle, RUN_ID


def test_stage_projection_counts_units_and_replicates_without_implied_measurements():
    screen = {"units": ["a"], "replicates": ["0", "1"]}
    confirm = {"units": ["a", "b"], "replicates": ["2", "3", "4"]}
    assert project_seconds(206.69, screen, confirm)["projected_seconds"] == 621
    assert project_seconds(0, screen, confirm) is None
    assert project_seconds(11, screen, {"units": ["new"]})["projected_seconds"] == 6


def test_confirmation_prefers_parent_timing_and_explains_outliers():
    from hypoloom.stage_progress import apply_parent_timing, timing_feedback
    plan = {"units": ["MELD"], "replicates": ["seed0", "seed1"]}
    timing = project_seconds(54.12, plan, dict(plan, replicates=["seed2", "seed3", "seed4"]))
    assert timing["projected_seconds"] == 82
    flow = {"time_budget": {"training_seconds": 345},
            "stage_transition": {"next_stage": "CONFIRMATION", "timing": timing}}
    args = {}
    apply_parent_timing(args, flow)
    assert args == {"estimated_runtime_seconds": 82}
    for duration in (40, 500):
        change = {"estimated_runtime_seconds": duration}
        assert "runtime_estimate_basis" in timing_feedback(change, flow, None)
        change["runtime_estimate_basis"] = "Full replay on CPU including three reloads"
        apply_parent_timing(change, flow)
        assert not timing_feedback(change, flow, None)
        assert change["estimated_runtime_seconds"] == duration
    with pytest.raises(AgentACIError, match="duration"):
        apply_parent_timing({}, flow, prior_refusal={"estimated_runtime_seconds": 500})
    other = {}
    apply_parent_timing(other, {"time_budget": {}})
    assert not other


def test_confirmation_capacity_before_freeze_and_check_after_freeze_share_training_window():
    from hypoloom.stage_progress import guide_stage
    result = {"budget": {"remaining": {"run_experiments": 1}},
              "time_budget": {"process_seconds": 600, "training_seconds": 366}}
    proposal = {"next_stage": "CONFIRMATION", "seconds_per_observation": 95}
    guide_stage(result, "HYPOTHESIS_PROPOSAL", proposal)
    assert proposal["estimated_observation_capacity"] == 3
    plan = {"next_stage": "CONFIRMATION", "timing": {"projected_seconds": 380}}
    guide_stage(result, "EXPERIMENT_DESIGN_IMPLEMENT", plan)
    assert result["next_action"] == "check_runtime_before_submission"


def test_confirmation_validates_every_child_and_allows_other_forks():
    parent = {"hypothesis_id": "parent", "next_stage": "CONFIRMATION",
              "evidence": {"stage": "SCREENING", "units": ["a"], "replicates": ["0", "1"]}}
    def child(stage, *replicates):
        measure = None if not stage else SimpleNamespace(evidence=StageEvidence(stage, ("a",), "MEAN", replicates))
        return SimpleNamespace(parent_hypothesis_id="parent", measurement=measure)
    valid = child("CONFIRMATION", "2")
    validate_successor(parent, [child("SCREENING", "3"), valid])
    with pytest.raises(AgentACIError, match="exactly one"):
        validate_successor(dict(parent, literature_attempt_id="review"), [child("SCREENING", "3"), valid])
    with pytest.raises(AgentACIError, match="before GOAL"):
        validate_successor(parent, [valid, child(None)])
    with pytest.raises(AgentACIError, match="additional units"):
        validate_successor(parent, [valid, child("CONFIRMATION", "1", "0")])
    validate_successor(dict(parent, next_stage="GOAL"), [child(None)])


def test_staged_goal_keeps_first_local_command_separate_from_goal_and_parser():
    from hypoloom.agent_aci import EmbeddedInput
    from hypoloom.stage_progress import validate_stage_scope
    ref = "run--topic--expert-config"
    def request(required, transition=None):
        flow = {"require_staged_goal": required}
        if transition:
            flow["stage_transition"] = {"next_stage": transition}
        config = {"dynamic_workflow": flow, "goal_preflight": {"path": "scripts/goal.py"}}
        artifact = EmbeddedInput.from_bytes(ref, "application/json", json.dumps(config).encode())
        return SimpleNamespace(run_id="run", component_id="topic", immutable_context_refs=(ref,), input_artifacts=(artifact,))
    def spec(scope, program, *flags):
        return scope, ("python", program, *flags), ("python", "/input/parse.py")
    early = spec("GOAL", "/input/scripts/goal.py")
    validate_stage_scope(request(False), *early)
    validate_stage_scope(request(True, "GOAL"), *early)
    for transition in (None, "CONFIRMATION"):
        req = request(True, transition)
        for bad, reason in [(early, "LOCAL"), (spec("LOCAL", "/input/parse.py"), "parser"),
                            (spec("LOCAL", "/input/scripts/goal.py", "input"), "GOAL entrypoint")]:
            with pytest.raises(AgentACIError, match=reason):
                validate_stage_scope(req, *bad)
        validate_stage_scope(req, *spec("LOCAL", "/input/train.py"))
        validate_stage_scope(req, *spec("LOCAL", "/input/parse.py", "--train"))


def test_followup_order_preserves_interaction_priority_and_equal_order(monkeypatch):
    def work(role):
        key = SimpleNamespace(node_kind=SimpleNamespace(value="HYPOTHESIS_PROPOSAL"), expert_slot=role)
        return ("run", "run", SimpleNamespace(key=key), role, "component")
    tasks = [work(role) for role in ("a", "b", "c", "d", "e")]
    monkeypatch.setattr("hypoloom.stage_progress.stage_progress",
                        lambda host, task: {"next_stage": "CONFIRMATION"} if task.key.expert_slot in {"b", "d"} else None)
    prioritize_followups(None, tasks, {"c"})
    assert [item[3] for item in tasks] == ["c", "b", "d", "a", "e"]


class StageAgent(SharedAcceptanceAgent):
    replace_screen = False

    def measurement(self, request):
        screening = request.task_context.key.cycle <= 1 + int(self.replace_screen)
        evidence = (StageEvidence("SCREENING", ("A",), "MEAN") if screening
                    else StageEvidence("CONFIRMATION", ("B", "C"), "WORST"))
        if request_flow(request).get("local_negative_unit"):
            evidence = replace(evidence, units=("A",) if evidence.stage == "SCREENING" else ("A", "B"), reduction="WORST")
        return replace(super().measurement(request), evidence=evidence)

    def invoke(self, request):
        command = request.command
        flow = request_flow(request)
        if command is AgentCommand.HYPOTHESIS_PROPOSAL:
            from hypoloom.claude_agent_host import _prompt
            from hypoloom.full_cc_runtime import proposal_submission
            synthesis = request.task_context.key.subkind.value == "SYNTHESIS"
            assert proposal_submission(request) == synthesis
            assert (b"--prepare-proposal" in _prompt(request, tool_workspace=True)) == synthesis
            stage = flow.get("stage_transition")
            if stage and stage["next_stage"] == "CONFIRMATION" and not stage.get("screening_experiment_id"):
                assert stage["seconds_per_observation"] > 0
                assert stage["estimated_observation_capacity"] >= 1
                if request.task_context.key.subkind.value == "FORWARD":
                    assert stage["literature_attempt_id"] + "--response" in request.immutable_context_refs
        progress = flow.get("stage_transition")
        if command is AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT:
            self.scope = "GOAL" if progress and progress["next_stage"] == "GOAL" else "LOCAL"
            sources = [i for i in request.input_artifacts if i.ref.endswith("--parent--implementation-source")]
            assert len(sources) == int(bool(progress))
            if progress:
                from hypoloom.input_views import input_views
                parent_files = json.loads(sources[0].content_bytes())
                if progress.get("confirmed_experiment_id") or progress.get("screening_experiment_id"):
                    assert "exit 4" in parent_files["experiment.sh"]
                    assert flow["previous_cycle"]["latest_reviews"][0]["experiment_id"] == progress["experiment_id"]
                else:
                    assert "parse_metrics.py" in parent_files
                assert request.input_artifacts.index(sources[0]) in input_views(request)[1]
                if self.scope == "LOCAL" and not progress.get("screening_experiment_id"):
                    assert progress["timing"]["target_observations"] == 2
                    assert progress["timing"]["source_observations"] == 1
                else:
                    assert "timing" not in progress
        response = super().invoke(request)
        candidate = copy.deepcopy(response.typed_candidate)
        if self.replace_screen:
            if command is AgentCommand.HYPOTHESIS_PROPOSAL and "hypotheses" in candidate and request.task_context.key.cycle > 1:
                if request.task_context.key.cycle == 2:
                    assert flow["next_action"] == "screen_alternative"
                    with pytest.raises(AgentACIError, match="different method family"):
                        validate_postflight(request, response)
                for item in candidate["hypotheses"]:
                    item["candidate"]["method_family_id"] = "alternative"
                response = with_output_digest(replace(response, typed_candidate=candidate))
            if command is AgentCommand.HYPOTHESIS_UPDATE and request.task_context.key.cycle == 1:
                assert flow["next_action"] == "review_alternative"
                assert flow["alternative_review"]["reason"] == "screening_refuted"
                with pytest.raises(AgentACIError, match="no_viable_alternative"):
                    validate_postflight(request, response)
                stop = dict(candidate, termination_reason="no_viable_alternative",
                            summary="The authorized data cannot discriminate the two remaining mechanisms.")
                validate_postflight(request, with_output_digest(replace(response, typed_candidate=stop)))
                candidate.update(update_disposition="REVISE_NEXT_CYCLE")
                candidate.pop("termination_reason", None)
        if flow.get("require_staged_goal") and not progress:
            from hypoloom.claude_agent_host import _native_candidate_check
            if command is AgentCommand.HYPOTHESIS_PROPOSAL and "hypotheses" in candidate:
                check = _native_candidate_check(request, None)
                check({"typed_candidate": candidate})
                _check_development_draft(request, response)
                for group, conflict in (("raw_artifacts", "work/measurement-cases.json"),
                                        ("parser_files", "work/measurement-cases.json"),
                                        ("raw_artifacts", "work/cases/baseline/result.json"),
                                        ("parser_files", "smoke/parse.py")):
                    mixed = copy.deepcopy(candidate)
                    measurement = mixed["hypotheses"][0]["candidate"]["measurement"]
                    measurement[group] = [*measurement[group], conflict]
                    # Give the author feedback before freezing the hypothesis.
                    # An older, already accepted exchange must remain readable.
                    validate_postflight(request, with_output_digest(replace(response, typed_candidate=mixed)))
                    with pytest.raises(AgentACIError, match="known answers.*" + group):
                        check({"typed_candidate": mixed})
                for stage in (None, "CONFIRMATION"):
                    early = copy.deepcopy(candidate)
                    hypothesis = early["hypotheses"][0]["candidate"]
                    if stage is None:
                        hypothesis.pop("measurement")
                    else:
                        hypothesis["measurement"]["evidence"]["stage"] = stage
                    with pytest.raises(AgentACIError, match="SCREENING"):
                        validate_postflight(request, with_output_digest(replace(response, typed_candidate=early)))
                    with pytest.raises(AgentACIError, match="SCREENING"):
                        check({"typed_candidate": early})
            if command is AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT:
                from hypoloom.full_cc_runtime import full_cc_instruction
                assert "evaluation_scope=LOCAL" in full_cc_instruction(request)
                with pytest.raises(AgentACIError, match="LOCAL"):
                    validate_postflight(request, with_output_digest(replace(response,
                        typed_candidate=dict(candidate, evaluation_scope="GOAL"))))
        if command is AgentCommand.VERIFY_IMPLEMENTATION and candidate.get("probe"):
            ctx = context(request)
            probe = candidate["probe"]
            paired = ctx.get("paired_measurement")
            if paired:
                probe["checks"].append({"id": "paired_control", "purpose": "Run paired validation",
                    "basis": "Every toy timing must improve from ten to eight", "kind": "assertion", "required": True})
            probe["files"]["verification/probe.py"] = (
                "import subprocess, pathlib\nfrom hypoloom_probe import check\n"
                "with check('fixture') as c:\n"
                " c.equal(subprocess.run(['/bin/sh','/input/experiment.sh']).returncode, 0)\n"
                + ("with check('paired_control') as c:\n"
                   " rows=pathlib.Path('timings.csv').read_text().splitlines()\n"
                   " c.true(bool(rows) and all(line.endswith(',10,8') for line in rows))\n" if paired else ""))
            if self.replace_screen and ctx["experiment_id"].endswith("--experiment"):
                probe["files"]["verification/probe.py"] = probe["files"]["verification/probe.py"].replace(",10,8", ",10,11")
        if command is AgentCommand.HYPOTHESIS_UPDATE and progress:
            if flow.get("require_staged_goal") and progress["next_stage"] == "GOAL":
                from hypoloom.claude_agent_host import _output_schema
                from hypoloom.full_cc_runtime import full_cc_instruction
                props = _output_schema(request)["properties"]["typed_candidate"]["properties"]
                assert props["termination_reason"]["enum"] == ["validation_prerequisites_unmet"]
                assert "Only REVISE_NEXT_CYCLE" in full_cc_instruction(request)
                stop = dict(candidate, update_disposition="TERMINATE_LINEAGE", termination_reason="scientific_judgment")
                with pytest.raises(AgentACIError, match="REVISE_NEXT_CYCLE"):
                    validate_postflight(request, with_output_digest(replace(response, typed_candidate=stop)))
                stop.update(termination_reason="validation_prerequisites_unmet",
                            summary="The second unit failed the prespecified promotion margin.")
                validate_postflight(request, with_output_digest(replace(response, typed_candidate=stop)))
            candidate.update(update_disposition="REVISE_NEXT_CYCLE")
            candidate.pop("termination_reason", None)
        elif command is AgentCommand.RESULT_ANALYSIS and progress:
            from hypoloom.claude_agent_host import _output_schema
            schema = _output_schema(request)["properties"]["typed_candidate"]["properties"]
            assert schema["iteration_disposition"]["enum"] == ["COMPLETE"]
            with pytest.raises(AgentACIError, match="COMPLETE"):
                validate_postflight(request, with_output_digest(replace(response,
                    typed_candidate=dict(candidate, iteration_disposition="ITERATE"))))
        elif command is AgentCommand.HYPOTHESIS_PROPOSAL and progress and "hypotheses" in candidate:
            rejected = copy.deepcopy(candidate)
            for member in rejected["hypotheses"]:
                member["candidate"]["measurement"]["evidence"] = progress["evidence"]
            with pytest.raises(AgentACIError, match="repair" if progress.get("confirmed_experiment_id")
                               or progress.get("screening_experiment_id") else "additional units"):
                validate_postflight(request, with_output_digest(replace(response, typed_candidate=rejected)))
            if progress.get("screening_experiment_id"):
                for member in candidate["hypotheses"]:
                    member["candidate"]["parent_hypothesis_id"] = progress["hypothesis_id"]
                    member["candidate"]["method_family_id"] = progress["method_family_id"]
            if progress["next_stage"] == "GOAL":
                for member in candidate["hypotheses"]:
                    member["candidate"].pop("measurement")
                    if progress.get("confirmed_experiment_id"):
                        member["candidate"]["parent_hypothesis_id"] = progress["hypothesis_id"]
                        member["candidate"]["method_family_id"] = progress["method_family_id"]
        elif command is AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT:
            files = {i.path: i.content_bytes() for i in response.proposed_workspace_artifacts}
            if self.scope == "GOAL":
                candidate.update(measurement=None, metrics=[])
                files = {"implementation.patch": b"", "experiment.sh":
                    b"""echo '{"alpha":"0.7","beta":"0.8","causal":true}' > raw.json\n"""}
                if getattr(self, "break_goal", False) and not progress.get("confirmed_experiment_id"):
                    files["experiment.sh"] = b"exit 4\n"
            else:
                units = self.measurement(request).evidence.units
                def rows(amount):
                    return "".join(f"{unit},10,{amount}\n" for unit in units).encode()
                value = 11 if self.replace_screen and request.task_context.key.cycle == 1 else 8
                files["experiment.sh"] = b"printf '%s' '" + rows(value) + b"' > timings.csv\n"
                files["parse_metrics.py"] = b"""import csv, json
from pathlib import Path
obs = {unit: {'value': value, 'baseline': base} for unit, base, value in csv.reader(Path('/raw/timings.csv').open())}
Path('/parsed/result.json').write_text(json.dumps({'metric': 'median_latency_delta', 'observations': obs}))
"""
                cases = json.loads(files["work/measurement-cases.json"])
                for name, amount in (("baseline", 10), ("faster", 8)):
                    cases[name]["observation"]["observations"] = {u: {"value": amount, "baseline": 10} for u in units}
                    prefix = "smoke" if name == "baseline" else "work/cases/faster"
                    files[prefix + "/timings.csv"] = rows(amount)
                if unit := flow.get("local_negative_unit"):
                    assert unit == "A" and flow["required_negative_case"] == "slower"
                    cases["baseline"] = cases.pop("faster")
                    files["smoke/timings.csv"] = files.pop("work/cases/faster/timings.csv")
                    cases["slower"] = copy.deepcopy(cases["baseline"])
                    cases["slower"]["observation"]["observations"][unit]["value"] = 10
                    cases["slower"]["metric_value"] = "0"
                    files["work/cases/slower/timings.csv"] = rows(8).replace(b"A,10,8", b"A,10,10")
                files["work/measurement-cases.json"] = json.dumps(cases).encode()
                if progress and request.task_context.key.cycle <= 1 + getattr(self, "break_confirmations", 0):
                    files["experiment.sh"] = f"exit 4\n# repair {request.task_context.key.cycle}\n".encode()
            response = replace(response, proposed_workspace_artifacts=tuple(
                WorkspaceArtifact.from_bytes(path, data) for path, data in files.items()))
        return with_output_digest(replace(response, typed_candidate=candidate))


def _stage_payload(tmp_path, target, experts):
    payload = shared_payload(tmp_path, Path(target))
    contract = payload["research_contract"]
    controls = product(max_submissions=15)
    controls["experts"]["experts"][0]["name"] = contract["roles"][0]["id"]
    controls["goal"].update(evaluation="grounding", completion_mode="shared_goal")
    controls["methodology"]["interaction"] = {"leader": {"enabled": False}, "debate": {"enabled": False}}
    controls["methodology"]["inner_loop"]["max_iterations_per_hypothesis"] = 3
    contract["methodology"]["controls"]["product"] = controls
    contract["budget"]["max_experiments"] = 4 if experts == 1 else experts + 2
    contract["budget"]["wallclock_hours"] = 2
    contract["roles"][0]["budget"]["max_experiments"] = 4
    if experts > 1:
        contract["budget"].update(max_active_agents=4, max_active_processes=2, max_active_hypotheses=experts)
        contract["goal"]["summary_metric"]["target"] = str(experts)
        contract["protocols"]["shared-metric"] = {"result_kind": "metric", "requirements": {"required_metrics": []}}
        contract["components"][0]["protocol"] = "shared-metric"
        contract["roles"][0]["protocols"] = {"default": "shared-metric", "allowed": ["shared-metric"]}
        for i in range(1, experts):
            role = f"scientist-{i}"
            contract["roles"].append(dict(copy.deepcopy(contract["roles"][0]), id=role))
            contract["components"].append(dict(copy.deepcopy(contract["components"][0]),
                id="primary." + role, name=role, owner=role, proposers=[role]))
            controls["experts"]["experts"].append(dict(copy.deepcopy(controls["experts"]["experts"][0]), name=role))
    return payload


def test_refuted_screen_gets_a_fresh_family_and_full_staged_path(tmp_path):
    with tempfile.TemporaryDirectory(dir="/var/tmp") as target:
        payload = _stage_payload(tmp_path, target, 1)
        controls = payload["research_contract"]["methodology"]["controls"]["product"]
        controls["goal"].update(require_staged_goal=True, local_all_of=["A"], local_negative_unit="A")
        controls["methodology"]["dynamic_workflow"]["required_negative_case"] = "slower"
        agent = StageAgent()
        agent.replace_screen = True
        host = WorkflowHost(tmp_path / "state", local_agent=agent)
        host.initialize()
        try:
            response = host.handle(ControlRequest(1, "replace-screen", 0, "CREATE_RUN", payload))
            assert response.status == "accepted", response
            deadline = time.monotonic() + 150
            while host.store.latest_transition(RUN_ID)["state"] not in {"FAILED", "COMPLETED"}:
                assert time.monotonic() < deadline
                host.tick()
                time.sleep(0.005)
            assert host.store.latest_transition(RUN_ID)["state"] == "COMPLETED"
            facts = host.store.list_facts(RUN_ID, "ExperimentPreregistered")
            specs = [f["payload"] for f in facts]
            assert [(s.get("measurement") or {}).get("evidence", {}).get("stage",
                    s["goal_evaluation"]["scope"]) for s in specs] == ["SCREENING", "SCREENING", "CONFIRMATION", "GOAL"]
            assert specs[0]["method_family_id"] != "alternative"
            assert all(s["method_family_id"] == "alternative" for s in specs[1:])
            assert host._workflow_budget(RUN_ID)["formal"] == 4
            assert host.store.list_facts(RUN_ID, "GoalVerdictRecorded")[0]["payload"]["verdict"] == "GOAL_MET"
            assert not host.store.list_attempts(state="OPEN")
            assert_oracle(host)
        finally:
            host.close()


def test_isolate_failed_request_then_close_with_peer_evidence(tmp_path, monkeypatch):
    from hypoloom import workflow_host
    from hypoloom.expert_loop import ResearchNodeKind, ResearchNodeSubkind

    with tempfile.TemporaryDirectory(dir="/var/tmp") as target:
        payload = _stage_payload(tmp_path, target, 2)
        host = WorkflowHost(tmp_path / "state", local_agent=StageAgent())
        host.initialize()
        try:
            assert host.handle(ControlRequest(1, "create-fault", 0, "CREATE_RUN", payload)).status == "accepted"
            attempts = []
            inputs = host._expert_inputs

            def inject(run_id, task, component, role, *rest):
                key = getattr(task, "key", None)
                if (key and role == "scientist-1" and key.node_kind is ResearchNodeKind.HYPOTHESIS_PROPOSAL
                        and key.subkind is ResearchNodeSubkind.SYNTHESIS):
                    attempts.append(task.command_id)
                    raise AgentACIError("invalid_schema", "test request failure")
                return inputs(run_id, task, component, role, *rest)

            monkeypatch.setattr(host, "_expert_inputs", inject)
            deadline = time.monotonic() + 90
            while not host.store.list_facts(RUN_ID, "CanonicalOutcomeAccepted"):
                assert not host.dispatch_errors and time.monotonic() < deadline
                host.tick()
                time.sleep(0.005)
            assert len(attempts) == 1
            assert not any(row["command_id"] == attempts[0] for row in host.store.list_attempts())
            status = host.handle(ControlRequest(1, "fault", None, "STATUS", {"run_id": RUN_ID})).result
            assert status["dispatch_error"] is None and status["request_errors"][0]["role"] == "scientist-1"
            assert host.store.list_facts(RUN_ID, "CanonicalOutcomeAccepted")[0]["payload"]["outcome"] == "SUCCESS"
            monkeypatch.setattr(workflow_host, "wallclock_remaining_seconds", lambda *args: 175)
            for _ in range(20):
                host.tick()
                if host.store.latest_transition(RUN_ID)["state"] == "FAILED":
                    break
            assert host.store.latest_transition(RUN_ID)["state"] == "FAILED"
            assert not host.store.list_attempts(state="OPEN")
            assert len(attempts) == 1
            assert any(json.loads(row["observation_json"]).get("request", {}).get("command") == "FINAL_REPORT"
                       and row["terminal_reason"] == "SUCCEEDED" for row in host.store.list_attempts())
            assert_oracle(host)
        finally:
            host.close()


def _check_development_draft(request, response):
    from hypoloom.agent_aci import EmbeddedInput
    from hypoloom.claude_agent_host import _native_candidate_check
    from hypoloom.full_cc_runtime import full_cc_instruction

    source = next(i for i in request.input_artifacts if i.ref == request.run_id + "--shared-acceptance")
    config = json.loads(source.content_bytes())
    config["acceptance"]["criteria"][0]["name"] = "primary_mean_test_accuracy"
    updated = EmbeddedInput.from_bytes(source.ref, source.media_type, json.dumps(config).encode())
    revised = replace(request, input_artifacts=tuple(updated if i is source else i for i in request.input_artifacts))
    draft = copy.deepcopy(response.typed_candidate)
    measurement = draft["hypotheses"][0]["candidate"]["measurement"]
    measurement["metric"]["name"] = "paired_test_accuracy_gain"
    measurement["parse_rule"] = "Read mean test accuracy for both arms."
    validate_postflight(request, with_output_digest(replace(response, typed_candidate=draft)))
    check = _native_candidate_check(revised, None)
    with pytest.raises(AgentACIError, match="primary_mean_test_accuracy.*validation"):
        check({"typed_candidate": draft})
    # No global ban on 'test', statistical tests or mentions of a GOAL threshold.
    _native_candidate_check(request, None)({"typed_candidate": draft})
    measurement["parse_rule"] = "Read validation accuracy. Reserve test accuracy for GOAL."
    for name in ("paired_validation_accuracy", "paired_t_test", "contest_accuracy", "paired_test_accuracy2"):
        measurement["metric"]["name"] = name
        check({"typed_candidate": draft})
    instruction = full_cc_instruction(revised)
    assert "validation" in instruction and "held-out" in instruction
    assert "measurement=null for a GOAL-only hypothesis" not in instruction


def test_local_all_of_checks_the_frozen_proposal_before_design(tmp_path):
    from hypoloom.full_cc_runtime import full_cc_instruction

    class RequiredUnits(StageAgent):
        checked = False

        def invoke(self, request):
            response = super().invoke(request)
            if request.command is AgentCommand.HYPOTHESIS_PROPOSAL and "hypotheses" in response.typed_candidate:
                assert request_flow(request)["local_all_of"] == ["primary", "secondary"]
                assert "secondary" in full_cc_instruction(request)
                def propose(units, reduction):
                    candidate = copy.deepcopy(response.typed_candidate)
                    for item in candidate["hypotheses"]:
                        item["candidate"]["measurement"]["evidence"] = {
                            "stage": "SCREENING", "units": units, "reduction": reduction}
                    return with_output_digest(replace(response, typed_candidate=candidate))
                with pytest.raises(AgentACIError, match="secondary"):
                    validate_postflight(request, propose(["primary"], "WORST"))
                from hypoloom.claude_agent_host import _native_candidate_check
                check = _native_candidate_check(request, None)
                with pytest.raises(AgentACIError, match="secondary"):
                    check({"typed_candidate": propose(["primary"], "WORST").typed_candidate})
                with pytest.raises(AgentACIError, match="WORST"):
                    validate_postflight(request, propose(["primary", "secondary"], "MEAN"))
                response = propose(["secondary", "primary", "extra"], "WORST")
                validate_postflight(request, response)
                self.checked = True
            return response

    with tempfile.TemporaryDirectory(dir="/var/tmp") as target:
        payload = _stage_payload(tmp_path, target, 1)
        controls = payload["research_contract"]["methodology"]["controls"]["product"]
        controls["goal"]["local_all_of"] = ["primary", "secondary"]
        agent = RequiredUnits()
        host = WorkflowHost(tmp_path / "state", local_agent=agent)
        host.initialize()
        try:
            response = host.handle(ControlRequest(1, "all-of", 0, "CREATE_RUN", payload))
            assert response.status == "accepted", response
            deadline = time.monotonic() + 15
            while not agent.checked:
                assert time.monotonic() < deadline
                host.tick()
                time.sleep(0.005)
            assert not host.store.list_facts(RUN_ID, "ExperimentPreregistered")
        finally:
            host.close()


@pytest.mark.parametrize("experts,staged", [(1, False), (3, False), (1, True)])
def test_positive_local_stages_advance_through_selected_children_to_shared_goal(tmp_path, experts, staged):
    with tempfile.TemporaryDirectory(dir="/var/tmp") as target:
        payload = _stage_payload(tmp_path, target, experts)
        if staged:
            product = payload["research_contract"]["methodology"]["controls"]["product"]
            product["goal"].update(require_staged_goal=True, local_all_of=["A"], local_negative_unit="A")
            product["methodology"]["dynamic_workflow"]["required_negative_case"] = "slower"
        host = WorkflowHost(tmp_path / "state", local_agent=StageAgent())
        host.initialize()
        try:
            response = host.handle(ControlRequest(1, "create-stage", 0, "CREATE_RUN", payload))
            assert response.status == "accepted", response
            deadline = time.monotonic() + 120
            while host.store.latest_transition(RUN_ID)["state"] not in {"FAILED", "COMPLETED"}:
                assert time.monotonic() < deadline
                host.tick()
                time.sleep(0.005)
            assert host.store.latest_transition(RUN_ID)["state"] == "COMPLETED"
            specs = [json.loads(row["payload_json"]) for row in host.store.inspect(
                "SELECT payload_json FROM research_facts WHERE run_id=? AND fact_type='ExperimentPreregistered' ORDER BY rowid",
                (RUN_ID,))]
            goal, = [s for s in specs if s["goal_evaluation"]["scope"] == "GOAL"]
            stages = [s["measurement"]["evidence"]["stage"] for s in specs if s["goal_evaluation"]["scope"] == "LOCAL"]
            assert stages.count("SCREENING") == experts and stages.count("CONFIRMATION") == 1
            designs = [AgentRequest.from_dict(req) for row in host.store.list_attempts(kind="AGENT")
                       if (req := json.loads(row["observation_json"]).get("request", {})).get("command")
                       == "EXPERIMENT_DESIGN_IMPLEMENT"]
            assert len(designs) >= len(specs)
            assert all(request_flow(req).get("require_staged_goal", False) is staged for req in designs)
            if staged:
                assert all(request_flow(req)["local_negative_unit"] == "A" for req in designs)
            assert len({s["hypothesis_id"] for s in specs}) == experts + 2
            path = [s for s in specs if s["component_id"] == goal["component_id"]]
            assert [(s.get("measurement") or {}).get("evidence", {}).get("stage",
                    s["goal_evaluation"]["scope"]) for s in path] == ["SCREENING", "CONFIRMATION", "GOAL"]
            winner = [s["experiment_id"] for s in path]
            assert not any(req.get("command") == "LITERATURE_REVIEW" and req["component_id"] == goal["component_id"]
                and req["task_context"].get("key", {}).get("cycle") == 2 for row in host.store.list_attempts(kind="AGENT")
                if (req := json.loads(row["observation_json"]).get("request", {})))
            owner = host._research_contract(RUN_ID).component(goal["component_id"]).owner_role
            assert host.interaction.debate.literature_source(RUN_ID, owner, goal["component_id"], 2)
            command = host._tool_command(path[1]["execution_contract"]["source_submit_command_id"])
            assert json.loads(command["request_json"])["arguments"]["estimated_runtime_seconds"] > 0
            assert host.store.list_facts(RUN_ID, "GoalVerdictRecorded")[0]["payload"]["verdict"] == "GOAL_MET"
            assert len(host.store.list_facts(RUN_ID, "CanonicalOutcomeAccepted")) == experts + 2
            from hypoloom.final_report import accepted_report_view
            report = accepted_report_view(RUN_ID, host.store.list_attempts())["markdown"]
            assert report.count("## LOCAL · Accepted measurements") == 1
            assert report.count("### SCREENING") == experts and report.count("### CONFIRMATION") == 1
            assert "| 8 | 10 |" in report
            requests = (json.loads(row["observation_json"])["request"] for row in host.store.inspect(
                "SELECT observation_json FROM execution_attempts WHERE run_id=? AND kind='AGENT' ORDER BY rowid",
                (RUN_ID,)))
            contexts = [context(AgentRequest.from_dict(req)) for req in requests
                        if req["command"] == "VERIFY_IMPLEMENTATION"]
            assert len(contexts) == 2 * (experts + 2)
            contexts = [ctx for ctx in contexts if ctx["experiment_id"] in winner]
            assert [ctx["experiment_id"] for ctx in contexts] == [item for item in winner for _ in range(2)]
            assert [ctx["phase"] for ctx in contexts] == ["inspect", "review"] * 3
            for index, ctx in enumerate(contexts[:4]):
                count = 1 if index < 2 else 2
                expected = {"comparison": "RELATIVE_DELTA_FROM_BASELINE", "unit_count": count,
                            "replicates_per_unit": 0, "reduction": "MEAN"}
                if staged or count == 2:
                    expected.update(reduction="WORST", direction="MINIMIZE")
                assert ctx["dynamic_workflow"]["measurement_arithmetic"] == expected
            assert all("measurement_arithmetic" not in ctx["dynamic_workflow"] for ctx in contexts[4:])
            for i in (2, 4):
                assert contexts[i]["source_delta"]["base_experiment_id"] == contexts[i - 1]["experiment_id"]
                assert contexts[i]["dynamic_workflow"]["previous_probe"] == contexts[i - 1]["probe_report_ref"]
            assert not host.store.list_attempts(state="OPEN")
            assert_oracle(host)
        finally:
            host.close()


def test_bound_goal_venv_reaches_probe_sample_and_formal_without_changing_local(tmp_path):
    import hashlib
    import subprocess
    import sys

    class BoundAgent(StageAgent):
        def invoke(self, request):
            response = super().invoke(request)
            if request.command is AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT and self.scope == "GOAL":
                candidate = dict(response.typed_candidate, execution_argv=["python", "/input/goal.py"])
                files = tuple(WorkspaceArtifact.from_bytes(k, v)
                              for k, v in {"implementation.patch": b"", "goal.py": source}.items())
                return with_output_digest(replace(response, typed_candidate=candidate, proposed_workspace_artifacts=files))
            if request.command is AgentCommand.VERIFY_IMPLEMENTATION and response.typed_candidate.get("probe"):
                candidate = copy.deepcopy(response.typed_candidate)
                probe = candidate["probe"]["files"]
                path = "verification/probe.py"
                if context(request).get("goal_preflight"):
                    probe[path] = ("import sys\nfrom hypoloom_probe import check\nwith check('fixture') as c:\n"
                                   f" c.equal(sys.executable, {str(exe)!r})\n")
                else:
                    probe[path] = "import sys\nassert sys.prefix == '/runtime'\n" + probe[path]
                return with_output_digest(replace(response, typed_candidate=candidate))
            return response

    with tempfile.TemporaryDirectory(dir="/var/tmp") as target:
        payload = _stage_payload(tmp_path, target, 1)
        root = Path(target) / "target"
        exe = Path(target) / "venv/bin/python"
        exe.parent.mkdir(parents=True)
        exe.symlink_to(Path(sys.prefix) / "bin/python")
        (exe.parents[1] / "pyvenv.cfg").write_text(f"home = {sys.prefix}/bin\n")
        source = f"""import sys, json
from pathlib import Path
assert sys.executable == {str(exe)!r}
assert sys.prefix == {str(exe.parents[1])!r}
Path('raw.json').write_text(json.dumps(dict(alpha='0.7', beta='0.8', causal=True)))
if '--preflight' in sys.argv:
    Path('preflight.json').write_text(json.dumps(dict(passed=True)))
""".encode()
        (root / "goal.py").write_bytes(source)
        subprocess.run(["git", "add", "goal.py"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@local", "commit", "-qm", "goal"],
                       cwd=root, check=True)
        execution = payload["execution"]
        execution["target"]["commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
        contract = payload["research_contract"]
        execution["read_roots"] = contract["safety"]["read_roots"] = [str(exe.parents[1]), sys.prefix]
        execution["runtime_prefix"] = contract["runtime"]["conda_env"] = sys.prefix
        contract["methodology"]["controls"]["product"]["goal"]["preflight"] = {
            "path": "goal.py", "sha256": hashlib.sha256(source).hexdigest(), "timeout_seconds": 5, "python": str(exe)}
        host = WorkflowHost(tmp_path / "state", local_agent=BoundAgent())
        host.initialize()
        try:
            response = host.handle(ControlRequest(1, "bound-stage", 0, "CREATE_RUN", payload))
            assert response.status == "accepted", response
            deadline = time.monotonic() + 100
            while host.store.latest_transition(RUN_ID)["state"] not in {"FAILED", "COMPLETED"}:
                assert time.monotonic() < deadline
                host.tick()
                time.sleep(0.005)
            assert host.store.list_facts(RUN_ID, "GoalVerdictRecorded")[0]["payload"]["verdict"] == "GOAL_MET"
            assert host._workflow_budget(RUN_ID)["formal"] == 3
            assert not host.store.list_attempts(state="OPEN")
            assert_oracle(host)
        finally:
            host.close()


@pytest.mark.parametrize("blocked", ["GOAL", "CONFIRMATION"])
def test_blocked_stage_preserves_the_selected_lineage_before_last_slot(tmp_path, blocked):
    with tempfile.TemporaryDirectory(dir="/var/tmp") as target:
        payload = _stage_payload(tmp_path, target, 1)
        contract = payload["research_contract"]
        contract["budget"]["max_experiments"] = 3
        agent = StageAgent()
        agent.break_goal = blocked == "GOAL"
        agent.break_confirmations = 2 if blocked == "CONFIRMATION" else 0
        host = WorkflowHost(tmp_path / "state", local_agent=agent)
        host.initialize()
        try:
            response = host.handle(ControlRequest(1, "repair-stage", 0, "CREATE_RUN", payload))
            assert response.status == "accepted", response
            deadline = time.monotonic() + 100
            while host.store.latest_transition(RUN_ID)["state"] not in {"FAILED", "COMPLETED"}:
                assert time.monotonic() < deadline
                host.tick()
                time.sleep(0.005)
            assert host.store.latest_transition(RUN_ID)["state"] == "COMPLETED"
            view = host._workflow_budget(RUN_ID)
            assert view["formal"] == 3 and view["blocked"] == (agent.break_confirmations or 1) and view["reserved"] == 0
            requests = [AgentRequest.from_dict(json.loads(row["observation_json"])["request"])
                        for row in host.store.list_attempts(kind="AGENT")]
            key = "confirmed_experiment_id" if agent.break_goal else "screening_experiment_id"
            repairs = [r for r in requests if request_flow(r).get("stage_transition", {}).get(key)]
            assert any(r.command is AgentCommand.EXPERIMENT_EXECUTION for r in repairs)
            if agent.break_goal:
                assert all(r.task_context.key.cycle != 4 for r in requests if r.command is AgentCommand.LITERATURE_REVIEW and hasattr(r.task_context, "key"))
            else:
                specs = [f["payload"] for f in host.store.list_facts(RUN_ID, "ExperimentPreregistered")]
                screens = [s for s in specs if (s.get("measurement") or {}).get("evidence", {}).get("stage") == "SCREENING"]
                assert len(screens) == 1
                assert {request_flow(r)["stage_transition"][key] for r in repairs} == {screens[0]["experiment_id"]}
                assert len([s for s in specs if s["goal_evaluation"]["scope"] == "GOAL"]) == 1
            assert host.store.list_facts(RUN_ID, "GoalVerdictRecorded")[0]["payload"]["verdict"] == "GOAL_MET"
            assert not host.store.list_attempts(state="OPEN")
            assert_oracle(host)
        finally:
            host.close()
