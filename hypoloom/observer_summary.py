"""Disposable numerical read projections over the existing run evidence.

No counter is persisted. Attempts identify retries, facts identify scientific
objects, and ordinary accepted plugin Git supplies native skill entrypoints.
"""
from __future__ import annotations

import base64
import binascii
import json
import math
import os
import stat
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from .diagnostics import recovery_summary

_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}


def institutional_history(log_path, run_id, *, max_bytes=1024 * 1024):
    """Bounded read of existing best-effort events, never a download ledger."""
    unknown = {"state": "unknown", "document_verified": {}}
    if not isinstance(log_path, str) or not Path(log_path).is_absolute():
        return unknown
    try:
        descriptor = os.open(log_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode):
                return unknown
            start = max(0, info.st_size - max_bytes)
            handle.seek(start)
            data = handle.read(max_bytes)
        if start:
            data = data.partition(b"\n")[2]
        counts = Counter()
        for line in data.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if not isinstance(event, dict) or event.get("run_id") != run_id or event.get("type") != "literature_access":
                continue
            payload = event.get("payload")
            if (isinstance(payload, dict) and payload.get("to") == "available"
                    and payload.get("reason_code") == "document_verified" and isinstance(payload.get("provider"), str)):
                counts[payload["provider"]] += 1
        return {"state": "observed", "tail_only": bool(start), "document_verified": dict(counts)}
    except (OSError, ValueError):
        return unknown


def _payload(row):
    return row["payload"] if "payload" in row else json.loads(row.get("payload_json") or "{}")


