"""Optional evidence-directed scheduling. All allowances derive from existing records."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import datetime
import json
import math
import shlex
import time
from statistics import median

from .agent_budget import profile_role_cap

# With the template's two repairs, leave room for two distinct execution nodes.
DEFAULT_BLOCK_LIMIT = 6
CLOSEOUT_DIAGNOSTIC = "Remaining wall time reserved for research closeout"


def settings(document):
    product = document.get("methodology", {}).get("controls", {}).get("product", {})
    return product.get("methodology", {}).get("dynamic_workflow")


def verification_arithmetic(candidate):
    measurement = candidate.get("measurement") or {}
    if candidate.get("evaluation_scope") != "GOAL" and (evidence := measurement.get("evidence")):
        return {"comparison": measurement["comparison"], "reduction": evidence["reduction"],
                "unit_count": len(evidence["units"]), "replicates_per_unit": len(evidence.get("replicates", ())),
                **({"direction": measurement["metric"]["direction"]} if evidence["reduction"] == "WORST" else {})}
    return None


def local_example_options(document):
    """Use the Profile's same case and optional unit at capture, submission and audit."""
    if not (case := (settings(document) or {}).get("required_negative_case")):
        return {}
    unit = document["methodology"]["controls"]["product"].get("goal", {}).get("local_negative_unit")
    return {"required_negative_case": case, **({"local_negative_unit": unit} if unit else {})}


def closeout_windows(document):
    """Seconds held back for finishing admitted work, then for the final report."""
    hours = document.get("budget", {}).get("wallclock_hours")
    if hours is None or settings(document) is None:
        return 0.0, 0.0
    # Keep short runs proportional. Long campaigns need at most 15 minutes.
    seconds = hours * 3600
    return min(600.0, seconds * 0.10), min(300.0, seconds * 0.05)


def available_wall(document, remaining, command=None):
    """Apply the same pause-adjusted clock at admission and after recovery."""
    if remaining is None or command == "FINAL_REPORT":
        return remaining
    drain, report = closeout_windows(document)
    if command in {"GROUNDING", "LITERATURE_REVIEW", "PAPER_READ", "HYPOTHESIS_PROPOSAL",
                   "EXPERIMENT_DESIGN_IMPLEMENT", "EXPERIMENT_EXECUTION", "GRAPH_EVOLVE",
                   "DEBATE", "LEADER"}:
        return remaining - report - drain
    return remaining - report


def prelaunch_delay(inspect, run_id, pause):
    """Measure the submit-to-dispatch interval once per capture, never the full training time."""
    rows = inspect("""
        SELECT c.created_at, a.started_at
        FROM workflow_transitions c JOIN execution_attempts a
          ON a.run_id=c.run_id AND a.experiment_id=c.workflow_id
        WHERE c.run_id=? AND c.workflow_kind='EXPERIMENT' AND c.revision=1
          AND a.kind='PROCESS' AND a.attempt_ordinal=1
          AND a.execution_id != c.workflow_id || '--implementation-probe'
          AND (a.process_group_id IS NOT NULL OR
              (a.state='CLOSED' AND json_extract(a.observation_json,'$.synthetic_before_spawn')=1
               AND json_extract(a.observation_json,'$.failure_class') IN
                   ('implementation_not_verified','insufficient_wall_time')))
        ORDER BY a.started_at DESC, a.rowid DESC LIMIT 5""", (run_id,))
    delays = []
    for row in rows:
        start = datetime.fromisoformat(row["created_at"]).timestamp()
        end = row["started_at"]
        delays.append(max(0, end - start - pause.seconds(end, start)))
    return math.ceil(median(delays)) if delays else 0


def prior_cycle_seconds(rows, component, role, cycle, pause):
    """Measure the previous planning path only before its successor has started."""
    started, submitted, execution_requested = [], [], []
    for row, payload in rows:
        if row["command_type"] == "REQUEST_RESEARCH_NODE":
            key = (payload.get("task_context") or {}).get("key") or {}
            if (key.get("component_id"), key.get("expert_slot")) != (component, role):
                continue
            if key.get("cycle") == cycle and key.get("node_kind") == "EXPERIMENT_EXECUTION":
                execution_requested.append(row["created_at"])
            if key.get("node_kind") not in ("LITERATURE_REVIEW", "HYPOTHESIS_PROPOSAL"):
                continue
            if key.get("cycle") == cycle + 1:
                return None
            if key.get("cycle") == cycle:
                started.append(row["created_at"])
        elif (row["command_type"] == "CREATE_EXPERIMENT" and
              (payload.get("component_id"), payload.get("role"), payload.get("expert_cycle")) == (component, role, cycle)):
            submitted.append(row["created_at"])
    # A time refusal can close a whole batch before CREATE_EXPERIMENT. In that
    # case the first execution request still measures planning and implementation.
    endpoints = submitted or execution_requested
    if not started or not endpoints:
        return None
    begin = datetime.fromisoformat(min(started)).timestamp()
    end = datetime.fromisoformat(min(endpoints)).timestamp()
    return max(0, end - begin - pause.seconds(end, begin))


