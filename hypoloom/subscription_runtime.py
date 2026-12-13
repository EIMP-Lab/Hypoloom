"""Use unmodified signed-in CLIs. OAuth stays inside a separate client sandbox."""

from __future__ import annotations

import http.client
import json
import sys
import threading
import time
from pathlib import Path

from .agent_routing import LOGIN_FILES, SubscriptionProxyUnavailable
from .network_proxy import AttemptNetworkProxy, _Rejected

_DESTINATIONS = {
    "codex": {"chatgpt.com", "auth.openai.com", "api.openai.com", "ab.chatgpt.com"},
    "claude": {"api.anthropic.com", "console.anthropic.com", "platform.claude.com", "claude.ai"},
    "antigravity": {
        "oauth2.googleapis.com",
        "cloudcode-pa.googleapis.com",
        "daily-cloudcode-pa.googleapis.com",
        "daily-cloudcode-pa.sandbox.googleapis.com",
        "antigravity.googleapis.com",
        "antigravity-pa.googleapis.com",
        "accounts.google.com",
        "www.googleapis.com",
        "antigravity.google",
        "play.googleapis.com",
    },
}


class SubscriptionNetwork(AttemptNetworkProxy):
    """Only CONNECT to the selected service. TLS and authentication belong to its official CLI."""

    def __init__(self, path, route, budget, deadline, traffic_binding):
        self.route = route
        if route.adapter == "antigravity":
            # Google's model endpoint can return eight A and eight AAAA records.
            self.max_dns_answers = 16
        self.traffic = traffic_binding
        self.permit = None
        self.gate = threading.Lock()
        self._proxy_connected = False
        self._proxy_failure = None
        super().__init__(
            path,
            max_connections=budget.max_turns * 8 + 32,
            max_total_bytes=512 * 1024 * 1024,
            deadline_at=deadline,
        )

    @property
    def stream_idle_seconds(self):
        # First-token latency can exceed the proxy header timeout. The attempt
        # deadline still bounds the whole tunnel.
        return 600

    def _destination(self, method, value):
        host, port, path = super()._destination(method, value)
        if method != "CONNECT" or host not in _DESTINATIONS[self.route.adapter]:
            raise _Rejected(403, "domain outside the selected subscription provider")
        return host, port, path

    @property
    def proxy_failure(self):
        # A failed auxiliary connection alongside successful tunnels cannot
        # explain a login failure on its own. Never retain proxy response text.
        with self._lock:
            return None if self._proxy_connected else self._proxy_failure

    def _open_approved(self, host, port, addresses, deadline):
        proxy = getattr(self.route, "subscription_proxy", None)
        if proxy is None:
            return super()._open_approved(host, port, addresses, deadline)
        # The Host already checked every local DNS answer. Domain routing lets
        # the trusted loopback proxy resolve the final peer, as in an interactive
        # CLI. Never fall back between policies or connect directly on failure.
        if port != 443 or host not in _DESTINATIONS[self.route.adapter]:
            raise _Rejected(403, "domain outside the selected subscription provider")
        if self.route.subscription_proxy_mode == "domain":
            targets = (host,)
        elif self.route.subscription_proxy_mode == "ip":
            targets = addresses
        else:
            raise _Rejected(403, "invalid subscription proxy mode")
        failure = "subscription_proxy_tunnel_failed"
        for target in targets:
            self._check()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            connection = http.client.HTTPConnection(*proxy, timeout=remaining)
            try:
                connection.set_tunnel(target, port)
                connection.connect()
                stream, connection.sock = connection.sock, None
                with self._lock:
                    self._proxy_connected = True
                return stream
            except ConnectionRefusedError:
                # All targets use the same loopback listener.
                failure = SubscriptionProxyUnavailable.code
                break
            except (OSError, http.client.HTTPException):
                continue
            finally:
                connection.close()
        with self._lock:
            self._proxy_failure = failure
        raise _Rejected(502, "subscription proxy tunnel unavailable")

    def _connect(self, host, port):
        if self.traffic:
            with self.gate:
                if self.permit is None:
                    traffic, owner, connection, attempt = self.traffic
                    from .provider_traffic import ProviderDeferred

                    try:
                        self.permit = traffic.acquire(
                            model=self.route.model,
                            owner=owner,
                            connection=connection,
                            deadline=self.deadline_at,
                            cancelled=self._closed,
                            attempt_id=attempt,
                        )
                    except ProviderDeferred:
                        raise _Rejected(429, "provider deferred") from None
        return super()._connect(host, port)

    def close(self):
        super().close()
        with self.gate:
            if self.permit is not None:
                self.traffic[0].finish(self.permit, {})
                self.permit = None


class SubscriptionProtocol:
    path = None

    def __init__(self, route, effort):
        self.route = route
        self.codex = route.adapter == "codex"
        self.effort = effort


