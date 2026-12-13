"""Launch the existing read-only Textual monitor outside a captured agent shell.

The helper owns no run state.  Inside tmux it places the existing monitor CLI
in a new window; otherwise it prints one complete command for an external
interactive terminal.  JSON monitoring deliberately bypasses this helper.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Sequence


_SAFE_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_TMUX_TARGET = re.compile(r"@[0-9]+\Z")
_TMUX_TIMEOUT_SECONDS = 10.0


class MonitorLaunchError(RuntimeError):
    """A fixed, non-sensitive launcher failure."""


class LauncherArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # noqa: ARG002 - argparse API
        raise MonitorLaunchError("invalid_arguments")


def _absolute_path(raw: str, *, existing_directory: bool = False) -> Path:
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise MonitorLaunchError("path_not_absolute")
    try:
        resolved = candidate.resolve(strict=existing_directory)
    except (OSError, RuntimeError) as exc:
        raise MonitorLaunchError("path_invalid") from exc
    if existing_directory and not resolved.is_dir():
        raise MonitorLaunchError("working_directory_invalid")
    return resolved


def _control_python(raw: str) -> Path:
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise MonitorLaunchError("python_invalid")
    executable = Path(os.path.abspath(raw))
    try:
        metadata = executable.stat()
    except OSError as exc:
        raise MonitorLaunchError("python_invalid") from exc
    if not stat.S_ISREG(metadata.st_mode) or not os.access(executable, os.X_OK):
        raise MonitorLaunchError("python_invalid")
    return executable


def _interval_text(value: float) -> str:
    if not math.isfinite(value) or value <= 0:
        raise MonitorLaunchError("interval_invalid")
    return format(value, ".15g")


def _web_port_text(value: int | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not 0 <= value <= 65535:
        raise MonitorLaunchError("web_port_invalid")
    return str(value)


def _monitor_argv(
    *,
    python: Path,
    state_root: Path,
    run_id: str,
    interval: str,
    web_port: str | None,
    web_enabled: bool,
) -> tuple[str, ...]:
    command = (
        "env",
        "PYTHONDONTWRITEBYTECODE=1",
        "HYPOLOOM_RUNTIME_FAMILY=hypoloom",
        str(python),
        "-m",
        "hypoloom.cli",
        "monitor",
        "--state-root",
        str(state_root),
        "--run-id",
        run_id,
        "--interval",
        interval,
    )
    if web_port is not None:
        command += ("--web-port", web_port)
    if not web_enabled:
        command += ("--no-web",)
    return command


def _external_command(working_directory: Path, monitor_argv: Sequence[str]) -> str:
    return (
        f"cd -- {shlex.quote(str(working_directory))} && "
        f"{shlex.join(tuple(monitor_argv))}"
    )


def monitor_commands(
    *,
    python: Path,
    working_directory: Path,
    state_root: Path,
    run_id: str,
    interval: float = 2.0,
    web_port: int | None = None,
    web_enabled: bool = True,
) -> dict:
    """Generate observer entry points from known identity; never launch or persist."""
    if _SAFE_RUN_ID.fullmatch(run_id) is None:
        raise MonitorLaunchError("run_id_invalid")
    options = ["--state-root", str(state_root), "--interval", _interval_text(interval)]
    port = _web_port_text(web_port)
    if port is not None:
        options += ["--web-port", port]
    if not web_enabled:
        options += ["--no-web"]
    argv = _monitor_argv(
        python=python,
        state_root=state_root,
        run_id=run_id,
        interval=_interval_text(interval),
        web_port=port,
        web_enabled=web_enabled,
    )
    return {
        "cc_command": shlex.join(["/autoresearch-monitor", run_id, *options]),
        "terminal_command": _external_command(working_directory, argv),
        "launcher_argv": [
            str(python),
            "-B",
            "-m",
            "hypoloom.monitor_launch",
            "--python",
            str(python),
            "--working-directory",
            str(working_directory),
            "--run-id",
            run_id,
            *options,
        ],
        "json_argv": [*argv, "--json"],
    }


def inspect_runs(
    *,
    python: str,
    working_directory: str,
    state_root: str | None = None,
    run_id: str | None = None,
    interval: float = 2.0,
    web_port: int | None = None,
    web_enabled: bool = True,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    """Reconstruct choices from existing stores, without an active-run pointer.

    StateStore owns the read-only connection and run-head semantics. Discovery
    reads only immediate project state roots, or the exact supplied root; it
    neither contacts Hosts nor treats durable ACTIVE as process liveness.
    """
    from .state_store import StateStore, StateStoreError, StateTransaction
    from .monitor import MonitorError, validate_monitor_source

    selected_python = _control_python(python)
    repository = _absolute_path(working_directory, existing_directory=True)
    _interval_text(interval)
    _web_port_text(web_port)
    if run_id is not None and _SAFE_RUN_ID.fullmatch(run_id) is None:
        raise MonitorLaunchError("run_id_invalid")
    if not 1 <= limit <= 100 or offset < 0:
        raise MonitorLaunchError("page_invalid")
    warnings, runs = [], []
    if state_root is not None:
        roots = [_absolute_path(state_root)]
    else:
        parent = repository / "state"
        try:
            roots = sorted(parent.iterdir()) if parent.exists() else []
        except OSError:
            roots = []
            warnings.append(
                {"state_root": str(parent), "reason": "state_roots_unreadable"}
            )
    deadline = time.monotonic() + 8
    for root in roots:
        if time.monotonic() >= deadline:
            warnings.append({"reason": "scan_incomplete"})
            break
        if state_root is None and (root.is_symlink() or not root.is_dir()):
            continue
        database = root / "state.sqlite"
        if not database.is_file():
            if state_root is not None:
                warnings.append(
                    {"state_root": str(root), "reason": "state_database_missing"}
                )
            continue
        try:
            with StateStore(
                root, busy_timeout_ms=250
            ).readonly_connection() as connection:
                connection.set_progress_handler(
                    lambda: int(time.monotonic() >= deadline), 1000
                )
                query = "SELECT run_id FROM workflow_runs"
                parameters = ()
                if run_id is not None:
                    query += " WHERE run_id=?"
                    parameters = (run_id,)
                tx = StateTransaction(connection)
                for row in connection.execute(query, parameters):
                    identifier = row["run_id"]
                    if (
                        not isinstance(identifier, str)
                        or _SAFE_RUN_ID.fullmatch(identifier) is None
                    ):
                        raise ValueError("invalid run identity")
                    head = tx.latest_transition(identifier)
                    if head is None or head["workflow_kind"] != "RUN":
                        raise ValueError("missing run head")
                    runs.append(
                        {
                            "run_id": identifier,
                            "state_root": str(root),
                            "durable_state": head["state"],
                            "revision": head["revision"],
                        }
                    )
        except (OSError, sqlite3.Error, StateStoreError, ValueError):
            warnings.append({"state_root": str(root), "reason": "state_unreadable"})
    runs.sort(key=lambda row: (row["run_id"], row["state_root"]), reverse=True)
    result = {
        "status": "needs_selection"
        if runs
        else "unavailable"
        if warnings
        else "not_found"
        if run_id
        else "empty",
        "runs": runs[offset : offset + limit],
        "total": len(runs),
        "warnings": warnings,
        "next_offset": offset + limit if offset + limit < len(runs) else None,
        "host_liveness": "not_checked",
        "discovery_scope": str(roots[0]) if state_root else str(repository / "state"),
    }
    # Never resolve ambiguity from only a page or an incomplete scan.
    if len(runs) == 1 and not warnings:
        selected = runs[0]
        try:
            validate_monitor_source(selected["state_root"], selected["run_id"])
        except MonitorError:
            result["status"] = "unavailable"
            result["warnings"].append(
                {"state_root": selected["state_root"], "reason": "source_changed"}
            )
        else:
            result.update(
                status="ready",
                selected=selected,
                commands=monitor_commands(
                    python=selected_python,
                    working_directory=repository,
                    state_root=Path(selected["state_root"]),
                    run_id=selected["run_id"],
                    interval=interval,
                    web_port=web_port,
                    web_enabled=web_enabled,
                ),
            )
    return result


def _ancestor_pids() -> set[int]:
    """Follow only the launcher's own process tree, without reading environments."""
    ancestors = set()
    pid = os.getppid()
    while pid > 1 and pid not in ancestors:
        ancestors.add(pid)
        try:
            status = Path(f"/proc/{pid}/status").read_bytes()
        except OSError:
            break
        parent = re.search(rb"^PPid:\s+([0-9]+)$", status, re.MULTILINE)
        if not parent:
            break
        pid = int(parent[1])
    return ancestors


