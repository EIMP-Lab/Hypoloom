"""Validate a managed restart without clearing the operator's pause."""
from __future__ import annotations

from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys

from .gpu_pool_lifecycle import _hold_controller
from .host_settings import runtime_environment_id
from .pool_run_recovery import recovery_launch
from .research_pause import CONTROLLABLE, read_pause
from .state_store import StateStore


def verify_target(root: Path, run_id: str, revision: int):
    """Caller holds controller.lock. Validate again in serve before recovery."""
    store = StateStore(root)
    if (root.is_symlink() or root.stat().st_uid != os.geteuid() or root.stat().st_mode & 0o077
            or (root / "state.sqlite").is_symlink()
            or store.inspect("SELECT run_id FROM workflow_runs") != ({"run_id": run_id},)):
        raise ValueError("unsafe_run_root")
    head = store.latest_transition(run_id)
    if (not head or head["revision"] != revision or head["state"] not in CONTROLLABLE
            or not read_pause(store, run_id).requested):
        raise ValueError("pause_review_changed")
    if store.inspect("SELECT 1 FROM execution_attempts WHERE state='OPEN' LIMIT 1"):
        raise ValueError("unfinished_attempts_require_recovery")
    first = store.inspect("SELECT payload_json FROM workflow_transitions WHERE workflow_id=? AND revision=1 "
                          "AND state='CREATED'", (run_id,))
    launch = json.loads(first[0]["payload_json"]).get("host_launch") if first else None
    bundle = root / "bundle"
    package = bundle / "hypoloom"
    if (not isinstance(launch, dict) or not (package / "paused_host.py").is_file()
            or Path(launch["python"]).resolve() != Path(sys.executable).resolve()
            or bundle.is_symlink() or any(path.is_symlink() for path in bundle.rglob("*"))
            or launch.get("bundle_id") != runtime_environment_id(package, ())):
        raise ValueError("original_bundle_unavailable")
    return {"state_root": str(root), "launch": launch}


def wake_launch(root: Path, run_id: str, revision: int):
    with ExitStack() as locks:
        _hold_controller(root, locks)
        target = verify_target(root, run_id, revision)
        argv, directory, transport = recovery_launch(target, paused=True)
        argv.extend(["--wake-run-id", run_id, "--wake-expected-revision", str(revision)])
        return argv, directory, transport


def offline_checks(root, run_id, revision):
    from .agent_routing import options
    from .agent_runtime import RoutedRuntime
    from .cli import build_parser
    from .gpu_pool import PoolError
    from .gpu_pool_client import PoolClient, validate_pool_snapshot
    from .host_settings import validate_private_settings
    from .resource_controls import selection_history

    argv, _, transport = wake_launch(root, run_id, revision)
    checks = {"runtime": "original_bundle", "gpu_count": 0}
    args = build_parser().parse_args(argv[3:])
    if args.agent_config:
        try:
            runtime = RoutedRuntime(args.agent_config, adapter=args.agent_adapter,
                bwrap=args.claude_bwrap or "/usr/bin/bwrap", **options(args))
        except (ValueError, RuntimeError, OSError):
            raise ValueError("runtime_changed") from None
        try:
            try:
                runtime.environment(os.environ)
                checks["credentials"] = "local_files_or_environment"
            except (ValueError, OSError):
                raise ValueError("credentials_unavailable") from None
            try:
                checks["proxies"] = runtime.plan.check_agent_proxies()
            except ValueError:
                raise ValueError("proxy_unavailable") from None
        finally:
            runtime.close_diagnostics()
    elif transport == "settings":
        try:
            validate_private_settings(Path(args.claude_settings))
        except (RuntimeError, OSError):
            raise ValueError("credentials_unavailable") from None
        checks["credentials"] = "private_settings"
    elif transport == "environment":
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise ValueError("credentials_unavailable")
        checks["credentials"] = "environment"
    if args.gpu_pool_socket:
        history = selection_history(StateStore(root), run_id)
        devices = history[-1]["gpu_uuids"] if history else args.gpu_device_uuid or []
        try:
            client = PoolClient(args.gpu_pool_socket, expected_server_uid=args.gpu_pool_server_uid)
            validate_pool_snapshot(client.request("snapshot", {}), aci_version=27, allowed_gpu_uuids=devices)
        except PoolError:
            raise ValueError("gpu_unavailable") from None
        checks["gpu_count"] = len(devices)
    return checks


def wake(root, run_id, revision):
    helper = Path(__file__).resolve().parent.parent / ".claude/skills/autoresearch/scripts/manage_host.py"
    try:
        result = subprocess.run([sys.executable, "-B", str(helper), "wake", "--state-root", str(root),
            "--run-id", run_id, "--expected-revision", str(revision), "--ready-timeout", "30"],
            capture_output=True, timeout=45)
        return result.returncode == 0 and json.loads(result.stdout)["status"] == "ready_paused"
    except (OSError, subprocess.TimeoutExpired, KeyError, ValueError):
        return False