def account_sandbox(bwrap, route, network_socket, modules, extra_paths=()):
    """Share the same login, isolation and network boundary with quota reads."""
    from .full_cc_runtime import runtime_mounts

    route.check_login()
    native = [
        str(bwrap),
        "--unshare-all",
        "--die-with-parent",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--tmpfs",
        "/home",
        "--dir",
        "/home/agent",
        "--dir",
        "/workspace",
        "--dir",
        "/bin",
        "--dir",
        "/usr/bin",
        "--dir",
        "/usr/lib",
        "--dir",
        "/runtime",
    ]
    # No research paths, project config, personal home, account keyring, or unrelated logins.
    for source, target in runtime_mounts(extra_paths):
        native.extend(("--ro-bind", str(source), target))
    for module in modules:
        source = Path(module.__file__).resolve()
        native.extend(("--ro-bind", str(source), "/runtime/" + source.name))
    name = "agy" if route.adapter == "antigravity" else route.adapter
    native.extend(
        (
            "--ro-bind",
            str(route.executable),
            "/runtime/" + name,
            "--ro-bind",
            str(route.login_file),
            "/home/agent/" + LOGIN_FILES[route.adapter],
            "--ro-bind",
            str(network_socket),
            "/account.sock",
            "--ro-bind",
            "/etc/ssl/certs/ca-certificates.crt",
            "/etc/ssl/certs/ca-certificates.crt",
        )
    )
    return native


def launch_pair(*, bwrap, worker, options, route, network_socket, output_socket, session_root, extra_paths):
    """Launch the filesystem/tool worker and the CLI as siblings under the existing process guardian."""
    from . import (
        native_output,
        network_proxy,
        portable_cli,
        subscription_cli,
        subscription_context,
        subscription_quota,
    )

    native = account_sandbox(bwrap, route, network_socket,
        (native_output, network_proxy, portable_cli, subscription_cli, subscription_context, subscription_quota), extra_paths)
    directory = network_socket.parent / "mcp"
    directory.mkdir(mode=0o700)
    # A single disposable file, inaccessible to the workspace worker. The Host
    # validates its counters before publishing anything in diagnostics.
    snapshot = network_socket.parent / subscription_context.SNAPSHOT
    snapshot.touch(mode=0o600, exist_ok=False)
    native.extend(("--bind", str(snapshot), "/" + snapshot.name))
    native.extend(
        (
            "--ro-bind",
            str(directory),
            "/bridge",
            "--ro-bind",
            str(output_socket),
            "/output-validation.sock",
            "--bind",
            str(session_root),
            "/sessions",
            "--symlink",
            "/bin/bash",
            "/bin/sh",
            "--chdir",
            "/workspace",
            "--",
            "/usr/bin/python3",
            "/runtime/portable_cli.py",
            json.dumps(options, separators=(",", ":")),
        )
    )
    worker.extend(
        (
            "--die-with-parent",
            "--bind",
            str(directory),
            "/bridge",
            "--ro-bind",
            str(Path(subscription_cli.__file__).resolve()),
            "/runtime/subscription_cli.py",
            "--symlink",
            "/bin/bash",
            "/bin/sh",
            "--chdir",
            "/workspace",
            "--",
            "/usr/bin/python3",
            "/runtime/subscription_cli.py",
            "worker",
            json.dumps(options, separators=(",", ":")),
        )
    )
    # Both argv vectors contain paths and configuration only. The supervisor runs
    # from trusted project code with the same gate, deadline, and process group.
    return (
        sys.executable,
        "-I",
        "-B",
        str(Path(subscription_cli.__file__).resolve()),
        "supervise",
        str(directory / "tools.sock"),
        str(len(worker)),
        *worker,
        *native,
    )


