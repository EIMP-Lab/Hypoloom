"""No real accounts, model requests or notification deliveries."""
from io import BytesIO
import json
import time
from types import SimpleNamespace

import pytest
from rich.text import Text

from hypoloom import notification_tailer, quota_control, quota_history
from hypoloom.agent_budget import agent_attempts_exhausted
from hypoloom.agent_runtime import Route, RoutedRuntime
from hypoloom.domain import AttemptTerminalReason
from hypoloom.monitor import build_monitor_snapshot
from hypoloom.notification_templates import event_text
from hypoloom.observation_api import build_product_observation
from hypoloom.oracle import Oracle
from hypoloom.quota_control import SubscriptionQuotas
from hypoloom.research_pause import read_pause
from hypoloom.subscription_quota import agy_windows, claude_windows, codex_windows, probe, validated, window
from hypoloom.tui import _quota_lines
from test_provider_modes import registry
from test_expert_roster import bindings as bindings
from test_research_pause import RUN, control, running as running, status


def agy(remaining=0):
    return {"conversation_id": "private", "command": {"data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"window": "weekly", "remaining_fraction": .4555},
            {"window": "5h", "remaining_fraction": remaining, "reset_time": "2027-01-02T00:00:00Z"}]},
        {"name": "Claude and GPT models", "buckets": [{"window": "5h", "remaining_fraction": 1}]},
        {"name": "private", "buckets": []}]}}}


def test_native_readers_keep_only_supplied_windows_and_no_account_metadata():
    data = agy_windows(agy())
    assert len(data) == 3 and data[0] == window("Gemini", 300, 0, 1798848000)
    assert data[1]["remaining"] == pytest.approx(45.55)
    assert data[2] == window("Claude / GPT", 300, 100)
    limits = {"primary": {"windowDurationMins": 10080, "usedPercent": 25, "resetsAt": 1900000000},
              "secondary": None, "credits": {"balance": "private"}}
    usage = codex_windows({"accountId": "private", "rateLimits": limits,
                          "rateLimitsByLimitId": {"codex": limits, "private": limits}})
    assert usage == [window("Codex", 10080, 75, 1900000000)]
    assert "private" not in json.dumps([data, usage])
    assert agy_windows(agy(False))[0]["minutes"] == 10080
    with pytest.raises(ValueError):
        validated("antigravity", [data[1], data[1]])
    with pytest.raises(ValueError):
        validated("codex", [dict(usage[0], remaining=float("nan"))])
    with pytest.raises(ValueError):
        window("Gemini", 300, True)
    assert quota_history.display_percent(.001) != "0%"


def test_claude_reads_only_labelled_native_events():
    rows = [
        {"type": "assistant", "rate_limit_info": {"rateLimitType": "seven_day", "utilization": 1}},
        {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "utilization": 0}},
        {"type": "rate_limit_event", "rate_limit_info": {"rateLimitType": "five_hour",
            "status": "rejected", "utilization": 1, "resetsAt": 1900000000, "account": "private"}}]
    stream = BytesIO(b"\n".join(json.dumps(row).encode() for row in rows))
    assert claude_windows(stream) == ([window("Claude", 300, 0, 1900000000)], True)


@pytest.fixture
def subscription(tmp_path, running, monkeypatch):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    login = tmp_path / "quota-test-login"
    login.touch(mode=0o600)
    login.write_text("private")
    spec["providers"]["antigravity"] = {"auth": "subscription", "login_file": str(login)}
    path.write_text(json.dumps(spec))
    runtime = RoutedRuntime(path, provider="antigravity")
    monkeypatch.setattr(running, "agent_runtime", runtime)
    monkeypatch.setattr(running, "_check_agent_runtime", lambda: None)
    monkeypatch.setattr(running, "_provider_retry_status", lambda run: {"state": "ready"})
    monkeypatch.setattr(runtime, "start", lambda *a, **kw: pytest.fail("unexpected Agent call"))
    running.quotas = SubscriptionQuotas(runtime)
    source = running.quotas.sources["antigravity"]
    source.due = time.time() + 900
    try:
        yield running, source
    finally:
        running.quotas.close()
        runtime.close_diagnostics()


def sample(host, source, remaining):
    w = window("Gemini", 300, remaining, time.time() + 900)
    host.quotas._accept(host, [RUN], source, [w], time.time())
    host.quotas.tick(host, [RUN])


