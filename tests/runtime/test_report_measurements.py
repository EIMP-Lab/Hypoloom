"""A correct citation must not carry an unrelated comparison into a dynamic report."""
import json
from dataclasses import replace

import pytest

from hypoloom.agent_aci import EmbeddedInput, validate_postflight
from hypoloom.fake_agent import FakeAgent
from hypoloom.final_report import validate_final_report
from hypoloom.report_measurements import check_narrative, local_measurements
from test_final_report_oracle import audit, records


@pytest.fixture
def measurements(tmp_path):
    request, attempts, observed, facts, payloads, transitions = records()
    facts.pop()
    payloads.pop("outcome-fact")
    for index, (score, control) in enumerate((("0.524", "0.499"), ("0.375", "0.541"))):
        shared = dict(run_id=request.run_id, component_id=f"component-{index}", method_family_id=f"method-{index}",
                      experiment_id=f"experiment-{index}", execution_id=f"execution-{index}")
        spec = dict(shared, fact_id=f"spec-{index}", fact_type="ExperimentPreregistered",
            goal_evaluation={"scope": "LOCAL"}, measurement={
                "metric": {"name": "accuracy", "direction": "MAXIMIZE", "target": "0"},
                "parse_rule": "mean paired difference", "parser_argv": ["python", "parse.py"],
                "parser_files": ["parse.py"], "raw_artifacts": ["scores.csv"],
                "comparison": "DELTA_FROM_BASELINE", "evidence": {
                    "stage": "SCREENING", "reduction": "MEAN", "units": ["dev|split"], "replicates": ["seed0"]}})
        path = (request.run_id, shared["experiment_id"], shared["execution_id"], "attempt", "result")
        root = tmp_path.joinpath("artifacts", *path)
        root.mkdir(parents=True)
        (root / "result.json").write_text(json.dumps({"metric": "accuracy", "observations": {
            "dev|split": {"seed0": {"value": score, "baseline": control}}}}))
        outcome = dict(shared, fact_id=f"fact-{index}", fact_type="CanonicalOutcomeAccepted",
            outcome_id=f"outcome-{index}", artifact_id=":".join(path),
            outcome="CLEAN_REFUTATION" if index else "SUCCESS", metric_value="-0.166" if index else "0.025")
        for row in (spec, outcome):
            payloads[row["fact_id"]] = row
            facts.append({key: row[key] for key in ("run_id", "fact_id", "fact_type")} | {"payload_json": json.dumps(row)})

    def render(limit=request.budget.max_output_bytes):
        return local_measurements(list(payloads.values()),
            lambda row: tmp_path.joinpath("artifacts", *row["artifact_id"].split(":")), limit)

    def with_table(table):
        content = json.dumps({"facts": facts, "stop_reason": "All work closed.", "local_measurements": table})
        item = EmbeddedInput.from_bytes(request.input_artifacts[0].ref, "application/json", content.encode())
        req = replace(request, input_artifacts=(item,))
        observed[req.attempt_id] = {"request": req.to_dict(), "response": FakeAgent().invoke(req).to_dict()}
        return req, attempts, observed, facts, payloads, transitions
    return render, with_table


def test_report_and_oracle_rebuild_the_exact_published_pairs(tmp_path, measurements):
    render, build = measurements
    table = render()
    assert table.index("method-0") < table.index("| 0.524 | 0.499 |") < table.index("method-1")
    assert "dev&#124;split | seed0 | 0.375 | 0.541 |" in table
    assert "MEAN = -0.166" in table
    assert audit(tmp_path, build(table)) == []
    # Even if both the input and output contain the same bogus pair, the publication disagrees.
    errors = audit(tmp_path, build(table.replace("0.375 | 0.541", "0.524 | 0.499")))
    assert errors[0][0] == "final_report_source_or_publication_invalid"
    assert "omitted" in render(800) and "| seed0 |" not in render(800)


@pytest.mark.parametrize("values,baseline_flat", [
    ([("0.25", "0.253"), ("0.2500", "0.2530")], True),
    ([("0.25", "0.252"), ("0.25", "0.254")], False),
    ([("0.249", "0.253"), ("0.251", "0.253")], None),
])
def test_replicate_review_uses_each_units_values_without_reclassifying(tmp_path, measurements, values, baseline_flat):
    from hypoloom.report_measurements import staged_readings
    _, build = measurements
    payloads = build("")[4]
    spec, outcome = payloads["spec-1"], payloads["fact-1"]
    outcome.update(metric_value="-0.003")
    spec["measurement"]["evidence"].update(replicates=["seed0", "seed1"])
    (tmp_path / "result.json").write_text(json.dumps({"metric": "accuracy", "observations": {
        "dev|split": {f"seed{i}": {"value": a, "baseline": b} for i, (a, b) in enumerate(values)}}}))
    _, _, score, review = staged_readings(spec, outcome, tmp_path)
    assert score == "-0.003" and outcome["outcome"] == "CLEAN_REFUTATION"
    if baseline_flat is None:
        assert review is None
    else:
        assert review["outcome_id"] == outcome["outcome_id"]
        assert review["constant_candidate_units"] == [{"unit": "dev|split", "baseline_also_constant": baseline_flat}]


def test_host_appendix_cannot_supply_missing_prose_citations_or_hide_edits(measurements):
    render, build = measurements
    table = render()
    request = build(table)[0]
    report = validate_postflight(request, FakeAgent().invoke(request)).workspace_files["FINAL_REPORT.md"].decode()
    assert report.endswith(table)
    narrative = report.removesuffix(table)
    for altered, reason in ((narrative, "appendix"), (report.replace("0.375", "0.524"), "appendix"),
                            (narrative.replace("outcome-1", "") + table, "missing_reference_ids")):
        with pytest.raises(ValueError, match=reason):
            validate_final_report({"FINAL_REPORT.md": altered.encode()}, request)
    with pytest.raises(ValueError, match="scores"):
        check_narrative(report, table, "LOCAL score 0.514624")
    with pytest.raises(ValueError, match="scores"):
        check_narrative("候选与对照的验证 weighted-F1 为 0.514624/0.527581" + report, table)
    with pytest.raises(ValueError, match="scores"):
        check_narrative("初筛得分为0.514624." + report, table)
    assert check_narrative("GOAL score 0.777" + report, table).endswith(narrative)
    assert check_narrative("duration 0.174 seconds" + report, table).endswith(narrative)
    assert check_narrative("LOCAL score 0.514624", None) == "LOCAL score 0.514624"


def test_report_session_stop_capture_and_archive_agree_without_rewriting_the_draft(tmp_path, measurements):
    import base64
    from test_agent_sessions import _manager, _transcript
    from test_grounding_manager import _with_plugin

    render, build = measurements
    table = render()
    manager = _manager(tmp_path)
    _, _, request = _with_plugin(manager, build(table)[0])
    workspace = manager.prepare(request, None)
    _transcript(workspace, "local experiment report")
    narrative = "verdict-fact GOAL_MET outcome-0 outcome-1\n"
    path = workspace.final_report_root / "FINAL_REPORT.md"
    path.write_text(narrative)
    first, = workspace.capture_workspace()
    assert workspace.capture_workspace() == [first]
    assert path.read_text() == narrative
    archived = manager.publisher.root / workspace.finish_node()["transcript"]["path"]
    assert (archived / path.name).read_bytes() == base64.b64decode(first["content_base64"]) == (narrative + table).encode()
