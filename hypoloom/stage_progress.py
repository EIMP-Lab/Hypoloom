"""Advance selected local evidence through the existing hypothesis lineage."""
from __future__ import annotations

import json
import math
from dataclasses import replace


def _expert_config(request):
    """Only the Host's expert configuration supplies dynamic scheduling advice."""
    ref = f"{request.run_id}--{request.component_id}--expert-config"
    for item in request.input_artifacts:
        if item.ref == ref and ref in request.immutable_context_refs:
            return json.loads(item.content_bytes())
    return {}


def request_flow(request):
    return _expert_config(request).get("dynamic_workflow", {})


def _progress(host, run_id, experiment_id):
    spec = host.store.find_fact(run_id, "ExperimentPreregistered", experiment_id)
    if not spec:
        return None
    payload = spec["payload"]
    evidence = (payload.get("measurement") or {}).get("evidence")
    if not evidence or (payload.get("goal_evaluation") or {}).get("scope") != "LOCAL":
        return None
    result = next((row["payload"] for row in host.store.list_facts(run_id, "CanonicalOutcomeAccepted")
                   if row["experiment_id"] == experiment_id), None)
    if not result or result["outcome"] != "SUCCESS":
        return None
    return {"experiment_id": experiment_id, "outcome_id": result["outcome_id"],
            "hypothesis_id": payload["hypothesis_id"], "evidence": evidence,
            "next_stage": "CONFIRMATION" if evidence["stage"] == "SCREENING" else "GOAL"}


def project_seconds(seconds, prior, target):
    """Scale a selected run by declared observations. This is advice, never a grant."""
    def count(plan):
        return len(plan["units"]) * max(1, len(plan.get("replicates", ())))
    if not seconds or seconds <= 0:
        return None
    return {"source_seconds": round(seconds, 2), "source_observations": count(prior),
            "target_observations": count(target),
            "projected_seconds": math.ceil(seconds * count(target) / count(prior))}


def apply_parent_timing(arguments, flow, *, prior_refusal=None):
    """Fill only a missing confirmation estimate, before freezing submission arguments."""
    from .agent_aci import AgentACIError
    stage = flow.get("stage_transition", {})
    projection = stage.get("timing", {}).get("projected_seconds")
    if not projection or stage.get("next_stage") != "CONFIRMATION" or "time_budget" not in flow:
        return
    if prior_refusal and "estimated_runtime_seconds" not in arguments:
        raise AgentACIError("invalid_budget", "Keep the duration estimate or close with existing evidence.")
    arguments.setdefault("estimated_runtime_seconds", projection)


def timing_feedback(arguments, flow, prior_refusal):
    """Explain outliers at admission without preventing an honest no-time exit."""
    stage = flow.get("stage_transition", {})
    projection = stage.get("timing", {}).get("projected_seconds")
    estimate = arguments["estimated_runtime_seconds"]
    if not projection or stage.get("next_stage") != "CONFIRMATION" or arguments.get("runtime_estimate_basis"):
        return ""
    if estimate > 2 * projection or estimate * 2 < projection or (
            prior_refusal and estimate < prior_refusal["estimated_runtime_seconds"]):
        return (f"Selected parent projects {projection}s for confirmation. Before submitting, explain the "
                f"{estimate}s estimate in runtime_estimate_basis with timing, changed workload or device. "
                "Never drop observations or lower a duration to bypass a time limit.")
    return ""


