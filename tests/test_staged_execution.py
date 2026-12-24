"""Keep formal identity separate from draft metadata and verification attempts."""
import json
from copy import deepcopy
from types import SimpleNamespace as NS

import pytest

from hypoloom.agent_aci import AgentACIError, EmbeddedInput, WorkspaceArtifact
from hypoloom.dynamic_workflow import _scientific_inputs, check_submission
from hypoloom.entrypoint_validation import check_design_imports
from hypoloom.report_measurements import stage_register
from hypoloom.stage_progress import _stage_repair, validate_successor
from hypoloom.verification_contract import validate_probe_calls


def submission(example, description="first"):
    script = "scripts/screen.py"
    control = "work/cases/negative/score.json"
    argv = ["python", "/input/" + script]
    candidate = {"execution_argv": argv, "evaluation_scope": "LOCAL", "method": description,
                 "acceptance_criteria": [description], "measurement": {"raw_artifacts": ["score.json"],
                 "evidence": {"stage": "SCREENING", "replicates": ["seed1"], "units": ["dev"]}}}
    design = json.dumps({"typed_candidate": candidate, "declared_effects": []})
    files = {script: "run(seed=1)", control: example, "settings.json": '{"alpha":0.5}'}
    files["implementation.patch"] = "".join(
        f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n@@ -0,0 +1 @@\n+{value}\n"
        for name, value in [(control, example), ("work/design-candidate.json", design), ("src/model.py", "train()")])
    return {"candidate": candidate, "description": description, "workspace_files": [
                WorkspaceArtifact.from_bytes(k, v.encode()).to_dict() for k, v in files.items()]}


def test_direct_scientific_iteration_cannot_respend_a_parent_on_changed_examples(monkeypatch):
    parent = submission("0")
    draft = submission("1", "rephrased")
    draft["resource_estimate"] = {"basis": "updated"}
    assert _scientific_inputs(parent) == _scientific_inputs(draft)
    document = {"methodology": {"controls": {"product": {"methodology": {"dynamic_workflow": {"max_submissions": 3}}}}}}
    host = NS(_research_contract=lambda _: NS(document=document),
              verification=NS(source=lambda *_: (None, None, None, {"arguments": parent}, None)))
    monkeypatch.setattr("hypoloom.dynamic_workflow.check_runtime_window", lambda *_: None)
    candidate = NS(evaluation_scope="LOCAL", measurement=None, execution_argv=draft["candidate"]["execution_argv"])
    with pytest.raises(AgentACIError, match="repeats its measured parent"):
        check_submission(host, NS(run_id="run"), candidate, draft, None, iteration_parent="parent")
    # A fresh child, explicit replacement or independent replication keeps ordinary admission.
    check_submission(host, NS(run_id="run"), candidate, draft, None)
    for index in (0, 2, 3):
        changed = deepcopy(draft)
        item = changed["workspace_files"][index]
        changed["workspace_files"][index] = WorkspaceArtifact.from_bytes(item["path"], b"changed").to_dict()
        assert _scientific_inputs(parent) != _scientific_inputs(changed)
    for field, value in (("replicates", ["seed2"]), ("units", ["new"])):
        changed = deepcopy(draft)
        changed["candidate"]["measurement"]["evidence"][field] = value
        assert _scientific_inputs(parent) != _scientific_inputs(changed)
    draft["reuse_experiments"] = ["another-input"]
    assert _scientific_inputs(parent) != _scientific_inputs(draft)


def test_goal_repair_is_not_a_new_test_after_launch_or_an_unrelated_fork():
    tip = dict(outcome="SUCCESS", node_id="parent", method_family_id="method", experiment_id="local")
    retained = NS(cycle=3, members={"one": "child"}, selection={"selected_tip": None, "candidate": {"keep": ["one"]}})
    source = {"parent_hypothesis_id": "parent", "method_family_id": "method"}
    history = NS(run_id="run", hypotheses={"child": {"payload": source}},
                 batches=[None, NS(selection={"selected_tip": tip}), retained])
    specs = {"local": {"goal_evaluation": {"scope": "LOCAL"}, "hypothesis_id": "parent",
                       "measurement": {"evidence": {"stage": "CONFIRMATION"}}},
             "blocked": {"goal_evaluation": {"scope": "GOAL"}}}
    rows = [dict(stage="blocked", hypothesis_id="child", experiment_id="blocked")]
    host = NS(store=NS(inspect=lambda *_: rows, find_fact=lambda *args: {"payload": specs[args[-1]]},
                       list_facts=lambda *_: [{"experiment_id": "local",
                           "payload": {"outcome": "SUCCESS", "outcome_id": "accepted"}}]))
    progress = _stage_repair(host, history, retained)
    assert progress["confirmed_outcome_id"] == "accepted"
    proposal = NS(parent_hypothesis_id="child", measurement=None, method_family_id="method")
    validate_successor(progress, [proposal])
    proposal.method_family_id = "changed"
    with pytest.raises(AgentACIError, match="GOAL repair"):
        validate_successor(progress, [proposal])
    retained.selection["candidate"]["keep"] = []
    assert not _stage_repair(host, history, retained)
    retained.selection = None
    assert _stage_repair(host, history, retained)  # forecast only until adjudication
    rows.append(dict(rows[0], stage="formal"))
    assert not _stage_repair(host, history, retained)
    rows.pop()
    specs["local"]["measurement"]["evidence"]["stage"] = "SCREENING"
    assert not _stage_repair(host, history, retained)


