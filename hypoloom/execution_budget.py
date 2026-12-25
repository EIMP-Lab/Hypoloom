"""Execution allowances projected from accepted experiments, never new counters."""
from __future__ import annotations

import json

from .agent_aci import AgentACIError, AgentRequest
from .expert_batch import batch_limits
from .gpu_diagnostics import confirmed_gpu_fault
from .verification_contract import coverage_feedback, sample_timing


def device_fault_experiments(attempts):
    latest = {}
    for row in attempts:
        if row["kind"] == "PROCESS":
            key = row.get("experiment_id", row.get("workflow_id"))
            if key not in latest or row.get("attempt_ordinal", 0) > latest[key].get("attempt_ordinal", 0):
                latest[key] = row
    return {key for key, row in latest.items() if row["state"] == "CLOSED"
        and row.get("terminal_reason") == "FAILED"
        and confirmed_gpu_fault(json.loads(row.get("observation_json") or "{}"))}


def execution_budget(host, request, owned=None):
    contract = host._research_contract(request.run_id)
    limit = batch_limits(contract.document, request.role)["repairs"]
    members = [row for row in (host._owned_tool_experiments(request) if owned is None else owned)
        if row.get("execution_node_command_id") == request.command_id]
    device_limit = host._agent_attempt_limits(contract)[1] - 1 if request.schema_version >= 30 else 0
    faults = device_fault_experiments(host.store.list_attempts(run_id=request.run_id)) if request.schema_version >= 30 else set()
    recoveries = sum(row["exp_id"] in faults for row in members[:-1])
    repairs = max(0, len(members) - 1) - recoveries
    kind = "device_recovery" if members and members[-1]["exp_id"] in faults else "repair"
    blocked = bool(host.resource_recovery.for_request(request))
    result = {"initial_submissions": int(bool(members)), "repair_limit": limit,
        "repairs_used": repairs, "repairs_remaining": max(0, limit - repairs),
        "device_recovery_limit": device_limit, "device_recoveries_used": recoveries,
        "device_recoveries_remaining": max(0, device_limit - recoveries),
        "next_replacement_kind": kind, "resource_recheck_required": blocked,
        "replacement_budget_available": not blocked and (recoveries < device_limit if kind == "device_recovery" else repairs < limit)}
    from .dynamic_workflow import role_context, settings
    if settings(contract.document) is not None:
        view = role_context(host._workflow_budget(request.run_id), request.role)
        result["workflow"] = view
        if not all(view["remaining"].values()) or host._request_wallclock_expired(request):
            result["replacement_budget_available"] = False
    return result


def check_replacement_budget(host, request, owned, predecessor):
    if predecessor is None:
        return
    budget = execution_budget(host, request, owned)
    kind = budget["next_replacement_kind"]
    remaining = budget["device_recoveries_remaining"] if kind == "device_recovery" else budget["repairs_remaining"]
    if not remaining:
        used, limit = ((budget["device_recoveries_used"], budget["device_recovery_limit"])
            if kind == "device_recovery" else (budget["repairs_used"], budget["repair_limit"]))
        raise AgentACIError("device_recovery_budget_exhausted" if kind == "device_recovery" else "repair_budget_exhausted",
            f"execution node exhausted its {'device recovery' if kind == 'device_recovery' else 'repair'} attempts "
            f"(used={used}, limit={limit}); the initial submission is not a repair. "
            "Finish with the recorded technical result; the Host decides further research under the remaining run budgets.")