def _stage_repair(host, history, batch):
    """Keep a selected measurement behind a retained, never-launched child.

    While adjudication is pending this only forecasts demand. An actual successor
    still requires the normal unselected revision, update and budget checks.
    """
    if batch.cycle < 2 or len(batch.members) != 1:
        return None
    chain, identity = next(iter(batch.members.items()))
    if batch.selection is not None and (batch.selection.get("selected_tip")
            or chain not in batch.selection.get("candidate", {}).get("keep", ())):
        return None
    child = history.hypotheses[identity]["payload"]
    measurement = child.get("measurement")
    if measurement and (measurement.get("evidence") or {}).get("stage") != "CONFIRMATION":
        return None
    if not measurement and batch.cycle < 3:
        return None
    from .dynamic_workflow import _SUBMISSIONS
    rows = host.store.inspect(_SUBMISSIONS, (history.run_id,))
    failed = identity
    latest = None
    for prior in reversed(history.batches[:batch.cycle - 1]):
        entries = [row for row in rows if row["hypothesis_id"] == failed]
        if not entries or any(row["stage"] not in {"blocked", "unverified"} for row in entries):
            return None
        latest = latest or entries[-1]["experiment_id"]
        for row in entries:
            spec = host.store.find_fact(history.run_id, "ExperimentPreregistered", row["experiment_id"])
            if not spec or (spec["payload"].get("goal_evaluation") or {}).get("scope") != (
                    "LOCAL" if measurement else "GOAL") or spec["payload"].get("measurement") != measurement:
                return None
        parent_id = history.hypotheses[failed]["payload"]["parent_hypothesis_id"]
        selection = prior.selection or {}
        if parent := selection.get("selected_tip"):
            break
        # Only confirmation can span multiple contiguous engineering revisions.
        # A GOAL repair still gets exactly one cycle.
        if not measurement or len(prior.members) != 1:
            return None
        prior_chain, failed = next(iter(prior.members.items()))
        if failed != parent_id or prior_chain not in selection.get("candidate", {}).get("keep", ()):
            return None
        previous = history.hypotheses[failed]["payload"]
        if previous.get("measurement") != measurement or previous["method_family_id"] != child["method_family_id"]:
            return None
    else:
        return None
    if (parent["outcome"] != "SUCCESS" or parent["node_id"] != parent_id
            or child["method_family_id"] != parent["method_family_id"]):
        return None
    source = _progress(host, history.run_id, parent["experiment_id"])
    if not source or source["hypothesis_id"] != parent_id:
        return None
    result = {"hypothesis_id": identity, "experiment_id": latest,
              "method_family_id": child["method_family_id"], "evidence": source["evidence"]}
    if measurement:
        if source["evidence"]["stage"] != "SCREENING":
            return None
        return dict(result, next_stage="CONFIRMATION", screening_experiment_id=source["experiment_id"],
                    screening_outcome_id=source["outcome_id"], repair_measurement=measurement)
    if source["evidence"]["stage"] == "CONFIRMATION":
        return dict(result, next_stage="GOAL", confirmed_experiment_id=source["experiment_id"],
                    confirmed_outcome_id=source["outcome_id"])