def new_cycle_too_late(host, run_id, component, role, cycle):
    from .research_pause import read_pause
    document = host._research_contract(run_id).document
    if not closeout_windows(document)[1] or host.interaction.directed_round(run_id, role, component, cycle + 1):
        return False
    def read():
        rows = host.store.inspect("""
            SELECT c.command_type,t.created_at,t.payload_json
            FROM workflow_transitions t JOIN workflow_commands c ON c.command_id=t.command_id
            WHERE t.run_id=? AND c.command_type IN ('REQUEST_RESEARCH_NODE','CREATE_EXPERIMENT')""", (run_id,))
        return prior_cycle_seconds(((row, json.loads(row["payload_json"])) for row in rows),
                                   component, role, cycle, read_pause(host.store, run_id))
    prior = host.store.cached_read(("cycle-time", run_id, component, role, cycle), read)
    remaining = available_wall(document, host._remaining_wall(run_id), "HYPOTHESIS_PROPOSAL")
    return prior is not None and remaining is not None and remaining < prior


def time_budget(host, run_id):
    """Fresh planning and training deadlines on the same adjusted run clock."""
    document = host._research_contract(run_id).document
    if not closeout_windows(document)[1]:
        return None
    remaining = host._remaining_wall(run_id)
    if remaining is None:
        return None
    from .research_pause import read_pause
    delay = host.store.cached_read(("prelaunch-delay", run_id),
        lambda: prelaunch_delay(host.store.inspect, run_id, read_pause(host.store, run_id)))
    process = max(0, int(available_wall(document, remaining)))
    return {"submit_seconds": max(0, int(available_wall(document, remaining, "EXPERIMENT_EXECUTION"))),
            "process_seconds": process, "prelaunch_seconds": delay, "training_seconds": max(0, process - delay)}


def plan_observations(flow, evidence):
    """Show the ceiling per complete observation before spending time on implementation."""
    if not flow or "time_budget" not in flow or not evidence:
        return
    count = len(evidence.units) * max(1, len(evidence.replicates))
    flow["observation_budget"] = {
        "observations": count,
        "max_average_seconds": flow["time_budget"]["training_seconds"] // count,
        "scope": "Include every paired arm and evaluation in each unit and replicate. This ceiling shrinks "
                 "during implementation. Check a representative workload first. Preserve all required observations."}


def check_runtime_window(host, request, arguments, predecessor):
    from .agent_aci import AgentACIError
    if (estimate := arguments.get("estimated_runtime_seconds")) is None:
        if request.attempt_id in host.submission_time_limits:
            raise AgentACIError("invalid_budget", "Keep the duration estimate or close with existing evidence.")
        return
    from .stage_progress import request_flow, timing_feedback
    feedback = timing_feedback(arguments, request_flow(request), host.submission_time_limits.get(request.attempt_id))
    budget = time_budget(host, request.run_id)
    if budget and estimate > budget["training_seconds"]:
        if predecessor is None and host._batch_enabled(request.run_id):
            # Only the writer can authorize a no-submission summary. A retry after a crash
            # has a different attempt ID and must check the remaining window again.
            host.submission_time_limits[request.attempt_id] = {
                **budget, "estimated_runtime_seconds": estimate, "observed_at": time.time()}
        raise AgentACIError("experiment_not_eligible",
            f"Estimated run needs {estimate}s but only {budget['training_seconds']}s remain for training after "
            f"{budget['prelaunch_seconds']}s for verification and queueing. No submission was charged. "
            "Do not drop the estimate or any required observation. "
            "Reuse compatible work or return a final summary without waiting_for_experiment_id. "
            "Report the time limit and missing evidence. A smaller predicate needs a new hypothesis."
            + (f" {feedback}" if feedback else ""))
    if feedback:
        raise AgentACIError("invalid_budget", feedback)


def time_rejection(host, run_id, spec):
    """A sample and queue wait can consume the window after a successful submit."""
    source = spec["payload"]["execution_contract"].get("source_submit_command_id")
    if not source or not (budget := time_budget(host, run_id)):
        return None
    rows = host.store.inspect("""
        SELECT json_extract(request_json, '$.source_snapshot.arguments.estimated_runtime_seconds') AS eta
        FROM workflow_commands WHERE run_id=? AND command_id=?""", (run_id, source))
    estimate = rows[0]["eta"]
    if budget["process_seconds"] and (estimate is None or estimate <= budget["process_seconds"]):
        return None
    return {"failure_class": "insufficient_wall_time", "estimated_runtime_seconds": estimate,
            "process_seconds": budget["process_seconds"]}


# Do not free a reservation based on an Agent's diagnosis or a failed probe.
# Only a closed pre-registration rejection or an actual Host rejection releases it.
# A failed formal run consumes its place, including if it failed to produce a metric.
_SUBMISSIONS = """
SELECT c.workflow_id AS experiment_id, json_extract(c.payload_json, '$.role') AS role,
       json_extract(c.payload_json, '$.hypothesis_id') AS hypothesis_id,
       json_extract(c.payload_json, '$.execution_node_command_id') AS node,
       CASE WHEN t.previous_state='DRAFTED'
                 AND json_extract(t.payload_json,'$.discarded_before_preregistration')=1
            THEN 'withdrawn'
            WHEN a.kind='PROCESS' AND a.state='CLOSED'
                 AND a.attempt_ordinal=1 AND a.process_group_id IS NULL AND a.terminal_reason='CANCELLED'
                 AND json_extract(a.observation_json,'$.synthetic_before_spawn')=1
                 AND json_extract(a.observation_json,'$.failure_class')='insufficient_wall_time'
            THEN 'time_limited'
            WHEN a.kind='PROCESS' AND a.state='CLOSED'
                 AND json_extract(a.observation_json,'$.synthetic_before_spawn')=1
                 AND json_extract(a.observation_json,'$.failure_class')='implementation_not_verified'
            THEN CASE WHEN json_extract(a.observation_json,
                        '$.implementation_verification.report.verdict')='changes_required'
                      THEN 'blocked' ELSE 'unverified' END
            WHEN t.rowid IS NULL THEN 'reserved'
            ELSE 'formal' END AS stage
FROM workflow_transitions c
LEFT JOIN workflow_transitions t ON t.workflow_id=c.workflow_id AND t.run_id=c.run_id
    AND t.workflow_kind='EXPERIMENT' AND t.state='TERMINAL'
LEFT JOIN execution_attempts a ON a.attempt_id=json_extract(t.payload_json, '$.attempt_id')
    AND a.run_id=c.run_id AND a.experiment_id=c.workflow_id
WHERE c.run_id=? AND c.workflow_kind='EXPERIMENT' AND c.revision=1
ORDER BY t.rowid, c.rowid
"""