def _time(value):
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            result = float(value)
        else:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            result = (parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp()
        return result if math.isfinite(result) else None
    except (ValueError, OverflowError):
        return None


def _observation(row):
    observation = row.get("observation")
    return json.loads(row.get("observation_json") or "{}") if observation is None else observation


def _agents(attempts):
    for row in attempts:
        if row.get("kind") != "AGENT":
            continue
        observation = _observation(row)
        yield row, observation, observation.get("request", {})


@lru_cache(maxsize=128)
def _packet_papers(encoded):
    """Parse immutable packet bytes once; do not retain entire session archives."""
    packet = json.loads(base64.b64decode(encoded, validate=True))
    papers = packet["papers"]
    if not isinstance(papers, list) or any(not isinstance(paper, dict)
            or not isinstance(paper.get("bibliographic_identity"), str)
            or not paper["bibliographic_identity"]
            or paper.get("retrieval_disposition") not in {"RETRIEVED", "PDF_UNAVAILABLE"}
            for paper in papers):
        raise ValueError("literature packet lacks recorded bibliographic evidence")
    return papers


def literature_catalog(state_root: str | Path, run_id: str, attempts) -> dict[str, Any]:
    """Exact bibliography identities and PDF availability, never paper reads.

    The root is intentionally unused: packet bytes already belong to the frozen
    request. Missing old packet evidence remains distinguishable from no work.
    """
    papers, unavailable = {}, []
    for row, observation, request in _agents(attempts):
        if row.get("run_id", run_id) != run_id:
            continue
        role = request.get("role")
        preflight = observation.get("preflight_diagnostics")
        recorded_downloads = preflight.get("literature_download_trace", ()) if isinstance(preflight, dict) else ()
        downloads = {entry.get("bibliographic_identity"): entry for entry in recorded_downloads[:128]
            if isinstance(entry, dict) and isinstance(entry.get("bibliographic_identity"), str)} if isinstance(recorded_downloads, (list, tuple)) else {}
        inputs = [item for item in request.get("input_artifacts", ())
            if str(item.get("ref", "")).endswith("--literature-packet")]
        task = request.get("task_context") or {}
        key = task.get("key") or {}
        expects_packet = request.get("command") == "GROUNDING" or (
            request.get("command") == "LITERATURE_REVIEW" and key.get("subkind", "MAIN") == "MAIN"
            and task.get("request_kind") != "GROUNDING_QUERY_PLAN")
        if expects_packet and not inputs and observation.get("failure_stage") != "literature_retrieval":
            unavailable.append({"attempt_id": row["attempt_id"], "role": role})
        for item in inputs:
            try:
                found = _packet_papers(item["content_base64"])
            except (KeyError, TypeError, ValueError, binascii.Error):
                unavailable.append({"attempt_id": row["attempt_id"], "role": role})
                continue
            for paper in found:
                identity = paper["bibliographic_identity"]
                if identity not in papers:
                    papers[identity] = {**deepcopy(paper), "roles": set(), "pdf_available_roles": set(),
                        "source_attempt_ids": set(), "download_attempts": []}
                current = papers[identity]
                current["roles"].add(role)
                current["source_attempt_ids"].add(row["attempt_id"])
                download = downloads.get(identity)
                if download is not None and isinstance(download.get("events"), list):
                    events = [{name: value for name, value in event.items()
                        if name in {"stage", "outcome", "source_host", "failure_code", "http_status"}
                        and (value is None or type(value) is int or isinstance(value, str) and len(value) <= 256)}
                        for event in download["events"][:64] if isinstance(event, dict)]
                    current["download_attempts"].append({"attempt_id": row["attempt_id"], "role": role,
                        "retrieval_disposition": paper["retrieval_disposition"], "events": events})
                if paper["retrieval_disposition"] == "RETRIEVED":
                    current["pdf_available_roles"].add(role)
                    # Preserve available extracted evidence if an earlier packet
                    # had metadata only for this exact bibliographic identity.
                    current.update(deepcopy(paper))
    values = []
    for identity in sorted(papers):
        paper = papers[identity]
        values.append({**paper, "download_coverage": "recorded" if paper["download_attempts"] else "unknown",
            **{name: sorted(paper[name], key=lambda item: str(item))
            for name in ("roles", "pdf_available_roles", "source_attempt_ids")}})
    return {"papers": values, "coverage": "partial" if unavailable and values else "unavailable" if unavailable else "complete",
        "unavailable_attempt_ids": sorted({item["attempt_id"] for item in unavailable}), "unavailable": unavailable}


def _literature_counts(catalog, role=None):
    papers = [item for item in catalog["papers"] if role is None or role in item["roles"]]
    missing = any(role is None or item["role"] == role for item in catalog["unavailable"])
    coverage = "partial" if missing and papers else "unavailable" if missing else "complete"
    return {"retrieved": None if coverage == "unavailable" else len(papers),
        "pdf_available": None if coverage == "unavailable" else sum(
            bool(item["pdf_available_roles"]) if role is None else role in item["pdf_available_roles"] for item in papers),
        "coverage": coverage}


def _skill_counts(catalog, role=None):
    # Versions are intentionally visible in detail: parallel bound commits can
    # differ. A skill's role/name is counted once across those current versions.
    skills = [item for item in catalog["skills"] if item.get("current", True)
        and (role is None or item["role"] == role)]
    versions = [item for item in catalog["versions"] if item.get("current", True)
        and (role is None or item["role"] == role)]
    unavailable = not versions or any(not item.get("available", False) for item in versions)
    coverage = "partial" if unavailable and skills else "unavailable" if unavailable else "complete"
    return {"count": None if coverage == "unavailable" else len({(item["role"], item["name"]) for item in skills}),
        "coverage": coverage}


def _logical_stages(agents, observed_at, state_root, run_id, final_failure_ids=(), scopes=None):
    from .agent_budget import cost_summary, fold_agent_attempts
    from .provider_observation import read_exchanges, summarize_exchanges

    grouped = defaultdict(list)
    for row, observation, request in agents:
        identity = request.get("command_id") or row.get("command_id") or row["attempt_id"]
        grouped[(request.get("role"), identity)].append((row, observation, request))
    stages = []
    for (role, command_id), records in grouped.items():
        from .context_observation import attempt_order
        row, observation, request = max(records, key=lambda item: attempt_order(
            {**item[0], "started_at": _time(item[0].get("started_at")) or 0}, item[2]))
        task = request.get("task_context") or {}
        key = task.get("key") or {}
        start = _time(row.get("started_at"))
        finish = observed_at if row.get("state") == "OPEN" else _time(row.get("ended_at"))
        charges = fold_agent_attempts((record for record, _, _ in records),
            _observations={record['attempt_id']: value for record, value, _ in records})
        failed = {record["attempt_id"] for record, _, _ in records
            if record.get("state") == "CLOSED" and record.get("terminal_reason") in {"FAILED", "LOST", "TIMED_OUT"}}
        reserved = [charge for charge in charges if charge.source == "declared"]
        reported = [c for c in charges if c.source not in ("pre_model", "rejected", "declared") and c.tokens is not None]
        efficiency = {
            "reported_attempts": len(reported),
            "pre_model_attempts": sum(c.source == "pre_model" for c in charges),
            "open_reserved_tokens": sum(c.tokens or 0 for c in reserved if c.state == "OPEN"),
            "unknown_closed_reserved_tokens": sum(c.tokens or 0 for c in reserved if c.state == "CLOSED"),
            "over_target_attempts": sum(c.tokens > c.budget["max_tokens"] for c in reported
                                        if c.budget and type(c.budget.get("max_tokens")) is int),
        }
        unknown_ids = {charge.attempt_id for charge in reserved}
        observed_unsettled = 0
        for record, value, _ in records:
            if record["attempt_id"] not in unknown_ids:
                continue
            diagnostics = value.get("diagnostics")
            diagnostics = diagnostics if isinstance(diagnostics, dict) else {}
            observed = diagnostics.get("provider_observed_usage")
            if not isinstance(observed, dict):
                # Old retained calls have no aggregate. Read their existing
                # capture only; no settlement or rewriting of run state.
                observed = summarize_exchanges(read_exchanges(
                    state_root / "diagnostics" / "agents" / run_id / record["attempt_id"] / "provider"))
            tokens = observed.get("total_tokens")
            if type(tokens) is int and tokens >= 0:
                observed_unsettled += tokens
        accounting = {**cost_summary(charges, failed),
            "unknown_closed_attempts": sum(item.state == "CLOSED" for item in reserved),
            "open_attempts": sum(item.state == "OPEN" for item in charges),
            "reported_tokens": sum(item.tokens for item in charges if item.source != "declared" and item.tokens is not None),
            "failed_reported_tokens": sum(item.tokens for item in charges if item.source != "declared" and item.tokens is not None and item.attempt_id in failed),
            "observed_unsettled_tokens": observed_unsettled,
            "reserved_tokens": sum(item.tokens for item in reserved if item.tokens is not None),
            "unavailable_token_attempts": sum(item.tokens is None for item in charges)}
        diagnostics = observation.get("diagnostics") or {}
        from .context_observation import recovery_metrics
        context_cost = recovery_metrics(records, charges)
        reason = (diagnostics.get("provider_failure") or {}).get("code") or observation.get("failure_code")
        final_failure = row["attempt_id"] in final_failure_ids
        from .context_management import CONTEXT_FAILURES
        rebuilding = row.get("state") == "OPEN" and request.get("schema_version", 0) >= 24 and any(
            (value.get("diagnostics", {}).get("provider_failure") or {}).get("code") in CONTEXT_FAILURES
            for record, value, _ in records if record["attempt_id"] != row["attempt_id"])
        stages.append({"role": role, **(scopes or {}).get(row["attempt_id"], {}),
            "node": task.get("request_kind") or request.get("command"), "subkind": key.get("subkind"),
            "chain": key.get("chain"), "component_id": key.get("component_id", request.get("component_id")),
            "cycle": key.get("cycle", task.get("cycle")), "experiment_ordinal": key.get("experiment_ordinal"),
            "state": row.get("state"), "terminal_reason": row.get("terminal_reason"),
            "attempt_id": row["attempt_id"], "command_id": command_id, "attempts": len(records),
            "failed_attempts": len(failed), "accounting": accounting, "token_efficiency": efficiency,
            "context_recovery": context_cost,
            "failure_code": reason, "failure_stage": observation.get("failure_stage"),
            "operational_status": "rebuilding_context" if rebuilding else "recovery_exhausted" if final_failure else None,
            "recovery_summary": recovery_summary(observation) if final_failure else None,
            "recovery_note": ("Initial request exceeds the local working allowance at minimum inline load. Change input/runtime limits for a new run; unchanged retries cannot help."
                if (diagnostics.get("provider_failure") or {}).get("recovery_action") == "input_reconfiguration_required"
                else "Automatic recovery ended for this node. API retry does not reopen it; required scientific acceptance still applies.") if final_failure else None,
            "context": diagnostics.get("context"),
            "started_at": start, "ended_at": _time(row.get("ended_at")),
            "elapsed_seconds": None if start is None or finish is None else max(0.0, finish - start)})
    return sorted(stages, key=lambda item: (item["started_at"] or 0, item["attempt_id"]))


def _token_accounting(stages):
    # All logical commands, including retries and earlier cycles; never just the
    # currently visible stages. The existing admission fold supplies the values.
    return {key: sum(stage["accounting"][key] for stage in stages) for key in (
        "reported_tokens", "failed_reported_tokens", "observed_unsettled_tokens", "reserved_tokens", "unknown_closed_attempts", "open_attempts",
        "unavailable_token_attempts")}


def research_efficiency(agents, experiments, elapsed):
    from .agent_budget import confirmed_login_failure
    from .provider_observation import measured_usage
    wire, by_stage, by_model, by_role = Counter(), defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    shadow = 0
    for row, observation, request in agents:
        usage = ({"pre_model_attempts": 1} if row.get("state") == "CLOSED" and confirmed_login_failure(observation)
                 else measured_usage(observation))
        wire.update(usage)
        by_stage[request.get("command") or "unknown"].update(usage)
        by_model[request.get("required_model_identity") or "unknown"].update(usage)
        by_role[request.get("role") or "unknown"].update(usage)
        shadow += bool((observation.get("design_checkpoint") or {}).get("would_pause"))
    scopes = {s: {"preregistered": 0, "comparable": 0} for s in ("LOCAL", "GOAL")}
    for record in experiments.values():
        if not record.get("preregistered"):
            continue
        group = scopes.setdefault(record["evaluation_scope"], {"preregistered": 0, "comparable": 0})
        group["preregistered"] += 1
        group["comparable"] += record.get("outcome") in ("SUCCESS", "CLEAN_REFUTATION")
    for group in scopes.values():
        group["comparable_per_hour"] = group["comparable"] * 3600 / elapsed if elapsed else None
    count = sum(g["comparable"] for g in scopes.values())
    fresh = wire["uncached_input_tokens"] + wire["output_tokens"]
    return {"measured_usage": dict(wire),
            "by_stage": {stage: dict(counts) for stage, counts in by_stage.items()},
            "by_role": {role: dict(counts) for role, counts in by_role.items()},
            "by_requested_model": {model: dict(counts) for model, counts in by_model.items()},
            "design_repeated_failures": shadow, "outcomes": scopes, "elapsed_seconds": elapsed,
            "measured_uncached_input_plus_output_per_comparable": fresh / count if count and wire["completed_requests"] else None}


def _stage_accounting(stages):
    groups = defaultdict(list)
    for stage in stages:
        groups[(stage["node"], stage.get("verification_phase") or stage["subkind"])].append(stage)
    return [{"node": node, "subkind": subkind, "accounting": _token_accounting(selected),
             "efficiency": {key: sum(stage["token_efficiency"][key] for stage in selected)
                            for key in selected[0]["token_efficiency"]},
             "context_recovery": _context_accounting(selected)}
            for (node, subkind), selected in sorted(groups.items(), key=lambda item: (item[0][0] or "", item[0][1] or ""))]


def _context_accounting(stages):
    from .context_observation import recovery_totals
    return recovery_totals(stages)


def _current_activity(stages, processes, observed_at):
    opened = [stage for stage in stages if stage["state"] == "OPEN"]
    for row in processes:
        if row.get("state") != "OPEN":
            continue
        start = _time(row.get("started_at"))
        opened.append({"node": "EXPERIMENT_EXECUTION", "kind": "PROCESS", "state": "OPEN",
            "attempt_id": row["attempt_id"], "experiment_id": row.get("experiment_id") or row.get("workflow_id"),
            "started_at": start, "elapsed_seconds": None if start is None or observed_at is None
                else max(0.0, observed_at - start)})
    # An executing job is current work even between Agent calls. With no OPEN
    # work show only the latest recorded cycle, not a stale stage from every cycle.
    if opened:
        return opened
    cycle = max((stage["cycle"] or 0 for stage in stages), default=0)
    return _visible_stages([stage for stage in stages if (stage["cycle"] or 0) == cycle])


def _host_observation(state_root, run_id=None):
    """Historical diagnostics are not evidence that a Host is alive or dead."""
    from .diagnostics import bounded_diagnostic_text

    latest = None
    try:
        with (Path(state_root) / "diagnostics/host.jsonl").open("rb") as source:
            source.seek(0, 2)
            source.seek(max(0, source.tell() - 65536))
            lines = source.read(65536).splitlines()
        for line in reversed(lines):
            try:
                record = json.loads(line)
            except (ValueError, UnicodeDecodeError):
                continue
            if not isinstance(record, dict) or record.get("kind") != "host_exception":
                continue
            if run_id is not None and record.get("run_id") not in (run_id, None):
                continue
            latest = {key: bounded_diagnostic_text(record.get(key))
                for key in ("timestamp", "stage", "exception_type")}
            latest["stage"] = bounded_diagnostic_text(record.get("phase", record.get("stage")))
            for key in ("scope", "run_id", "experiment_id", "command_id", "command", "failed_phase", "revision", "host_generation"):
                if key in record: latest[key] = bounded_diagnostic_text(str(record[key]))
            latest["evidence"] = "diagnostics/host.jsonl"
            break
    except OSError:
        pass
    import fcntl
    import os
    import stat

    root = Path(state_root)
    lock_state = "unknown"
    try:
        descriptor = os.open(root / "controller.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if stat.S_ISREG(os.fstat(descriptor).st_mode):
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    lock_state = "held"
                else:
                    lock_state = "unheld"
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)
    except FileNotFoundError:
        lock_state = "missing"
    except OSError:
        pass
    try:
        socket_state = "present" if stat.S_ISSOCK((root / "control.sock").lstat().st_mode) else "invalid"
    except FileNotFoundError:
        socket_state = "missing"
    except OSError:
        socket_state = "unknown"
    absent = lock_state in {"missing", "unheld"} and socket_state == "missing"
    return {"availability": "absent" if absent else "unconfirmed", "last_recorded_exception": latest,
        "lock": lock_state, "control_socket": socket_state}


def _evolutions(agents, role=None):
    records = [(row, observation, request) for row, observation, request in agents
        if request.get("command") == "SELF_EVOLVE" and (role is None or request.get("role") == role)]
    completed, changed = set(), set()
    failed, unknown_update = 0, False
    for row, observation, request in records:
        if row.get("state") != "CLOSED":
            continue
        identity = request.get("command_id") or row.get("command_id") or row["attempt_id"]
        if row.get("terminal_reason") == "SUCCEEDED":
            completed.add(identity)
            update = observation.get("plugin_update") or {}
            if not update.get("commit") or not update.get("base_commit"):
                unknown_update = True
            elif update["commit"] != update["base_commit"]:
                changed.add(identity)
        elif row.get("terminal_reason") in {"FAILED", "LOST", "TIMED_OUT"}:
            failed += 1
    return {"completed": len(completed), "changed": None if unknown_update else len(changed), "failed": failed}


def _interactions(transitions):
    leaders, debates = {}, {}
    for row in transitions:
        if row.get("workflow_kind") != "RUN":
            continue
        event = _payload(row).get("expert_interaction") or {}
        action = event.get("action", "")
        if action.startswith("leader_"):
            identity, target = event.get("source_attempt_id"), leaders
        elif action.startswith("debate_"):
            identity, target = event.get("debate_id"), debates
        else:
            continue
        if not identity:
            continue
        current = target.setdefault(identity, {"roles": set(), "started": False, "state": "selected"})
        if leader := event.get("leader"):
            if leader.get("role"):
                current["roles"].add(leader["role"])
        debate = event.get("proposal", {}).get("debate")
        participants = event.get("participants") or (debate.get("participants", []) if debate is not None else [])
        for participant in participants:
            scope = participant.get("participant", participant).get("scope", {})
            if scope.get("role"):
                current["roles"].add(scope["role"])
        if action in {"leader_round_started", "debate_started"}:
            current.update(started=True, state="active")
        elif action in {"leader_round_finished", "debate_restarts_finished"}:
            current["state"] = "failed" if event.get("terminal_reason") == "AGENT_FINAL_FAILURE" else "completed"
        elif action in {"leader_aborted", "debate_aborted"}:
            current["state"] = "aborted"
        elif action in {"leader_failed", "debate_failed"}:
            current["state"] = "failed"
        elif action == "leader_not_started":
            current["state"] = "not_started"
        # A debate verdict can still require designated restart work. Keep its
        # observed active status until restarts-finished or a recorded abort.
    return leaders, debates


def _interaction_counts(records, role=None):
    values = [item for item in records.values() if role is None or role in item["roles"]]
    return {"started": sum(item["started"] for item in values),
        **{name: sum(item["state"] == name for item in values) for name in ("active", "completed", "failed", "aborted")}}


def _experiment_records(facts, transitions, agents, experts):
    owners, hypotheses, experiments = {}, {}, {}
    for expert in experts:
        for component in expert.get("owned_component_ids", ()):
            owners[component] = expert["role"]
    for row in facts:
        payload = _payload(row)
        if row["fact_type"] == "HypothesisProposed":
            hypotheses[payload["hypothesis_id"]] = payload.get("proposer_role")
    for row in transitions:
        if row.get("workflow_kind") == "EXPERIMENT":
            payload = _payload(row)
            record = experiments.setdefault(row["workflow_id"], {})
            record["state"] = row["state"]
            if row.get("revision") == 1:
                record.update(execution_node_command_id=payload.get("execution_node_command_id"),
                    submitted_at=_time(row.get("created_at")))
            if row.get("command_type") == "CREATE_EXPERIMENT" and payload.get("chain") is not None:
                record["chain_identity"] = (payload.get("component_id"), payload.get("expert_cycle"), payload["chain"])
            role = payload.get("role") or payload.get("proposer_role") or owners.get(payload.get("component_id"))
            if role:
                record["role"] = role
    for row in facts:
        payload = _payload(row)
        if row["fact_type"] not in {"ExperimentPreregistered", "CanonicalOutcomeAccepted"}:
            continue
        record = experiments.setdefault(payload["experiment_id"], {})
        if row["fact_type"] == "ExperimentPreregistered":
            record["execution_id"] = payload.get("execution_id")
            record["preregistered"] = True
            record["evaluation_scope"] = (payload.get("goal_evaluation") or {}).get("scope") or "UNSPECIFIED"
            record["role"] = hypotheses.get(payload.get("hypothesis_id")) or owners.get(payload.get("component_id"))
        else:
            record["outcome"] = payload.get("outcome")
    for row, _, request in agents:
        if row.get("experiment_id") in experiments:
            record = experiments[row["experiment_id"]]
            if not record.get("role"):
                record["role"] = request.get("role")
    return experiments


def _experiment_counts(records, role=None):
    values = [item for item in records.values() if role is None or item.get("role") == role]
    return {"total": len(values), "states": dict(Counter(item.get("state") or "UNKNOWN" for item in values)),
        "outcomes": dict(Counter(item["outcome"] for item in values if item.get("outcome")))}


def _first_experiment_start(attempts, experiments):
    starts = []
    for row in attempts:
        execution = experiments.get(row.get("experiment_id"), {}).get("execution_id")
        if (row.get("kind") == "PROCESS" and row.get("process_group_id") and execution
                and row.get("execution_id") == execution and (at := _time(row.get("started_at"))) is not None):
            starts.append(at)
    return min(starts, default=None)


def _chains(nodes, stages):
    grouped = {}
    for node in nodes:
        identity = (node.get("component_id"), node.get("cycle"), node.get("chain"))
        # Legacy accepted hypotheses have no recorded chain identity. Do not
        # manufacture one from a display position or a hypothesis ID.
        if identity[2] is None:
            continue
        group = grouped.setdefault(identity, {"component_id": identity[0], "cycle": identity[1],
            "chain": identity[2], "nodes": [], "stages": []})
        group["nodes"].append({"hypothesis_id": node["hypothesis_id"], "assessment": node.get("assessment"),
            "pruned": node.get("state") == "PRUNED" or bool(node.get("pruned_by"))})
    for stage in stages:
        identity = (stage["component_id"], stage["cycle"], stage["chain"])
        if identity[2] is None:
            continue
        group = grouped.setdefault(identity, {"component_id": identity[0], "cycle": identity[1],
            "chain": identity[2], "nodes": [], "stages": []})
        group["stages"].append(stage)
    return sorted(grouped.values(), key=lambda item: (str(item["component_id"]), item["cycle"] or 0, str(item["chain"])))


def _visible_stages(stages):
    opened = [item for item in stages if item["state"] == "OPEN"]
    if opened:
        return opened
    latest = {}
    for stage in stages:
        latest[(stage["component_id"], stage["chain"])] = stage
    return list(latest.values())


def _chain_coverage(nodes, stages, chains):
    missing = any(node.get("chain") is None for node in nodes) or any(
        stage["chain"] is None and stage["node"] in {
            "EXPERIMENT_DESIGN_IMPLEMENT", "EXPERIMENT_EXECUTION", "RESULT_ANALYSIS"}
        for stage in stages)
    return "partial" if missing and chains else "unavailable" if missing else "complete"


def _parallel_activity(role, agents, stages, nodes, commands, contract, run_active, reliability, scopes):
    from .agent_budget import agent_attempts_exhausted
    from .paper_reading import reading_state
    from .observer_details import decode_embedded_content
    from .expert_batch import batch_limits

    by_id = {row["attempt_id"]: row for row, _, _ in agents}
    by_command = defaultdict(list)
    for row, _, request in agents:
        by_command[request.get("command_id", row.get("command_id"))].append(row)
    commands = [(row["command_id"], json.loads(row["request_json"])) for row in commands]
    cancelled = {value["cancel_paper_reading"] for _, value in commands if "cancel_paper_reading" in value}
    readers = []
    for command_id, value in commands:
        job = value.get("paper_reading")
        parent_scope = scopes.get((job or {}).get("parent_attempt_id"), {})
        if job is None or parent_scope.get("task_scope") != "expert" or parent_scope.get("owner_role") != role: continue
        rows = sorted(by_command[command_id], key=lambda row: row.get("attempt_ordinal", 0))
        parent = by_id.get(job["parent_attempt_id"])
        budget = contract.get("budget", {})
        # Legacy missing retry limits are unknown; do not guess Host defaults.
        exhausted = (agent_attempts_exhausted(contract, rows, model_fallback=1, infrastructure_fallback=1)
            if all(budget.get(key) is not None for key in ("max_retries", "max_infrastructure_retries")) else None)
        status = reading_state(rows, cancelled=command_id in cancelled, run_active=run_active,
            parent_active=parent is not None and parent["state"] == "OPEN", exhausted=exhausted)
        readers.append({"command_id": command_id, "status": status, "attempts": len(rows)})
    traces = [attempt["trace"] for node in reliability for attempt in node["attempts"]]
    calls = {key: sum(trace.get("reading_calls", {}).get(key, 0) for trace in traces)
             for key in ("calls", "rejected", "unanswered")}
    calls["unknown_attempts"] = sum(trace.get("coverage") != "complete" for trace in traces)
    calls["observed_wait_reasons"] = sorted({trace["reading_calls"]["last_wait_reason"] for trace in traces
        if trace.get("reading_calls", {}).get("last_wait_reason") is not None})
    cycles = {}
    for stage in stages:
        if stage["component_id"] is not None and stage["cycle"] is not None:
            cycles[stage["component_id"]] = max(cycles.get(stage["component_id"], 0), stage["cycle"])
    proposals = [stage for stage in stages if stage["cycle"] == cycles.get(stage["component_id"])
        and stage["node"] == "HYPOTHESIS_PROPOSAL"]
    limits = {}
    for _, _, request in agents:
        key = (request.get("task_context") or {}).get("key") or {}
        if request.get("role") != role or key.get("cycle") is None or key.get("cycle") != cycles.get(request.get("component_id")): continue
        for item in request.get("input_artifacts", ()):
            if str(item.get("ref", "")).endswith("--expert-config"):
                config = decode_embedded_content(item)
                if isinstance(config, str):
                    try: config = json.loads(config)
                    except ValueError: continue
                if isinstance(config, dict):
                    component = request.get("component_id")
                    limits[component] = config.get("effective_max_forks")
    try: chain_limit = batch_limits(contract, role)["parallel_chains"] if contract else None
    except (ValueError, KeyError, TypeError): chain_limit = None
    return {"cycle": max(cycles.values(), default=0), "chain_limit": chain_limit,
        "proposals": [{"component_id": component, "cycle": cycle,
            "accepted_candidates": len([node for node in nodes if node.get("component_id") == component and node.get("cycle") == cycle]),
            "candidate_limit": limits.get(component),
            "stages": [stage for stage in proposals if stage["component_id"] == component]} for component, cycle in sorted(cycles.items())],
        "readers": {"tasks": len(readers), "attempts": sum(item["attempts"] for item in readers),
            "states": {status: sum(item["status"] == status for item in readers)
                       for status in ("queued", "running", "completed", "failed", "cancelled", "unknown")},
            "calls": calls}}


def refresh_summary_clock(summary, run_state, observed_at):
    """Advance display durations without claiming historical evidence is fresh."""
    from copy import deepcopy
    result = deepcopy(summary)
    previous = result.get("clock_observed_at", result.get("observed_at"))
    delta = max(0, observed_at - previous) if type(previous) in (int, float) else 0
    result["clock_observed_at"] = observed_at
    if run_state not in _TERMINAL:
        pause = result.get("research_pause") or {}
        if pause.get("requested"):
            pause["paused_seconds"] += delta
        charged = 0 if pause.get("requested") else delta
        if result.get("elapsed_seconds") is not None: result["elapsed_seconds"] += charged
        if (efficiency := result.get("research_efficiency")) and result.get("elapsed_seconds"):
            efficiency["elapsed_seconds"] = result["elapsed_seconds"]
            for group in efficiency["outcomes"].values():
                group["comparable_per_hour"] = group["comparable"] * 3600 / result["elapsed_seconds"]
        if result.get("remaining_seconds") is not None: result["remaining_seconds"] = max(0, result["remaining_seconds"] - charged)
        if run_state == "WAITING_HUMAN": result["waiting_human_seconds"] += delta
    # Compact views share some stage dictionaries; advance each object once.
    visited = set()
    def advance(value):
        if not isinstance(value, (list, dict)) or id(value) in visited: return
        visited.add(id(value))
        if isinstance(value, list):
            for item in value: advance(item)
            return
        if value.get("state") == "OPEN" and type(value.get("started_at")) in (int, float):
            value["elapsed_seconds"] = max(0, observed_at - value["started_at"])
        if value.get("open_controllers") and value.get("oldest_controller_seconds") is not None:
            value["oldest_controller_seconds"] += delta
        for item in value.values(): advance(item)
    advance(result)
    grounding = result.get("grounding", {})
    if grounding.get("state") == "active" and grounding.get("elapsed_seconds") is not None:
        grounding["elapsed_seconds"] += delta
    return result


def build_run_summary(state_root: str | Path, run_id: str, *, facts, transitions,
                      attempts, experts, graph, observed_at, created_at=None, reading_commands=(),
                      agent_aci_version=None, verification=None) -> dict[str, Any]:
    """Build all-run counts from complete transaction rows, never event pages."""
    from .observer_details import skill_catalog
    from .observer_reliability import build_reliability, reliability_context, summarize_reliability
    from .observer_scope import attempt_scopes, grounding_sharing

    # Decode transaction rows once for all projections and expert subsets. These
    # are disposable local copies; no parsed value is retained across refreshes.
    facts = [{**row, "payload": _payload(row)} for row in facts]
    transitions = [{**row, "payload": _payload(row)} for row in transitions]
    attempts = [{**row, "observation": _observation(row)} if row.get("kind") == "AGENT" else row
        for row in attempts]
    observed = _time(observed_at)
    agents = list(_agents(attempts))
    scopes = attempt_scopes(attempts, reading_commands, include_run_group=True)
    final_failure_ids = {row["payload"].get("attempt_id") for row in transitions if row["payload"].get("agent_final_failure")}
    stages = _logical_stages(agents, observed, state_root, run_id, final_failure_ids, scopes)
    literature = literature_catalog(state_root, run_id, attempts)
    expert_attempts = [row for row in attempts if scopes[row["attempt_id"]]["task_scope"] == "expert"]
    expert_literature = literature_catalog(state_root, run_id, expert_attempts)
    skills = skill_catalog(state_root, run_id, attempts)
    leaders, debates = _interactions(transitions)
    experiments = _experiment_records(facts, transitions, agents, experts)
    run_rows = [row for row in transitions if row.get("workflow_kind") == "RUN"]
    terminal = next((row for row in run_rows if row.get("state") in _TERMINAL), None)
    reliability = build_reliability(state_root, run_id, attempts, **reliability_context(transitions, facts))
    reliability = summarize_reliability([{**node, **scopes[node["attempt_ids"][-1]]} for node in reliability["nodes"]])
    finish = _time(terminal["created_at"]) if terminal else observed
    created = _time(created_at)
    notices = []
    missing = next((row["payload"] for row in run_rows if row["payload"].get("report_missing")), None)
    if terminal and missing:
        from .diagnostics import terminal_diagnostic_summary
        source = missing.get("source_attempt_id")
        failure = next((a["observation"] for a in attempts if a["attempt_id"] == source and a["kind"] == "AGENT"), None)
        if failure:
            reason = terminal_diagnostic_summary(failure) or failure.get("failure_code", "unknown")
            notices.append(f"No final research report. {reason}")
    if created is None:
        first = next((row for row in run_rows if row.get("state") == "CREATED"), None)
        created = _time(first["created_at"]) if first else None
        notices.append("Run creation timestamp unavailable; elapsed time uses the CREATED transition when present.")
    from .research_pause import fold_pause, legacy_holds
    pause = fold_pause(run_rows)
    elapsed = None if created is None or finish is None else max(0.0, finish - created - pause.seconds(finish))
    waiting = 0.0
    for index, row in enumerate(run_rows):
        if row.get("state") != "WAITING_HUMAN":
            continue
        start = _time(row.get("created_at"))
        end = _time(run_rows[index + 1].get("created_at")) if index + 1 < len(run_rows) else finish
        if start is not None and end is not None:
            waiting += max(0.0, min(end, finish) - start)
    goal = next((_payload(row) for row in facts if row["fact_type"] == "GoalDefined"), {})
    from .observer_concurrency import concurrency_projection
    concurrency = concurrency_projection(goal.get("research_contract", {}), attempts, experiments, observed, agent_aci_version)
    hours = goal.get("research_contract", {}).get("budget", {}).get("wallclock_hours")
    remaining = max(0.0, float(hours) * 3600 - elapsed) if isinstance(hours, (int, float)) and elapsed is not None else None
    activity = [_time(row.get("created_at")) for row in (*facts, *transitions)]
    activity.extend(_time(row.get("ended_at") or row.get("started_at")) for row in attempts)
    roles = list(dict.fromkeys([item["role"] for item in experts] + [value["owner_role"] for value in scopes.values() if value["task_scope"] == "expert"]
        + [node.get("proposer_role") for node in graph["nodes"]]))
    roles = [role for role in roles if role is not None]
    stages_by_role, nodes_by_role, reliability_by_role = defaultdict(list), defaultdict(list), defaultdict(list)
    for stage in stages:
        if stage["task_scope"] == "expert":
            stages_by_role[stage["owner_role"]].append(stage)
    for node in graph["nodes"]:
        nodes_by_role[node.get("proposer_role")].append(node)
    for node in reliability["nodes"]:
        ownership = scopes[node["attempt_ids"][-1]]
        if ownership["task_scope"] == "expert":
            reliability_by_role[ownership["owner_role"]].append(node)
    expert_values = []
    for role in roles:
        own_stages = stages_by_role[role]
        nodes = nodes_by_role[role]
        chains = _chains(nodes, own_stages)
        own_activity = [item["ended_at"] or item["started_at"] for item in own_stages]
        hypothesis_ids = {node["hypothesis_id"] for node in nodes}
        experiment_ids = {identity for identity, item in experiments.items() if item.get("role") == role}
        own_processes = [row for row in attempts if row.get("kind") == "PROCESS"
            and (row.get("experiment_id") or row.get("workflow_id")) in experiment_ids]
        active_chains = {(stage["component_id"], stage["cycle"], stage["chain"]) for stage in own_stages
            if stage["state"] == "OPEN" and stage["chain"] is not None}
        active_chains.update(experiments[row.get("experiment_id") or row["workflow_id"]]["chain_identity"]
            for row in own_processes if row["state"] == "OPEN"
            and "chain_identity" in experiments[row.get("experiment_id") or row["workflow_id"]])
        for row in (*facts, *transitions):
            payload = _payload(row)
            if payload.get("task_context", {}).get("kind") == "AUXILIARY" and payload["task_context"].get("expert_slot") is None:
                continue
            if (payload.get("proposer_role") == role or payload.get("role") == role
                    or payload.get("hypothesis_id") in hypothesis_ids
                    or payload.get("experiment_id") in experiment_ids
                    or row.get("workflow_id") in experiment_ids):
                own_activity.append(_time(row.get("created_at")))
        own_activity.extend(_time(row.get("ended_at") or row.get("started_at"))
            for row in attempts if row.get("experiment_id") in experiment_ids)
        expert_values.append({"role": role, "cycle": max((item["cycle"] or 0 for item in own_stages), default=0),
            "execution_wait": concurrency["experts"].get(role, {}),
            "accounting": _token_accounting(own_stages),
            "stage_accounting": _stage_accounting(own_stages),
            "context_recovery": _context_accounting(own_stages),
            "parallel_activity": _parallel_activity(role, agents, own_stages, nodes, reading_commands,
                goal.get("research_contract", {}), bool(run_rows) and run_rows[-1]["state"] == "ACTIVE", reliability_by_role[role], scopes),
            "activity": _current_activity(own_stages, own_processes, observed),
            "reliability": summarize_reliability(reliability_by_role[role],
                include_nodes=False, include_groups=True),
            "stages": _visible_stages(own_stages), "hypotheses": len({item["hypothesis_id"] for item in nodes}),
            "chains": chains, "chain_coverage": _chain_coverage(nodes, own_stages, chains),
            "active_chains": len(active_chains),
            "experiments": _experiment_counts(experiments, role), "literature": _literature_counts(expert_literature, role),
            "skills": _skill_counts(skills, role), "evolutions": _evolutions(list(_agents(expert_attempts)), role),
            "leader": _interaction_counts(leaders, role), "debate": _interaction_counts(debates, role),
            "last_activity_at": max((value for value in own_activity if value is not None), default=None)})
    hypotheses = {_payload(row)["hypothesis_id"] for row in facts if row["fact_type"] == "HypothesisProposed"}
    chain_count = sum(len(item["chains"]) for item in expert_values)
    chain_missing = any(item["chain_coverage"] != "complete" for item in expert_values)
    chain_coverage = "partial" if chain_missing and chain_count else "unavailable" if chain_missing else "complete"
    totals = {"experiments": _experiment_counts(experiments), "hypotheses": len(hypotheses),
        "chains": None if chain_coverage == "unavailable" else chain_count, "chain_coverage": chain_coverage,
        "active_chains": sum(item["active_chains"] for item in expert_values),
        "literature": _literature_counts(literature), "skills": _skill_counts(skills), "evolutions": _evolutions(agents),
        "leader": _interaction_counts(leaders), "debate": _interaction_counts(debates)}
    first_start = _first_experiment_start(attempts, experiments)
    totals["experiments"]["first_started_at"] = first_start
    totals["experiments"]["time_to_first_start_seconds"] = (
        max(0.0, first_start - created) if first_start is not None and created is not None else None)
    if any(item["skills"]["coverage"] != "complete" for item in expert_values):
        totals["skills"]["coverage"] = "partial" if totals["skills"]["count"] is not None else "unavailable"
    if any(row.get("state") == "OPEN" for row in attempts):
        notices.append("OPEN is durable Attempt state, not a process heartbeat; live subphases may be unknown.")
    if any("reported_cost_usd" in stage["accounting"] for stage in stages):
        notices.append("USD estimates cover priced API calls only. Check provider billing for actual charges.")
    unsettled = sum(stage["accounting"]["observed_unsettled_tokens"] for stage in stages)
    if unsettled:
        notices.append(f"An additional {unsettled:,} tokens were observed in unsettled calls; they are not included in reported usage or confirmed USD cost.")
    retry_times = []
    for _, value, _ in agents:
        diagnostics = value.get("diagnostics")
        failure = diagnostics.get("provider_failure") if isinstance(diagnostics, dict) else None
        retry_at = _time(failure.get("retry_at")) if isinstance(failure, dict) else None
        if isinstance(failure, dict) and failure.get("code") == "rate_limited" and retry_at is not None:
            retry_times.append(retry_at)
    retry_at = max(retry_times, default=None)
    if terminal is None and retry_at is not None and observed is not None and retry_at > observed:
        notices.append(f"Provider rate limit: new Agent calls are waiting; retry in {math.ceil(retry_at - observed)} seconds.")
    if literature["coverage"] != "complete":
        notices.append("Literature packet evidence is unavailable or incomplete; counts are observed coverage, not papers read.")
    if totals["skills"]["coverage"] != "complete":
        notices.append("Accepted or bound plugin evidence is unavailable or incomplete.")
    if totals["evolutions"]["changed"] is None:
        notices.append("Successful self-evolution lacks retained plugin-update evidence; effective change count is unknown.")
    host_observation = _host_observation(state_root, run_id)
    host_observation["orphaned"] = terminal is None and host_observation["availability"] == "absent"
    def auxiliary_group(scope, group=None):
        def selected_scope(value):
            return value["task_scope"] == scope and (group is None or value.get("run_group") == group)
        selected = [stage for stage in stages if selected_scope(stage)]
        nodes = [node for node in reliability["nodes"] if selected_scope(scopes[node["attempt_ids"][-1]])]
        return {"stages": selected, "activity": _current_activity(selected, [], observed),
            "accounting": _token_accounting(selected), "stage_accounting": _stage_accounting(selected),
            "context_recovery": _context_accounting(selected),
            "reliability": summarize_reliability(nodes, include_nodes=False, include_groups=True)}
    sharing = grounding_sharing(attempts, roles, run_rows[-1]["state"] if run_rows else None)
    grounding = auxiliary_group("run", "grounding")
    owned = [row for row in attempts if scopes[row["attempt_id"]].get("run_group") == "grounding"]
    opened = [row for row in owned if row.get("state") == "OPEN"]
    start_times = [_time(row.get("started_at")) for row in owned]
    end_times = [_time(row.get("ended_at")) for row in owned]
    start = min((v for v in start_times if v is not None), default=None)
    end = observed if opened else max((v for v in end_times if v is not None), default=None)
    grounding.update(attempt_ids=[row["attempt_id"] for row in owned], sharing=sharing,
        elapsed_seconds=None if start is None or end is None else max(0, end - start),
        active_readers=sum(scopes[row["attempt_id"]]["task_kind"] == "PAPER_READ" for row in opened),
        state="completed" if sharing["state"] == "accepted" else
            "waiting_human" if sharing["state"] == "waiting_human" else "active" if opened else
            "cancelled" if terminal and terminal["state"] == "CANCELLED" and owned else
            "failed" if any(row["attempt_id"] in final_failure_ids for row in owned) else
            "preparing" if owned else "not_started")
    from .verification_observation import verification_view
    verifier = {**auxiliary_group("run", "verifier"), **(verification if verification is not None else
        verification_view(goal.get("research_contract", {}), reading_commands, attempts, now=observed))}
    return {"run_id": run_id, "observed_at": observed_at, "elapsed_seconds": elapsed,
        "research_pause": {**pause.view(sum(a["state"] == "OPEN" for a in attempts), now=observed),
                           **legacy_holds(run_rows)},
        "concurrency": {key: value for key, value in concurrency.items() if key != "experts"},
        "global_tasks": auxiliary_group("run"), "unknown_tasks": auxiliary_group("unknown"),
        "grounding": grounding, "other_global_tasks": auxiliary_group("run", "other"),
        "verifier": verifier,
        "grounding_sharing": sharing,
        "reliability": reliability, "accounting": _token_accounting(stages),
        "research_efficiency": research_efficiency(agents, experiments, elapsed),
        "stage_accounting": _stage_accounting(stages),
        "context_recovery": _context_accounting(stages),
        "host_observation": host_observation, "stages": stages,
        "waiting_human_seconds": waiting, "remaining_seconds": remaining,
        "last_activity_at": max((value for value in activity if value is not None), default=created),
        "totals": totals, "experts": expert_values, "notices": notices}
