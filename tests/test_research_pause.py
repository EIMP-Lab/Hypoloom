"""Run-wide stops never change participant intent or allocate a new run."""
from dataclasses import asdict
import time

import pytest

from hypoloom.control_protocol import ControlRequest
from hypoloom.monitor import build_monitor_snapshot
from hypoloom.observer_summary import refresh_summary_clock
from hypoloom.oracle import Oracle
from hypoloom.participant_controls import ParticipantScope
from hypoloom.research_pause import fold_pause, read_pause
from hypoloom.workflow_host import WorkflowHost
from test_expert_roster import bindings as bindings, preview, roster_source
from test_live_gpu_selection import live as live

RUN = "run-fake"


@pytest.fixture
def running(tmp_path, bindings):
    host = WorkflowHost(tmp_path / "state" / RUN)
    host.initialize()
    try:
        admission = preview(roster_source(1), bindings, run_id=RUN)
        assert admission.admitted, admission.blockers
        response = host.handle(ControlRequest(1, "create", 0, "CREATE_RUN", admission.create_run_payload))
        assert response.status == "accepted", response.error
        host._activate(RUN)
        yield host
    finally:
        host.close()


def control(host, verb, role=None, reason="research"):
    revision = host.store.latest_transition(RUN)["revision"]
    return ControlRequest(1, f"{verb}-{revision}", revision, verb.upper(),
        {"run_id": RUN, "scope": asdict(ParticipantScope(role)), "reason": reason})


def status(host):
    response = host.handle(ControlRequest(1, "read", None, "STATUS", {"run_id": RUN}))
    assert response.status == "accepted", response.error
    return response.result


def test_pause_survives_host_restart_and_respects_scoped_controls(running):
    host = running
    role = host._research_contract(RUN).role_ids[0]
    assert host.handle(control(host, "pause", role, "operator")).status == "accepted"
    independent = status(host)["participant_controls"]
    assert independent["pause_requested"]
    request = control(host, "pause")
    reply = host.handle(request)
    assert reply.status == "accepted" and host.handle(request) == reply
    assert host.handle(control(host, "pause")).status == "rejected"
    assert host.handle(control(host, "resume", role)).status == "rejected"
    host.close()
    host = WorkflowHost(host.state_root)
    host.initialize()
    try:
        for _ in range(4):
            host.tick()
        assert not host.store.list_attempts()
        assert status(host)["research_pause"]["phase"] == "PAUSED"
        snapshot = build_monitor_snapshot(host.state_root, RUN)
        assert snapshot.overview["research_pause"]["requested"]
        later = refresh_summary_clock(snapshot.overview, "ACTIVE", snapshot.observed_at + 10000)
        assert later["elapsed_seconds"] == snapshot.overview["elapsed_seconds"]
        assert later["remaining_seconds"] == snapshot.overview["remaining_seconds"]
        resume = control(host, "resume")
        response = host.handle(resume)
        assert response.status == "accepted", response
        assert host.handle(resume) == response
        assert status(host)["participant_controls"] == independent
        assert status(host)["research_pause"]["phase"] == "RUNNING"
        assert read_pause(host.store, RUN).intervals
        report = Oracle(host.state_root / "state.sqlite", host.state_root / "artifacts").audit(RUN)
        assert report.ok, report.issues
        for _ in range(5):
            host.tick()
        assert host.store.list_attempts() or host._role_view_jobs
    finally:
        host.close()


def test_cancel_is_terminal_even_during_pause(running, monkeypatch):
    assert running.handle(control(running, "pause")).status == "accepted"
    resume = control(running, "resume")
    cancel = ControlRequest(1, "end", resume.expected_revision, "CANCEL", {"run_id": RUN, "cause": "operator"})
    assert running.handle(cancel).status == "accepted"
    assert not read_pause(running.store, RUN).requested
    assert running.handle(resume).status == "conflict"
    assert running.handle(control(running, "resume")).status == "rejected"
    from hypoloom.research_export import research_view_files
    monkeypatch.setattr(running, "_ensure_final_report", lambda *_: pytest.fail("cancel commissioned a model"))
    running._drive_stopping(RUN)
    snapshot = build_monitor_snapshot(running.state_root, RUN)
    assert snapshot.status["run_state"] == "CANCELLED"
    assert not snapshot.status["open_attempts"] and not snapshot.status["goal_verdict"]
    files = research_view_files(snapshot, ())
    assert "CANCELLATION.md" in files and "FINAL_REPORT.md" not in files