@pytest.mark.parametrize("auto", [True, False])
def test_quota_pause_freezes_retries_and_requires_fresh_matching_recovery(subscription, auto):
    host, source = subscription
    host.quotas.auto_resume = auto
    sample(host, source, 0)
    before = read_pause(host.store, RUN)
    assert before.quota["reason"] == "quota_exhausted"
    assert before.quota["auto_resume"] == auto
    assert host.handle(control(host, "resume")).status == "rejected"
    assert status(host)["subscription_quota"][0]["windows"][0]["remaining"] == 0
    for _ in range(3):
        host.tick()
    assert not host.store.list_attempts()
    for windows in ([], [window("Gemini", 10080, 45)], [window("Claude / GPT", 300, 100)]):
        host.quotas._accept(host, [RUN], source, windows, time.time())
        host.quotas.tick(host, [RUN])
        assert read_pause(host.store, RUN) == before
    sample(host, source, 80)
    if not auto:
        assert read_pause(host.store, RUN).requested
        assert host.handle(control(host, "resume")).status == "accepted"
    assert not read_pause(host.store, RUN).requested
    assert read_pause(host.store, RUN).intervals
    snapshot = build_monitor_snapshot(host.state_root, RUN)
    assert snapshot.overview["quota_history"][0]["points"][-1][1] == 80
    assert snapshot.oracle["ok"], snapshot.oracle
    kinds = [e["type"] for e in build_product_observation(host.state_root, RUN)["events"]]
    assert kinds.count("subscription_paused") == kinds.count("subscription_recovered") == 1
    assert kinds.count("subscription_resumed") == int(auto)


def test_manual_hold_survives_recovery_and_ignores_unused_groups(subscription):
    host, source = subscription
    host.quotas.auto_resume = True
    host.quotas._accept(host, [RUN], source, [window("Claude / GPT", 300, 0)], time.time())
    host.quotas.tick(host, [RUN])
    assert not read_pause(host.store, RUN).requested
    assert host.handle(control(host, "pause")).status == "accepted"
    sample(host, source, 0)
    sample(host, source, 75)
    assert read_pause(host.store, RUN).requested and read_pause(host.store, RUN).quota is None


def test_single_probe_per_account_refresh_and_failure_backoff(subscription, monkeypatch):
    host, source = subscription
    calls = []
    def query(bwrap, route):
        calls.append(route.model)
        return [window("Gemini", 300, 95)] if len(calls) == 1 else []
    monkeypatch.setattr(quota_control, "probe", query)
    source.due = 0
    host.quotas.tick(host, [RUN])
    source.future.result(timeout=2)
    for _ in range(4):
        host.quotas.tick(host, [RUN])
    assert len(calls) == 1
    assert not host.quotas.status()[0]["unavailable"]
    source.refresh = True
    host.quotas.tick(host, [RUN])
    source.future.result(timeout=2)
    host.quotas.tick(host, [RUN])
    assert len(calls) == 2
    assert host.quotas.status()[0]["unavailable"] and source.due > time.time()
    assert not read_pause(host.store, RUN).requested


def test_subscription_generation_429_defers_even_the_final_report_but_not_login(subscription):
    host, source = subscription
    manager = host.quotas
    source.windows = [window("Gemini", 300, 10)]
    source.at = time.time()
    code = "subscription_rate_limited"
    req = SimpleNamespace(required_model_identity=source.route.model, run_id=RUN, attempt_id="initial")
    details = {"diagnostics": {"auth_mode": "subscription", "subscription_client_error": {"source": "AGY_ERROR"}},
               "failure_code": code, "request": {"command": "FINAL_REPORT"}}
    assert not manager.defer(host, req, code, {"diagnostics": {"auth_mode": "subscription",
        "provider_failure": {"source": "antigravity_login"}}})
    assert not manager.defer(host, req, code, {"diagnostics": {"auth_mode": "api"}})
    for _ in range(8):
        assert manager.defer(host, req, code, details)
    assert source.refresh and manager.blocked(host, RUN, source.route.model)
    assert manager._reason(RUN, time.time()) is None
    wait = next(iter(manager.waits.values()))
    assert wait.rounds == 1
    rows = [{"terminal_reason": "FAILED", "attempt_ordinal": i, "state": "CLOSED",
             "observation_json": json.dumps(details)} for i in range(5)]
    assert not agent_attempts_exhausted({}, rows, model_fallback=1, infrastructure_fallback=1)
    for i in range(2):
        next(iter(manager.waits.values())).until = 0
        source.refresh = False
        assert not manager.blocked(host, RUN, source.route.model)
        req.attempt_id = f"trial-{i}"
        manager.admitted(host, req)
        assert manager.blocked(host, RUN, source.route.model)
        manager.defer(host, req, code, details)
    source.refresh = False
    manager.tick(host, [RUN])
    assert read_pause(host.store, RUN).quota["reason"] == "subscription_rate_limited"
    assert host.handle(control(host, "resume")).status == "accepted"
    assert not manager.waits