def experiment_execution_feedback(host, spec, observation):
    review = observation.get("implementation_verification") or {}
    report = review.get("report", {})
    result = coverage_feedback(report)
    if observation.get("synthetic_before_spawn") and observation.get("failure_class") == "insufficient_wall_time":
        result.update(failure_category="insufficient_wall_time", next_action="close_with_existing_evidence",
            process_seconds=observation["process_seconds"], estimated_runtime_seconds=observation["estimated_runtime_seconds"],
            repair_instruction="Formal execution did not start. Time was insufficient after queueing or verification. "
                "Preserve the implementation and close with the available evidence.")
    if report.get("verdict") == "changes_required":
        result.update(failure_category="implementation_changes_required",
            repair_instruction="Formal execution did not start. Fix the cited blockers in the retained workspace. "
                               "Check each resolution condition and reuse the accepted scoring files.",
            blocker_ids=[f["id"] for f in report.get("findings", ()) if f["severity"] == "blocker"])
    elif report.get("verdict") == "inconclusive":
        result.update(failure_category="implementation_inconclusive",
            repair_instruction="Read the missing evidence before changing code. Reuse the candidate and address "
                               "only evidenced gaps. Do not infer scientific failure from an unverified implementation.")
    if actions := review.get("probe_actions"):
        result["probe_actions"] = actions
        if actions["author_entrypoint"]:
            result.update(failure_category="submitted_entrypoint_failed", repair_instruction=
                "Use the entrypoint exit code and expected outputs to repair the submitted command or identify an environment failure.")
        elif actions["fixture_only"] and review["report"]["verdict"] == "inconclusive":
            result.update(failure_category="verifier_fixture_inconclusive", repair_instruction=
                "Report incomplete verification. The fixture failed to exercise the candidate; no author code change is evidenced.")
    if observation.get("gpu_diagnostic") is not None:
        result["gpu_diagnostic"] = observation["gpu_diagnostic"]
        if confirmed_gpu_fault(observation):
            result.update(failure_category="gpu_device_fault", repair_instruction=
                "An owned GPU process has a correlated Xid 38 driver/firmware event. "
                "Inspect the device and driver, then use operator GPU resource recheck. "
                "Do not treat empty_cache or a code retry as a device repair.")
    if spec is None:
        return result
    source = host._tool_command(spec["payload"]["execution_contract"].get("source_submit_command_id"))
    if source is not None:
        request = AgentRequest.from_dict(json.loads(source["request_json"])["source_request"])
        if request.schema_version >= 30:
            result["execution_budget"] = execution_budget(host, request)
            budget = result["execution_budget"]
            if "workflow" in budget and report.get("verdict") in {"changes_required", "inconclusive"}:
                result.update(sample_timing(host.store, request.run_id, spec["experiment_id"]))
                if budget["resource_recheck_required"]:
                    result["next_action"] = "wait_for_resource_recheck"
                elif not budget["replacement_budget_available"]:
                    result.update(next_action="close_unverified",
                        repair_instruction="No further submission is available. Preserve the blocker or coverage gap in the handoff.")
                elif result.get("failure_category") == "submitted_entrypoint_failed":
                    result["next_action"] = "repair_entrypoint"
                elif report["verdict"] == "changes_required":
                    result["next_action"] = "repair_candidate"
                elif result.get("failure_category") == "verifier_fixture_inconclusive":
                    result["next_action"] = "report_fixture_gap"
                else:
                    result.update(next_action="isolate_missing_evidence",
                        repair_instruction="Inspect blocking_gaps. Change only the missing observable, sample or source. "
                            "If no local change can supply that evidence, close the branch as unverified.")
                flow = budget["workflow"]
                expert = flow["expert"]
                if report["verdict"] == "changes_required" and expert:
                    left = max(0, flow["max_consecutive_blocks"] - expert["verification_streak"])
                    result["blocks_until_stop"] = left
                    if left == 1 and budget["replacement_budget_available"]:
                        result["repair_instruction"] = (
                            result.get("repair_instruction", "") + " One more confirmed defect stops this expert. "
                            "Run the bounded sample and check the formal path before replacing. If unresolved, "
                            "close this attempt with the exact blocker so the next cycle can replan.").strip()
            from .agent_aci import BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION
            if (request.schema_version >= BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION
                    and report.get("verdict") == "changes_required" and result["execution_budget"]["replacement_budget_available"]):
                result["repair_references"] = {"candidate_ref": spec["experiment_id"],
                                               "replaces_experiment_id": spec["experiment_id"]}
    return result


def research_round_budget(task, limits):
    return {"current_round": task.key.cycle,
        **({"max_rounds_per_expert": limits["rounds"], "remaining_future_rounds": max(0, limits["rounds"] - task.key.cycle)} if "rounds" in limits else {}),
        "current_scientific_iteration": task.key.experiment_ordinal,
        "max_iterations_per_hypothesis": limits["iterations"],
        "repair_attempts_per_execution_node": limits["repairs"],
        "round_definition": "One research cycle: literature, hypotheses, design/execution/analysis, adjudication, update, report and evolution. Repairs do not start new rounds."}