def test_wallclock_excludes_only_overlapping_pause_intervals(monkeypatch):
    def row(revision, action, hour):
        return {"state": "ACTIVE", "revision": revision, "created_at": f"2026-01-01T{hour:02}:00:00Z",
                "payload": {"participant_control": {"action": action, "reason": "research"}}}
    pause = fold_pause([row(2, "pause", 1), row(3, "resume", 5), row(4, "pause", 7)])
    start = 1767225600
    monkeypatch.setattr(time, "time", lambda: start + 15 * 3600)
    assert pause.seconds(time.time()) == 12 * 3600
    assert pause.seconds(time.time(), start + 4 * 3600) == 9 * 3600
    assert pause.budget_start("2026-01-01T00:00:00Z") == "2026-01-01T12:00:00+00:00"
    assert pause.view(1)["phase"] == "PAUSING"
    assert pause.view(0, pending=True)["phase"] == "PAUSING"


def test_skill_exact_request_survives_timeout_and_stale_review(running, monkeypatch):
    from hypoloom import research_control as client
    sent = []

    def send(path, request, **kw):
        response = running.handle(request)
        if request.command in {"PAUSE", "RESUME"}:
            sent.append(request)
            raise TimeoutError("lost reply after durable commit")
        return response

    root = running.state_root
    monkeypatch.setattr(client, "request_over_socket", send)
    draft = client.discover("pause", RUN, str(root))
    assert draft["status"] == "ready_for_review" and draft["mode"] == "research"
    assert not sent and not read_pause(running.store, RUN).requested
    assert client.apply_review(draft)["status"] == "accepted"
    assert client.apply_review(draft)["status"] == "accepted"
    assert len(sent) == 1
    assert not client.discover("pause", state_root=str(root))["runs"]
    assert client.discover("resume", state_root=str(root))["runs"][0]["run_id"] == RUN
    resume = client.review(root, RUN, "resume")
    assert resume["checks"]["provider"] == "ready"
    role = running._research_contract(RUN).role_ids[0]
    assert running.handle(control(running, "pause", role, "operator")).status == "accepted"
    assert client.apply_review(resume)["status"] == "conflict" and len(sent) == 1
    assert client.apply_review(client.review(root, RUN, "resume"))["status"] == "accepted"
    assert status(running)["participant_controls"]["pause_requested"]


def test_legacy_exploration_is_explicit_and_cannot_clear_scope(running, monkeypatch):
    from hypoloom import research_control as client

    def old(path, request, **kw):
        response = running.handle(request)
        response.result.pop("research_pause", None)
        return response

    monkeypatch.setattr(client, "request_over_socket", old)
    draft = client.review(running.state_root, RUN)
    assert draft["mode"] == "legacy"
    assert client.apply_review(draft)["status"] == "accepted"
    assert not read_pause(running.store, RUN).requested
    assert client.review(running.state_root, RUN)["action"] == "resume"
    role = running._research_contract(RUN).role_ids[0]
    assert running.handle(control(running, "pause", role, "operator")).status == "accepted"
    assert client.review(running.state_root, RUN)["blockers"] == ["independent_operator_holds"]


def test_check_failure_keeps_pause_and_does_not_spend_a_model_call(running, monkeypatch):
    from hypoloom import research_control as client
    monkeypatch.setattr(client, "request_over_socket", lambda sock, request, **kw: running.handle(request))
    assert running.handle(control(running, "pause")).status == "accepted"
    running.dispatch_errors[RUN] = {"phase": "dispatch"}
    assert "dispatch_error" in client.review(running.state_root, RUN)["blockers"]
    assert running.handle(control(running, "resume")).status == "rejected"
    assert read_pause(running.store, RUN).requested
    assert not running.store.list_attempts()


