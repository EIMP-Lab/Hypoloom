"""Standard-library launch supervisor, isolated MCP stdio bridge and native usage readers."""

from __future__ import annotations

import json
import os
import re
import socket
import socketserver
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

_SOCKET = "/bridge/tools.sock"

# For failed calls only fixed categories and allowlisted metadata leave the
# account sandbox. The Host renders explanations without raw provider text.
SUBSCRIPTION_TERMINAL_ERRORS = {
    "subscription_region_unsupported": "The provider does not support this request location. Check regional availability or select another provider.",
    "subscription_model_unavailable": "The selected model is unavailable. Check the CLI version and the account's model list.",
    "subscription_access_denied": "Access denied. Check subscription sign-in and model permissions.",
    "subscription_quota_exhausted": "Subscription quota exhausted. Check account usage before starting a new run.",
    "subscription_request_rejected": "The provider rejected the request. Check the selected model and request settings.",
    "subscription_client_error": "The client reported a non-retryable error. Check the CLI installation and settings.",
}
SUBSCRIPTION_TRANSIENT_ERRORS = {
    "subscription_rate_limited": "The provider temporarily rate-limited the request.",
    "subscription_service_unavailable": "The provider reported a temporary service failure.",
    "subscription_network_error": "The client could not reach the provider. Check network and proxy connectivity.",
}
SUBSCRIPTION_LOGIN_ERRORS = {
    "subscription_login_timeout": "The subscription sign-in check timed out.",
    "subscription_login_required": "The CLI requires a fresh sign-in. Restore the subscription login and request recovery.",
    "subscription_login_unavailable": "The subscription sign-in check failed without a recognized cause.",
}
_ERROR_BYTES = 64 * 1024
AGY_STATUSES = frozenset({
    "INVALID_ARGUMENT", "PERMISSION_DENIED", "UNAUTHENTICATED", "RESOURCE_EXHAUSTED",
    "NOT_FOUND", "UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL", "FAILED_PRECONDITION",
})


@contextmanager
def diagnostic_stderr(enabled):
    """Drain concurrently with stdin. Keep only a bounded tail in memory."""
    tail = bytearray()
    if not enabled:
        yield subprocess.DEVNULL, tail
        return
    read_fd, write_fd = os.pipe()

    def drain():
        with os.fdopen(read_fd, "rb", buffering=0) as pipe:
            while chunk := pipe.read(8192):
                tail.extend(chunk)
                del tail[:-_ERROR_BYTES]

    reader = threading.Thread(target=drain, daemon=True)
    try:
        with os.fdopen(write_fd, "wb") as writer:
            reader.start()
            yield writer, tail
    finally:
        # A descendant can briefly inherit stderr after the CLI exits.
        reader.join(timeout=1)


def _error_json(raw):
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def _terminal_events(events):
    offset = max(0, events.seek(0, os.SEEK_END) - _ERROR_BYTES)
    events.seek(offset)
    lines = events.read(_ERROR_BYTES).splitlines()
    if offset:
        lines = lines[1:]  # Never parse a partial line as a terminal event.
    return (_error_json(line) for line in reversed(lines))