def stage_progress(host, task):
    """Resolve the exact analysis tip or the adjudicated parent, never the most recent score."""
    key = task.key
    kind = key.node_kind.value
    if not host.shared_acceptance.enabled(key.run_id):
        return None
    if kind == "RESULT_ANALYSIS":
        from .agent_context import _analysis_experiment_id
        return _progress(host, key.run_id, _analysis_experiment_id(host.store, key.run_id, task))
    source_cycle = key.cycle if kind == "HYPOTHESIS_UPDATE" else key.cycle - 1
    if source_cycle < 1:
        return None
    history = host._batch_history(key.run_id, key.component_id, key.expert_slot)
    batch = history.batches[source_cycle - 1]
    selection = batch.selection or {}
    tip = selection.get("selected_tip")
    from .dynamic_workflow import settings
    if (not tip and selection and settings(host._research_contract(key.run_id).document) is not None
            and (repair := _stage_repair(host, history, batch))):
        if source_cycle < key.cycle:
            if host.interaction.directed_round(key.run_id, key.expert_slot, key.component_id, key.cycle):
                return None
            if key.chain is not None:
                child = history.hypothesis(key.cycle, key.chain)["payload"]
                if (child["parent_hypothesis_id"] != repair["hypothesis_id"]
                        or child.get("measurement") != repair.get("repair_measurement")
                        or child["method_family_id"] != repair["method_family_id"]):
                    return None
            if repair["next_stage"] == "GOAL" and kind == "HYPOTHESIS_PROPOSAL" and (reading := previous_reading(host, key)):
                repair["literature_attempt_id"] = reading["attempt_id"]
        return repair
    if not tip or tip["outcome"] != "SUCCESS":
        return None
    child = None
    if source_cycle < key.cycle:
        if host.interaction.directed_round(key.run_id, key.expert_slot, key.component_id, key.cycle):
            return None
        if key.chain is not None:
            child = history.hypothesis(key.cycle, key.chain)["payload"]
            if child["parent_hypothesis_id"] != tip["node_id"]:
                return None
            # Other forks remain free to test independent screening hypotheses.
            if child.get("measurement") is not None and (
                    child["measurement"].get("evidence") or {}).get("stage") != "CONFIRMATION":
                return None
    progress = _progress(host, key.run_id, tip["experiment_id"])
    if progress and ((child and child.get("measurement") is not None)
                     or (kind == "HYPOTHESIS_PROPOSAL" and progress["next_stage"] == "CONFIRMATION")):
        if child:
            progress["next_stage"] = "CONFIRMATION"
        # Anchor to the accepted parent. A different chain's timings can be orders
        # of magnitude off, even for identical evidence labels.
        from .dynamic_workflow import closeout_windows
        if closeout_windows(host._research_contract(key.run_id).document)[1]:
            records = host.store.inspect("""
                SELECT a.ended_at - a.started_at AS seconds
                FROM workflow_transitions t JOIN execution_attempts a ON
                  a.attempt_id=json_extract(t.payload_json, '$.attempt_id')
                  AND a.run_id=t.run_id AND a.experiment_id=t.workflow_id
                WHERE t.run_id=? AND t.workflow_id=? AND t.workflow_kind='EXPERIMENT'
                  AND t.state='TERMINAL' AND a.kind='PROCESS' AND a.terminal_reason='SUCCEEDED'
                  AND a.process_group_id IS NOT NULL""", (key.run_id, tip["experiment_id"]))
            if records and records[0]["seconds"] > 0:
                if child:
                    progress["timing"] = project_seconds(records[0]["seconds"], progress["evidence"],
                                                         child["measurement"]["evidence"])
                else:
                    # No child plan exists yet. Estimate capacity before freezing its units.
                    source = progress["evidence"]
                    count = len(source["units"]) * max(1, len(source.get("replicates", ())))
                    progress["seconds_per_observation"] = records[0]["seconds"] / count
                    reading = previous_reading(host, key)
                    if reading is not None:
                        progress["literature_attempt_id"] = reading["attempt_id"]
    return progress


def previous_reading(host, key):
    """Never replace an in-flight review or reuse a different expert's literature."""
    from .expert_loop import ResearchNodeKind, ResearchNodeSubkind, ResearchNodeTask
    main = replace(key, node_kind=ResearchNodeKind.LITERATURE_REVIEW, subkind=ResearchNodeSubkind.MAIN)
    if any(host._expert_attempts(ResearchNodeTask(key=replace(main, subkind=subkind)))
           for subkind in (ResearchNodeSubkind.QUERY_PLAN, ResearchNodeSubkind.MAIN)):
        return None
    return host._expert_success(ResearchNodeTask(key=replace(main, cycle=key.cycle - 1)))


def prioritize_followups(host, work, priority_roles):
    """Stable tie-break before the existing result-first, round-robin dispatcher."""
    if len(work) < 2:
        return
    def order(args):
        task, role = args[2:4]
        if role in priority_roles:
            return 0
        key = getattr(task, "key", None)
        if key and key.node_kind.value in (
                "HYPOTHESIS_UPDATE", "LITERATURE_REVIEW", "HYPOTHESIS_PROPOSAL",
                "EXPERIMENT_DESIGN_IMPLEMENT", "EXPERIMENT_EXECUTION"):
            if progress := stage_progress(host, task):
                return 1 if progress["next_stage"] == "GOAL" else 2
        return 3
    work.sort(key=order)