def test_tui_review_is_cancelable_and_switches_to_resume(running, monkeypatch):
    import asyncio
    from textual.widgets import Button
    from hypoloom import research_control_tui as ui
    from hypoloom import research_control as client
    from hypoloom.tui import HypoloomVNextMonitor
    from dataclasses import replace

    captured = []
    root = running.state_root
    monkeypatch.setattr(client, "request_over_socket", lambda sock, request, **kw: running.handle(request))
    draft = client.review(root, RUN)
    monkeypatch.setattr(ui, "review", lambda *args: draft)
    monkeypatch.setattr(ui, "apply_review", lambda item: captured.append(item) or {"status": "accepted"})

    def snapshot():
        return replace(build_monitor_snapshot(root, RUN), status=status(running),
            status_source="offline-state-store+resident-host-status")

    app = HypoloomVNextMonitor(root, RUN, initial_snapshot=snapshot(), interval=300, web_enabled=False)
    monkeypatch.setattr(app, "action_refresh", lambda: None)

    async def exercise():
        async with app.run_test(size=(125, 42)) as pilot:
            button = app.query_one("#research-button", Button)
            assert str(button.label) == "Pause research"
            await pilot.press("s")
            await pilot.pause()
            assert isinstance(app.screen, ui.ResearchControlScreen)
            await pilot.press("escape")
            assert not captured
            await pilot.click("#research-button")
            await pilot.pause()
            assert await pilot.click("#research-confirm")
            await pilot.pause()
            assert captured == [draft]
            assert client.apply_review(draft)["status"] == "accepted"
            app._render(snapshot())
            assert str(button.label) == "Resume research"
            app.action_toggle_language()
            assert str(button.label) == "恢复研究"
            monkeypatch.setattr(ui, "review", lambda *args, item=client.review(root, RUN): item)
            await pilot.press("s")
            await pilot.pause()
            assert str(app.screen.confirm.label) == "恢复研究"
            await pilot.click("#research-confirm")
            await pilot.pause()
            assert [item["action"] for item in captured] == ["pause", "resume"]

    asyncio.run(exercise())


def test_reopen_frozen_fake_host_requires_review_and_remains_paused(tmp_path, bindings):
    import subprocess
    from hypoloom import research_control as client
    from hypoloom.paused_host import wake_launch
    from hypoloom.pool_run_recovery import launch_binding
    from hypoloom.runtime_bundle import prepare_runtime_bundle

    root = tmp_path / "state"
    bundle = prepare_runtime_bundle(root)
    args = ["serve", "--state-root", str(root), "--exit-when-terminal", "--agent-adapter", "fake"]
    host = WorkflowHost(root, host_launch=launch_binding(args))
    host.initialize()
    try:
        admission = preview(roster_source(1), bindings, run_id=RUN)
        assert host.handle(ControlRequest(1, "create", 0, "CREATE_RUN", admission.create_run_payload)).status == "accepted"
        assert host.handle(control(host, "pause")).status == "accepted"
        revision = host.store.latest_transition(RUN)["revision"]
    finally:
        host.close()
    item = client.review(root, RUN)
    assert item["status"] == "ready_for_review" and item["host"] == "offline", item
    assert "--restart-host" in item["apply_argv"]
    assert client.apply_review({**item, "host": "online"})["reason"] == "restart_requires_review"
    with pytest.raises(ValueError, match="changed"):
        wake_launch(root, RUN, revision - 1)
    entry = bundle / "hypoloom" / "cli.py"
    source = entry.read_bytes()
    entry.write_bytes(b"# changed")
    assert client.review(root, RUN)["blockers"] == ["original_bundle_unavailable"]
    entry.write_bytes(source)
    argv, cwd, transport = wake_launch(root, RUN, revision)
    assert transport == "none"
    with subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
        try:
            deadline = time.monotonic() + 12
            while not (root / "control.sock").exists() and time.monotonic() < deadline:
                if process.poll() is not None:
                    pytest.fail(process.stdout.read()[-1500:])
                time.sleep(.05)
            assert client.review(root, RUN)["phase"] == "PAUSED"
            with pytest.raises(BlockingIOError):
                wake_launch(root, RUN, revision)
            assert client.apply_review(item)["status"] == "accepted"
            assert client.apply_review(item)["status"] == "accepted"
        finally:
            process.terminate()
            process.wait(timeout=10)