def codex_failure(events, stderr, exit_code):
    """Only classify a failed turn. Reconnection notices can precede a successful completion."""
    source = None
    text = ""
    for event in _terminal_events(events):
        kind = event.get("type")
        if kind == "turn.completed":
            return {}
        if kind == "turn.failed" or (kind == "error" and (exit_code or source)):
            source = kind
            error = event.get("error") or event.get("message")
            if isinstance(error, dict):
                error = " ".join(str(error[key]) for key in ("code", "type", "message")
                                 if isinstance(error.get(key), str))
            if isinstance(error, str) and error:
                text = error.lower()
                break
    if not text and exit_code:
        for line in reversed(bytes(stderr[-_ERROR_BYTES:]).splitlines()):
            if line.lower().startswith(b"error:"):
                text, source = line.decode(errors="replace").lower(), "stderr"
                break
    if not text:
        return {}
    status = re.search(r"\b(?:http(?:/\d(?:\.\d)?)?|status(?: code)?|code)[: ]+([45]\d{2})\b", text)
    http = int(status[1]) if status else None
    if any(x in text for x in ("unsupported_country", "unsupported region", "country is not supported")):
        code = "subscription_region_unsupported"
    elif "model" in text and any(x in text for x in (
        "not supported", "not available", "unavailable for", "does not exist", "model_not_found",
        "unknown model", "invalid model", "no longer supported",
    )):
        code = "subscription_model_unavailable"
    elif http in (401, 403) or any(x in text for x in (
        "unauthorized", "permission denied", "login required", "refresh token", "sign in again",
    )):
        code = "subscription_access_denied"
    elif any(x in text for x in ("usage limit", "quota exceeded", "quota exhausted", "insufficient_quota")):
        code = "subscription_quota_exhausted"
    elif http == 429 or "rate limit" in text or "rate_limit_exceeded" in text:
        code = "subscription_rate_limited"
    elif http == 408 or (http and http >= 500) or any(x in text for x in (
        "server_overloaded", "service_unavailable", "server_error", "temporarily unavailable",
    )):
        code = "subscription_service_unavailable"
    elif http in (400, 404, 422):
        code = "subscription_request_rejected"
    elif any(x in text for x in ("connection refused", "connection reset", "timed out",
                                 "error sending request", "stream disconnected", "failed to connect",
                                 "stream closed before response.completed", "connection closed before",
                                 "websocket connection failed", "dns error", "broken pipe")):
        code = "subscription_network_error"
    else:
        return {}
    return {"code": code, "source": source, "retryable": code in SUBSCRIPTION_TRANSIENT_ERRORS,
            **({"http_status": http} if http else {})}


def codex_exit_context(events, stderr):
    """Report only fixed lifecycle labels for an otherwise unidentified client exit."""
    phases = {"turn.failed": "turn_failed", "turn.completed": "after_completion",
              "turn.started": "during_turn", "thread.started": "before_turn"}
    phase = "unknown"
    for event in _terminal_events(events):
        kind = event.get("type")
        if isinstance(kind, str) and kind in phases:
            phase = phases[kind]
            break
    return {"phase": phase, "stderr_present": bool(stderr)}


def antigravity_failure(events, stderr, exit_code):
    """Extract terminal error evidence only. Assistant output is never diagnostic input."""
    result = {}
    for event in _terminal_events(events):
        if event.get("event") == "result" and isinstance(event.get("result"), dict):
            result = event["result"]
            break
    if not exit_code and not (result.get("status") == "ERROR" or result.get("error")):
        return {}
    return _antigravity_error(result, stderr)