def _stage_demand(host, run_id, view):
    """Forecast unsubmitted work once per hypothesis. Do not change formal allowances."""
    from .dynamic_workflow import allowances, submitted_stages

    submitted = submitted_stages(host.store.inspect, run_id)
    pending = protected = 0
    goal_pending = False
    selected = {}
    blocked = {(error["component_id"], error["chain"])
               for error in getattr(host, "request_errors", {}).get(run_id, {}).values()}
    for component in host._research_contract(run_id).components:
        role, name = component.owner_role, str(component.component_id)
        if component.tier.value == "should" or not all(allowances(view, role).values()):
            continue
        if (name, None) in blocked or host._participant_paused(run_id, role, name, "HYPOTHESIS_PROPOSAL"):
            continue
        history = host._batch_history(run_id, name, role)
        batch = history.latest
        if batch is None or host._batch_control_closed(run_id, name, role):
            continue
        if ((repair := _stage_repair(host, history, batch))
                and not any((name, chain) in blocked or host._participant_paused(
                    run_id, role, name, "CREATE_EXPERIMENT", chain) for chain in batch.members)):
            selected[name] = repair["next_stage"]
            continue
        if batch.selection is not None:
            tip = batch.selection.get("selected_tip")
            if tip and (progress := _progress(host, run_id, tip["experiment_id"])):
                selected[name] = progress["next_stage"]
            continue
        context, _, terminal = host._batch_context(run_id, name, role, batch.cycle)
        for chain, identity in batch.members.items():
            if (name, chain) in blocked or host._participant_paused(run_id, role, name, "CREATE_EXPERIMENT", chain):
                continue
            tip = context["terminal_tips"][chain]
            if chain in terminal and (not tip or tip["outcome"] != "SUCCESS"):
                continue
            if chain not in terminal and submitted.get(identity) not in {"formal", "reserved"}:
                pending += 1
            stage = ((history.hypotheses[identity]["payload"].get("measurement") or {}).get("evidence") or {}).get("stage")
            if stage:
                protected = max(protected, 2 if stage == "SCREENING" else 1)
                goal_pending |= stage == "CONFIRMATION"

    # An in-flight synthesis can publish a new batch before the next tick.
    # It no longer appears in the ready queue, even across a Host restart.
    for row in host.store.inspect("""
        SELECT json_extract(observation_json,'$.request.task_context.key.component_id') AS component,
               json_extract(observation_json,'$.request.role') AS role
        FROM execution_attempts WHERE run_id=? AND state='OPEN' AND kind='AGENT'
          AND json_extract(observation_json,'$.request.task_context.key.node_kind')
              IN ('LITERATURE_REVIEW','HYPOTHESIS_PROPOSAL')""", (run_id,)):
        pending += host._effective_batch_forks(run_id, row["role"])
        stage = selected.pop(row["component"], None)
        goal_pending |= stage == "CONFIRMATION"
        protected = max(protected, {"GOAL": 0, "CONFIRMATION": 1}.get(stage, 2))
    for stage in selected.values():
        protected = max(protected, 1 if stage == "GOAL" else 2)
    return pending, protected, goal_pending or "GOAL" in selected.values()