def submitted_stages(inspect, run_id):
    return {row["hypothesis_id"]: row["stage"] for row in inspect(_SUBMISSIONS, (run_id,))}


def budget_view(document, inspect, run_id):
    config = settings(document)
    if config is None:
        return None
    entries = list(inspect(_SUBMISSIONS, (run_id,)))
    totals = Counter()
    used = Counter()
    streak = Counter()
    nodes = set()
    for entry in entries:
        role, stage = entry["role"], entry["stage"]
        totals[stage] += 1
        nodes.add(entry["node"] or entry["experiment_id"])
        if stage in {"formal", "reserved"}:
            used[role] += 1
        if stage == "blocked":
            streak[role] += 1
        elif stage == "formal":
            streak[role] = 0
    cap = document["budget"]["max_experiments"]
    limit = config["max_submissions"]
    threshold = config.get("max_consecutive_blocks", DEFAULT_BLOCK_LIMIT)
    roles = {}
    for role in (r["id"] for r in document["roles"]):
        local = profile_role_cap(document, role, "max_experiments")
        roles[role] = {"used": used[role], "limit": local, "verification_streak": streak[role],
                       "stopped": streak[role] >= threshold}
    drain, report = closeout_windows(document)
    return {"submissions": len(entries), "max_submissions": limit,
            **({"closeout_seconds": drain + report, "report_seconds": report} if report else {}),
            "revisions": len(entries) - len(nodes), "max_consecutive_blocks": threshold,
            "formal": totals["formal"], "reserved": totals["reserved"],
            "blocked": totals["blocked"] + totals["unverified"],
            "changes_required": totals["blocked"], "unverified": totals["unverified"],
            "withdrawn": totals["withdrawn"],
            "time_limited": totals["time_limited"],
            "max_experiments": cap, "roles": roles}


def allowances(view, role):
    remaining = min(view["max_experiments"] - view["formal"] - view["reserved"],
                    view["max_submissions"] - view["submissions"])
    result = {"run_experiments": max(0, remaining)}
    current = view["roles"].get(role)
    if current and current["stopped"]:
        result["expert_experiments"] = 0
    elif current and current["limit"] is not None:
        result["expert_experiments"] = max(0, current["limit"] - current["used"])
    return result


def recent_results(store, run_id, role, component_id, *, cycle=None):
    """Keep the participant's measured outcomes separate from engineering history."""
    return [dict(row) for row in store.inspect("""
        SELECT o.experiment_id, json_extract(o.payload_json, '$.outcome') AS outcome,
               json_extract(p.payload_json, '$.measurement.evidence.stage') AS stage,
               round(a.ended_at-a.started_at, 2) AS process_seconds,
               json_extract(c.payload_json, '$.expert_cycle') AS cycle,
               coalesce(json_extract(p.payload_json, '$.goal_evaluation.scope'), 'LOCAL') AS scope,
               json_extract(p.payload_json, '$.method_family_id') AS family,
               coalesce(json_extract(p.payload_json, '$.measurement.metric.name'),
                        json_extract(p.payload_json, '$.metric.name')) AS metric,
               json_extract(o.payload_json, '$.metric_value') AS value
        FROM research_facts o JOIN workflow_transitions c ON c.run_id=o.run_id
          AND c.workflow_kind='EXPERIMENT' AND c.workflow_id=o.experiment_id AND c.revision=1
        JOIN research_facts p ON p.run_id=o.run_id AND p.experiment_id=o.experiment_id
          AND p.fact_type='ExperimentPreregistered'
        LEFT JOIN workflow_transitions t ON t.run_id=o.run_id AND t.workflow_kind='EXPERIMENT'
          AND t.workflow_id=o.experiment_id AND t.state='TERMINAL'
        LEFT JOIN execution_attempts a ON a.attempt_id=json_extract(t.payload_json,'$.attempt_id')
          AND a.run_id=o.run_id AND a.experiment_id=o.experiment_id AND a.kind='PROCESS'
        WHERE o.run_id=? AND o.fact_type='CanonicalOutcomeAccepted'
          AND json_extract(o.payload_json, '$.outcome') IN ('SUCCESS','CLEAN_REFUTATION')
          AND json_extract(c.payload_json, '$.role')=? AND json_extract(c.payload_json, '$.component_id')=?
          AND (? IS NULL OR json_extract(c.payload_json, '$.expert_cycle')=?)
        ORDER BY o.rowid DESC LIMIT 3""", (run_id, role, component_id, cycle, cycle))]