def test_real_host_retains_request_without_final_failure(running, monkeypatch):
    host = running
    route = SimpleNamespace(adapter="antigravity", auth="subscription", selectors={}, model="gemini-test")
    manager = host.quotas = SubscriptionQuotas(SimpleNamespace(routes={"test": route}))
    source = manager.sources["antigravity"]
    source.at = time.time()
    source.due = time.time() + 300
    source.windows = [window("Gemini", 300, 40)]
    monkeypatch.setattr(manager, "_route", lambda *a: route)
    original = host._finish_fake_agent
    def reject(request, response):
        host._agent_failure(request, AttemptTerminalReason.FAILED, "subscription_rate_limited",
            retryable=True, details={"diagnostics": {"auth_mode": "subscription", "runtime_adapter": "antigravity"}})
        source.refresh = False
        source.windows = [window("Gemini", 300, 0)]
    monkeypatch.setattr(host, "_finish_fake_agent", reject)
    for _ in range(50):
        host.tick()
        if read_pause(host.store, RUN).requested:
            break
        time.sleep(.01)
    attempts = host.store.list_attempts()
    assert len(attempts) == 1
    assert json.loads(attempts[0]["observation_json"])["subscription_wait"]
    assert read_pause(host.store, RUN).requested
    assert not host._expert_final_failures(RUN)
    monkeypatch.setattr(host, "_finish_fake_agent", original)
    sample(host, source, 75)
    assert host.handle(control(host, "resume")).status == "accepted"
    for _ in range(20):
        host.tick()
        if len(host.store.list_attempts()) >= 2:
            break
    next_attempt = host.store.list_attempts()[1]
    assert next_attempt["command_id"] == attempts[0]["command_id"]
    assert next_attempt["attempt_ordinal"] == 2 and next_attempt["terminal_reason"] == "SUCCEEDED"
    report = Oracle(host.state_root / "state.sqlite", host.state_root / "artifacts").audit(RUN)
    assert report.ok, report.issues


def test_quota_events_reach_error_subscribers_once(tmp_path, monkeypatch):
    root = tmp_path / "state"
    for i, remaining in enumerate([30, 10, 6, 3, 0, 0, 89, 81]):
        assert quota_history.record(root, RUN, {"provider": "antigravity", "groups": ["Gemini"],
            "at": 1700000000 + i, "windows": [window("Gemini", 300, remaining, 1900000000),
                window("Claude / GPT", 300, 3)]})
    obs = {"run": {"report_language": "zh-CN"}, "events": list(quota_history.events(root, RUN))}
    assert [e["type"] for e in obs["events"]] == ["subscription_low", "subscription_recovered"]
    config = {"sinks": {"telegram": {"enabled": True}}, "events": {"telegram": ["error"]}}
    monkeypatch.setattr(notification_tailer, "load_notification_config", lambda *args: config)
    tailer = notification_tailer.NotificationTailer(root, RUN, tmp_path / "notifications",
        environ={}, observation_reader=lambda: obs)
    delivered = []
    monkeypatch.setattr(tailer, "_remote", lambda sink: None)
    monkeypatch.setattr(tailer, "_deliver", lambda sink, event, *args: delivered.append(event_text(event, obs)))
    assert tailer.poll_once().delivered["telegram"] == 2
    assert tailer.poll_once().delivered["telegram"] == 0
    assert "10%" in delivered[0] and "Gemini" in delivered[0]
    assert "/autoresearch resume " + RUN in delivered[1]


def test_tui_left_capacity_battery_distinguishes_stale_from_zero():
    state = {"subscription_quota": [{"provider": "antigravity", "at": 100, "windows": [
        window("Gemini", 300, 0, 230), window("Gemini", 10080, 45.55)]}]}
    def render(now):
        return Text.from_markup("\\n".join(_quota_lines(state, now=now))).plain
    text = render(110)
    assert "[░░░░░░░░]╸" in text and "0%" in text and "45.55%" in text and "Week" in text
    assert "0%" not in render(290) and "?" in render(290)
    state["subscription_quota"][0]["windows"] = [window("Gemini", 10080, .001)]
    assert "5h" not in render(110) and "<0.01%" in render(110)