def _tmux_access_denied(stderr: str) -> bool:
    return "Operation not permitted" in stderr or "Permission denied" in stderr


def _parent_tmux_session(tmux: str) -> str | None:
    """A captured agent shell can lose TMUX while still running under a pane."""
    try:
        panes = subprocess.run(
            (tmux, "list-panes", "-a", "-F", "#{session_id} #{pane_pid}"),
            check=False,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_TMUX_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if panes.returncode:
        if _tmux_access_denied(panes.stderr):
            print("monitor launcher: tmux_access_denied", file=sys.stderr)
        return None
    ancestors = _ancestor_pids()
    sessions = set()
    for row in panes.stdout.splitlines():
        match = re.fullmatch(r"(\$[0-9]+) ([0-9]+)", row)
        if match and int(match[2]) in ancestors:
            sessions.add(match[1])
    # Linked windows can put the same pane in multiple sessions.
    return sessions.pop() if len(sessions) == 1 else None


def _tmux_preflight(
    *, python: Path, working_directory: Path, monitor_argv: Sequence[str]
) -> None:
    environment = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "HYPOLOOM_RUNTIME_FAMILY": "hypoloom",
    }
    checks = (
        (
            (str(python), "-c", "import hypoloom.tui"),
            "TUI unavailable; install 'hypoloom[monitor]' or use --json",
        ),
        (
            (
                str(python),
                "-c",
                "import sys; from hypoloom.monitor import validate_monitor_source; "
                "validate_monitor_source(sys.argv[1], sys.argv[2])",
                monitor_argv[monitor_argv.index("--state-root") + 1],
                monitor_argv[monitor_argv.index("--run-id") + 1],
            ),
            "monitor snapshot unavailable; use --json for details",
        ),
    )
    for command, failure in checks:
        try:
            completed = subprocess.run(
                command,
                check=False,
                cwd=working_directory,
                env=environment,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=_TMUX_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MonitorLaunchError(failure) from exc
        if completed.returncode != 0:
            raise MonitorLaunchError(failure)


def launch(
    *,
    python: str,
    working_directory: str,
    state_root: str,
    run_id: str,
    interval: float,
    web_port: int | None = None,
    web_enabled: bool = True,
) -> int:
    if _SAFE_RUN_ID.fullmatch(run_id) is None:
        raise MonitorLaunchError("run_id_invalid")
    selected_python = _control_python(python)
    selected_working_directory = _absolute_path(
        working_directory, existing_directory=True
    )
    selected_state_root = _absolute_path(state_root, existing_directory=False)
    selected_interval = _interval_text(interval)
    selected_web_port = _web_port_text(web_port)
    monitor_argv = _monitor_argv(
        python=selected_python,
        state_root=selected_state_root,
        run_id=run_id,
        interval=selected_interval,
        web_port=selected_web_port,
        web_enabled=web_enabled,
    )

    tmux = shutil.which("tmux")
    target_session = ()
    if not os.environ.get("TMUX"):
        session = _parent_tmux_session(tmux) if tmux else None
        if session is None:
            print(_external_command(selected_working_directory, monitor_argv))
            return 0
        target_session = ("-t", f"{session}:")
    if tmux is None:
        raise MonitorLaunchError("tmux_not_found")
    _tmux_preflight(
        python=selected_python,
        working_directory=selected_working_directory,
        monitor_argv=monitor_argv,
    )
    tmux_command = (
        tmux,
        "new-window",
        *target_session,
        "-P",
        "-F",
        "#{window_id}",
        "-n",
        "hypoloom-monitor",
        "-c",
        str(selected_working_directory),
        f"exec {shlex.join(monitor_argv)}",
    )
    try:
        completed = subprocess.run(
            tmux_command,
            check=False,
            capture_output=True,
            text=True,
            timeout=_TMUX_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MonitorLaunchError("tmux_launch_failed") from exc
    if completed.returncode and _tmux_access_denied(completed.stderr):
        raise MonitorLaunchError("tmux_access_denied")
    target = completed.stdout.strip()
    if completed.returncode != 0 or _TMUX_TARGET.fullmatch(target) is None:
        raise MonitorLaunchError("tmux_launch_failed")
    print(f"monitor TUI started in tmux window {target}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = LauncherArgumentParser(
        description="Launch the read-only Textual monitor in an external PTY."
    )
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--working-directory", default=str(Path.cwd()))
    parser.add_argument("--state-root")
    identity = parser.add_mutually_exclusive_group()
    identity.add_argument("--run-id")
    identity.add_argument(
        "--open",
        metavar="RUN_ID",
        dest="open_id",
        help="discover one exact run and launch its TUI in tmux or print the external command",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="read-only discovery and complete commands; never open a monitor",
    )
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument(
        "--web-port",
        type=int,
        help="TUI Web port on 127.0.0.1 (0 lets the OS choose)",
    )
    parser.add_argument(
        "--no-web",
        action="store_false",
        dest="web_enabled",
        help="do not start the TUI-owned loopback Web observer",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    try:
        arguments = build_parser().parse_args(argv)
        if os.environ.get("HYPOLOOM_RUNTIME_FAMILY") not in (None, "", "hypoloom"):
            raise MonitorLaunchError("conflicting_runtime_family")
        opening = arguments.open_id is not None
        if opening and arguments.inspect:
            raise MonitorLaunchError("invalid_arguments")
        run_id = arguments.open_id if opening else arguments.run_id
        state_root = arguments.state_root
        if opening or arguments.inspect or run_id is None or state_root is None:
            result = inspect_runs(
                python=arguments.python,
                working_directory=arguments.working_directory,
                state_root=state_root,
                run_id=run_id,
                interval=arguments.interval,
                web_port=arguments.web_port,
                web_enabled=arguments.web_enabled,
                limit=arguments.limit,
                offset=arguments.offset,
            )
            if not opening or result["status"] != "ready":
                print(json.dumps(result, ensure_ascii=False, sort_keys=True))
                return 2 if opening else 0
            state_root = result["selected"]["state_root"]
            run_id = result["selected"]["run_id"]
        return launch(
            python=arguments.python,
            working_directory=arguments.working_directory,
            state_root=state_root,
            run_id=run_id,
            interval=arguments.interval,
            web_port=arguments.web_port,
            web_enabled=arguments.web_enabled,
        )
    except MonitorLaunchError as exc:
        print(f"monitor launcher: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