def peer_screenings(store, run_id, role):
    """Describe recently tested comparisons for planning, without copying scores or implementations."""
    rows = store.inspect("""
        SELECT p.experiment_id, json_extract(h.payload_json, '$.proposer_role') AS expert,
               substr(json_extract(h.payload_json, '$.claim'), 1, 200) AS claim_excerpt,
               json_extract(p.payload_json, '$.measurement.metric.name') AS metric,
               json_extract(p.payload_json, '$.measurement.comparison') AS comparison,
               json_extract(p.payload_json, '$.measurement.evidence') AS plan
        FROM research_facts o JOIN research_facts p ON p.run_id=o.run_id
          AND p.experiment_id=o.experiment_id AND p.fact_type='ExperimentPreregistered'
        JOIN research_facts h ON h.run_id=p.run_id AND h.hypothesis_id=p.hypothesis_id
          AND h.fact_type='HypothesisProposed'
        WHERE o.run_id=? AND o.fact_type='CanonicalOutcomeAccepted'
          AND json_extract(o.payload_json, '$.outcome') IN ('SUCCESS','CLEAN_REFUTATION')
          AND json_extract(p.payload_json, '$.goal_evaluation.scope')='LOCAL'
          AND json_extract(p.payload_json, '$.measurement.evidence.stage')='SCREENING'
          AND json_extract(h.payload_json, '$.proposer_role')<>?
        ORDER BY o.rowid DESC LIMIT 3""", (run_id, role))
    result = []
    for row in rows:
        item = dict(row)
        plan = json.loads(item.pop("plan"))
        for field in ("units", "replicates"):
            values = plan.get(field) or []
            item[field] = values[:6]
            if len(values) > 6:
                item[field + "_omitted"] = len(values) - 6
        result.append(item)
    return result


def role_context(view, role):
    expert = view["roles"].get(role)
    result = {**{k: v for k, v in view.items() if k != "roles"},
              "expert": expert, "remaining": allowances(view, role)}
    if expert and expert["stopped"]:
        result["stop_reason"] = "max_consecutive_blocks"
    return result


def repair_context(host, key, *, cycle=None):
    """Summarize one expert cycle only when every submission stopped at verification."""
    from .expert_loop import ResearchNodeKey, ResearchNodeKind, ResearchNodeTask
    from .verification_contract import coverage_feedback, sample_timing

    previous = key.cycle - 1 if cycle is None else cycle
    rows = host.store.inspect("""
        SELECT c.workflow_id, json_extract(c.payload_json, '$.hypothesis_id') AS hypothesis_id,
               json_extract(c.payload_json, '$.method_family_id') AS family,
               json_extract(a.observation_json, '$.failure_class') AS failure,
               json_extract(a.observation_json, '$.implementation_verification') AS verification
        FROM workflow_transitions c
        LEFT JOIN workflow_transitions t ON t.run_id=c.run_id AND t.workflow_id=c.workflow_id
          AND t.workflow_kind='EXPERIMENT' AND t.state='TERMINAL'
        LEFT JOIN execution_attempts a ON a.run_id=t.run_id AND a.experiment_id=t.workflow_id
          AND a.attempt_id=json_extract(t.payload_json, '$.attempt_id') AND a.kind='PROCESS'
        WHERE c.run_id=? AND c.workflow_kind='EXPERIMENT' AND c.revision=1
          AND json_extract(c.payload_json, '$.role')=? AND json_extract(c.payload_json, '$.component_id')=?
          AND json_extract(c.payload_json, '$.expert_cycle')=? ORDER BY c.rowid DESC""",
        (key.run_id, key.expert_slot, key.component_id, previous))
    if not rows or any(row["failure"] != "implementation_not_verified" for row in rows):
        return None
    latest = {}
    for row in rows:
        identity = row["hypothesis_id"]
        if identity in latest:
            continue
        review = json.loads(row["verification"])
        report = review["report"]
        latest[identity] = {"experiment_id": row["workflow_id"], "hypothesis_id": identity,
            "method_family_id": row["family"],
            "report_ref": review["report_ref"], "verdict": report["verdict"],
            "fixture_only": bool(review.get("probe_actions", {}).get("fixture_only")),
            "summary": report["summary"][:480], **coverage_feedback(report),
            **sample_timing(host.store, key.run_id, row["workflow_id"])}
        if len(latest) == 3:
            break
    result = {"cycle": previous, "latest_reviews": list(latest.values())}
    if key.node_kind is ResearchNodeKind.LITERATURE_REVIEW:
        prior = host._expert_success(ResearchNodeTask(key=ResearchNodeKey(run_id=key.run_id,
            component_id=key.component_id, expert_slot=key.expert_slot, cycle=previous,
            node_kind=ResearchNodeKind.LITERATURE_REVIEW)))
        if prior:
            summary = json.loads(prior["observation_json"])["response"]["typed_candidate"]["summary"]
            result["prior_reading"] = {"attempt_id": prior["attempt_id"], "excerpt": summary[:1000]}
    return result