def schedule_new_cycles(host, run_id, work, priority_roles):
    """Delay new proposals only. Never stall an accepted chain or manufacture an exhausted budget."""
    from .dynamic_workflow import allowances

    def proposal(args):
        key = getattr(args[2], "key", None)
        return key and key.node_kind.value in ("LITERATURE_REVIEW", "HYPOTHESIS_PROPOSAL")

    if not any(proposal(args) and args[2].key.cycle > 1 for args in work):
        return
    if not any((row["payload"].get("measurement") or {}).get("evidence")
               for row in host.store.list_facts(run_id, "HypothesisProposed")):
        return
    view = host._workflow_budget(run_id)
    pending, protected, goal_pending = _stage_demand(host, run_id, view)
    free = allowances(view, None)["run_experiments"] - pending
    optional = {}
    paused = set()
    for args in work:
        if not proposal(args):
            continue
        task, role, component = args[2:5]
        width = host._effective_batch_forks(run_id, role)
        if (task.key.cycle == 1 or role in priority_roles
                or host.interaction.directed_round(run_id, role, component, task.key.cycle)):
            free -= width
            protected = max(protected, 2)
        elif host._participant_paused(run_id, role, component, task.key.node_kind.value):
            paused.add(task.command_id)
        elif ("retrieve", task.command_id) in host._literature_jobs:
            # MAIN owns the serialized reader before it owns an Agent attempt.
            # Collect the same read even when another open QUERY_PLAN now
            # protects the remaining places and needs the reader for coverage.
            free -= width
            protected = max(protected, 2)
        else:
            progress = stage_progress(host, task)
            optional[task.command_id] = (width, progress["next_stage"] if progress else "SCREENING")

    # When only one submission is left, finish an already researched proposal
    # before commissioning another search at the same evidence stage.
    if free == 1 and len(optional) > 1:
        def order(args):
            task = args[2]
            if task.command_id not in optional:
                return (0, 0)
            _, stage = optional[task.command_id]
            synthesis = getattr(getattr(task.key, "subkind", None), "value", "") == "SYNTHESIS"
            return ({"GOAL": 1, "CONFIRMATION": 2, "SCREENING": 3}[stage],
                    0 if synthesis else 1 if task.key.node_kind.value == "HYPOTHESIS_PROPOSAL" else 2)
        work.sort(key=order)
    ready = []
    for args in work:
        task = args[2]
        if task.command_id in paused:
            continue
        if task.command_id in optional:
            width, stage = optional[task.command_id]
            # A selected confirmation may use one of the two protected places.
            # Keep the last place for GOAL while that path is still viable.
            floor = {"SCREENING": protected, "CONFIRMATION": int(goal_pending), "GOAL": 0}[stage]
            # Width is a maximum, never a minimum. A final single confirmation
            # remains useful even when there is no room for a later GOAL.
            if free <= floor:
                continue
            free -= width
            goal_pending |= stage == "CONFIRMATION"
            protected = max(protected, {"GOAL": 0, "CONFIRMATION": 1, "SCREENING": 2}[stage])
        ready.append(args)
    work[:] = ready


def parent_sources(host, task, progress, inputs):
    """Page the selected submission for design only, within the existing request limit."""
    from .agent_aci import EmbeddedInput, canonical_json
    key = task.key
    source = host.verification.source(key.run_id, progress["experiment_id"])
    if source is None:
        return ()
    spec, _, owner, _, validated = source
    if (owner.role, owner.component_id, spec["hypothesis_id"]) != (
            key.expert_slot, key.component_id, progress["hypothesis_id"]):
        raise ValueError("selected stage source differs from the admitted parent")
    # Never mount another chain's checkout, or inline a transcript or generated data.
    # Use the same read-only source pages as the verifier. Binary files remain in
    # the original capture and the normal reuse path for published work stays explicit.
    files = {}
    for path, data in validated.workspace_files.items():
        try:
            files[path] = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
    if not files:
        return ()
    data = canonical_json(files)
    if len(data) + sum(len(item.content_bytes()) for item in inputs) > 4 * 1024 * 1024:
        return ()
    return (EmbeddedInput.from_bytes(task.command_id + "--parent--implementation-source", "application/json", data),)


