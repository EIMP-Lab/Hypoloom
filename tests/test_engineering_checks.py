"""Reproduce implementation coverage, local scoring and verifier fixture failures."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path

import pytest
import yaml

from hypoloom.agent_aci import AgentACIError, EmbeddedInput
from hypoloom.candidate_validation import check_submitted_measurement
from hypoloom.domain import AgentCommand, MetricDirection, MetricSpec
from hypoloom.evaluator_examples import MEASUREMENT_CASES, fixture_path, measurement_examples
from hypoloom.execution_budget import experiment_execution_feedback
from hypoloom.fake_agent import FakeAgent, default_request
from hypoloom.measurement_contract import MeasurementComparison, ScientificMeasurement, StageEvidence
from hypoloom.native_output import parser_smoke
from hypoloom.profile_v4 import project_profile_v4, validate_product_settings
from hypoloom.verification_contract import can_repair_probe, context, probe_actions, validate_review
from hypoloom.verification_probe import FixtureError, paired_inputs


def measurement_package():
    spec = ScientificMeasurement(metric=MetricSpec(name="score", direction=MetricDirection.MAXIMIZE, target="0"),
        comparison=MeasurementComparison.DELTA_FROM_BASELINE, parse_rule="Read the two paired scores",
        evidence=StageEvidence("SCREENING", ("a", "b"), "MEAN"), success_operator="GT",
        parser_argv=("python", "parse.py"), parser_files=("parse.py",), raw_artifacts=("scores.json",))
    parser = b"""import json