def _repair_plan(host, key, result, repair):
    """Replan before the configured stop. A fresh mechanism never resets the expert's counter."""
    budget = result["budget"]
    streak = budget["expert"]["verification_streak"]
    remaining = budget["max_consecutive_blocks"] - streak
    kind = key.node_kind.value
    reviews = repair["latest_reviews"]
    # An inconclusive review neither adds to nor clears earlier confirmed defects.
    repeated = streak >= 2
    if kind == "HYPOTHESIS_UPDATE" and not repeated:
        return
    child = None
    if kind in {"EXPERIMENT_DESIGN_IMPLEMENT", "EXPERIMENT_EXECUTION"} and key.chain is not None:
        history = host._batch_history(key.run_id, key.component_id, key.expert_slot)
        child = history.hypothesis(key.cycle, key.chain)["payload"]
        if not any(r["method_family_id"] == child["method_family_id"] for r in reviews):
            return
    result["blocked_cycle" if kind == "HYPOTHESIS_UPDATE" else "previous_cycle"] = repair
    result.update(next_action="resolve_verification_gap_before_expanding",
        instructions="Use the independent review. Isolate the smallest failing path. Run the actual sample "
            "and check the formal command, input bindings, both arms, output paths and parser before submitting. "
            "A probe problem is not counterevidence. Keep the original controls and independent verification.")
    if repeated:
        result.update(next_action="replan_blocked_implementation", blocks_until_stop=remaining)
        result["instructions"] += (
            f" Only {remaining} further changes_required verdict(s) before this expert stops. "
            "Replan now. Name the failing "
            "assumption and a different implementation that can be tested. If infeasible, switch to an "
            "independent mechanism with a new chain and explicit relation to the prior hypothesis. "
            "Do not relabel unchanged code. A new mechanism starts with its own screening.")
        if kind == "HYPOTHESIS_UPDATE":
            result["instructions"] += (
                " Use REVISE_NEXT_CYCLE if a viable implementation or alternative mechanism remains. "
                "To stop, explain why neither path is viable and cite the independent findings.")
    if child:
        for review in reviews:
            if ((repeated or review["verdict"] == "changes_required")
                    and review["hypothesis_id"] == child["parent_hypothesis_id"]
                    and review["method_family_id"] == child["method_family_id"]):
                result["repair_source"] = {k: review[k] for k in ("experiment_id", "hypothesis_id")}
                result["instructions"] += (" Refer to the blocked parent's submitted source when available. "
                    "It contains no accepted scores. For changes_required submit a changed implementation. "
                    "For inconclusive isolate the missing evidence first. Preserve a correct implementation "
                    "when only the verifier fixture failed.")
                break


def _review_alternative(host, key, result):
    """Ask for a decision before closing a single failed screening route."""
    run, role, component = key.run_id, key.expert_slot, key.component_id
    budget = result["budget"]
    # A fresh staged route needs room for screening, confirmation and GOAL.
    if min(budget["remaining"].values()) < 3 or not host._can_expand_batch(run, role):
        return
    batch = host._batch_history(run, component, role).latest
    if not batch or batch.cycle != key.cycle or not batch.selection or len(batch.members) != 1:
        return
    measured = [r for r in result.get("recent_measurements", ()) if r["cycle"] == key.cycle]
    if measured and all(r["stage"] == "SCREENING" and r["outcome"] == "CLEAN_REFUTATION" for r in measured):
        family = measured[0]["family"]
        reason = "screening_refuted"
    elif (not measured and "blocked_cycle" in result and key.cycle > 1
            and 0 < result.get("blocks_until_stop", 0) <= 2):
        current = result["blocked_cycle"]["latest_reviews"][0]
        family = current["method_family_id"]
        spec = host.store.find_fact(run, "ExperimentPreregistered", current["experiment_id"])
        measurement = spec["payload"].get("measurement") if spec else None
        if ((measurement or {}).get("evidence") or {}).get("stage") != "SCREENING":
            return
        previous = repair_context(host, key)
        if not previous or not any(r["method_family_id"] == family for r in previous["latest_reviews"]):
            return
        reason = "repeated_prelaunch_blocks"
    else:
        return
    if (not family or new_cycle_too_late(host, run, component, role, key.cycle)
            or host.interaction.directed_round(run, role, component, key.cycle)
            or host.interaction.directed_round(run, role, component, key.cycle + 1)):
        return
    result["alternative_review"] = {"reason": reason, "previous_family": family, "cycle": key.cycle}
    result.update(next_action="review_alternative", instructions=(
        "Close this route and assess a different mechanism within your assigned research focus. "
        "A prelaunch block leaves the science unresolved. A negative screening applies only to that comparison. "
        "Identify an untested alternative and its smallest feasible controlled screening. If viable, request "
        "REVISE_NEXT_CYCLE for that different method family. Otherwise use TERMINATE_LINEAGE with "
        "no_viable_alternative and explain why the alternatives cannot be tested. "
        "Keep the existing evidence, verification streak, budgets and held-out restrictions."))


def _alternative_proposal(host, key, result):
    """Only an accepted, explicit revision can transfer this decision to synthesis."""
    from .agent_aci import AgentRequest
    from .expert_loop import ResearchNodeKey, ResearchNodeKind, ResearchNodeTask
    from .stage_progress import request_flow
    if key.cycle <= 1 or host.interaction.directed_round(
            key.run_id, key.expert_slot, key.component_id, key.cycle):
        return
    task = ResearchNodeTask(key=ResearchNodeKey(run_id=key.run_id, component_id=key.component_id,
        expert_slot=key.expert_slot, cycle=key.cycle-1, node_kind=ResearchNodeKind.HYPOTHESIS_UPDATE))
    prior = host._expert_success(task)
    if not prior:
        return
    obs = json.loads(prior["observation_json"])
    if obs["response"]["typed_candidate"].get("update_disposition") != "REVISE_NEXT_CYCLE":
        return
    review = request_flow(AgentRequest.from_dict(obs["request"])).get("alternative_review")
    if review:
        result.update(next_action="screen_alternative", alternative_review=review, instructions=(
            "The preceding update requested a different mechanism. Propose a fresh SCREENING under a different "
            "method_family_id from alternative_review.previous_family. Explain the changed mechanism and the "
            "relation to an admitted parent. Keep the assigned focus. Do not relabel the prior implementation, "
            "reuse held-out outcomes for selection or skip the independent review."))


