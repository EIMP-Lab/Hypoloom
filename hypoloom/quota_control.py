"""Host-owned subscription polling and admission. Only the Host thread changes a run."""
from __future__ import annotations

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from . import quota_history
from .control_protocol import ControlRequest
from .participant_controls import ParticipantScope
from .research_pause import CONTROLLABLE, REASON, read_pause
from .subscription_quota import probe, validated

INTERVAL = 60


def group_for(route):
    if route.adapter == "codex":
        return "Spark" if "spark" in route.model.lower() else "Codex"
    if route.adapter == "claude":
        return "Claude"
    # The AGY registry can name aliases. Don't bind an ambiguous selector
    # to the first group returned by the service.
    families = set()
    for model in route.selectors.values() or [route.model]:
        name = model.lower().strip()
        if name.startswith("gemini"):
            families.add("Gemini")
        elif name.startswith(("claude", "gpt")):
            families.add("Claude / GPT")
        else:
            return None
    return next(iter(families)) if len(families) == 1 else None


@dataclass
class Source:
    route: object
    groups: set = field(default_factory=set)
    windows: list = field(default_factory=list)
    future: object = None
    at: float = 0
    due: float = 0
    failures: int = 0
    refresh: bool = False

    def current(self, group, now):
        if self.failures or not self.at or now - self.at > 2 * INTERVAL:
            return []
        return [w for w in self.windows if w["group"] == group
                and (w["reset_at"] is None or w["reset_at"] > now)]

    def sample(self, now):
        return {"provider": self.route.adapter, "at": self.at, "groups": sorted(self.groups),
                "windows": self.windows, "unavailable": bool(self.failures or not self.windows),
                "refreshing": self.future is not None, "stale": bool(self.windows and now - self.at > 2 * INTERVAL)}


@dataclass
class Wait:
    rounds: int
    until: float
    reason: str
    trial: str | None = None


def _timed_probe(bwrap, route):
    rows = probe(bwrap, route)
    return time.time(), rows


