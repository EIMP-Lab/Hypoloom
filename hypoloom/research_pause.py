"""Run-wide operator pause, replayed from the Host's ordered RUN transitions."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from .gpu_pool import PoolError
from .gpu_pool_client import validate_pool_snapshot

REASON = "research"
CONTROLLABLE = {"CREATED", "ACTIVE"}
# Include the stop boundary so cancellation during a pause never freezes cleanup.
HISTORY_SQL = """
    SELECT t.revision,t.state,t.created_at,t.payload_json
    FROM workflow_transitions t JOIN workflow_commands c ON c.command_id=t.command_id
    WHERE t.workflow_id=? AND t.workflow_kind='RUN'
      AND (c.command_type IN ('PAUSE_PARTICIPANT','RESUME_PARTICIPANT')
           OR (t.state IN ('STOPPING','COMPLETING','FAILED','COMPLETED','CANCELLED')
               AND t.state != t.previous_state))
    ORDER BY t.revision
"""


@dataclass(frozen=True)
class ResearchPause:
    since: float | None = None
    intervals: tuple[tuple[float, float], ...] = ()
    revision: int = 0
    quota: dict | None = None

    @property
    def requested(self):
        return self.since is not None

    def seconds(self, now, start=0):
        periods = self.intervals + (((self.since, now),) if self.requested else ())
        return sum(max(0, min(now, end) - max(start, begin)) for begin, end in periods)

    def budget_start(self, created_at, now=None):
        """Shift only the budget origin. Never move the run or attempt timestamps."""
        if not self.revision:
            return created_at
        start = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        return (start + timedelta(seconds=self.seconds(time.time() if now is None else now))).isoformat()

    def view(self, open_attempts, *, pending=False, now=None):
        draining = self.requested and (open_attempts or pending)
        return {"phase": "PAUSING" if draining else "PAUSED" if self.requested else "RUNNING",
                "requested": self.requested, "since": self.since, "revision": self.revision,
                **({"quota": self.quota} if self.quota else {}),
                "paused_seconds": self.seconds(time.time() if now is None else now),
                "open_attempts": open_attempts, "pending_cleanup": bool(pending)}


def fold_pause(rows):
    """Use committed timestamps, never a client clock or Host uptime."""
    pause = ResearchPause()
    for row in rows:
        if row["state"] not in CONTROLLABLE | {"WAITING_HUMAN"}:
            if not pause.requested:
                break
            action = "resume"
        else:
            payload = row.get("payload")
            if payload is None:
                payload = json.loads(row["payload_json"])
            control = payload.get("participant_control") or {}
            if control.get("reason") != REASON:
                continue
            action = control["action"]
        at = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).timestamp()
        if action == "pause" and not pause.requested:
            pause = ResearchPause(at, pause.intervals, row["revision"], payload.get("quota"))
        elif action == "resume" and pause.requested:
            pause = ResearchPause(None, pause.intervals + ((pause.since, at),), row["revision"])
    return pause


def legacy_holds(rows):
    # A retained Host can only pause exploration. Never clear independent
    # operator holds, even when the last unscoped command was a pause.
    from .participant_controls import ParticipantScope
    held = set()
    for row in rows:
        payload = row.get("payload")
        control = (json.loads(row["payload_json"]) if payload is None else payload).get("participant_control") or {}
        if control.get("reason") != "operator":
            continue
        scope = ParticipantScope.from_dict(control["scope"])
        if control["action"] == "pause":
            held.add(scope)
        elif control["action"] == "resume":
            held = {other for other in held if not scope.contains(other)}
            if scope.role and ParticipantScope() in held:
                held.add(scope)  # A partially resumed global pause is ambiguous.
    return {"legacy_scoped": bool(held - {ParticipantScope()}), "legacy_requested": ParticipantScope() in held}


def read_pause(store, run_id):
    return store.cached_read(("research-pause", run_id),
        lambda: fold_pause(store.inspect(HISTORY_SQL, (run_id,))))


def check_resume(host, run_id):
    """Inspect local prerequisites only. Never invoke a model or change credentials."""
    checks, blockers = {}, []
    runtime = host.agent_runtime
    if runtime is not None:
        try:
            host._check_agent_runtime()
            checks["runtime"] = "pinned"
        except (RuntimeError, ValueError, OSError):
            blockers.append("runtime_changed")
        try:
            environment = host._provider_environment_for(run_id)
            if hasattr(runtime, "routes"):
                runtime.environment(environment)
            checks["credentials"] = "local_files_or_environment"
        except (RuntimeError, ValueError, OSError):
            blockers.append("credentials_unavailable")
        if hasattr(runtime, "plan"):
            try:
                checks["proxies"] = runtime.plan.check_agent_proxies()
            except (ValueError, OSError):
                blockers.append("proxy_unavailable")
    if host.quotas.resume_blocked(run_id):
        blockers.append("subscription_quota_exhausted")
    if run_id in host.dispatch_errors:
        blockers.append("dispatch_error")
    provider = host._provider_retry_status(run_id)
    checks["provider"] = provider.get("state")
    if provider.get("state") == "waiting_operator":
        blockers.append("provider_waiting_operator")
    if host._run_config(run_id)["execution"]["allow_gpu"]:
        try:
            devices = [item.uuid for item in host.resource_controls.capabilities(run_id).gpus]
            if host.shared_gpu is not None:
                validate_pool_snapshot(host.shared_gpu.snapshot(), aci_version=27, allowed_gpu_uuids=devices)
            checks["gpu_count"] = len(devices)
            if not devices:
                selected = host.resource_controls.current(run_id)
                if selected is not None and not selected["gpu_uuids"]:
                    checks["gpu_selection_paused"] = True
                else:
                    blockers.append("gpu_unavailable")
        except (PoolError, ValueError, OSError, RuntimeError):
            blockers.append("gpu_unavailable")
    else:
        checks["gpu_count"] = 0
    return {"checks": checks, "blockers": blockers}