def test_gpu_reservation_suspends_and_restores_even_without_selection_history(live):
    import os
    from test_live_gpu_selection import add_experiment, intent, A
    from types import SimpleNamespace

    host, pool = live
    document = host._research_contract("run").document
    host._research_contract = lambda _: SimpleNamespace(document=document, role_ids=["researcher"])
    key = add_experiment(host)
    assert host.shared_gpu.reserve(intent(), key).device_uuids == (A,)
    payload = {"run_id": "run", "scope": asdict(ParticipantScope()), "reason": "research"}
    request = ControlRequest(1, "pause", 2, "PAUSE", payload)
    assert host.handle(request).status == "accepted"
    reservation = pool.handle(os.getuid(), "status", {"key": key})
    assert reservation["state"] == "QUEUED" and not reservation["gpu_uuids"]
    assert host.resource_controls.status("run")["gpu_uuids"] == [A]
    reply = host.handle(ControlRequest(1, "resume", 3, "RESUME", payload))
    assert reply.status == "accepted", reply
    assert host.shared_gpu.reserve(intent(), key).device_uuids == (A,)



@pytest.mark.parametrize("adapter", ["antigravity", "codex", "claude"])
def test_subscription_resume_checks_local_login_and_proxy_without_model_calls(tmp_path, running, monkeypatch, adapter):
    import json
    from hypoloom.agent_runtime import RoutedRuntime
    from hypoloom.research_pause import check_resume
    from test_provider_modes import registry

    path = registry(tmp_path)
    config = json.loads(path.read_text())
    login = tmp_path / "private-login"
    config["providers"][adapter] = {**config.get("providers", {}).get(adapter, {}),
        "auth": "subscription", "login_file": str(login)}
    path.write_text(json.dumps(config))
    runtime = RoutedRuntime(path, provider=adapter)
    monkeypatch.setattr(running, "agent_runtime", runtime)
    monkeypatch.setattr(running, "_check_agent_runtime", lambda: None)
    monkeypatch.setattr(running, "_provider_retry_status", lambda run: {"state": "ready"})
    monkeypatch.setattr(runtime, "start", lambda *a, **kw: pytest.fail("a check cannot dispatch an agent"))
    try:
        assert "credentials_unavailable" in check_resume(running, RUN)["blockers"]
        login.touch(mode=0o600)
        login.write_text("disposable-subscription")
        monkeypatch.setattr(runtime.plan, "check_agent_proxies", lambda: [adapter])
        result = check_resume(running, RUN)
        assert result["blockers"] == [] and result["checks"]["proxies"] == [adapter]
        assert "disposable-subscription" not in json.dumps(result)
        def unavailable():
            raise ValueError("unreachable")
        monkeypatch.setattr(runtime.plan, "check_agent_proxies", unavailable)
        assert check_resume(running, RUN)["blockers"] == ["proxy_unavailable"]
    finally:
        runtime.close_diagnostics()


def test_skill_requires_explicit_selection_and_matching_root(running, monkeypatch, tmp_path):
    from hypoloom import research_control as client
    monkeypatch.setattr(client, "REPO", tmp_path)
    root = running.state_root
    options = client.discover("pause")
    assert options["status"] == "needs_selection" and options["runs"][0]["run_id"] == RUN
    assert client.discover("resume")["status"] == "empty"
    assert client.discover("pause", state_root=str(root))["status"] == "needs_selection"
    assert not client.discover("pause", "different", str(root))["runs"]
    missing = tmp_path / "missing"
    assert not client.discover("resume", RUN, str(missing))["runs"] and not missing.exists()
    assert not read_pause(running.store, RUN).requested



def test_skill_cli_uses_reviewed_arguments_and_refuses_conflicting_family(running, monkeypatch, capsys):
    import json
    from hypoloom import research_control as client
    monkeypatch.setattr(client, "request_over_socket", lambda sock, request, **kw: running.handle(request))
    assert client.main(["pause", "--state-root", str(running.state_root), "--run-id", RUN]) == 0
    review = json.loads(capsys.readouterr().out)
    assert review["status"] == "ready_for_review" and not read_pause(running.store, RUN).requested
    command = review["apply_argv"][len(client.MODULE):]
    monkeypatch.setenv("HYPOLOOM_RUNTIME_FAMILY", "other")
    assert client.main(command) == 2 and not read_pause(running.store, RUN).requested
    capsys.readouterr()
    monkeypatch.setenv("HYPOLOOM_RUNTIME_FAMILY", "hypoloom")
    assert client.main(command) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["status"] == "accepted" and receipt["request_id"] == review["request_id"]
    assert read_pause(running.store, RUN).requested