def _antigravity_error(result, stderr, *, login=False):
    marker = {}
    plain = ""
    for line in reversed(bytes(stderr[-_ERROR_BYTES:]).splitlines()):
        if line.startswith(b"AGY_ERROR:"):
            marker = _error_json(line[len(b"AGY_ERROR:"):])
            if marker:
                break
        if not plain and line.startswith(b"error: "):
            plain = line.decode(errors="replace")
    text = " ".join(v.lower() for v in (marker.get("short_error"), result.get("error")) if isinstance(v, str))
    if login:
        # Only login --status has no assistant output. Never treat arbitrary
        # model output as evidence of an authentication or network failure.
        text = text or bytes(stderr[-_ERROR_BYTES:]).decode(errors="replace").lower()
    elif not text:
        text = plain.lower()
    status = marker.get("status")
    http = marker.get("error_code") if marker.get("code_kind") == "http" else None
    if type(http) is not int or not 400 <= http <= 599:
        match = re.search(r"\b(?:code|http(?:/\d(?:\.\d)?)?|status(?: code)?)[ :]+([45][0-9]{2})\b", text)
        http = int(match[1]) if match else None
    permanent = marker.get("retryable") is False
    if "user location is not supported for the api use" in text or (login and "unsupported region" in text):
        code = "subscription_region_unsupported"
    elif login and (http == 401 or status == "UNAUTHENTICATED" or any(term in text for term in (
        "invalid_grant", "invalid grant", "not logged in", "not signed in", "authentication expired",
        "login required", "please log in", "please sign in", "refresh token has expired", "unauthenticated",
    ))):
        code = "subscription_login_required"
    elif "invalid model selection" in text or "unknown model" in text or ("model" in text and http == 404):
        code = "subscription_model_unavailable"
    elif http in (401, 403) or status in ("PERMISSION_DENIED", "UNAUTHENTICATED"):
        code = "subscription_access_denied"
    elif "quota exhausted" in text or "quota exceeded" in text:
        code = "subscription_quota_exhausted"
    elif http == 429 or status == "RESOURCE_EXHAUSTED":
        code = "subscription_request_rejected" if permanent else "subscription_rate_limited"
    elif http in (400, 404, 422) or status == "INVALID_ARGUMENT":
        code = "subscription_request_rejected"
    elif login and any(term in text for term in (
        "connection refused", "connection reset", "no such host", "network is unreachable",
        "temporary failure in name resolution", "tls handshake", "unexpected eof", "proxyconnect",
    )):
        code = "subscription_network_error"
    elif login and (status == "DEADLINE_EXCEEDED" or any(term in text for term in (
        "context deadline exceeded", "timeout", "timed out",
    ))):
        code = "subscription_login_timeout"
    elif permanent:
        code = "subscription_client_error"
    elif http == 408 or (http and http >= 500) or status in ("UNAVAILABLE", "DEADLINE_EXCEEDED", "INTERNAL"):
        code = "subscription_service_unavailable"
    elif any(term in text for term in ("connection refused", "connection reset", "i/o timeout", "no such host")):
        code = "subscription_network_error"
    else:
        return {}
    fields = {"code": code, "source": "AGY_ERROR" if marker else "result" if result.get("error") else "stderr"}
    if http:
        fields["http_status"] = http
    if isinstance(status, str) and status in AGY_STATUSES:
        fields["status"] = status
    if type(marker.get("retryable")) is bool:
        fields["retryable"] = marker["retryable"]
    return fields


class SubscriptionLoginError(ValueError):
    """Carry only a fixed classification across the account check boundary."""

    def __init__(self, **detail):
        super().__init__("subscription sign-in unavailable")
        self.detail = detail


def supervise(ready, size, *args):
    size = int(size)
    with subprocess.Popen(args[:size], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL) as worker:
        try:
            until = time.monotonic() + 15
            while not Path(ready).is_socket():
                if worker.poll() is not None or time.monotonic() >= until:
                    raise RuntimeError("isolated workspace unavailable")
                time.sleep(0.02)
            return subprocess.run(args[size:], check=False).returncode
        finally:
            worker.terminate()
            try:
                worker.wait(timeout=2)
            except subprocess.TimeoutExpired:
                worker.kill()


def serve(options):
    from contextlib import ExitStack

    from portable_cli import workspace_server

    servers = options["mcp"]
    servers["workspace"] = workspace_server(options)
    env = dict(os.environ)

    class Handler(socketserver.StreamRequestHandler):
        rbufsize = 0

        def handle(self):
            key = self.rfile.readline(64).decode().strip()
            if key in servers:
                server = servers[key]
                subprocess.run(
                    [server["command"], *server["args"]],
                    env=env,
                    stdin=self.request,
                    stdout=self.request,
                    check=False,
                    timeout=options["wall"],
                    cwd="/workspace",
                )

    with ExitStack() as stack:
        if os.path.exists("/network.sock"):
            from network_proxy import NetworkBridge

            bridge = stack.enter_context(NetworkBridge("/network.sock"))
            env.update(
                HTTP_PROXY=bridge.proxy_url, HTTPS_PROXY=bridge.proxy_url, NO_PROXY="localhost,127.0.0.1"
            )
        server = stack.enter_context(socketserver.ThreadingUnixStreamServer(_SOCKET, Handler))
        server.daemon_threads = True
        server.serve_forever()