def decision_context(host, document, task, *, required_family=False):
    key = task.key
    role = key.expert_slot
    config = settings(document)
    view = role_context(host._workflow_budget(key.run_id), role)
    current = view["expert"]
    result = {"budget": view, "next_action": "test_smallest_discriminating_case"}
    if not all(view["remaining"].values()):
        result["next_action"] = "close_with_existing_evidence"
        result["instructions"] = ("Keep the required analysis and closure concise. Cite accepted measurements and "
            "unresolved checks once. Do not spend time designing another experiment after the budget is exhausted.")
        if current and current["stopped"]:
            result["instructions"] += (" The expert reached max_consecutive_blocks. Report a prelaunch "
                "verification stop separately from formal slots used or a scientific refutation.")
    elif current and current["verification_streak"]:
        result["next_action"] = "resolve_verification_gap_before_expanding"
    goal = document["methodology"]["controls"]["product"].get("goal", {})
    if key.node_kind.value in {"HYPOTHESIS_PROPOSAL", "EXPERIMENT_DESIGN_IMPLEMENT", "EXPERIMENT_EXECUTION"}:
        from .verification_probe import required_public_calls
        if units := goal.get("local_all_of"):
            result["local_all_of"] = units
        if goal.get("require_staged_goal"):
            result["require_staged_goal"] = True
        requirements = goal.get("implementation_requirements")
        if calls := required_public_calls(requirements):
            result["public_calls"] = calls
        result.update(local_example_options(document))
        if timing := time_budget(host, key.run_id):
            result["time_budget"] = timing
            result["timing_guidance"] = ("Before freezing a proposal, check for prior submission_time_limits and "
                "choose a feasible discriminator. Before full implementation, time one representative development "
                "unit or use compatible measurements. Estimate all "
                "arms, seeds, datasets and evaluation. Refresh get_resources before submitting estimated_runtime_seconds. "
                "Fit within training_seconds, which already deducts the observed prelaunch_seconds. "
                "Use work_units.py for expensive independent work. "
                "Do not silently drop evidence or substitute a timeout for a duration estimate.")
        if config.get("require_entrypoint_smoke") or config.get("runtime_checks"):
            result["local_submission"] = {
                "require_entrypoint_smoke": True,
                "runtime_checks": config.get("runtime_checks"),
                "example": {"entrypoint_smoke": {"args": ["--smoke"], "outputs": [
                    (config.get("runtime_checks") or {}).get("artifact", "sample.json")]}},
                "instructions": "Declare the check artifact, when configured, in the hypothesis measurement.raw_artifacts "
                "and in entrypoint_smoke.outputs. The Host appends entrypoint_smoke.args to execution_argv. "
                "Use only extra sample arguments such as [\"--smoke\"]. Keep python and /input/script.py "
                "in execution_argv only. The captured script has no execute permission. "
                "Build sample and formal models through the same factory with the same effective depth, width, "
                "loss and optimizer. Reduce examples and steps for smoke. Check inherited settings after a model change. "
                "Time the sample and aim for at most a third of the probe timeout to leave room for independent checks. "
                "Emit the same raw fields in sample and formal output. "
                "Initialize every formal arm from a clean state. Never warm up a scored model with the smoke optimizer."}
            if requirements:
                result["local_submission"]["implementation_checks"] = sorted(requirements)
            if key.node_kind.value == "EXPERIMENT_EXECUTION":
                from .expert_loop import ResearchNodeKind, ResearchNodeTask
                design = host._expert_success(ResearchNodeTask(key=replace(key,
                    node_kind=ResearchNodeKind.EXPERIMENT_DESIGN_IMPLEMENT)))
                if design and json.loads(design["observation_json"])["response"]["typed_candidate"].get("evaluation_scope") == "GOAL":
                    result.pop("local_submission")
    if key.node_kind.value != "EXPERIMENT_EXECUTION":
        measured = recent_results(host.store, key.run_id, role, key.component_id)
        if measured and result["next_action"] == "test_smallest_discriminating_case":
            result["next_action"] = "compare_or_replicate_before_scaling"
        result["recent_measurements"] = measured
        # Keep the historical comparison on the goal and proposal/design paths.
        # Post-experiment updates already have the current accepted facts.
        if (references := config.get("prior_evidence")) and key.node_kind.value not in {
                "RESULT_ANALYSIS", "HYPOTHESIS_UPDATE"}:
            result["historical_references"] = references
        result["evidence_rule"] = ("Match protocol, split, metric, seeds and control before comparing. Reproduce an "
            "unmatched strong baseline first. Historical references and LOCAL scores cannot certify the shared goal. "
            "Keep verification gaps separate from scientific counterevidence.")
    from .stage_progress import stage_progress, guide_stage
    if progress := stage_progress(host, task):
        if (key.node_kind.value == "HYPOTHESIS_UPDATE" and progress["next_stage"] == "GOAL"
                and document["methodology"]["controls"]["product"].get("goal", {}).get("require_staged_goal")):
            result["require_staged_goal"] = True
        guide_stage(result, key.node_kind.value, progress)
        if (progress.get("confirmed_experiment_id") or progress.get("screening_experiment_id")) and key.node_kind.value in {
                "HYPOTHESIS_PROPOSAL", "EXPERIMENT_DESIGN_IMPLEMENT", "EXPERIMENT_EXECUTION"}:
            if repair := repair_context(host, key):
                result["previous_cycle"] = repair
    elif (key.node_kind.value == "HYPOTHESIS_UPDATE" and current and current["verification_streak"] >= 2
            and all(view["remaining"].values()) and not host.interaction.directed_round(
                key.run_id, role, key.component_id, key.cycle)):
        if repair := repair_context(host, key, cycle=key.cycle):
            _repair_plan(host, key, result, repair)
    elif (key.cycle > 1 and key.node_kind.value in {
            "LITERATURE_REVIEW", "HYPOTHESIS_PROPOSAL", "EXPERIMENT_DESIGN_IMPLEMENT", "EXPERIMENT_EXECUTION"}
            and all(view["remaining"].values())
            and not host.interaction.directed_round(key.run_id, role, key.component_id, key.cycle)):
        if repair := repair_context(host, key):
            _repair_plan(host, key, result, repair)
    if (goal.get("require_staged_goal") and not required_family and "stage_transition" not in result
            and all(view["remaining"].values()) and host.shared_acceptance.enabled(key.run_id)):
        if key.node_kind.value == "HYPOTHESIS_UPDATE":
            _review_alternative(host, key, result)
        elif key.node_kind.value in {"LITERATURE_REVIEW", "HYPOTHESIS_PROPOSAL"}:
            _alternative_proposal(host, key, result)
        if (key.node_kind.value == "HYPOTHESIS_PROPOSAL"
                and not host.interaction.directed_round(key.run_id, role, key.component_id, key.cycle)
                and (peers := peer_screenings(host.store, key.run_id, role))):
            result["peer_screenings"] = peers
    return result