from pathlib import Path
rows = json.loads(Path('/raw/scores.json').read_bytes())
obs = {unit: {'value': value, 'baseline': baseline} for unit, (value, baseline) in rows.items()}
Path('/parsed/result.json').write_text(json.dumps({'metric': 'score', 'observations': obs}))
"""
    files, examples = {"parse.py": parser}, {}
    for name, rows, gain in (("baseline", {"a": [0.75, 0.5], "b": [0.5, 0.25]}, "0.25"),
                             ("mixed", {"a": [0.25, 0.75], "b": [0.75, 0.5]}, "-0.125")):
        obs = {unit: {"value": x, "baseline": y} for unit, (x, y) in rows.items()}
        files[fixture_path(name, "scores.json")] = json.dumps(rows).encode()
        examples[name] = {"observation": {"metric": "score", "observations": obs}, "metric_value": gain}
    files[MEASUREMENT_CASES] = json.dumps(examples).encode()
    return spec, files


def test_draft_and_submitted_bytes_run_through_production_parser_and_scoring(tmp_path):
    spec, files = measurement_package()
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    packet = json.dumps({"typed_candidate": {"measurement": spec.to_dict()}})
    args = dict(source_root=tmp_path, test_root=tmp_path, declaration_key="measurement",
                measurement_examples_required=True, timeout_seconds=15, max_bytes=100_000)
    assert parser_smoke(packet, **args)["error"] is None
    check_submitted_measurement(spec, files, max_bytes=100_000)
    for before, after, message in [(b"'value': value", b"'value': value - baseline", "expected metric_value"),
                                   (b"'metric': 'score'", b"'value': 0, 'metric': 'score'", "observations object")]:
        with pytest.raises(AgentACIError, match=message):
            check_submitted_measurement(spec, {**files, "parse.py": files["parse.py"].replace(before, after)}, max_bytes=100_000)
    del files[fixture_path("mixed", "scores.json")]
    with pytest.raises(AgentACIError, match="missing captured smoke input"):
        check_submitted_measurement(spec, files, max_bytes=100_000)
    (tmp_path / MEASUREMENT_CASES).unlink()
    assert "missing regular smoke input" in parser_smoke(packet, **args)["error"]
    assert parser_smoke(packet, **{**args, "measurement_examples_required": False})["error"] is None


def test_synthesis_corrects_the_manifest_before_design_and_runs_the_same_parser():
    from hypoloom.claude_agent_host import _native_candidate_check
    spec, files = measurement_package()
    files["scripts/score.py"] = files.pop("parse.py")
    files["config.json"] = b"{}"
    spec = replace(spec, parser_argv=("python", "./scripts/score.py"), parser_files=("config.json",))
    request = replace(default_request(AgentCommand.HYPOTHESIS_PROPOSAL), schema_version=46)
    check = _native_candidate_check(request, None)
    def batch(measurement):
        return {"typed_candidate": {"hypotheses": [{"chain_id": "a", "candidate": {"measurement": measurement.to_dict()}}]}}
    with pytest.raises(ValueError, match="scripts/score.py.*parser_files"):
        check(batch(spec))
    spec = replace(spec, parser_files=("config.json", "scripts/score.py"))
    check(batch(spec))
    check_submitted_measurement(spec, files, max_bytes=100_000)


def test_measurement_rows_require_named_keys_and_an_explicit_repair():
    spec, files = measurement_package()
    cases = json.loads(files[MEASUREMENT_CASES])
    rows = [dict(name=name, **case) for name, case in cases.items()]
    for wrong in (rows, {row["name"]: row for row in rows}):
        with pytest.raises(ValueError) as error:
            measurement_examples(json.dumps(wrong), spec)
        message = str(error.value)
        assert MEASUREMENT_CASES in message and "top-level keys" in message
        assert "exactly observation and metric_value" in message
    repaired = {}
    for row in rows:
        name = row.pop("name")
        repaired[name] = row
    assert measurement_examples(json.dumps(repaired), spec) == measurement_examples(files[MEASUREMENT_CASES], spec)


def test_case_labels_cannot_change_the_host_rule_or_escape_the_fixture_root():
    spec, files = measurement_package()
    cases = json.loads(files[MEASUREMENT_CASES])
    cases["mixed"]["metric_value"] = 100
    with pytest.raises(ValueError, match="disagrees with Host scoring"):
        measurement_examples(json.dumps(cases), spec)
    cases["../escape"] = cases.pop("mixed")
    with pytest.raises(ValueError, match="named cases"):
        measurement_examples(json.dumps(cases), spec)


@pytest.mark.parametrize("direction,strict,inclusive", [
    (MetricDirection.MAXIMIZE, "GT", "GE"), (MetricDirection.MINIMIZE, "LT", "LE")])
def test_required_negative_case_uses_the_declared_boundary(direction, strict, inclusive):
    spec, files = measurement_package()
    spec = replace(spec, metric=MetricSpec(name="score", direction=direction, target="-0.125"),
                   success_operator=strict)
    data = files[MEASUREMENT_CASES]
    assert measurement_examples(data, spec, required_negative_case="mixed")["mixed"][1] == "-0.125"
    with pytest.raises(ValueError, match="mixed.*passes"):
        measurement_examples(data, replace(spec, success_operator=inclusive), required_negative_case="mixed")
    # The existing case name carries no implicit verdict for other Profiles.
    measurement_examples(data, replace(spec, success_operator=inclusive))


@pytest.mark.parametrize("paired", [True, False])
@pytest.mark.parametrize("replicates", [(), ("s0", "s1")])
def test_negative_unit_cannot_move_control_or_another_unit(paired, replicates):
    spec, _ = measurement_package()
    spec = replace(spec, evidence=StageEvidence("SCREENING", ("a", "b"), "WORST", replicates),
                   comparison=spec.comparison if paired else MeasurementComparison.VALUE)
    def row(value, baseline=1):
        cell = {"value": baseline + value, "baseline": baseline} if paired else {"value": value}
        return {s: dict(cell) for s in replicates} if replicates else cell
    def case(a, b, score):
        return {"observation": {"metric": "score", "observations": {"a": a, "b": b}}, "metric_value": score}
    def evaluate(positive, negative, unit="b"):
        data = json.dumps({"loss": negative, "baseline": positive})
        return measurement_examples(data, spec, required_negative_case="loss", local_negative_unit=unit)
    good, bad = case(row(1), row(1), 1), case(row(1), row(-1), -1)
    assert evaluate(good, bad)["loss"][1] == "-1"
    with pytest.raises(ValueError, match="baseline.*pass"):
        evaluate(case(row(1), row(0), 0), bad)
    with pytest.raises(ValueError, match="only.*b"):
        evaluate(good, case(row(2), row(-1), -1))
    if paired:
        shifted = row(-1, 2)
        if replicates:
            shifted["s0"] = row(-1)["s0"]
        with pytest.raises(ValueError, match="b.*control"):
            evaluate(good, case(row(1), shifted, -1))


def test_submitted_counterexample_rechecks_the_same_profile_rule():
    spec, files = measurement_package()
    check_submitted_measurement(spec, files, max_bytes=100_000, required_negative_case="mixed")
    with pytest.raises(AgentACIError, match="only.*a"):
        check_submitted_measurement(spec, files, max_bytes=100_000, required_negative_case="mixed", local_negative_unit="a")


def test_staged_local_submission_cannot_reuse_a_bound_goal_test_metric(monkeypatch):
    from types import SimpleNamespace
    from hypoloom.dynamic_workflow import check_submission

    req = default_request(AgentCommand.EXPERIMENT_EXECUTION)
    ref = f"{req.run_id}--{req.component_id}--expert-config"
    config = EmbeddedInput.from_bytes(ref, "application/json", b'{"dynamic_workflow":{"require_staged_goal":true}}')
    goal = EmbeddedInput.from_bytes(req.run_id + "--shared-acceptance", "application/json",
        b'{"acceptance":{"criteria":[{"name":"group_mean_test_weighted_f1"}]}}')
    req = replace(req, schema_version=51, input_artifacts=(config, goal), immutable_context_refs=(ref, goal.ref))
    doc = {"methodology": {"controls": {"product": {"methodology": {"dynamic_workflow": {}}}}}}
    host = SimpleNamespace(_research_contract=lambda _: SimpleNamespace(document=doc))
    monkeypatch.setattr("hypoloom.dynamic_workflow.check_runtime_window", lambda *args: None)
    metric = SimpleNamespace(name="paired_TEST-weighted-F1_gain")
    candidate = SimpleNamespace(measurement=SimpleNamespace(metric=metric), execution_argv=(), evaluation_scope="LOCAL")
    for previous in (None, "prior"):
        with pytest.raises(AgentACIError, match="group_mean_test_weighted_f1.*validation"):
            check_submission(host, req, candidate, {}, previous)
    for refs in ((ref,), (goal.ref,)):
        check_submission(host, replace(req, immutable_context_refs=refs), candidate, {}, None)
    candidate.evaluation_scope = "GOAL"
    check_submission(host, req, candidate, {}, None)
    candidate.evaluation_scope = "LOCAL"
    metric.name = "paired_validation_weighted_f1_gain"
    check_submission(host, req, candidate, {}, None)


def test_staged_help_is_corrected_before_design_capture_and_active_submission(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from hypoloom.claude_agent_host import _native_design_output_check
    from hypoloom.dynamic_workflow import check_submission

    req = default_request(AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT)
    ref = f"{req.run_id}--{req.component_id}--expert-config"
    config = EmbeddedInput.from_bytes(ref, "application/json", b'{"dynamic_workflow":{"require_staged_goal":true}}')
    req = replace(req, schema_version=48, input_artifacts=(config,), immutable_context_refs=(ref,))
    monkeypatch.setattr("hypoloom.claude_agent_host._output_schema", lambda *args, **kwargs: {})
    monkeypatch.setattr("hypoloom.claude_agent_host._capture_tool_workspace", lambda *a, **kw: pytest.fail("capture"))
    argv = ["python", "/input/train.py", "--help"]
    draft = {"evaluation_scope": "LOCAL", "execution_argv": argv}
    with pytest.raises(ValueError, match="--help"):
        _native_design_output_check(req, SimpleNamespace(worktree_root=tmp_path), {"typed_candidate": draft})
    doc = {"methodology": {"controls": {"product": {"methodology": {"dynamic_workflow": {}}}}}}
    host = SimpleNamespace(_research_contract=lambda _: SimpleNamespace(document=doc))
    monkeypatch.setattr("hypoloom.dynamic_workflow.check_runtime_window", lambda *args: None)
    candidate = SimpleNamespace(measurement=None, execution_argv=tuple(argv), evaluation_scope="LOCAL")
    args = {"workspace_files": [{"path": "train.py"}]}
    with pytest.raises(ValueError, match="--help"):
        check_submission(host, req, candidate, args, None)
    check_submission(host, replace(req, input_artifacts=(), immutable_context_refs=()), candidate, args, None)
    candidate.execution_argv = tuple(argv[:2])
    args["entrypoint_smoke"] = {"args": ["--help"], "outputs": ["result.json"]}
    with pytest.raises(ValueError, match="--help"):
        check_submission(host, req, candidate, args, None)
    args["entrypoint_smoke"]["args"] = ["--smoke"]
    check_submission(host, req, candidate, args, None)


def test_design_captures_required_negative_case_from_bound_expert_config(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from hypoloom.agent_sessions import PreparedSessionWorkspace
    spec, files = measurement_package()
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    req = default_request(AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT)
    ref = f"{req.run_id}--{req.component_id}--expert-config"
    config = EmbeddedInput.from_bytes(ref, "application/json",
        b'{"dynamic_workflow":{"required_negative_case":"secondary_regression"}}')
    req = replace(req, schema_version=48, input_artifacts=(config,), immutable_context_refs=(ref,))
    monkeypatch.setattr("hypoloom.agent_sessions.declared_measurement_request", lambda _: True)
    workspace = SimpleNamespace(request=req, worktree_root=tmp_path, capture_patch=lambda **_: b"")
    candidate = {"measurement": spec.to_dict(), "execution_argv": ["python", "/input/parse.py"]}
    with pytest.raises(ValueError, match="secondary_regression"):
        PreparedSessionWorkspace.capture_workspace(workspace, candidate)
    from hypoloom.claude_agent_host import _native_design_output_check
    # The fixture supplies the actual captured files without a full model schema.
    monkeypatch.setattr("hypoloom.claude_agent_host._output_schema", lambda *args, **kwargs: {})
    monkeypatch.setattr("hypoloom.claude_agent_host._capture_tool_workspace",
        lambda work, **kwargs: PreparedSessionWorkspace.capture_workspace(work, **kwargs))
    with pytest.raises(ValueError, match="secondary_regression") as failure:
        _native_design_output_check(req, workspace, {"typed_candidate": candidate, "declared_effects": []})
    assert "work/cases/secondary_regression/scores.json" in str(failure.value)
    assert "output limit" not in str(failure.value)
    assert "Reduce the submitted sources" not in str(failure.value)
    manifest = tmp_path / MEASUREMENT_CASES
    manifest.write_bytes(manifest.read_bytes().replace(b'"mixed"', b'"secondary_regression"'))
    (tmp_path / "work/cases/mixed").rename(tmp_path / "work/cases/secondary_regression")
    captured = PreparedSessionWorkspace.capture_workspace(workspace, candidate)
    assert "work/cases/secondary_regression/scores.json" in {item["path"] for item in captured}
    scoped = EmbeddedInput.from_bytes(ref, "application/json",
        b'{"dynamic_workflow":{"required_negative_case":"secondary_regression","local_negative_unit":"a"}}')
    workspace.request = replace(req, input_artifacts=(scoped,))
    with pytest.raises(ValueError, match="only.*a"):
        PreparedSessionWorkspace.capture_workspace(workspace, candidate)


def test_project_requirements_reach_authors_and_require_independent_observed_checks():
    root = Path(__file__).resolve().parents[1] / "profiles/templates/multi-expert-en"
    docs = {p.stem: yaml.safe_load(p.read_text()) for p in root.glob("*.yaml")}
    requirements = {"reload_output": "Load the artifact through the project's reader."}
    docs["goal"]["implementation_requirements"] = requirements
    profile = project_profile_v4(**docs)
    assert not profile.issues
    assert validate_product_settings(profile.settings)["goal"]["implementation_requirements"] == requirements
    assert requirements["reload_output"] in profile.projection.goal_text
    original = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    req = replace(original, input_artifacts=(EmbeddedInput.from_bytes(original.input_artifacts[0].ref,
        "application/json", json.dumps({**context(original), "implementation_requirements": requirements}).encode()),))
    report = deepcopy(FakeAgent().invoke(original).typed_candidate)
    with pytest.raises(ValueError, match="reload_output"):
        validate_review(req, report)
    check = {**report["probe"]["checks"][0], "id": "reload_output"}
    report["probe"]["checks"].append(check)
    validate_review(req, report)
    check["required"] = False
    with pytest.raises(ValueError, match="required assertions"):
        validate_review(req, report)
    docs["goal"]["implementation_requirements"] = {"formal_entrypoint": "Conflicting ID"}
    assert project_profile_v4(**docs).issues


def test_project_can_bind_an_existing_requirement_to_one_public_function():
    root = Path(__file__).resolve().parents[1] / "profiles/templates/multi-expert-en"
    docs = {p.stem: yaml.safe_load(p.read_text()) for p in root.glob("*.yaml")}
    rule = {"description": "Compare predictions after reloading", "public_call": "library.reader.load"}
    requirements = {"reload": rule, "other": "Exercise an unrelated condition."}
    docs["goal"]["implementation_requirements"] = requirements
    profile = project_profile_v4(**docs)
    assert not profile.issues
    assert validate_product_settings(profile.settings)["goal"]["implementation_requirements"] == requirements
    assert all(part in profile.projection.goal_text for part in rule.values())
    for invalid in ({"description": "no call"}, {"public_call": "library.reader.load"},
                    {**rule, "optional": True}, {**rule, "description": " "}, {**rule, "description": 1},
                    *({**rule, "public_call": v} for v in [0, None, [], "", "load", "x._private", "a.b()",
                        "reader..load", "import.name", "x.y\n", "x." + "a" * 260])):
        docs["goal"]["implementation_requirements"] = {"reload": invalid}
        assert project_profile_v4(**docs).issues, invalid


def test_profile_excludes_only_declared_non_required_probe_symbols():
    root = Path(__file__).resolve().parents[1] / "profiles/templates/multi-expert-en"
    docs = {p.stem: yaml.safe_load(p.read_text()) for p in root.glob("*.yaml")}
    key = "exclude_probe_symbols"
    rule = {"description": "Recompute independently", "public_call": "project.check.equal",
            key: ["project.mix.blend", "project.mix.weights"]}
    rules = {"mixture": rule, "read": {"description": "Load sample", "public_call": "project.data.load"}}
    docs["goal"]["implementation_requirements"] = rules
    profile = project_profile_v4(**docs)
    assert not profile.issues
    assert validate_product_settings(profile.settings)["goal"]["implementation_requirements"] == rules
    for bad in (None, True, [], {}, "a.f", ["f"], ["a.f", "a.f"], [["a.f"]], ["a._f"], ["a.in"],
                ["x." + "a"*260], [f"a.f{i}" for i in range(5)], ["project.check.equal"], ["project.data.load"]):
        rule[key] = bad
        assert any(key in issue.message for issue in project_profile_v4(**docs).issues), bad


def test_public_probe_examples_are_bounded_guidance_and_do_not_change_the_check():
    from hypoloom.verification_contract import instructions
    from hypoloom.verification_probe import required_public_calls

    root = Path(__file__).resolve().parents[1] / "profiles/templates/multi-expert-en"
    docs = {p.stem: yaml.safe_load(p.read_text()) for p in root.glob("*.yaml")}
    rule = {"description": "Compare reloads", "public_call": "project.reader.load"}
    example = "示" * 1365
    rules = {"reload": {**rule, "probe_example": example}, "other": {**rule, "probe_example": "x"}}
    docs["goal"]["implementation_requirements"] = rules
    profile = project_profile_v4(**docs)
    assert not profile.issues
    assert validate_product_settings(profile.settings)["goal"]["implementation_requirements"] == rules
    assert example not in profile.projection.goal_text and rule["description"] in profile.projection.goal_text
    assert required_public_calls(rules) == {key: rule["public_call"] for key in rules}

    original = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    ctx = {**context(original), "implementation_requirements": rules}
    req = replace(original, input_artifacts=(EmbeddedInput.from_bytes(original.input_artifacts[0].ref,
        "application/json", json.dumps(ctx).encode()),))
    message = instructions(req)
    assert "probe_example" in message and "independent" in message
    assert example not in message and "probe_example" not in instructions(original)
    with pytest.raises(ValueError, match="same-ID required assertions"):
        validate_review(req, FakeAgent().invoke(original).typed_candidate)

    for value in (None, 3, False, ["source"], "", "  ", "x\x00", "xx", "\ud800"):
        rules["other"]["probe_example"] = value
        assert project_profile_v4(**docs).issues
    for invalid in ({"probe_example": "demo"}, {**rule, "probe_example": "demo", "skip": True}):
        docs["goal"]["implementation_requirements"] = {"reload": invalid}
        assert project_profile_v4(**docs).issues


def test_failed_sample_and_repeated_fixture_have_different_owners():
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    checks = [{"id": key, "required": True} for key in ("formal_entrypoint", "prefix")]
    with pytest.raises(FixtureError) as err:
        paired_inputs(lambda: [1, 2], lambda sample: None, control=lambda s: s[0], target=lambda s: s[1])
    rows = [{"id": "prefix", "status": "ERROR", "details": ["FixtureError: " + str(err.value)]}]
    def route(rows, previous, author_smoke=True):
        return probe_actions(rows, checks, previous=previous, author_smoke=author_smoke)
    def repair(actions):
        return can_repair_probe(req, {"phase": "review", "probe_repairs_remaining": 2, "probe_actions": actions})
    first = route(rows, {})
    assert first["fixture_only"] and repair(first)
    repeated = route(rows, first)
    assert repeated["repeated_fixtures"] == ["prefix"] and not repair(repeated)
    feedback = experiment_execution_feedback(None, None, {"implementation_verification":
        {"report": {"verdict": "inconclusive"}, "probe_actions": repeated}})
    assert feedback["failure_category"] == "verifier_fixture_inconclusive"
    mixed = [*rows, {"id": "formal_entrypoint", "status": "FAIL", "details": ["exit=1"]}]
    assert not repair(route(mixed, {}))
    assert repair(route(mixed, {}, author_smoke=False))
    assert not route([{**rows[0], "failures": 1}], {}).get("fixture_only")
