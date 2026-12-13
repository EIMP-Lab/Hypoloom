"""Shared review and explicit commit path for the monitor and research skills."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sqlite3
import sys
import uuid

from .agent_budget import wallclock_remaining_seconds
from .control_protocol import ControlRequest, ProtocolError, request_over_socket
from .monitor_launch import MonitorLaunchError, inspect_runs
from .participant_controls import ParticipantScope, supports_participant_controls
from .research_pause import CONTROLLABLE, HISTORY_SQL, REASON, fold_pause, legacy_holds
from .state_store import StateStore, StateStoreError, StateTransaction

REPO = Path(__file__).resolve().parent.parent
ERRORS = (OSError, ProtocolError, StateStoreError, MonitorLaunchError, sqlite3.Error, ValueError,
          KeyError, TypeError, IndexError)
MODULE = [sys.executable, "-B", "-m", "hypoloom.research_control"]


def _routing(launch):
    # Only report recorded, public choices. No credentials or reconstructed shell commands.
    from .agent_routing import ADAPTERS, AUTH, validate_profile_runtime
    args = launch.get("arguments", [])
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise ValueError("invalid_launch")

    def option(key):
        return args[args.index(key) + 1] if key in args else None

    adapter = option("--agent-adapter")
    raw = option("--reviewed-agent-runtime")
    profile = validate_profile_runtime(json.loads(raw)) if raw else {}
    mode = (profile.get("providers", {}).get(adapter, {}).get("auth") or profile.get("auth_mode"))
    mode = option("--auth-mode") or mode
    for key, value in zip(args, args[1:]):
        if key == "--provider-auth" and value.startswith(f"{adapter}="):
            mode = value.partition("=")[2]
    return {"provider": adapter if adapter in (*ADAPTERS, "fake") else None,
            "auth": mode if mode in AUTH else None}


def _record(root, run_id, *, detail=False):
    with StateStore(root, busy_timeout_ms=500).readonly_connection() as db:
        db.execute("BEGIN")
        tx = StateTransaction(db)
        run, head = tx.get_run(run_id), tx.latest_transition(run_id)
        if not run or not head or not supports_participant_controls(run["workflow_definition_version"]):
            raise ValueError("unsupported_run")
        rows = [dict(r) for r in db.execute(HISTORY_SQL, (run_id,))]
        pause = fold_pause(rows)
        launch = json.loads(db.execute("SELECT payload_json FROM workflow_transitions "
            "WHERE workflow_id=? AND revision=1", (run_id,)).fetchone()[0]).get("host_launch") or {}
        result = {"run_id": run_id, "state_root": str(root), "state": head["state"], **_routing(launch)}
        result.update(legacy_holds(rows))
        result["mode"] = REASON if pause.revision or launch.get("bundle_id") else "legacy"
        opened = db.execute("SELECT COUNT(*) FROM execution_attempts WHERE run_id=? AND state='OPEN'", (run_id,)).fetchone()[0]
        result.update(pause.view(opened))
        if detail:
            goal = tx.list_facts(run_id, "GoalDefined")[0]["payload"]["research_contract"]
            result["remaining_seconds"] = wallclock_remaining_seconds(goal, pause.budget_start(run["created_at"]))
            result["outcomes"] = db.execute("SELECT COUNT(*) FROM research_facts WHERE run_id=? "
                "AND fact_type='CanonicalOutcomeAccepted'", (run_id,)).fetchone()[0]
        result["revision"] = head["revision"]
        return result


def _phase(item):
    if item["mode"] == "legacy":
        item["requested"] = item["legacy_requested"]
        item["phase"] = "EXPLORATION_PAUSED" if item["requested"] else "LEGACY"
    return item


def _query(root, run_id, command):
    request = ControlRequest(1, str(uuid.uuid4()), None, command, {"run_id": run_id})
    response = request_over_socket(root / "control.sock", request, timeout=15 if command != "STATUS" else 3)
    if response.request_id != request.request_id or response.status != "accepted" or response.result is None:
        raise ValueError("host_unavailable")
    return response


def review(root: Path, run_id: str, action=None):
    """Read-only. Recheck the selected root independently of any cached TUI view."""
    root = root.resolve()
    item = _record(root, run_id, detail=True)
    blockers = []
    item.update(status="blocked", blockers=blockers, host="unconfirmed", checks={})
    if item["state"] not in CONTROLLABLE:
        blockers.append("answer_grounding_first" if item["state"] == "WAITING_HUMAN" else "run_not_controllable")
        return item
    try:
        reply = _query(root, run_id, "STATUS")
    except ConnectionError as exc:
        if not isinstance(exc.__cause__, (FileNotFoundError, ConnectionRefusedError)):
            raise
        if not item["requested"] or action == "pause":
            blockers.append("host_offline")
            return item
        from .paused_host import offline_checks
        item["host"] = "offline"
        try:
            item["checks"] = offline_checks(root, run_id, item["revision"])
        except BlockingIOError:
            blockers.append("host_present_or_unknown")
        except ERRORS as exc:
            blockers.append(str(exc) if isinstance(exc, ValueError) and str(exc) in {
                "unsafe_run_root", "pause_review_changed", "unfinished_attempts_require_recovery",
                "original_bundle_unavailable", "gpu_unavailable", "credentials_unavailable",
                "proxy_unavailable", "runtime_changed"} else "restart_unavailable")
    else:
        status = reply.result
        if (status.get("run_id") != run_id or status.get("run_revision") != item["revision"]
                or status.get("run_state") != item["state"] or (status.get("status_snapshot") or {}).get("stale")):
            blockers.append("stale_status")
            return item
        item["host"] = "online"
        usage = status.get("agent_usage") or {}
        item["tokens"] = (usage.get("profile_cumulative") or {}).get("tokens")
        if status.get("subscription_quota"):
            item["subscription_quota"] = status["subscription_quota"]
        current = status.get("research_pause")
        if current is not None:
            item["mode"] = REASON
            if current.get("quota"):
                item["quota_hold"] = current["quota"]
            if current["requested"] != item["requested"]:
                blockers.append("stale_status")
            item["phase"] = current["phase"]
        elif item["mode"] != "legacy" or "participant_controls" not in status:
            blockers.append("unsupported_host")
        elif item["legacy_scoped"]:
            blockers.append("independent_operator_holds")
        _phase(item)
        if not blockers and item["requested"] and action != "pause":
            if item["mode"] == REASON:
                check = _query(root, run_id, "RESEARCH_CHECK")
                if check.revision != item["revision"]:
                    blockers.append("stale_status")
                item["checks"] = check.result["checks"]
                blockers.extend(check.result["blockers"])
            else:
                item["checks"] = {"provider": (status.get("provider_retry") or {}).get("state")}
    item["action"] = "resume" if item["requested"] else "pause"
    if action is not None and action != item["action"]:
        blockers.append("pause_state_changed")
    if blockers:
        return item
    item["status"] = "ready_for_review"
    item["request_id"] = "research-" + str(uuid.uuid4())
    item["apply_argv"] = [*MODULE, item["action"], "--state-root", str(root), "--run-id", run_id,
        "--apply", "--mode", item["mode"], "--expected-revision", str(item["revision"]),
        "--request-id", item["request_id"]]
    if item["host"] == "offline":
        item["apply_argv"].append("--restart-host")
    return item


def _accepted(root, request):
    with StateStore(root).readonly_connection() as db:
        row = StateTransaction(db).get_command(request.request_id)
        if row is None:
            return None
        if row["response_status"] == "accepted" and json.loads(row["request_json"]) == request.to_mapping():
            return {"status": "accepted", "revision": row["accepted_revision"], "request_id": request.request_id}
        return {"status": "conflict", "reason": "request_id_in_use"}


def apply_review(item):
    """Send exactly the reviewed action, never toggle based on a newer observation."""
    root, run_id = Path(item["state_root"]), item["run_id"]
    request = ControlRequest(1, item["request_id"], item["revision"], item["action"].upper(),
        {"run_id": run_id, "scope": asdict(ParticipantScope()),
         "reason": REASON if item["mode"] == REASON else "operator"})
    previous = _accepted(root, request)
    if previous:
        return previous
    current = review(root, run_id, item["action"])
    if current["revision"] != item["revision"] or current["mode"] != item["mode"]:
        return {"status": "conflict", "reason": "review_changed"}
    if current["status"] != "ready_for_review":
        return current
    if current["host"] == "offline":
        if item["host"] != "offline":
            return {"status": "blocked", "reason": "restart_requires_review"}
        from .paused_host import wake
        if not wake(root, run_id, item["revision"]):
            return {"status": "blocked", "reason": "restart_unconfirmed"}
        current = review(root, run_id, item["action"])
        if (current["status"] != "ready_for_review" or current["host"] != "online"
                or current["revision"] != item["revision"] or current["mode"] != REASON):
            return {"status": "blocked", "reason": "recheck_after_restart", "blockers": current["blockers"]}
    try:
        reply = request_over_socket(root / "control.sock", request, timeout=30)
        if reply.request_id == request.request_id and reply.status in {"accepted", "conflict", "rejected"}:
            return {"status": reply.status, "revision": reply.revision, "request_id": request.request_id,
                    "reason": (reply.error or {}).get("code")}
    except (OSError, ProtocolError):
        pass
    return _accepted(root, request) or {"status": "unknown", "request_id": request.request_id}


def discover(action, run_id=None, state_root=None, offset=0):
    found = inspect_runs(python=sys.executable, working_directory=str(REPO), run_id=run_id,
                         state_root=state_root, offset=offset, limit=100)
    if found["status"] == "ready" and run_id:
        return review(Path(found["selected"]["state_root"]), run_id, action)
    items = []
    for row in found["runs"]:
        if row["durable_state"] not in CONTROLLABLE and not (
                action == "resume" and row["durable_state"] == "WAITING_HUMAN"):
            continue
        try:
            item = _phase(_record(Path(row["state_root"]), row["run_id"]))
        except ERRORS:
            found["warnings"].append({"state_root": row["state_root"], "reason": "state_unreadable"})
            continue
        if item["requested"] == (action == "resume"):
            items.append(item)
    return {"status": "needs_selection" if items or found["next_offset"] is not None else "empty",
            "runs": items, "next_offset": found["next_offset"], "warnings": found["warnings"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("pause", "resume"))
    parser.add_argument("--run-id")
    parser.add_argument("--state-root")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--mode", choices=(REASON, "legacy"))
    parser.add_argument("--expected-revision", type=int)
    parser.add_argument("--request-id")
    parser.add_argument("--restart-host", action="store_true")
    args = parser.parse_args(argv)
    if os.environ.get("HYPOLOOM_RUNTIME_FAMILY") not in (None, "", "hypoloom"):
        print(json.dumps({"status": "blocked", "reason": "conflicting_runtime_family"}))
        return 2
    try:
        if args.apply:
            if not (args.run_id and args.state_root and Path(args.state_root).is_absolute() and args.request_id
                    and args.mode and args.expected_revision and args.expected_revision > 0):
                parser.error("--apply requires an exact run, absolute root, mode, request ID and reviewed revision")
            result = apply_review({"run_id": args.run_id, "state_root": args.state_root, "action": args.action,
                "request_id": args.request_id, "revision": args.expected_revision, "mode": args.mode,
                "host": "offline" if args.restart_host else "online"})
        else:
            result = discover(args.action, args.run_id, args.state_root, args.offset)
    except ERRORS:
        result = {"status": "blocked", "reason": "inspection_unavailable"}
    print(json.dumps(result, sort_keys=True, ensure_ascii=False))
    return 0 if result["status"] in {"ready_for_review", "needs_selection", "accepted", "empty"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