def proxy(name):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.connect(_SOCKET)
        conn.sendall((name + "\n").encode())

        def write():
            try:
                while data := os.read(0, 65536):
                    conn.sendall(data)
                conn.shutdown(socket.SHUT_WR)
            except OSError:
                pass

        threading.Thread(target=write, daemon=True).start()
        while data := conn.recv(65536):
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()


def check_account(adapter, env):
    """Ask the vendor client. Never parse OAuth files or archive account identifiers."""
    command = {
        "codex": ["/runtime/codex", "login", "status"],
        "antigravity": ["/runtime/agy", "login", "--status"],
        "claude": ["/runtime/claude", "auth", "status", "--json"],
    }[adapter]
    try:
        result = subprocess.run(
            command, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=45, check=False
        )
    except subprocess.TimeoutExpired:
        if adapter != "antigravity":
            raise
        raise SubscriptionLoginError(code="subscription_login_timeout") from None
    if result.returncode:
        if adapter == "antigravity":
            tail = (result.stdout or b"")[-_ERROR_BYTES:] + b"\n" + (result.stderr or b"")[-_ERROR_BYTES:]
            failure = _antigravity_error({}, tail, login=True)
            failure.setdefault("code", "subscription_login_unavailable")
            raise SubscriptionLoginError(exit_code=result.returncode, **failure)
        raise ValueError("subscription sign-in unavailable. Check the CLI login and provider network access")
    if adapter == "codex" and b"chatgpt" not in (result.stdout + result.stderr).lower():
        raise ValueError("Codex requires Sign in with ChatGPT")
    if adapter == "claude":
        account = json.loads(result.stdout)
        if account.get("loggedIn") is not True or account.get("authMethod") != "claude.ai":
            raise ValueError("Claude Code requires a signed-in Claude subscription")


def claude_command(options, servers, env):
    env.update(
        CLAUDE_CONFIG_DIR="/home/agent/.claude",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
        DISABLE_AUTOUPDATER="1",
    )
    tools = ["mcp__" + key for key in servers]
    return [
        "/runtime/claude",
        "--print",
        "--input-format",
        "text",
        "--output-format",
        "stream-json",
        "--verbose",
        "--no-session-persistence",
        "--model",
        options["selector"],
        "--tools",
        "",
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        *tools,
        "--strict-mcp-config",
        "--mcp-config",
        json.dumps({"mcpServers": servers}),
        "--setting-sources",
        "",
        "--max-turns",
        str(options["max_turns"]),
        *(["--effort", options["effort"]] if options["effort"] else []),
    ]


def token_counters(usage):
    """Only allowlisted integer counters may leave the account sandbox."""
    return {
        key: usage[key]
        for key in (
            "input_tokens",
            "output_tokens",
            "total_tokens",
            "thinking_tokens",
            "cache_read_tokens",
            "cached_input_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
        )
        if isinstance(usage, dict) and type(usage.get(key)) is int and abs(usage[key]) < 2**53
    }


class SubscriptionUsageError(ValueError):
    def __init__(self, usage):
        super().__init__("invalid subscription token counts")
        self.counts = token_counters(usage)


def _antigravity_counts(usage):
    """Read one terminal result. Cache and thinking counters can overlap the totals."""
    prompt = usage.get("input_tokens")
    output = usage.get("output_tokens")
    cached = usage.get("cache_read_tokens", 0)
    thinking = usage.get("thinking_tokens", 0)
    if any(type(n) is not int or n < 0 for n in (prompt, output, cached, thinking)):
        raise SubscriptionUsageError(usage)
    total = usage.get("total_tokens", prompt + output)
    if type(total) is not int or total < prompt + output or prompt + output <= 0:
        raise SubscriptionUsageError(usage)

    # Preserve the original CLI counters even when they cannot be expressed
    # as disjoint categories in the Host's input + output ledger.
    counts = token_counters(usage)
    extra = total - prompt - output
    if cached and extra != thinking and extra in (cached, cached + thinking):
        # Cache reads were counted separately in this terminal total.
        prompt += cached
    # A cumulative cache counter can be larger than the entire prompt.
    # In that case retain it only as a diagnostic, without inflating usage.
    cache_part = cached if cached <= prompt else 0
    # Match the Gemini wire adapter: the budget includes all non-input
    # tokens, even if the CLI only identified some of them as output.
    return prompt - cache_part, total - prompt, cache_part, counts


