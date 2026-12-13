"""Exact-ID TUI entry from a captured agent shell, using disposable state."""

import json
import shlex
import subprocess
from pathlib import Path

import pytest

from hypoloom import monitor_launch
from hypoloom.state_store import HostWriterCapability, StateStore
from hypoloom.workflow_host import installed_run_version


def _failed_run(root):
    with StateStore(root, HostWriterCapability.issue()) as store:
        with store.transaction() as tx:
            tx.create_run("study-1", installed_run_version())
            tx.record_command({
                "command_id": "end", "run_id": "study-1", "workflow_id": "study-1",
                "command_type": "FINAL_REPORT_FAILED", "request": {},
            })
            tx.append_transition({
                "workflow_id": "study-1", "run_id": "study-1", "revision": 1,
                "workflow_kind": "RUN", "state": "FAILED", "command_id": "end",
            })


def test_open_discovers_real_directory_and_preserves_terminal_flags(tmp_path, monkeypatch, capsys):
    root = tmp_path / "state" / "custom's path"
    _failed_run(root)
    before = (root / "state.sqlite").read_bytes()
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    opts = ["--working-directory", str(tmp_path), "--no-web", "--interval", "1.5"]
    assert monitor_launch.main([*opts, "--open", "study-1"]) == 0
    line = capsys.readouterr().out.strip()
    assert monitor_launch.main([*opts, "--inspect", "--run-id", "study-1"]) == 0
    discovery = json.loads(capsys.readouterr().out)
    assert discovery["selected"]["durable_state"] == "FAILED"
    assert line == discovery["commands"]["terminal_command"]
    args = shlex.split(line)
    assert args[args.index("--state-root") + 1] == str(root)
    assert args[-3:] == ["--interval", "1.5", "--no-web"]
    assert (root / "state.sqlite").read_bytes() == before


def test_ancestor_lookup_follows_nested_shells_and_stops_at_hidden_parent(monkeypatch):
    def status(path):
        if str(path) == "/proc/321/status":
            return b"Name:\tbash\nPPid:\t123\nUid:\t1000\n"
        if str(path) == "/proc/123/status":
            return b"Name:\tagy\nPPid:\t42\n"
        assert str(path) == "/proc/42/status"
        raise PermissionError

    monkeypatch.setattr(monitor_launch.os, "getppid", lambda: 321)
    monkeypatch.setattr(Path, "read_bytes", status)
    assert monitor_launch._ancestor_pids() == {321, 123, 42}


@pytest.mark.parametrize("inherited", [True, False])
def test_open_in_agent_pane_targets_its_session(tmp_path, monkeypatch, capsys, inherited):
    root = tmp_path / "state" / "selected"
    _failed_run(root)
    monkeypatch.setenv("TMUX", "/tmp/example,123,0" if inherited else "")
    monkeypatch.delenv("TMUX_PANE", raising=False)
    monkeypatch.setattr(monitor_launch.shutil, "which", lambda _: "/bin/tmux")
    monkeypatch.setattr(monitor_launch, "_ancestor_pids", lambda: {123, 321})
    calls = []

    def run(argv, **kwargs):
        calls.append(argv[1])
        if argv[1] == "list-panes":
            return subprocess.CompletedProcess(argv, 0, "$2 456\n$9 321\n")
        if argv[1] == "new-window":
            if inherited:
                assert "-t" not in argv
            else:
                assert argv[argv.index("-t") + 1] == "$9:"
            assert shlex.split(argv[-1])[-3:] == ["--interval", "3", "--no-web"]
            return subprocess.CompletedProcess(argv, 0, "@17\n")
        assert argv[1] == "-c"
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(monitor_launch.subprocess, "run", run)
    assert monitor_launch.main(["--open", "study-1", "--state-root", str(root),
                                "--interval", "3", "--no-web"]) == 0
    assert calls == ([] if inherited else ["list-panes"]) + ["-c", "-c", "new-window"]
    assert capsys.readouterr().out == "monitor TUI started in tmux window @17\n"


@pytest.mark.parametrize("panes", [
    "$1 456\n",  # A single unrelated session is insufficient.
    "$1 123\n$2 123\n",  # A linked window belongs to both sessions.
    "invalid 123\n",
    None,
])
def test_stripped_tmux_never_guesses_session(tmp_path, monkeypatch, capsys, panes):
    root = tmp_path / "state" / "selected"
    _failed_run(root)
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setattr(monitor_launch.shutil, "which", lambda _: "/bin/tmux")
    monkeypatch.setattr(monitor_launch, "_ancestor_pids", lambda: {123})

    def run(argv, **kwargs):
        assert argv[1] == "list-panes"
        if panes is None:
            return subprocess.CompletedProcess(argv, 1, "", "Operation not permitted")
        return subprocess.CompletedProcess(argv, 0, panes)

    monkeypatch.setattr(monitor_launch.subprocess, "run", run)
    assert monitor_launch.main(["--open", "study-1", "--state-root", str(root)]) == 0
    output = capsys.readouterr()
    assert output.out.startswith("cd -- ") and "study-1" in output.out
    assert ("tmux_access_denied" in output.err) == (panes is None)


@pytest.mark.parametrize("condition", ["absent", "ambiguous", "incomplete"])
def test_open_never_guesses_a_run(tmp_path, monkeypatch, capsys, condition):
    monkeypatch.setattr(monitor_launch, "launch", lambda **kw: pytest.fail("unexpected launch"))
    if condition != "absent":
        _failed_run(tmp_path / "state" / "first")
        other = tmp_path / "state" / "other"
        if condition == "ambiguous":
            _failed_run(other)
        else:
            other.mkdir()
            (other / "state.sqlite").write_bytes(b"unreadable")
    assert monitor_launch.main(["--working-directory", str(tmp_path), "--open", "study-1"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["status"] in {"not_found", "needs_selection", "unavailable"}
    assert "selected" not in result
    assert bool(result["warnings"]) == (condition == "incomplete")


def test_open_exact_root_and_reject_conflicting_actions(tmp_path, monkeypatch):
    root = tmp_path / "external"
    _failed_run(root)
    opened = []
    monkeypatch.setattr(monitor_launch, "launch", lambda **kw: opened.append(kw) or 0)
    opts = ["--working-directory", str(tmp_path), "--open", "study-1", "--state-root", str(root)]
    assert monitor_launch.main([*opts, "--inspect"]) == 2
    assert monitor_launch.main([*opts, "--run-id", "different"]) == 2
    assert not opened
    assert monitor_launch.main(opts) == 0
    assert len(opened) == 1
    assert opened[0]["state_root"] == str(root) and opened[0]["run_id"] == "study-1"