def guide_stage(result, kind, progress):
    result["stage_transition"] = progress
    if not all(result["budget"]["remaining"].values()):
        result["instructions"] = ("Preserve the successful LOCAL result. Close with existing evidence, "
            "identify the missing next stage and do not claim that the shared goal has been met.")
        return
    if progress.get("screening_experiment_id"):
        result.update(next_action="repair_confirmation_before_launch", instructions=(
            "The selected SCREENING succeeded. Its CONFIRMATION stopped before launch. Keep the screening "
            "evidence and repair the missing integration. Use REVISE_NEXT_CYCLE for another attempt. "
            "Propose one child of the blocked hypothesis, preserving method_family_id and copying "
            "repair_measurement exactly. Use screening_experiment_id for compatible published inputs via "
            "reuse_experiments and HYPOLOOM_REUSE_INPUTS. The blocked experiment has source only. "
            "Check all bindings on the formal path. Never assume the fresh output directory contains old "
            "scores. Do not repeat SCREENING, count old observations as fresh or access test data."))
        return
    if progress.get("confirmed_experiment_id"):
        result.update(next_action="repair_goal_before_launch",
            instructions="The retained GOAL implementation stopped before launch. Its parent passed LOCAL "
            "confirmation. Preserve that evidence and the frozen method, inputs and assessment. After an "
            "explicit REVISE_NEXT_CYCLE, use one child of the blocked hypothesis with the same method_family_id "
            "and measurement=null. Reuse the prior reading and submitted sources. Fix only the reported integration "
            "gap and verify it on public data. No test access, selection or parameter changes during repair. "
            "Terminate if the method cannot be preserved.")
        result.pop("local_submission", None)
        return
    if kind == "RESULT_ANALYSIS":
        result["instructions"] = ("Return COMPLETE. The local stage succeeded. Preserve the measured tip for "
            "adjudication. A different evidence plan needs a child hypothesis in the next cycle.")
    elif kind == "HYPOTHESIS_UPDATE":
        if result.get("require_staged_goal") and progress["next_stage"] == "GOAL":
            result.update(next_action="review_goal_readiness", instructions=(
                "The selected LOCAL confirmation passed. GOAL has NOT started. Only REVISE_NEXT_CYCLE "
                "keeps this expert available to propose a GOAL child or gather missing validation evidence. "
                "Use it if any such work remains viable. Verify the Profile's promotion criteria first. "
                "TERMINATE_LINEAGE cancels that work for this lineage. Use validation_prerequisites_unmet "
                "only for a concrete scientific disqualification and cite the failed requirement and evidence "
                "in the summary. Finishing LOCAL or lacking test scores is not a disqualification."))
            return
        result["instructions"] = ("Use REVISE_NEXT_CYCLE to advance the selected method if scientifically justified "
            "and within budget. Explain any remaining prerequisites. Scientific termination remains available.")
    elif kind == "HYPOTHESIS_PROPOSAL":
        result["instructions"] = ("Keep the selected implementation and settings. Include a child with CONFIRMATION "
            "evidence on additional units or replicates. After successful confirmation, propose a GOAL child "
            "with measurement=null only when all validation prerequisites hold. Otherwise extend confirmation. "
            "Never use held-out scores to select a method.")
        if progress.get("literature_attempt_id"):
            result["instructions"] = ("Confirm only the selected screening result. Reuse the prior literature, "
                "method, controls and accepted implementation. FORWARD specifies only the additional observations. "
                "BACKWARD checks threats to comparability. SYNTHESIS returns one CONFIRMATION child. "
                "Keep the original thresholds and required independent tests. No new search or retuning.")
    else:
        result["instructions"] = ("Reuse the selected implementation. Use reuse_experiments for compatible work "
            "and only credit fresh evidence under the child's protocol. Keep validation separate from held-out "
            "inputs. GOAL needs the shared evaluator.")
    if all(result["budget"]["remaining"].values()):
        result["next_action"] = {"RESULT_ANALYSIS": "complete_local_stage", "HYPOTHESIS_UPDATE": "review_for_next_cycle"
                                 }.get(kind, "prepare_" + progress["next_stage"].lower())
        window = result.get("time_budget")
        if window and (seconds := progress.get("seconds_per_observation")):
            progress["estimated_observation_capacity"] = math.floor(window["training_seconds"] / seconds)
            result["instructions"] += (" Before freezing confirmation, compare units times replicates with "
                "estimated_observation_capacity at the parent's throughput. Leave time for design and submission. "
                "Preserve controls, protocol requirements and the full shared evaluation.")
        if window and (timing := progress.get("timing")):
            result["instructions"] += (" Review the per-observation projection for changes in hardware, workload, "
                "fixed costs and reusable results. Comparable confirmation defaults to projected_seconds. "
                "For changes, supply estimated_runtime_seconds and explain deviations beyond a factor of two "
                "in runtime_estimate_basis. Reuse the selected training and checkpoint paths. Implement only "
                "the additional observations and their validation. Do not rescore the screening seeds as fresh evidence.")
            if timing["projected_seconds"] > window["training_seconds"]:
                result["next_action"] = "check_runtime_before_submission"


