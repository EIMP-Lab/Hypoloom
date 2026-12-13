"""Read only native quota metadata. This file also runs inside the account sandbox."""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

# Fixed display names only. Never export account IDs, balances or raw CLI data.
GROUPS = {"antigravity": ("Gemini", "Claude / GPT"), "codex": ("Codex", "Spark"),
          "claude": ("Claude",)}
TIMEOUT = 18


def number(value, upper):
    return type(value) in (int, float) and 0 <= value <= upper and math.isfinite(value)


def window(group, minutes, remaining, reset=None):
    if not number(remaining, 100) or type(minutes) is not int or not 1 <= minutes <= 525600:
        raise ValueError("invalid quota window")
    if reset is not None and not number(reset, 32503680000):
        raise ValueError("invalid quota reset")
    return {"group": group, "minutes": minutes, "remaining": remaining, "reset_at": reset}


def validated(adapter, rows):
    if not isinstance(rows, list) or len(rows) > 16:
        raise ValueError("invalid quota data")
    result = []
    for item in rows:
        if not isinstance(item, dict) or item.get("group") not in GROUPS[adapter]:
            raise ValueError("unknown quota group")
        result.append(window(item["group"], item["minutes"], item["remaining"], item.get("reset_at")))
    if len({(w["group"], w["minutes"]) for w in result}) != len(result):
        raise ValueError("ambiguous quota window")
    return sorted(result, key=lambda w: (GROUPS[adapter].index(w["group"]), w["minutes"]))


def agy_windows(packet):
    rows = []
    for group in packet["command"]["data"]["groups"]:
        name = group["name"].strip().lower()
        group_id = {"gemini models": "Gemini", "gemini": "Gemini",
                    "claude and gpt models": "Claude / GPT", "claude & gpt models": "Claude / GPT"}.get(name)
        if not group_id:
            continue
        for item in group["buckets"]:
            minutes = {"weekly": 10080, "5h": 300}.get(item.get("window"))
            fraction = item.get("remaining_fraction")
            if not minutes or not number(fraction, 1):
                continue
            reset = item.get("reset_time")
            if reset is not None:
                dt = datetime.fromisoformat(reset.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    raise ValueError("missing quota timezone")
                reset = dt.timestamp()
            rows.append(window(group_id, minutes, fraction * 100, reset))
    return validated("antigravity", rows)


def codex_windows(result):
    rows = []
    primary = result.get("rateLimits") or {}
    buckets = result.get("rateLimitsByLimitId") or {primary.get("limitId") or "codex": primary}
    for key, bucket in buckets.items():
        group = {"codex": "Codex", "codex_spark": "Spark", "codex-spark": "Spark"}.get(key)
        if not group:
            continue
        for field in ("primary", "secondary"):
            entry = bucket.get(field) or {}
            if number(entry.get("usedPercent"), 100) and entry.get("windowDurationMins"):
                rows.append(window(group, entry["windowDurationMins"], 100 - entry["usedPercent"],
                                   entry.get("resetsAt")))
    return validated("codex", rows)


def claude_windows(stream):
    """Use labelled native limits only. Model text is never considered."""
    values = {}
    rejected = False
    for line in stream:
        row = json.loads(line)
        if not isinstance(row, dict) or row.get("type") != "rate_limit_event":
            continue
        limits = row.get("rate_limit_info") or row.get("rateLimitInfo") or {}
        if not isinstance(limits, dict):
            continue
        rejected |= limits.get("status") == "rejected"
        minutes = {"five_hour": 300, "seven_day": 10080}.get(
            limits.get("rateLimitType") or limits.get("rate_limit_type"))
        used = limits.get("utilization")
        if minutes and number(used, 1):
            values[minutes] = window("Claude", minutes, (1 - used) * 100,
                                     limits.get("resetsAt", limits.get("resets_at")))
    return list(values.values()), rejected


def _codex(env):
    # Use the app-server protocol without creating a thread, turn or consuming a reset.
    with subprocess.Popen(["/runtime/codex", "app-server", "--listen", "stdio://"], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        def rpc(method, identity=None, params=None):
            message = {"method": method}
            if identity:
                message.update(id=identity, params=params or {})
            proc.stdin.write(json.dumps(message).encode() + b"\n")
            proc.stdin.flush()
            if not identity:
                return
            for _ in range(64):
                response = json.loads(proc.stdout.readline(262144))
                if response.get("id") == identity and "result" in response:
                    return response["result"]
                if response.get("id") == identity and "error" in response:
                    break
            raise ValueError("quota RPC unavailable")

        try:
            rpc("initialize", 1, {"clientInfo": {"name": "hypoloom", "version": "1.0", "title": "Hypoloom"}})
            rpc("initialized")
            return codex_windows(rpc("account/rateLimits/read", 2))
        finally:
            proc.stdin.close()
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()


def _read_account(adapter):
    from network_proxy import NetworkBridge
    with NetworkBridge("/account.sock", timeout_seconds=TIMEOUT) as proxy:
        env = dict(os.environ, HTTP_PROXY=proxy.proxy_url, HTTPS_PROXY=proxy.proxy_url,
                   http_proxy=proxy.proxy_url, https_proxy=proxy.proxy_url, NO_PROXY="localhost,127.0.0.1",
                   SSL_CERT_FILE="/etc/ssl/certs/ca-certificates.crt")
        if adapter == "codex":
            return _codex(env)
        if adapter == "antigravity":
            def run(*args):
                return subprocess.check_output(["/runtime/agy", *args], env=env,
                                               stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT if "--help" in args else subprocess.DEVNULL)
            if b"Usage: agy usage" in run("usage", "--help"):
                return agy_windows(json.loads(run("usage", "--json")))
        return []


def probe(bwrap, route):
    """Called on a worker thread. No Host environment, workspace or model prompts."""
    from . import network_proxy, subscription_quota
    from .subscription_runtime import SubscriptionNetwork, account_sandbox
    from types import SimpleNamespace

    if route.auth != "subscription" or route.adapter not in ("codex", "antigravity"):
        return []
    with tempfile.TemporaryDirectory(prefix="hypoloom-quota-") as tmp:
        sock = Path(tmp) / "account.sock"
        args = account_sandbox(bwrap, route, sock, (network_proxy, subscription_quota))
        args += ["--symlink", "/bin/bash", "/bin/sh", "--chdir", "/workspace",
                 "--", "/usr/bin/python3", "-B", "/runtime/subscription_quota.py", route.adapter]
        network = SubscriptionNetwork(sock, route, SimpleNamespace(max_turns=1), time.monotonic() + TIMEOUT, None)
        try:
            result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=TIMEOUT,
                env={"PATH": "/usr/bin:/bin", "HOME": "/home/agent", "LANG": "C.UTF-8",
                     "CODEX_HOME": "/home/agent/.codex", "TMPDIR": "/tmp"})
            if result.returncode or len(result.stdout) > 16384:
                return []
            return validated(route.adapter, json.loads(result.stdout))
        finally:
            network.close()


if __name__ == "__main__":
    print(json.dumps(_read_account(sys.argv[1]), allow_nan=False))
