"""Planning suggestions from owned facts preserve stage, budget and verification boundaries."""
import json
import sqlite3
from types import SimpleNamespace as NS

import pytest

from hypoloom import dynamic_workflow as workflow
from hypoloom.verification_contract import sample_timing


@pytest.fixture
def store():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE research_facts(run_id, fact_type, hypothesis_id, experiment_id, payload_json);
        CREATE TABLE execution_attempts(run_id, experiment_id, kind, state, terminal_reason, observation_json);
    """)
    try:
        yield NS(inspect=lambda sql, args: list(db.execute(sql, args)), execute=db.execute)
    finally:
        db.close()


def test_slow_sample_feedback_uses_last_owned_closed_probe_only(store):
    def add(seconds, run="run", probe=True, reason="TIMED_OUT", status="PASS"):
        obs = {"implementation_probe": probe, "process_request": {"timeout_seconds": 216},
               "check_results": {"checks": [
                   {"id": "formal_entrypoint", "seconds": seconds, "status": status},
                   {"id": "train", "status": "ERROR"}, {"id": "reload", "status": "NOT_RUN"}]}}
        store.execute("INSERT INTO execution_attempts VALUES(?, 'e', 'PROCESS', 'CLOSED', ?, ?)",
                      (run, reason, json.dumps(obs)))
    add(211.426)
    add(10, run="elsewhere")
    add(10, probe=False)
    timing = sample_timing(store, "run", "e")["sample_timing"]
    assert timing["sample_seconds"] == 211.43 and timing["not_run"] == 1
    assert timing["suggested_sample_seconds"] == 72 and timing["probe_timeout_seconds"] == 216
    for row in (dict(seconds=10), dict(seconds=210, status="FAIL"), dict(seconds=215, reason="SUCCEEDED")):
        add(**row)
        assert not sample_timing(store, "run", "e")


def test_peer_planning_uses_only_measured_local_screenings_and_limits_context(store):
    def submit(name, role="peer", stage="SCREENING", outcome="SUCCESS", scope="LOCAL", run="run"):
        for kind, payload in [
            ("HypothesisProposed", dict(claim="x" * 250, proposer_role=role)),
            ("ExperimentPreregistered", {"goal_evaluation": {"scope": scope}, "measurement": {
                "metric": {"name": "validation"}, "comparison": "ABSOLUTE",
                "evidence": {"stage": stage, "units": ["dev"], "replicates": list("abcdefgh")}}}),
            ("CanonicalOutcomeAccepted", dict(outcome=outcome, metric_value=42)),
        ]:
            store.execute("INSERT INTO research_facts VALUES(?,?,?,?,?)", (run, kind, name, name, json.dumps(payload)))
    for i in range(3):
        submit(str(i))
    submit("refuted", outcome="CLEAN_REFUTATION")
    submit("blocked", outcome="EXECUTION_FAILURE")
    submit("own", role="self")
    submit("confirmed", stage="CONFIRMATION")
    submit("heldout", scope="GOAL")
    submit("unrelated", run="other")
    plans = workflow.peer_screenings(store, "run", "self")
    assert [x["experiment_id"] for x in plans] == ["refuted", "2", "1"]
    assert plans[0]["replicates"] == list("abcdef") and plans[0]["replicates_omitted"] == 2
    assert len(plans[0]["claim_excerpt"]) == 200
    assert not ({"outcome", "metric_value", "method", "execution_contract"} & plans[0].keys())


def test_inconclusive_does_not_hide_confirmed_blocks_or_reset_on_family_change(monkeypatch):
    key = NS(run_id="run", expert_slot="role", component_id="component", cycle=2,
             node_kind=NS(value="HYPOTHESIS_UPDATE"))
    batch = NS(cycle=2, selection=True, members=["h"])
    experiment = {"payload": {"measurement": {"evidence": {"stage": "SCREENING"}}}}
    host = NS(_can_expand_batch=lambda *_: True, _batch_history=lambda *_: NS(latest=batch),
              store=NS(find_fact=lambda *_: experiment), interaction=NS(directed_round=lambda *_: False))
    repair = {"latest_reviews": [{"hypothesis_id": "h", "method_family_id": "family",
                                  "verdict": "inconclusive", "experiment_id": "e"}]}
    monkeypatch.setattr(workflow, "repair_context", lambda *_: repair)
    monkeypatch.setattr(workflow, "new_cycle_too_late", lambda *_: False)
    budget = {"expert": {"verification_streak": 4}, "max_consecutive_blocks": 6,
              "remaining": {"run_experiments": 12, "expert_experiments": 3}}
    result = {"budget": budget}
    workflow._repair_plan(host, key, result, repair)
    assert result["blocks_until_stop"] == 2
    workflow._review_alternative(host, key, result)
    assert result["alternative_review"]["reason"] == "repeated_prelaunch_blocks"
    assert result["next_action"] == "review_alternative"
    child = {"parent_hypothesis_id": "h", "method_family_id": "family"}
    host._batch_history = lambda *_: NS(hypothesis=lambda *_: {"payload": child})
    key.node_kind.value, key.chain = "EXPERIMENT_DESIGN_IMPLEMENT", "child"
    result = {"budget": budget}
    workflow._repair_plan(host, key, result, repair)
    assert result["repair_source"] == {"hypothesis_id": "h", "experiment_id": "e"}
    child["method_family_id"] = "fresh"
    result = {"budget": budget}
    workflow._repair_plan(host, key, result, repair)
    assert result == {"budget": budget} and budget["expert"]["verification_streak"] == 4


@pytest.mark.parametrize("boundary", ["budget", "directed", "late", "fork", "success", "confirmation", "closed"])
def test_alternative_review_preserves_existing_boundaries(monkeypatch, boundary):
    key = NS(run_id="run", expert_slot="role", component_id="component", cycle=2)
    batch = NS(cycle=2, selection=True, members=["a", "b"] if boundary == "fork" else ["a"])
    host = NS(_can_expand_batch=lambda *_: boundary != "closed", _batch_history=lambda *_: NS(latest=batch),
              interaction=NS(directed_round=lambda *args: boundary == "directed" and args[-1] == 3))
    monkeypatch.setattr(workflow, "new_cycle_too_late", lambda *_: boundary == "late")
    result = {"budget": {"remaining": {"run_experiments": 2 if boundary == "budget" else 3}},
              "recent_measurements": [{"cycle": 2, "stage": "CONFIRMATION" if boundary == "confirmation" else "SCREENING",
                                       "outcome": "CLEAN_REFUTATION", "family": "prior"}]}
    if boundary == "success":
        result["recent_measurements"].append(dict(result["recent_measurements"][0], outcome="SUCCESS"))
    workflow._review_alternative(host, key, result)
    assert "alternative_review" not in result