def test_confirmation_repair_requires_the_retained_parent_family_and_frozen_measurement():
    evidence = {"stage": "CONFIRMATION", "units": ["dev"], "replicates": ["s1", "s2"]}
    measurement = {"evidence": evidence, "raw_artifacts": ["scores.json"]}
    tip = dict(outcome="SUCCESS", node_id="root", method_family_id="method", experiment_id="screen")
    retained = NS(cycle=2, members={"one": "child"}, selection={"candidate": {"keep": ["one"]}})
    child = {"parent_hypothesis_id": "root", "method_family_id": "method", "measurement": measurement}
    history = NS(run_id="run", hypotheses={"child": {"payload": child}},
                 batches=[NS(selection={"selected_tip": tip}), retained])
    specs = {"screen": {"goal_evaluation": {"scope": "LOCAL"}, "hypothesis_id": "root",
                        "measurement": {"evidence": {"stage": "SCREENING"}}},
             "blocked": {"goal_evaluation": {"scope": "LOCAL"}, "measurement": deepcopy(measurement)}}
    rows = [dict(stage="blocked", hypothesis_id="child", experiment_id="blocked")]
    host = NS(store=NS(inspect=lambda *_: rows, find_fact=lambda *args: {"payload": specs[args[-1]]},
                       list_facts=lambda *_: [{"experiment_id": "screen",
                           "payload": {"outcome": "SUCCESS", "outcome_id": "accepted"}}]))
    progress = _stage_repair(host, history, retained)
    assert progress["screening_outcome_id"] == "accepted"
    proposal = NS(parent_hypothesis_id="child", method_family_id="method",
                  measurement=NS(to_dict=lambda: deepcopy(measurement)))
    validate_successor(progress, [proposal])
    for change in ({"parent_hypothesis_id": "root"}, {"method_family_id": "other"}, {"measurement": None},
                   {"measurement": NS(to_dict=lambda: dict(measurement, evidence=dict(evidence, units=["other"])))}):
        with pytest.raises(AgentACIError, match="Confirmation repair"):
            validate_successor(progress, [NS(**(vars(proposal) | change))])
    rows[0]["stage"] = "formal"
    assert not _stage_repair(host, history, retained)
    rows[0]["stage"] = "blocked"
    specs["blocked"]["measurement"]["evidence"]["replicates"] = ["s1"]
    assert not _stage_repair(host, history, retained)


def test_probe_reads_require_a_binding_before_the_next_assertion():
    source = """from hypoloom_probe import check
def load():
    split = 1
    return split
with check('audit') as c:
    c.true(any(x for x in sorted(split.val)))
with check('reload') as c:
    split = load()
    c.true(split)
"""
    def issues(code):
        errors = []
        validate_probe_calls(code, "verification/probe.py", smoke=False, dynamic=True,
                             draft_calls=[], draft_errors=errors)
        return errors
    assert "line 6" in issues(source)[0] and "split" in issues(source)[0]
    assert not issues(source.replace("    c.true(any", "    split = load()\n    c.true(any"))
    assert not issues(source.replace("with check('audit')", "split = load()\nwith check('audit')"))
    validate_probe_calls(source, "probe.py", smoke=False, dynamic=True)  # old review remains readable


def test_design_checks_imports_without_executing_sources(tmp_path):
    site = tmp_path / "lib/python3.12/site-packages"
    site.mkdir(parents=True)
    (site / "present.py").write_text("raise RuntimeError('must never import me')")
    ref = "r--c--expert-config"
    config = {"dynamic_workflow": {"require_staged_goal": True}, "execution": {"runtime_prefix": str(tmp_path)}}
    req = NS(run_id="r", component_id="c", immutable_context_refs=[ref],
             input_artifacts=[EmbeddedInput.from_bytes(ref, "application/json", json.dumps(config).encode())])
    def check(source):
        check_design_imports(req, {"execution_argv": ["python", "/input/script.py"]},
                             {"script.py": source.encode()}, tmp_path)
    with pytest.raises(ValueError, match="script.py:2.*missing_pkg"):
        check("import present\nfrom missing_pkg import score")
    check("import present, os\ntry:\n import missing_pkg\nexcept ImportError:\n pass")
    (tmp_path / "src/missing_pkg").mkdir(parents=True)
    check("from missing_pkg import score")


def test_stage_register_keeps_probe_out_of_formal_launch_and_deduplicates_retries():
    spec = dict(fact_type="ExperimentPreregistered", experiment_id="e", execution_id="x",
                goal_evaluation={"scope": "GOAL"})
    process = dict(kind="PROCESS", attempt_id="blocked", experiment_id="e", execution_id="x",
                   process_group_id=None, observation=dict(synthetic_before_spawn=True,
                   failure_class="implementation_not_verified",
                   implementation_verification={"report": {"verdict": "inconclusive"}}))
    attempts = [process, dict(process, attempt_id="probe", execution_id="probe", process_group_id=222)]
    table = stage_register([spec], attempts, 65536)
    assert "| GOAL | 1 | 0 | 1 | 0 |" in table and "inconclusive" in table
    spec.update(goal_evaluation={"scope": "LOCAL"}, measurement={"evidence": {"stage": "SCREENING"}})
    assert "| LOCAL / SCREENING | 1 | 0 | 0 | 1 |" in stage_register([spec], [], 65536)
    attempts = [dict(process, process_group_id=i, observation={}) for i in (1, 2)]
    table = stage_register([spec], attempts, 65536)
    assert "| LOCAL / SCREENING | 1 | 1 | 0 | 0 |" in table
    assert "CONFIRMATION" not in table
