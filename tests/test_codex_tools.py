"""Offline Codex tool admission, isolation and failure handling."""

import json
import os
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_agent_runtimes import route

from hypoloom import codex_tools
from hypoloom.agent_context import agent_failure_stage, agent_retry_class, operational_agent_failure
from hypoloom.agent_runtime import Route, RoutedRuntime
from hypoloom.claude_agent_host import SandboxUnavailable
from hypoloom.observer_reliability import _attribution
from hypoloom.portable_cli import codex_tool_unavailable
from hypoloom.subscription_runtime import account_sandbox
from hypoloom.workflow_host import WorkflowHost


def executable(path, script):
    path.write_text("#!/bin/bash\nset -eu\n" + script + "\n")
    path.chmod(0o700)
    return path


def test_tools_are_pinned_probed_once_and_rechecked_at_launch(tmp_path, monkeypatch):
    cli = executable(tmp_path / "cli", "exit 0")
    link = tmp_path / "bin" / "codex"
    link.parent.mkdir()
    link.symlink_to(cli)
    tools = [executable(tmp_path / name, """
        test "$1" = --help
        test -x /runtime/codex
        test ! -e /runtime/other
        test ! -e /home/agent/.codex/auth.json
        test ! -e /account.sock
        test ! -e /inputs
        test -z "${OPENAI_API_KEY:-}"
    """) for name in (codex_tools.CODE_HOST, codex_tools.EXEC_SERVER)]
    executable(tmp_path / "other", "exit 1")
    executable(link.parent / codex_tools.CODE_HOST, "exit 1")
    models = {name: route("codex", link) for name in ("model-a", "model-b")}
    config = tmp_path / "routes.json"
    config.write_text(json.dumps({"default_model": "model-a", "models": models}))
    monkeypatch.setenv("OPENAI_API_KEY", "unused-fixture")
    seen = []
    original = codex_tools.probe

    def record(bwrap, selected):
        seen.append(selected.executable)
        return original(bwrap, selected)

    monkeypatch.setattr(codex_tools, "probe", record)
    runtime = RoutedRuntime(config)
    try:
        runtime.preflight(model="model-a", provider_environment={"OPENAI_API_KEY": "unused-fixture"})
        assert seen == [cli]
        assert runtime.codex_tools == {name: [tool.name for tool in tools] for name in models}
        for tool in tools:
            assert runtime.runtime_files.count(tool) == 1
        tools[0].unlink()
        with pytest.raises(SandboxUnavailable, match=codex_tools.CODE_HOST):
            runtime.preflight(model="model-a", provider_environment={"OPENAI_API_KEY": "unused-fixture"})
    finally:
        runtime.close_diagnostics()


def test_legacy_cli_and_incomplete_installs(tmp_path):
    cli = executable(tmp_path / "codex", "exit 2")

    def check():
        selected = Route.parse("model", route("codex", cli))
        return codex_tools.probe(Path("/usr/bin/bwrap"), selected)

    assert check() == []
    executable(cli, 'echo "code_mode_host    stable   true"')
    with pytest.raises(codex_tools.CodexToolsUnavailable, match=codex_tools.CODE_HOST):
        check()
    helper = executable(tmp_path / codex_tools.CODE_HOST, "echo private-info; exit 1")
    with pytest.raises(codex_tools.CodexToolsUnavailable, match="failed to start") as exc:
        check()
    assert "private-info" not in str(exc.value)
    helper.chmod(0o600)
    with pytest.raises(codex_tools.CodexToolsUnavailable, match="regular executable"):
        check()
    helper.unlink()
    helper.symlink_to(cli)
    with pytest.raises(codex_tools.CodexToolsUnavailable, match="regular executable"):
        check()
    assert Route.parse("model", route("antigravity", cli)).codex_helpers == ()


def test_package_metadata_cannot_select_arbitrary_binaries(tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    cli = executable(folder / "codex", "exit 0")
    (tmp_path / "codex-package.json").write_text(json.dumps(
        {"entrypoint": "bin/codex", "execServer": "/usr/bin/true"}))
    selected = Route.parse("model", route("codex", cli))
    assert selected.codex_helpers == ()
    with pytest.raises(codex_tools.CodexToolsUnavailable, match=codex_tools.EXEC_SERVER):
        codex_tools.probe(Path("/usr/bin/bwrap"), selected)


def test_only_cli_startup_errors_can_override_a_completed_turn():
    message = "failed to spawn code-mode host /runtime/codex-code-mode-host: host executable was not found"
    tail = (json.dumps({"type": "item.completed", "item": {"type": "agent_message",
            "text": "x" * 100000 + message}}) + '\n{"type":"turn.completed"}').encode()
    for kind in ("agent_message", "mcp_tool_call", "error"):
        item = {"type": kind, "message": message, "text": message}
        events = BytesIO(json.dumps({"type": "item.completed", "item": item}).encode() + b"\n" + tail)
        assert codex_tool_unavailable(events) is (kind == "error")
        assert events.tell() == len(events.getvalue())
    assert not codex_tool_unavailable(BytesIO(tail), b"error: permission denied")
    assert codex_tool_unavailable(BytesIO(json.dumps({"type": "turn.failed",
        "error": {"message": message}}).encode()))


def test_tool_failure_is_terminal_and_blocks_only_the_same_report_route():
    code = "codex_tool_runtime_unavailable"
    details = {"failure_code": code, "diagnostics": {"runtime_adapter": "codex", code: True},
               "request": {"required_model_identity": "model-a", "required_adapter_version": "codex/1"}}
    assert agent_retry_class(code, details, retryable=True) is None
    assert operational_agent_failure(details)
    assert agent_failure_stage(code, details) == "agent_workspace"
    assert _attribution(details, "FAILED", None, None)["category"] == "framework"
    host = SimpleNamespace(
        _expert_final_failures=lambda _: [{"attempt_id": "a1", "failure_code": code}],
        store=SimpleNamespace(inspect=lambda *_: [{"attempt_id": "a1", "observation_json": json.dumps(details)}]),
    )
    request = SimpleNamespace(run_id="r", **details["request"])
    assert WorkflowHost._blocked_report_source(host, request) == ("a1", "codex", code)
    request.required_model_identity = "model-b"
    assert WorkflowHost._blocked_report_source(host, request) is None


def test_installed_codex_helpers_in_account_sandbox(tmp_path):
    if not os.environ.get("HYPOLOOM_TEST_AGENT_BINARIES") or not shutil.which("codex"):
        pytest.skip("requires opt-in to run the installed Codex CLI")
    login = tmp_path / "login"
    login.write_text("{}")
    login.chmod(0o600)
    socket = tmp_path / "offline"
    socket.touch()
    selected = Route.parse("model", route("codex", shutil.which("codex")),
                           auth="subscription", login_file=login)
    names = codex_tools.probe(Path("/usr/bin/bwrap"), selected)
    base = account_sandbox("/usr/bin/bwrap", selected, socket, ())
    for name in names:
        subprocess.run([*base, "--", "/runtime/" + name, "--help"], check=True, timeout=10,
                       env={"PATH": "/usr/bin:/bin", "HOME": "/home/agent"}, capture_output=True)