def local_checks(document, spec):
    if (spec["payload"].get("goal_evaluation") or {}).get("scope") != "GOAL":
        if checks := (settings(document) or {}).get("runtime_checks"):
            # Convert read-only Host contracts to plain JSON for both Process plans.
            return {"artifact": checks["artifact"], "equals": dict(checks["equals"])}
    return None


def _implementation(arguments):
    # Files are already resolved and sorted. Compare the resource plan separately.
    metadata = {"description", "replaces_experiment_id", "estimated_runtime_seconds",
                "runtime_estimate_basis", "resource_estimate"}
    candidate = {k: v for k, v in arguments["candidate"].items() if k != "method"}
    return {**{k: v for k, v in arguments.items() if k not in metadata}, "candidate": candidate}


def check_local_help(request, scope, argv, sample=None):
    """Give feedback on editable commands without changing replay of past exchanges."""
    if (scope != "LOCAL" or not argv or len(argv) < 2 or argv[0] not in ("python", "python3")
            or not argv[1].endswith(".py")):
        return
    command_help = tuple(argv[2:]) == ("--help",)
    if not command_help and (not sample or sample.get("args") != ["--help"]):
        return
    from .stage_progress import request_flow
    if request_flow(request).get("require_staged_goal"):
        from .agent_aci import AgentACIError
        field = "execution_argv" if command_help else "entrypoint_smoke.args"
        raise AgentACIError("invalid_command" if command_help else "invalid_entrypoint_smoke",
            f"{field} selects --help. Implement the LOCAL experiment in the captured script and write its "
            "declared outputs. Supply a sample switch that runs the same implementation on a small input.")


def _check_python_path(candidate, arguments):
    from .agent_aci import AgentACIError
    from .execution_workspace import sandbox_command, submitted_source_path
    # Diagnose captured scripts only. Sample and formal commands start in /output.
    argv = candidate.execution_argv or arguments.get("command") or ()
    if isinstance(argv, str):
        try:
            argv = shlex.split(argv)
        except ValueError as exc:
            raise AgentACIError("invalid_command", str(exc)) from exc
    if (argv and argv[0].startswith("/input/") and argv[0].endswith(".py")
            and any(item["path"] == argv[0].removeprefix("/input/") for item in arguments["workspace_files"])):
        raise AgentACIError("invalid_command",
            f"Captured source files have no execute permission. Run python {argv[0]} in execution_argv "
            "and any matching command. Keep only additional sample arguments in entrypoint_smoke.args.")
    if len(argv) < 2 or argv[0] not in ("python", "python3"):
        return
    source = (submitted_source_path(argv, candidate.measurement.parser_files if candidate.measurement else ())
              if candidate.execution_argv else "experiment.py")
    argv = sandbox_command(argv, source, "python")
    sample = arguments.get("entrypoint_smoke")
    if (sample and argv[1].startswith("/input/") and argv[1].endswith(".py")
            and sample["args"][:2] == argv[:2]):
        raise AgentACIError("invalid_entrypoint_smoke",
            "entrypoint_smoke.args are appended to the formal command. Remove the repeated interpreter "
            "and script. Supply only the extra arguments that select a bounded sample, e.g. [\"--smoke\"].")
    if not argv[1].startswith(("-", "/")) and argv[1].endswith(".py"):
        script = argv[1].removeprefix("./")
        if any(item["path"] == script for item in arguments["workspace_files"]):
            raise AgentACIError("invalid_command",
                f"The working directory is /output. Run the captured script as /input/{script} "
                "in the command and any matching execution_argv.")