class SubscriptionQuotas:
    def __init__(self, runtime):
        self.sources = {}
        self.waits = {}
        self.resume_checks = {}
        self.pool = None
        self.auto_resume = getattr(runtime, "quota_auto_resume", False)
        for route in getattr(runtime, "routes", {}).values():
            if route.auth != "subscription":
                continue
            # RoutingPlan admits one login and proxy per provider. All its
            # stage models, runs, monitors and notification sinks share a read.
            source = self.sources.setdefault(route.adapter, Source(route))
            if group := group_for(route):
                source.groups.add(group)

    def close(self):
        if self.pool:
            self.pool.shutdown(wait=True, cancel_futures=True)
            self.pool = None

    def status(self, run=None):
        now = time.time()
        result = [s.sample(now) for s in self.sources.values()]
        for sample in result:
            sample["waits"] = [{"group": group, "rounds": wait.rounds, "until": wait.until}
                for (owner, provider, group), wait in self.waits.items()
                if owner == run and provider == sample["provider"]]
        return result

    @staticmethod
    def _accept(host, runs, source, windows, now):
        windows = [w for w in windows if w["reset_at"] is None or w["reset_at"] > now]
        if not windows:
            source.failures += 1
            source.due = now + min(300, 15 * 2 ** min(source.failures - 1, 5))
            return
        source.windows, source.at, source.failures = windows, now, 0
        source.due = min([now + INTERVAL] + [w["reset_at"] for w in windows
                                            if w["reset_at"] is not None and w["reset_at"] > now])
        for run in runs:
            quota_history.record(host.state_root, run, source.sample(now))

    def _poll(self, host, runs, now):
        for provider, source in self.sources.items():
            if provider == "claude":
                continue  # Native event stream only. Never generate a turn to get limits.
            if source.future:
                if not source.future.done():
                    continue
                try:
                    at, rows = source.future.result()
                    windows = validated(provider, rows)
                except Exception:
                    at, windows = now, []  # No stderr, response bodies or account metadata.
                source.future = None
                self._accept(host, runs, source, windows, at)
            if now < source.due and not source.refresh:
                continue
            source.refresh = False
            try:
                host._check_agent_runtime()
                host.agent_runtime.plan.network.check_current()
                if self.pool is None:
                    self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="subscription-usage")
                source.future = self.pool.submit(_timed_probe, host.agent_runtime.bwrap_path, source.route)
            except (RuntimeError, OSError, ValueError):
                self._accept(host, runs, source, [], now)

    def _route(self, host, model):
        route = getattr(host.agent_runtime, "routes", {}).get(model)
        return route if route and route.auth == "subscription" and route.adapter in self.sources else None

    def admitted(self, host, request):
        route = self._route(host, request.required_model_identity)
        if route:
            wait = self.waits.get((request.run_id, route.adapter, group_for(route)))
            if wait is not None:
                wait.trial = request.attempt_id

    def observed(self, host, request, diagnostics):
        route = self._route(host, request.required_model_identity)
        if route is None:
            return
        key = (request.run_id, route.adapter, group_for(route))
        wait = self.waits.get(key)
        if wait and wait.trial == request.attempt_id:
            self.waits.pop(key)
        if route.adapter == "claude" and diagnostics.get("quota_windows"):
            source = self.sources["claude"]
            windows = validated("claude", diagnostics["quota_windows"])
            self._accept(host, [request.run_id], source, windows, time.time())

    def defer(self, host, request, code, observation):
        route = self._route(host, request.required_model_identity)
        if not route:
            return False
        key = (request.run_id, route.adapter, group_for(route))
        before = self.waits.get(key)
        trial = before and before.trial == request.attempt_id
        if trial:
            before.trial = None
        if code not in ("subscription_rate_limited", "subscription_quota_exhausted"):
            return False
        diag = observation.get("diagnostics") or {}
        if (diag.get("auth_mode") != "subscription"
                or (diag.get("provider_failure") or {}).get("source") == "antigravity_login"
                or (diag.get("subscription_client_error") or {}).get("source") == "login_status"
                or host.store.latest_transition(request.run_id)["state"] not in CONTROLLABLE):
            return False
        if route.adapter == "claude" and diag.get("quota_windows"):
            windows = validated("claude", diag["quota_windows"])
            self._accept(host, [request.run_id], self.sources["claude"], windows, time.time())
        # Only an admitted trial advances the incident. Several parallel
        # agents may close late, even after the initial cooldown has elapsed.
        now = time.time()
        if before is None or trial or code == "subscription_quota_exhausted":
            rounds = before.rounds + 1 if before else 1
            self.waits[key] = Wait(rounds, now + (30 if rounds == 1 else 60), code)
            self.sources[route.adapter].refresh = route.adapter != "claude"
        observation.update(subscription_wait=True, retry_class="INFRASTRUCTURE")
        return True

    def blocked(self, host, run, model):
        route = self._route(host, model)
        if not route:
            return False
        group = group_for(route)
        s = self.sources[route.adapter]
        if route.adapter != "claude" and not s.at and not s.failures:
            return True  # First bounded read is still pending.
        now = time.time()
        wait = self.waits.get((run, route.adapter, group))
        return (any(w["remaining"] == 0 for w in s.current(group, now))
                or bool(wait and (wait.trial or wait.until > now or s.refresh or s.future is not None)))

    def _reason(self, run, now):
        for provider, s in self.sources.items():
            for group in sorted(s.groups):
                depleted = [w for w in s.current(group, now) if w["remaining"] == 0]
                if depleted:
                    return {"provider": provider, "group": group, "reason": "quota_exhausted",
                            "windows": depleted, "observed_at": s.at,
                            "auto_resume": bool(self.auto_resume and provider != "claude")}
        for (owner, provider, group), wait in self.waits.items():
            if owner == run and (wait.rounds >= 3 or wait.reason == "subscription_quota_exhausted"):
                return {"provider": provider, "group": group, "reason": wait.reason,
                        "windows": [], "observed_at": now, "auto_resume": False}
        return None

    def resume_blocked(self, run):
        reason = self._reason(run, time.time())
        return bool(reason and reason["windows"])

    def resumed(self, run):
        self.waits = {key: wait for key, wait in self.waits.items() if key[0] != run}
        self.resume_checks.pop(run, None)

    def _ready(self, pause, now):
        hold = pause.quota
        if not hold or not hold.get("auto_resume") or not self.auto_resume or not hold["windows"]:
            return False
        source = self.sources.get(hold["provider"])
        if not source or source.at <= pause.since or source.refresh or source.future:
            return False
        current = source.current(hold["group"], now)
        if not {w["minutes"] for w in hold["windows"]} <= {w["minutes"] for w in current}:
            return False
        for provider, other in self.sources.items():
            for group in other.groups:
                windows = other.current(group, now)
                if not windows and provider != "claude":
                    return False
                if any(w["remaining"] == 0 for w in windows):
                    return False
        return True

    def tick(self, host, runs):
        if not runs or not self.sources:
            return
        now = time.time()
        self._poll(host, runs, now)
        for run in runs:
            head = host.store.latest_transition(run)
            if head["state"] not in CONTROLLABLE or run in host.dispatch_errors:
                continue
            pause = read_pause(host.store, run)
            if pause.requested:
                if not self._ready(pause, now) or host.store.inspect(
                        "SELECT 1 FROM execution_attempts WHERE run_id=? AND state='OPEN' LIMIT 1", (run,)):
                    continue
                if run in host.resource_controls.pending or (host.shared_gpu and run in host.shared_gpu.pending_release_runs):
                    continue
                # Local failures should not trigger proxy/GPU checks on every Host tick.
                checked = self.sources[pause.quota["provider"]].at
                if self.resume_checks.get(run) == checked:
                    continue
                self.resume_checks[run] = checked
                verb, reason = "RESUME", pause.quota
            else:
                verb, reason = "PAUSE", self._reason(run, now)
                if not reason:
                    continue
            request = ControlRequest(1, "quota-" + uuid.uuid4().hex, head["revision"], verb,
                {"run_id": run, "scope": asdict(ParticipantScope()), "reason": REASON})
            try:
                host._control_participant(request, quota=reason)
            except ValueError:
                if verb != "RESUME":
                    raise
                # Local checks still apply. The next successful sample can retry.
                continue