def validate_successor(progress, hypotheses):
    """The first preregistration freezes a predicate. Changing it needs a new child."""
    from .agent_aci import AgentACIError
    if progress.get("screening_experiment_id"):
        if (len(hypotheses) != 1 or hypotheses[0].parent_hypothesis_id != progress["hypothesis_id"]
                or hypotheses[0].method_family_id != progress["method_family_id"]
                or hypotheses[0].measurement is None
                or hypotheses[0].measurement.to_dict() != progress["repair_measurement"]):
            raise AgentACIError("invalid_candidate", "Confirmation repair requires one child of the blocked "
                                "hypothesis with unchanged method_family_id and repair_measurement. "
                                "Do not repeat SCREENING or skip to GOAL.")
        return
    if progress.get("confirmed_experiment_id"):
        if (len(hypotheses) != 1 or hypotheses[0].parent_hypothesis_id != progress["hypothesis_id"]
                or hypotheses[0].method_family_id != progress["method_family_id"]
                or hypotheses[0].measurement is not None):
            raise AgentACIError("invalid_candidate", "GOAL repair needs one child of the blocked hypothesis "
                                "with the same method_family_id and measurement=null.")
        return
    if progress.get("literature_attempt_id") and len(hypotheses) != 1:
        raise AgentACIError("invalid_candidate", "The confirmation using prior literature requires exactly one child.")
    prior = progress["evidence"]
    advances = False
    for child in hypotheses:
        if child.parent_hypothesis_id != progress["hypothesis_id"]:
            continue
        if child.measurement is None:
            if progress["next_stage"] != "GOAL":
                raise AgentACIError("invalid_candidate", "A selected screening result needs CONFIRMATION before GOAL.")
            advances = True
            continue
        evidence = child.measurement.evidence
        if evidence is not None and evidence.stage == "CONFIRMATION":
            if not (set(evidence.units).difference(prior["units"])
                    or set(evidence.replicates).difference(prior.get("replicates", ()))):
                raise AgentACIError("invalid_candidate", "CONFIRMATION requires additional units or replicates.")
            advances = True
    if advances:
        return
    goal = (" or a GOAL child with measurement=null when validation is complete"
            if progress["next_stage"] == "GOAL" else "")
    raise AgentACIError("invalid_candidate", "Include a child of the selected successful hypothesis with "
        "measurement.evidence.stage=CONFIRMATION and additional units or replicates" + goal + ".")


def validate_stage_scope(request, scope, argv, parser_argv):
    from .agent_aci import AgentACIError
    config = _expert_config(request)
    flow = config.get("dynamic_workflow", {})
    transition = flow.get("stage_transition")
    if transition:
        expected = "GOAL" if transition["next_stage"] == "GOAL" else "LOCAL"
        if scope != expected:
            raise AgentACIError("invalid_candidate", f"This child requires evaluation_scope={expected}.")
    if not flow.get("require_staged_goal"):
        return
    if not transition and scope != "LOCAL":
        raise AgentACIError("invalid_candidate", "Start with evaluation_scope=LOCAL and a development entrypoint. "
                           "GOAL requires the selected successful confirmation.")
    if scope == "LOCAL" and argv:
        import posixpath
        def command(args):
            if len(args) < 2:
                return tuple(args)
            return (args[0], posixpath.normpath(posixpath.join("/input", args[1])), *args[2:])
        execution = command(argv)
        if parser_argv and execution == command(parser_argv):
            raise AgentACIError("invalid_candidate", "The LOCAL command must run the actual experiment and write raw "
                               "evidence. Use a different invocation from the measurement parser.")
        goal = config.get("goal_preflight")
        if goal and len(execution) >= 2 and execution[1] == "/input/" + goal["path"]:
            raise AgentACIError("invalid_candidate", "The GOAL entrypoint is reserved for frozen evaluation. "
                               "Supply the LOCAL training or validation script and its development sample.")