def observe(stream, options, meter):
    """Use terminal CLI totals only. Never sum snapshots or accept model-authored billing."""
    adapter = options["adapter"]
    final = None
    terminal = None
    calls = 0
    for line in stream:
        row = json.loads(line)
        if not isinstance(row, dict) or terminal is not None:
            raise ValueError("unexpected CLI event after completion")
        kind = row.get("type")
        if adapter == "codex":
            if kind == "turn.failed":
                raise ValueError("Codex subscription invocation failed")
            if kind == "item.completed":
                item = row["item"]
                if item.get("type") == "agent_message":
                    final = item["text"]
                elif item.get("type") == "mcp_tool_call":
                    calls += 1
                elif item.get("type") in {
                    "command_execution",
                    "file_change",
                    "web_search",
                    "collab_tool_call",
                }:
                    raise ValueError("unscoped native tool")
            if kind == "turn.completed":
                terminal = row
        elif adapter == "antigravity" and row.get("event") == "result":
            terminal = row["result"]
            if terminal.get("status") != "SUCCESS" or terminal.get("error"):
                raise ValueError("Antigravity subscription invocation failed")
            final = terminal["response"]
        elif adapter == "claude" and kind == "result":
            if row.get("is_error") or row.get("subtype") != "success":
                raise ValueError("Claude subscription invocation failed")
            terminal = row
            final = row["result"]
        if row.get("model") and adapter == "codex" and row["model"] != options["model"]:
            raise ValueError("native model mismatch")
    if terminal is None or not isinstance(final, str) or not final.strip():
        raise ValueError("no native CLI completion")
    usage = terminal.get("usage")
    if not isinstance(usage, dict):
        raise SubscriptionUsageError(usage)
    turns = terminal.get("num_turns") if adapter != "codex" else calls + 1
    created = 0
    if adapter == "antigravity":
        input_tokens, output, cached, counts = _antigravity_counts(usage)
    else:
        input_tokens = usage.get("input_tokens")
        output = usage.get("output_tokens")
        if adapter == "claude":
            cached = usage.get("cache_read_input_tokens", 0)
            created = usage.get("cache_creation_input_tokens", 0)
        else:
            cached = usage.get("cached_input_tokens", 0)
    if (
        any(type(n) is not int or n < 0 for n in (cached, input_tokens, output, created, turns))
        or turns < 1
        or input_tokens + output + created + cached < 1
    ):
        raise SubscriptionUsageError(usage)
    if adapter == "codex":
        total = usage.get("total_tokens", input_tokens + output)
        if cached > input_tokens or type(total) is not int or total != input_tokens + output:
            raise SubscriptionUsageError(usage)
        input_tokens -= cached
    if meter.get("turns", 0) + turns > options["max_turns"]:
        raise ValueError("subscription turn budget exhausted")
    if adapter == "antigravity":
        native = meter.setdefault("native_usage", {})
        for key, value in counts.items():
            native[key] = native.get(key, 0) + value
    for name, value in zip(
        ("input", "output", "cached", "created", "turns"), (input_tokens, output, cached, created, turns)
    ):
        meter[name] = meter.get(name, 0) + value
    return final


if __name__ == "__main__":
    if sys.argv[1] == "worker":
        serve(json.loads(sys.argv[2]))
    elif sys.argv[1] == "proxy":
        proxy(sys.argv[2])
    elif sys.argv[1] == "supervise":
        sys.exit(supervise(*sys.argv[2:]))