def _scientific_inputs(arguments):
    """Compare a staged iteration to its own admitted parent without the authoring examples."""
    from base64 import b64decode
    import re
    from .evaluator_examples import MEASUREMENT_CASES, fixture_path
    fields = _implementation(arguments)
    candidate = fields["candidate"]
    candidate.pop("acceptance_criteria", None)
    fields.pop("entrypoint_smoke", None)
    raw = {f["path"]: b64decode(f["content_base64"], validate=True) for f in fields.pop("workspace_files")}
    protected = set((candidate.get("measurement") or {}).get("parser_files", ()))
    protected.update(word.removeprefix("/input/") for word in candidate.get("execution_argv", ()))

    def example(path):
        if path in protected:
            return False
        if path == MEASUREMENT_CASES:
            return True
        parts = path.split("/")
        case = parts[2] if path.startswith("work/cases/") and len(parts) > 3 else "baseline"
        return any(path == fixture_path(case, name) for name in candidate["measurement"]["raw_artifacts"])

    # A captured Git patch also contains the generated fixture files and
    # occasionally a serialized design. Keep every other hunk byte-for-byte,
    # including model modules, data/configuration files and unrecognized diffs.
    patch = raw.pop("implementation.patch", b"")
    sections = []
    for section in re.split(rb"(?m)(?=^diff --git )", patch):
        match = re.match(rb"diff --git a/([a-zA-Z0-9._/-]+) b/\1\nnew file mode 100644\n", section)
        if match:
            path = match[1].decode("ascii")
            if path in raw and example(path):
                continue
            if path not in protected and path.endswith(".json"):
                try:
                    value = json.loads(b"\n".join(line[1:] for line in section.splitlines()
                                              if line.startswith(b"+") and not line.startswith(b"+++ ")))
                except (ValueError, RecursionError):
                    pass
                else:
                    if (isinstance(value, dict) and set(value) == {"typed_candidate", "declared_effects"}
                            and isinstance(value["typed_candidate"], dict)
                            and {k: v for k, v in value["typed_candidate"].items()
                                 if k not in {"method", "acceptance_criteria"}} == candidate):
                        continue
        sections.append(section)
    return fields, {k: v for k, v in raw.items() if not example(k)}, b"".join(sections)


def check_submission(host, request, candidate, arguments, predecessor, *, iteration_parent=None, files=None):
    from .agent_aci import AgentACIError, check_staged_metric_name
    config = settings(host._research_contract(request.run_id).document)
    if config is None: return
    if candidate.evaluation_scope == "LOCAL" and candidate.measurement:
        check_staged_metric_name(request, candidate.measurement.metric.name)
    _check_python_path(candidate, arguments)
    if files:
        from .submission_preflight import check_sources
        try:
            check_sources(request, arguments["candidate"], files)
        except ValueError as exc:
            raise AgentACIError("invalid_command", str(exc)) from exc
    smoke = arguments.get("entrypoint_smoke")
    check_local_help(request, candidate.evaluation_scope, candidate.execution_argv, smoke)
    checks = config.get("runtime_checks")
    if candidate.evaluation_scope != "GOAL" and (checks or config.get("require_entrypoint_smoke")):
        if not smoke or not host.verification.enabled(request.run_id):
            raise AgentACIError("invalid_entrypoint_smoke",
                "This Profile requires a verifier and entrypoint_smoke on the submitted LOCAL command. "
                "Run a disposable minimum sample with the same training path and separate initial state.")
        if checks and (candidate.measurement is None or checks["artifact"] not in candidate.measurement.raw_artifacts
                       or checks["artifact"] not in smoke["outputs"]):
            raise AgentACIError("invalid_entrypoint_smoke",
                f"Declare {checks['artifact']} in both entrypoint_smoke.outputs and measurement.raw_artifacts.")
    check_runtime_window(host, request, arguments, predecessor)
    cross_cycle = predecessor is None
    if cross_cycle and getattr(request, "input_artifacts", ()):
        from .stage_progress import request_flow
        flow = request_flow(request)
        repair = flow.get("repair_source") or flow.get("stage_transition", {})
        if (flow.get("repair_source") or repair.get("screening_experiment_id")
                or repair.get("confirmed_experiment_id")):
            # Reuse the ordinary prelaunch comparison without making the
            # cross-cycle parent a replacement or charging its repair budget.
            predecessor = repair["experiment_id"]
    if (iteration_parent and candidate.evaluation_scope == "LOCAL"
            and (arguments["candidate"].get("measurement") or {}).get("evidence")):
        source = host.verification.source(request.run_id, iteration_parent)
        if source and _scientific_inputs(source[3]["arguments"]) == _scientific_inputs(arguments):
            raise AgentACIError("unchanged_implementation",
                "This iteration repeats its measured parent with the same command, implementation, inputs and "
                "evidence. Changing examples, estimates or descriptions adds no evidence. Implement the proposed "
                "change or close with the existing result. A different evidence plan needs a child hypothesis.")
    if predecessor is not None and host.store.inspect(
        "SELECT 1 FROM execution_attempts WHERE run_id=? AND experiment_id=? AND kind='PROCESS' "
        "AND state='CLOSED' AND json_extract(observation_json,'$.synthetic_before_spawn')=1 "
        "AND json_extract(observation_json,'$.failure_class')='implementation_not_verified' "
        "AND (?=0 OR json_extract(observation_json,'$.implementation_verification.report.verdict')='changes_required') LIMIT 1",
        (request.run_id, predecessor, cross_cycle)):
        _, execution, _, snapshot, _ = host.verification.source(request.run_id, predecessor)
        original = snapshot["arguments"]
        if _implementation(original) == _implementation(arguments):
            if original.get("resource_estimate") != arguments.get("resource_estimate"):
                _, resource, _, _, _ = host._submission_execution_plan(request, candidate, arguments)
                if resource.to_dict() != (execution.get("resource_intent") or execution.get("resource_grant")):
                    return
            raise AgentACIError("unchanged_implementation",
                "This implementation already stopped before formal execution. Revising estimates alone cannot fix it "
                "unless the resource plan changes. "
                "Repair the source, sample or execution settings for the missing evidence, or close as unverified.")