def subscription_failure(output, route, *, proxy_failure=None):
    """Decode only errors emitted by the trusted runner, never vendor stderr."""
    from .provider_observation import AGY_LOGIN_WAITS
    from .subscription_cli import (
        AGY_STATUSES,
        SUBSCRIPTION_LOGIN_ERRORS,
        SUBSCRIPTION_TERMINAL_ERRORS,
        SUBSCRIPTION_TRANSIENT_ERRORS,
        token_counters,
    )

    packet = json.loads(output)
    if not isinstance(packet, dict):
        return {}
    error = packet.get("subscription_failure")
    login = error == "sign_in" and route.adapter == "antigravity"
    def login_wait(code, detail):
        # Only the trusted preflight envelope is eligible for a service wait.
        # A failed generation still follows the ordinary task retry policy.
        if not login or code not in AGY_LOGIN_WAITS:
            return {}
        return {"provider_failure": {"code": code, "source": "antigravity_login",
            **({"http_status": detail["http_status"]} if "http_status" in detail else {})}}

    if error in ("sign_in", "client_exit") and proxy_failure:
        if proxy_failure == SubscriptionProxyUnavailable.code:
            message = str(SubscriptionProxyUnavailable(
                route.adapter, route.subscription_proxy, getattr(route, "subscription_proxy_source", "registry")
            ))
        elif proxy_failure == "subscription_proxy_tunnel_failed":
            message = (
                f"{route.adapter} subscription proxy could not establish an HTTPS tunnel. "
                f"Check HTTP CONNECT support for {route.subscription_proxy_mode} targets and upstream connectivity."
            )
        else:
            return {}
        return {"subscription_proxy_error": proxy_failure, "provider_diagnostic": message,
                **({"subscription_client_error": {"source": "login_status", "code": proxy_failure}}
                   if error == "sign_in" else {}),
                **login_wait(proxy_failure, {})}
    if error == "usage":
        counts = token_counters(packet.get("counts"))
        summary = f"{route.adapter} returned missing or inconsistent subscription token counts"
        if counts:
            summary += " " + json.dumps(counts, sort_keys=True)
        return {
            "subscription_usage_error": counts,
            "provider_diagnostic": summary,
            "provider_accounting_error": summary,
        }
    if error == "sign_in" and not login:
        return {
            "subscription_client_error": {"source": "login_status", "code": "nonzero_exit"},
            "provider_diagnostic": f"{route.adapter} subscription sign-in unavailable. "
            "Check the CLI login and provider network access."
        }
    if login or (error == "client_exit" and type(packet.get("exit_code")) is int):
        code = packet.get("code")
        messages = SUBSCRIPTION_TERMINAL_ERRORS | SUBSCRIPTION_TRANSIENT_ERRORS
        if login:
            messages.update(SUBSCRIPTION_LOGIN_ERRORS)
            if not isinstance(code, str) or code not in messages:
                code = "subscription_login_unavailable"
        if (route.adapter == "claude" and error == "client_exit" and packet.get("source") == "rate_limit_event"
                and code == "subscription_rate_limited"):
            from .subscription_quota import validated
            return {"subscription_client_error": {"code": code, "source": "rate_limit_event"},
                    "quota_windows": validated("claude", packet.get("quota_windows", [])),
                    "provider_diagnostic": messages[code]}
        if route.adapter in ("codex", "antigravity") and isinstance(code, str) and code in messages:
            detail = {"code": code}
            if type(packet.get("exit_code")) is int:
                detail["exit_code"] = packet["exit_code"]
            if packet.get("source") in ("AGY_ERROR", "result", "stderr", "turn.failed", "error"):
                detail["source"] = packet["source"]
            if isinstance(packet.get("status"), str) and packet["status"] in AGY_STATUSES:
                detail["status"] = packet["status"]
            if type(packet.get("retryable")) is bool:
                detail["retryable"] = packet["retryable"]
            http = packet.get("http_status")
            if type(http) is int and 400 <= http <= 599:
                detail["http_status"] = http
            prefix = ("Codex" if route.adapter == "codex" else "Antigravity")
            if login:
                detail["source"] = "login_status"
                prefix += " sign-in check"
            if "http_status" in detail:
                prefix += f" HTTP {http}"
            return {"subscription_client_error": detail, "provider_diagnostic": f"{prefix}. {messages[code]}",
                    **login_wait(code, detail)}
        return {"provider_diagnostic": f"{route.adapter} exited with code {packet['exit_code']}"}
    return {}


def normalize_subscription(output, route, *, diagnostics=None):
    """Accept only the native CLI terminal usage captured outside the research sandbox."""
    from .subscription_cli import token_counters

    packet = json.loads(output)
    if (
        not isinstance(packet, dict)
        or packet.get("adapter") != route.adapter
        or not isinstance(packet.get("final"), str)
        or packet.get("model") != route.model
    ):
        raise ValueError("invalid native completion")
    if diagnostics is not None and route.adapter == "claude" and packet.get("quota_windows"):
        from .subscription_quota import validated
        diagnostics["quota_windows"] = validated("claude", packet["quota_windows"])
    values = packet["meter"]
    for key in ("turns", "input", "output", "cached", "created"):
        if type(values[key]) is not int or values[key] < 0:
            raise ValueError("invalid subscription counts")
    if (
        values["turns"] < 1
        or values["input"] + values["output"] + values["cached"] + values["created"] <= 0
    ):
        raise ValueError("missing subscription usage")
    if diagnostics is not None and "native_usage" in values:
        diagnostics["native_token_counts"] = token_counters(values["native_usage"])
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": packet["final"],
            "num_turns": values["turns"],
            "modelUsage": {route.model: {}},
            "usage": {
                "input_tokens": values["input"],
                "output_tokens": values["output"],
                "cache_read_input_tokens": values["cached"],
                "cache_creation_input_tokens": values["created"],
            },
        }
    ).encode()
