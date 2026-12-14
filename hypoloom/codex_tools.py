"""Pin the native Codex tools beside the resolved CLI and test them offline."""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

CODE_HOST = "codex-code-mode-host"
EXEC_SERVER = "codex-exec-server"


class CodexToolsUnavailable(ValueError):
    code = "codex_tool_runtime_unavailable"

    def __init__(self, name, reason):
        super().__init__(
            f"Codex tool preflight failed. {name} {reason}. "
            "Restore the complete Codex CLI installation and inspect again."
        )


def _validate(path: Path) -> None:
    try:
        if stat.S_ISREG(path.lstat().st_mode) and os.access(path, os.X_OK) and path.resolve() == path:
            return
    except OSError:
        pass
    raise CodexToolsUnavailable(path.name, "must be a regular executable beside the CLI")


def discover(executable: Path) -> tuple[Path, ...]:
    """Never mount an installation directory or follow a helper symlink."""
    helpers = []
    for name in (CODE_HOST, EXEC_SERVER):
        path = executable.with_name(name)
        if os.path.lexists(path):
            _validate(path)
            helpers.append(path)
    return tuple(helpers)


def mounts(route):
    for path in route.codex_helpers:
        _validate(path)
        yield from ("--ro-bind", str(path), "/runtime/" + path.name)


def _declares_exec_server(executable: Path) -> bool:
    # Package metadata is only a requirement hint, never a source of mount paths.
    manifest = executable.parent.parent / "codex-package.json"
    try:
        info = manifest.lstat()
        if stat.S_ISREG(info.st_mode) and info.st_size <= 64 * 1024:
            package = json.loads(manifest.read_bytes())
            return (isinstance(package, dict) and package.get("entrypoint") == "bin/" + executable.name
                    and bool(package.get("execServer")))
    except (OSError, ValueError, RecursionError):
        pass
    return False


def probe(bwrap: Path, route) -> list[str]:
    """Use the client mounts without a login, inherited environment, sockets or worktree."""
    from .full_cc_runtime import isolated_cli_argv

    names = [path.name for path in route.codex_helpers]
    if EXEC_SERVER not in names and _declares_exec_server(route.executable):
        raise CodexToolsUnavailable(EXEC_SERVER, "is missing from the installed package")
    base = isolated_cli_argv(bwrap, route)
    base.extend(("--dir", "/home/agent/.codex", "--symlink", "/bin/bash", "/bin/sh",
                 "--chdir", "/workspace", "--"))

    def run(name, *args):
        try:
            return subprocess.run(
                [*base, "/runtime/" + name, *args], timeout=8, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if name == "codex" else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "HOME": "/home/agent",
                                                "CODEX_HOME": "/home/agent/.codex"},
            )
        except (OSError, subprocess.TimeoutExpired):
            raise CodexToolsUnavailable(name, "could not start in the isolated sandbox") from None

    if CODE_HOST not in names:
        # Older monolithic clients may not expose this feature or the features command.
        features = run("codex", "features", "list")
        if features.returncode in (126, 127) or features.returncode < 0:
            raise CodexToolsUnavailable("codex", "could not start in the isolated sandbox")
        if any(fields[0] == b"code_mode_host" and fields[-1] == b"true"
               for line in features.stdout.splitlines() if (fields := line.split())):
            raise CodexToolsUnavailable(CODE_HOST, "is required by this CLI but missing")
    for name in names:
        if run(name, "--help").returncode:
            raise CodexToolsUnavailable(name, "failed to start in the isolated sandbox")
    return names
