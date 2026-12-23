"""Read scientific progress and technical failures from their exact published sources."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime

from .artifacts import ArtifactKey

VERIFICATION_ALERT_THRESHOLD = 3


def event_timestamp(value):
    try:
        return float(value or 0)
    except (ValueError, TypeError):
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _observation(attempt):
    return attempt.get("observation") or json.loads(attempt.get("observation_json") or "{}")


def result_producers(run_id, attempts):
    producers = {}
    for attempt in attempts:
        if attempt.get("kind") != "PROCESS" or attempt.get("run_id") != run_id:
            continue
        try:
            key = ArtifactKey(run_id=run_id, experiment_id=attempt.get("experiment_id"),
                execution_id=attempt.get("execution_id"), attempt_id=attempt.get("attempt_id"), artifact_kind="result")
        except (ValueError, TypeError):
            continue
        producers[key.artifact_id] = attempt
    return producers


def stage_coverage(measurement, outcome):
    evidence = (measurement or {}).get("evidence")
    if not evidence:
        return None
    verified = (outcome or {}).get("outcome") in {"SUCCESS", "CLEAN_REFUTATION"} and outcome.get("metric_value") is not None
    return {"stage": evidence["stage"], "units": evidence["units"], "replicates": evidence.get("replicates"),
        "validated": verified}


def failure_stage(process, expert):
    if process is None:
        return "unobserved", None
    observation = _observation(process)
    if observation.get("synthetic_before_spawn") and observation.get("failure_class") == "insufficient_wall_time":
        return "insufficient_wall_time", "host"
    if process.get("terminal_reason") == "CANCELLED":
        return "cancelled", None
    if observation.get("synthetic_before_spawn"):
        if observation.get("failure_class") == "implementation_not_verified":
            verdict = (observation.get("implementation_verification") or {}).get("report", {}).get("verdict")
            return "implementation_verification", expert if verdict == "changes_required" else "verifier"
        return "before_process_start", "host"
    if observation.get("returncode") is not None or process.get("process_group_id") is not None:
        from .gpu_diagnostics import confirmed_gpu_fault
        return "formal_execution", "operator" if confirmed_gpu_fault(observation) else expert
    return "unobserved", None


def experiment_diagnostics(facts, producers, owners, *, dynamic=False):
    """Derive interruption counts from canonical results and actual formal starts.

    A long job can complete after newer checks fail. Reset at dispatch, never
    at collection, and never on a probe or a synthetic pre-spawn closure.
    """
    details, timeline, components = {}, [], {}
    last_probe = {}
    if dynamic:
        for attempt in producers.values():
            if str(attempt.get("execution_id", "")).endswith("--implementation-probe"):
                experiment = attempt.get("experiment_id")
                if experiment not in last_probe or attempt["attempt_ordinal"] > last_probe[experiment]["attempt_ordinal"]:
                    last_probe[experiment] = attempt
    for row in facts:
        if row["fact_type"] not in {"ExperimentPreregistered", "CanonicalOutcomeAccepted"}:
            continue
        payload = row["payload"] if "payload" in row else json.loads(row["payload_json"])
        experiment = row.get("experiment_id") or payload.get("experiment_id")
        component = payload.get("component_id")
        if not experiment or not component:
            continue
        components[experiment] = component
        if (row["fact_type"] != "CanonicalOutcomeAccepted"
                or payload.get("outcome") not in {"EXECUTION_FAILURE", "INTEGRITY_REJECTED", "CANCELLED"}):
            continue
        process = producers.get(payload.get("artifact_id"))
        role = owners.get(component) or component
        stage, owner = failure_stage(process, owners.get(component))
        if payload.get("validation_code") == "goal_preflight_failed":
            stage, owner = "goal_preflight", owners.get(component)
        entry = details[experiment] = {"failure_stage": stage, "failure_owner": owner}
        if stage == "insufficient_wall_time":
            observation = _observation(process)
            entry.update(estimated_runtime_seconds=observation.get("estimated_runtime_seconds"),
                         process_seconds=observation.get("process_seconds"))
        if stage == "implementation_verification" and payload.get("outcome") == "EXECUTION_FAILURE":
            review = _observation(process).get("implementation_verification") or {}
            report = review.get("report") or {}
            entry["verification_verdict"] = report.get("verdict")
            entry["expert"] = role
            if dynamic:
                if report.get("verdict") != "changes_required":
                    from .gpu_diagnostics import confirmed_gpu_fault
                    actions = review.get("probe_actions") or {}
                    # This event must not repeat an expert alert. Do not assign
                    # a command failure to an author without independent evidence.
                    entry.update(verification_streak=0, failure_owner=None, verification_reason="insufficient_evidence")
                    if experiment in last_probe and confirmed_gpu_fault(_observation(last_probe[experiment])):
                        entry.update(failure_owner="operator", verification_reason="gpu_device_fault")
                    elif actions.get("fixture_only"):
                        entry.update(failure_owner="verifier", verification_reason="verifier_fixture")
                    elif actions.get("author_entrypoint"):
                        entry["verification_reason"] = "entrypoint_unverified"
                    continue
                entry["verification_reason"] = "implementation_changes_required"
            timeline.append((event_timestamp(row.get("created_at")), 1, experiment, role))
    for process in producers.values():
        experiment = process.get("experiment_id")
        component = components.get(experiment)
        if not component or str(process.get("execution_id", "")).endswith("--implementation-probe"):
            continue
        obs = _observation(process)
        if obs.get("synthetic_before_spawn") or not (process.get("process_group_id") or obs.get("pid")
                                                     or obs.get("returncode") is not None):
            continue
        timeline.append((event_timestamp(process.get("started_at")), 0, experiment, owners.get(component) or component))
    streaks = Counter()
    for _, blocked, experiment, role in sorted(timeline):
        if not blocked:
            streaks[role] = 0
        else:
            streaks[role] += 1
            details[experiment]["verification_streak"] = streaks[role]
    return details, streaks


def research_progress(facts, producers, owners, *, workflow_budget=None):
    specs = {row["experiment_id"]: row["payload"] for row in facts if row["fact_type"] == "ExperimentPreregistered"}
    details, streaks = experiment_diagnostics(facts, producers, owners, dynamic=workflow_budget is not None)
    progress = {}
    outcomes = (row for row in facts if row["fact_type"] == "CanonicalOutcomeAccepted")
    for row in sorted(outcomes, key=lambda r: (r.get("created_at") or "", r.get("fact_id") or "")):
        outcome = row["payload"]
        experiment = row["experiment_id"]
        spec = specs.get(experiment, {})
        component = outcome.get("component_id")
        if not component:
            continue
        view = progress.setdefault(component, {"last_evidence": None, "last_failure": None, "failure_counts": {}})
        role = owners.get(component) or component
        view["verification_streak"] = ((workflow_budget or {}).get("roles", {}).get(role, {})
            .get("verification_streak", streaks[role]))
        counts = view.setdefault("results", {"measured": 0, "verification": 0, "formal_failed": 0, "cancelled": 0, "other": 0})
        record = {"experiment_id": experiment, "outcome_id": outcome.get("outcome_id"), "at": row.get("created_at"),
            "scope": (spec.get("goal_evaluation") or {}).get("scope")}
        if details.get(experiment, {}).get("failure_stage") == "insufficient_wall_time":
            # Different retained evaluators publish CANCELLED or EXECUTION_FAILURE.
            # Attribute either one to the same pre-spawn Host decision.
            counts["time_limited"] = counts.get("time_limited", 0) + 1
            view["last_skip"] = {**record, **details[experiment]}
        elif outcome.get("outcome") in {"SUCCESS", "CLEAN_REFUTATION"}:
            counts["measured" if outcome.get("metric_value") is not None else "other"] += 1
            view["last_evidence"] = {**record, "coverage": stage_coverage(spec.get("measurement"), outcome)}
        elif outcome.get("outcome") == "EXECUTION_FAILURE":
            stage, owner = details[experiment]["failure_stage"], details[experiment]["failure_owner"]
            if stage == "cancelled":
                counts["cancelled"] += 1
                continue
            counts[{"implementation_verification": "verification", "formal_execution": "formal_failed"}.get(stage, "other")] += 1
            counts = view["failure_counts"].setdefault(record["scope"] or "component", {})
            counts[stage] = counts.get(stage, 0) + 1
            view["last_failure"] = {**record, "stage": stage, "owner": owner}
        else:
            counts["cancelled" if outcome.get("outcome") == "CANCELLED" else "other"] += 1
    return progress
