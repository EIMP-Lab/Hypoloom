"""Exact-ID TUI entry from a captured agent shell, using disposable state."""

import json
import shlex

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