@pytest.mark.parametrize("provider", ["antigravity", "codex"])
def test_sandboxed_probe_never_sends_a_model_request(provider, tmp_path, monkeypatch):
    import shutil
    bwrap = shutil.which("bwrap")
    if not bwrap:
        pytest.skip("requires bubblewrap")
    login = tmp_path / "login"
    login.touch(mode=0o600)
    login.write_text("disposable")
    exe = tmp_path / "client"
    exe.write_text("""#!/usr/bin/python3
import sys, os, json
assert 'HYPOLOOM_PRIVATE_FIXTURE' not in os.environ
assert os.environ['HTTPS_PROXY'].startswith('http://127.0.0.1:')
if sys.argv[1:] == ['usage', '--help']:
    print('Usage: agy usage', file=sys.stderr)
elif sys.argv[1:] == ['usage','--json']:
    print(json.dumps({'command': {'data': {'groups': [{'name': 'Gemini Models', 'buckets':
        [{'window':'weekly','remaining_fraction':.75}]}]}}, 'id':'private'}))
else:
    assert sys.argv[1:] == ['app-server','--listen','stdio://']
    for method in ['initialize','initialized','account/rateLimits/read']:
        msg=json.loads(sys.stdin.readline())
        assert msg['method']==method
        if 'id' in msg:
            print(json.dumps({'id':msg['id'], 'result':{'accountId':'private','rateLimits':{
                'primary':{'usedPercent':25, 'windowDurationMins':10080}}}}), flush=True)
""")
    exe.chmod(0o700)
    route = Route("gemini-test", provider, exe, None, (), {}, auth="subscription", login_file=login)
    monkeypatch.setenv("HYPOLOOM_PRIVATE_FIXTURE", "private")
    rows = probe(bwrap, route)
    assert rows == [window("Gemini" if provider == "antigravity" else "Codex", 10080, 75)]


def test_expired_zero_and_failed_reads_do_not_confirm_or_resume(subscription):
    host, source = subscription
    host.quotas.auto_resume = True
    source.windows = [window("Gemini", 300, 0, time.time() - 10)]
    source.at = time.time()
    host.quotas.tick(host, [RUN])
    assert not read_pause(host.store, RUN).requested
    sample(host, source, 0)
    source.windows[0]["reset_at"] = time.time() - 2
    source.failures = 1
    host.quotas.tick(host, [RUN])
    assert read_pause(host.store, RUN).requested


def test_auto_resume_rechecks_local_requirements(subscription, monkeypatch):
    host, source = subscription
    host.quotas.auto_resume = True
    sample(host, source, 0)
    def unavailable():
        raise ValueError("proxy unavailable")
    monkeypatch.setattr(host.agent_runtime.plan, "check_agent_proxies", unavailable)
    sample(host, source, 100)
    assert read_pause(host.store, RUN).requested


def test_history_ignores_partial_tail_and_does_not_repeat_account_details(tmp_path):
    sample = {"provider": "codex", "at": 100, "groups": ["Codex"],
              "windows": [window("Codex", 10080, 75)], "accountId": "sensitive"}
    assert quota_history.record(tmp_path, RUN, sample)
    path = tmp_path / "diagnostics" / "quotas" / (RUN + ".jsonl")
    with path.open("ab") as log:
        log.write(b'{"at":101')
    assert quota_history.record(tmp_path, RUN, {**sample, "at": 102})
    assert "sensitive" not in path.read_text()
    assert [item["at"] for item in quota_history.samples(tmp_path, RUN)] == [100, 102]
    assert path.stat().st_mode & 0o077 == 0


def test_late_success_does_not_release_a_pending_trial(subscription):
    host, source = subscription
    manager = host.quotas
    sample(host, source, 65)
    late = SimpleNamespace(required_model_identity=source.route.model, run_id=RUN, attempt_id="pre-limit")
    trial = SimpleNamespace(required_model_identity=source.route.model, run_id=RUN, attempt_id="probe")
    assert manager.defer(host, late, "subscription_rate_limited", {"diagnostics": {"auth_mode": "subscription"}})
    source.refresh = False
    next(iter(manager.waits.values())).until = 0
    manager.admitted(host, trial)
    manager.observed(host, late, {})
    assert manager.blocked(host, RUN, source.route.model)
    manager.observed(host, trial, {})
    assert not manager.blocked(host, RUN, source.route.model)


def test_quota_hold_survives_monitor_absence_and_host_restart(subscription):
    from hypoloom.workflow_host import WorkflowHost

    host, source = subscription
    host.quotas.auto_resume = True
    sample(host, source, 0)
    before = read_pause(host.store, RUN)
    host.close()
    reopened = WorkflowHost(host.state_root)
    reopened.initialize()
    try:
        assert read_pause(reopened.store, RUN) == before
        # A display-only "healthy" sample cannot release the hold.
        quota_history.record(host.state_root, RUN, {"at": time.time(), "provider": "antigravity",
            "groups": ["Gemini"], "windows": [window("Gemini", 300, 95)]})
        reopened.tick()
        assert status(reopened)["research_pause"]["quota"]["windows"][0]["remaining"] == 0
        assert not reopened.store.list_attempts()
    finally:
        reopened.close()
