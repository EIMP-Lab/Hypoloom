"""Exercise the managed Host readiness loop without starting a real Host."""
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def host(monkeypatch, tmp_path):
    path = Path(__file__).resolve().parents[1] / ".claude/skills/autoresearch/scripts/manage_host.py"
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    wait = runpy.run_path(str(path))["_wait_until_ready"]
    namespace = wait.__globals__
    context = namespace["Context"](tmp_path, tmp_path / "control.sock", "environment")
    properties = Mock()
    probe = Mock(return_value=True)
    monkeypatch.setitem(namespace, "_unit_properties", properties)
    monkeypatch.setitem(namespace, "_socket_state", lambda path: "socket")
    monkeypatch.setitem(namespace, "_control_socket_is_ready", probe)
    monkeypatch.setitem(namespace, "time", SimpleNamespace(monotonic=lambda: 0.0, sleep=lambda _: None))

    def check(states, launcher, timeout=1.0):
        properties.side_effect = [{"LoadState": "loaded", "ActiveState": state} for state in states]
        wait(context, None, {}, timeout, launcher)

    return SimpleNamespace(check=check, error=namespace["ManagedHostError"], probe=probe, properties=properties)


def test_scope_waits_for_activation_before_probing_socket(host):
    host.check(["inactive", "inactive", "active"], SimpleNamespace(poll=lambda: None))
    assert host.properties.call_count == 3
    host.probe.assert_called_once()


@pytest.mark.parametrize("states", [["failed"], ["active", "inactive"]])
def test_scope_failure_or_loss_after_activation_is_terminal(host, states):
    host.probe.return_value = False
    with pytest.raises(host.error, match="host_process_failed"):
        host.check(states, SimpleNamespace(poll=lambda: None))


def test_scope_exit_while_activation_pending_fails_fast(host):
    with pytest.raises(host.error, match="host_process_failed"):
        host.check(["inactive"], SimpleNamespace(poll=Mock(side_effect=[None, 1])))
    host.probe.assert_not_called()


def test_pending_scope_still_obeys_readiness_deadline(host):
    with pytest.raises(host.error, match="host_ready_timeout"):
        host.check(["inactive"], SimpleNamespace(poll=lambda: None), timeout=0)
    host.probe.assert_not_called()


def test_inactive_service_is_still_a_failure(host):
    with pytest.raises(host.error, match="host_process_failed"):
        host.check(["inactive"], None)
