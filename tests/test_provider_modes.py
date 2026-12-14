"""Provider policy and signed-in CLI contracts. All account data here is fictitious."""

from __future__ import annotations

import json
import socket
import threading
import time
from contextlib import closing
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from types import SimpleNamespace

import pytest
from test_agent_runtimes import ANSWER, MODELS, prepare, route

from hypoloom.agent_routing import LOGIN_FILES, RoutingPlan
from hypoloom.agent_runtime import RoutedRuntime
from hypoloom.domain import AgentCommand
from hypoloom.subscription_cli import (
    SubscriptionUsageError,
    antigravity_failure,
    observe,
)
from hypoloom.subscription_runtime import normalize_subscription, subscription_failure


def registry(tmp_path):
    models = {model: route(adapter, "/usr/bin/true") for adapter, model in MODELS.items()}
    models["custom-v1"] = {"adapter": "claude", "executable": "/usr/bin/true"}
    models["claude-native"] = {"adapter": "claude", "executable": "/usr/bin/true"}
    config = tmp_path / "agents.json"
    data = {
        "default_model": "custom-v1",
        "models": models,
        "providers": {"claude": {"api_model": "custom-v1", "subscription_model": "claude-native"}},
    }
    config.write_text(json.dumps(data))
    return config


def test_single_provider_overrides_all_routes_and_does_not_check_unselected_binaries(tmp_path):
    config = registry(tmp_path)
    spec = json.loads(config.read_text())
    spec["models"]["custom-v1"]["executable"] = "/uninstalled/claude"
    config.write_text(json.dumps(spec))
    runtime = RoutedRuntime(config, provider="codex")
    try:
        data = {
            "defaults": {"model": "custom-v1", "effort": "high"},
            "verifier": {"model": "other-model"},
            "grounding": {"model": "inactive-model"},
            "experts": [
                {
                    "model": "custom-v1",
                    "stage_overrides": {
                        "inner_loop.run": {"model": MODELS["antigravity"], "effort": "low"}
                    },
                }
            ],
        }
        runtime.plan.project(data)
        assert set(runtime.routes) == {MODELS["codex"]}
        assert all(data[role]["model"] == MODELS["codex"] for role in ("defaults", "grounding", "verifier"))
        assert data["experts"][0]["stage_overrides"]["inner_loop.run"] == {
            "model": MODELS["codex"],
            "effort": "low",
        }
        assert runtime.environment({"OPENAI_API_KEY": "fixture", "ANTHROPIC_API_KEY": "irrelevant"}) == {
            "OPENAI_API_KEY": "fixture"
        }
    finally:
        runtime.close_diagnostics()


def test_stage_selection_and_separate_modes(tmp_path):
    config = registry(tmp_path)
    plan = RoutingPlan(
        config,
        provider="claude",
        stage_provider=["verifier=antigravity", "inner_loop.code=codex"],
        provider_auth=["codex=subscription", "antigravity=api"],
    )
    roster = {"defaults": {"effort": "high"}, "experts": []}
    plan.project(roster)
    assert roster["defaults"]["model"] == "custom-v1"
    assert roster["stage_models"] == {"inner_loop.code": "gpt-5.4"}
    assert roster["verifier"]["model"] == MODELS["antigravity"]
    assert plan.modes == {"claude": "api", "codex": "subscription", "antigravity": "api"}
    assert RoutingPlan(config, provider="claude", auth_mode="subscription").default_model == "claude-native"
    with pytest.raises(ValueError, match="duplicate"):
        RoutingPlan(config, stage_provider=["inner_loop.run=codex", "experiment_execution=claude"])
    with pytest.raises(ValueError):
        RoutingPlan(config, stage_provider=["unknown=codex"])


def test_no_fallback_or_credential_leak(tmp_path):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    login = tmp_path / "missing"
    spec["providers"]["codex"] = {"auth": "subscription", "login_file": str(login)}
    path.write_text(json.dumps(spec))
    runtime = RoutedRuntime(path, provider="codex")
    try:
        with pytest.raises(ValueError, match="sign in|Sign in"):
            runtime.environment({"OPENAI_API_KEY": "must-be-ignored"})
        login.write_text("fictitious")
        login.chmod(0o644)
        with pytest.raises(ValueError, match="private"):
            runtime.environment({})
        login.chmod(0o600)
        assert runtime.environment({"OPENAI_API_KEY": "must-be-ignored"}) == {}
    finally:
        runtime.close_diagnostics()


@pytest.mark.parametrize("adapter", ["codex", "claude", "antigravity"])
def test_subscription_rejects_incomplete_usage(adapter):
    with pytest.raises((ValueError, KeyError)):
        observe([json.dumps({"type": "turn.completed", "usage": {}})], {"adapter": adapter}, {})


def agy_event(usage):
    return json.dumps(
        {
            "event": "result",
            "result": {
                "status": "SUCCESS",
                "response": ANSWER,
                "num_turns": 1,
                "usage": usage,
            },
        }
    )


@pytest.mark.parametrize(
    "cached,thinking,total,prompt,out",
    [
        (4, 3, 20, 15, 5),  # cache and thinking are included
        (120, 3, 20, 15, 5),  # cache counter exceeds input
        (120, 3, 140, 135, 5),  # separately counted cache
        (4, 3, 23, 15, 8),  # separately counted thinking
        (120, 3, 143, 135, 8),
        (4, 0, 21, 15, 6),  # additional non-input token, no breakdown
        (4, 4, 24, 15, 9),  # ambiguous extra counts stay in non-input
        (120, 3, None, 15, 5),  # CLI omitted the redundant total
    ],
)
def test_antigravity_terminal_counts_are_recorded_once(cached, thinking, total, prompt, out):
    counts = {
        "input_tokens": 15,
        "output_tokens": 5,
        "cache_read_tokens": cached,
        "thinking_tokens": thinking,
    }
    if total is not None:
        counts["total_tokens"] = total
    events = [
        json.dumps({"event": "step_update", "usage": counts}),
        agy_event({**counts, "total_cost_usd": 123, "private": "never-save"}),
    ]
    options = {"adapter": "antigravity", "max_turns": 2}
    meter = {}
    for turns in (1, 2):
        assert observe(events, options, meter) == ANSWER
        assert meter["turns"] == turns
        assert meter["input"] + meter["cached"] == prompt * turns
        assert meter["output"] == out * turns
        diagnostics = {}
        route = SimpleNamespace(adapter="antigravity", model="gemini-test")
        envelope = json.loads(
            normalize_subscription(
                json.dumps(
                    {
                        "adapter": route.adapter,
                        "model": route.model,
                        "final": ANSWER,
                        "meter": meter,
                    }
                ),
                route,
                diagnostics=diagnostics,
            )
        )
        assert sum(envelope["usage"].values()) == (total or 20) * turns
        assert "total_cost_usd" not in envelope
        assert diagnostics["native_token_counts"] == {k: v * turns for k, v in counts.items()}
        assert "never-save" not in repr(meter)
    before = json.dumps(meter)
    with pytest.raises(ValueError, match="turn budget"):
        observe(events, options, meter)
    assert json.dumps(meter) == before


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"input_tokens": True, "output_tokens": 1},
        {"input_tokens": -1, "output_tokens": 3},
        {"input_tokens": 0, "output_tokens": 0},
        {"input_tokens": 3, "output_tokens": 2, "total_tokens": 1},
        {"input_tokens": 3, "output_tokens": 2, "total_tokens": 5.0},
        {"input_tokens": 3, "output_tokens": 2, "thinking_tokens": False},
        {"input_tokens": 3, "output_tokens": 2, "cache_read_tokens": -4},
    ],
)
def test_unusable_counts_retain_only_safe_numbers_and_do_not_retry(bad):
    from hypoloom.agent_context import (
        RETRYABLE_AGENT_FAILURES,
        agent_failure_stage,
        agent_retry_class,
    )

    meter = {}
    with pytest.raises(SubscriptionUsageError) as exc:
        observe(
            [agy_event({**bad, "account": "private", "user_id": 9876})],
            {"adapter": "antigravity", "max_turns": 1},
            meter,
        )
    assert not meter
    assert exc.value.counts == {key: val for key, val in bad.items() if type(val) is int}
    diag = subscription_failure(
        json.dumps({"subscription_failure": "usage", "counts": {**exc.value.counts, "account": "private"}}),
        SimpleNamespace(adapter="antigravity"),
    )
    assert "private" not in repr(diag)
    assert "token counts" in diag["provider_diagnostic"]
    code = "invalid_subscription_usage"
    assert agent_failure_stage(code, {}) == "provider_accounting"
    assert code not in RETRYABLE_AGENT_FAILURES
    assert agent_retry_class(code, {}, retryable=True) is None


def test_codex_cached_input_still_requires_a_subset():
    with pytest.raises(SubscriptionUsageError):
        observe(
            [
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": ANSWER}}),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {"input_tokens": 3, "cached_input_tokens": 50, "output_tokens": 2},
                    }
                ),
            ],
            {"adapter": "codex", "max_turns": 1},
            {},
        )


def test_subscription_tokens_settle_independently_of_api_costs():
    from decimal import Decimal

    from hypoloom.agent_aci import AgentBudget
    from hypoloom.agent_budget import (
        charged_cost,
        fold_agent_attempts,
        remaining_agent_budget,
        usage_projection,
    )
    from hypoloom.final_report import run_outcome_context

    base = AgentBudget(max_tokens=100, max_turns=3, max_output_bytes=8192, wall_seconds=30, max_cost="1")
    document = {
        "budget": {"agent_invocation": base.to_dict(), "total_budget_usd": 1, "run_tokens": 250},
        "roles": [{"id": "expert"}],
    }

    def attempt(key, *, api=False, state="CLOSED", **data):
        version = "codex-bwrap/1" if api else "antigravity-subscription-bwrap/1"
        request = {"required_adapter_version": version, "role": "expert", "budget": base.to_dict()}
        return {
            "kind": "AGENT",
            "attempt_id": key,
            "command_id": key,
            "state": state,
            "terminal_reason": "SUCCEEDED" if "response" in data else "FAILED",
            "observation_json": json.dumps({"request": request, **data}),
        }

    usage = {"turn_count": 1, "token_usage": {"input_tokens": 15, "output_tokens": 5, "total_tokens": 20}}
    rows = [
        attempt("first", response=usage),
        attempt("rejected", diagnostics={"provider_accounting": usage}),
        attempt("pending", state="OPEN"),
        attempt("lost"),
    ]
    charges = fold_agent_attempts(rows)
    assert [c.source for c in charges] == ["response", "provider", "declared", "declared"]
    assert all(c.tokens_only and c.cost is None for c in charges)
    budget = remaining_agent_budget(document, "expert", charges, base, tokens_only=True)
    assert budget.max_tokens == 10 and budget.max_cost is None
    status = usage_projection(rows, future_attempts=0, future_budget=None, document=document)
    assert status["observed_lower_bound"]["tokens"] == 40
    assert "cost" not in status["observed_lower_bound"]
    assert "cost" not in status["profile_cumulative"]
    assert "cost" not in status["unobserved_declared_limits"]
    active = usage_projection(
        rows, future_attempts=2, future_budget=base.to_dict(), document=document, subscription_only=True
    )
    assert "cost" not in active["declared_limits"]
    assert "currency" not in active["remaining_declared_limits"]
    assert status["unobserved_declared_limits"]["tokens"] == 200
    assert status["profile_cumulative"]["tokens"]["remaining"] == 10
    report = run_outcome_context([], rows, [])["agent_accounting"]
    assert report["reported_tokens"] == 40 and report["reserved_tokens"] == 200
    assert not any("usd" in key for key in report)
    priced = attempt("api", api=True, response={**usage, "cost": "0.25", "cost_currency": "USD"})
    mixed = [*rows[:2], rows[-1], priced]
    charges = fold_agent_attempts(mixed)
    assert charged_cost(charges) == Decimal("0.25")
    budget = remaining_agent_budget(document, "expert", charges, base)
    assert budget.max_tokens == 90 and budget.max_cost == "0.75"
    report = run_outcome_context([], mixed, [])["agent_accounting"]
    assert report["reported_tokens"] == 60 and report["reported_cost_usd"] == "0.25"
    assert report["reserved_cost_usd"] == "0"
    assert remaining_agent_budget(document, "expert", charges, base, tokens_only=True).max_cost is None
    saturated = fold_agent_attempts([attempt("reserving", api=True, state="OPEN")])
    assert remaining_agent_budget(document, "expert", saturated, base) is None
    assert remaining_agent_budget(document, "expert", saturated, base, tokens_only=True).max_tokens == 100
    (unpriced,) = fold_agent_attempts([attempt("invalid", api=True, response=usage)])
    assert unpriced.source == "declared" and unpriced.cost == Decimal(1)


@pytest.mark.parametrize("message,status,retryable,expected", [
    ("User location is not supported for the API use.", 400, False, "subscription_region_unsupported"),
    ("invalid model selection", 400, False, "subscription_model_unavailable"),
    ("not authorized", 403, False, "subscription_access_denied"),
    ("rate limit", 429, True, "subscription_rate_limited"),
    ("quota exhausted", 429, False, "subscription_quota_exhausted"),
    ("try again", 503, True, "subscription_service_unavailable"),
    ("invalid request", 400, False, "subscription_request_rejected"),
    ("unsupported settings", None, False, "subscription_client_error"),
    ("connection reset", None, True, "subscription_network_error"),
])
def test_agy_error_evidence_is_bounded_and_classifies_retries(message, status, retryable, expected):
    from hypoloom.agent_context import (
        RETRYABLE_AGENT_FAILURES,
        agent_failure_stage,
        agent_retry_class,
        operational_agent_failure,
    )

    marker = {"short_error": message + " secret", "retryable": retryable, "error_id": "secret",
              "code_kind": "http", "error_code": status}
    raw = b"AGY_ERROR: " + json.dumps(marker).encode()
    failure = antigravity_failure(BytesIO(), raw, 3)
    assert failure["code"] == expected and failure["source"] == "AGY_ERROR"
    assert failure.get("http_status") == status and "secret" not in repr(failure)
    packet = dict(subscription_failure="client_exit", exit_code=3, **failure, secret="secret")
    diagnostics = subscription_failure(json.dumps(packet), SimpleNamespace(adapter="antigravity"))
    assert "secret" not in repr(diagnostics)
    assert diagnostics["subscription_client_error"]["retryable"] is retryable
    assert agent_failure_stage(expected, {}) == ("provider_transport" if retryable else "provider_admission")
    assert (expected in RETRYABLE_AGENT_FAILURES) is retryable
    assert agent_retry_class(expected, {}, retryable=True) == ("INFRASTRUCTURE" if retryable else None)
    assert operational_agent_failure({"failure_code": expected})


def test_agy_failure_ignores_model_text_and_untrusted_fields():
    phrase = "User location is not supported for the API use."
    success = {"event": "result", "result": {"status": "SUCCESS", "response": phrase}}
    marker = b'AGY_ERROR: {"error_code":400,"code_kind":"http","retryable":false}'
    events = BytesIO(json.dumps(success).encode())
    assert not antigravity_failure(events, marker, 0)
    assert not antigravity_failure(events, b"AGY_ERROR: broken", 3)
    assert not antigravity_failure(BytesIO(b"broken"), b"untrusted text", 3)
    assert antigravity_failure(BytesIO(), b"error: HTTP 503 secret", 3) == {
        "code": "subscription_service_unavailable", "source": "stderr", "http_status": 503}
    assert antigravity_failure(BytesIO(), b"error: HTTP 429", 3)["code"] == "subscription_rate_limited"
    assert antigravity_failure(BytesIO(), b"AGY_ERROR: not-json\nerror: HTTP 403", 3)["code"] == "subscription_access_denied"
    assert not antigravity_failure(BytesIO(b"{}"), b'AGY_ERROR: {"status":[],"error_code":true}', 3)
    # Old messages outside the bounded tail cannot override a newer failure.
    assert not antigravity_failure(BytesIO(), marker + b"\n" + b"x" * 70000, 3)
    result = json.dumps({"event": "result", "result": {"status": "ERROR", "error": "HTTP 503"}})
    events = BytesIO(b"x" * 70000 + b"\n" + result.encode())
    assert antigravity_failure(events, b"", 3)["code"] == "subscription_service_unavailable"
    assert events.tell() == len(events.getvalue())
    packet = {"subscription_failure": "client_exit", "exit_code": 3, "code": "arbitrary private string"}
    assert subscription_failure(json.dumps(packet), SimpleNamespace(adapter="antigravity")) == {
        "provider_diagnostic": "antigravity exited with code 3"}


_CLI = r"""#!/usr/bin/python3
import sys, os, subprocess, json
from pathlib import Path
kind=Path(sys.argv[0]).name
assert not any(os.environ.get(name) for name in ("ANTHROPIC_API_KEY","GEMINI_API_KEY","OPENAI_API_KEY","ANTHROPIC_AUTH_TOKEN"))
assert not Path("/inputs").exists()
assert not Path("/provider.sock").exists()
assert not Path("/network.sock").exists()
if kind=="codex":
    assert subprocess.check_output(["/runtime/codex-code-mode-host","--help"]) == b"helper"
    assert not Path("/runtime/unrelated").exists()
assert Path(LOGIN).read_text()=="fictional-login-content"
if "login" in sys.argv or "auth" in sys.argv:
    print('{"loggedIn":true,"authMethod":"claude.ai"}' if kind=="claude" else "Logged in using ChatGPT")
    sys.exit(0)
assert "LEADER" in sys.stdin.read()
message={"jsonrpc":"2.0","method":"tools/call","id":1,"params":{"name":"shell","arguments":{"command":
    "test ! -e "+LOGIN+" && test ! -e /account.sock && test ! -e /runtime/codex-code-mode-host && test -f /runtime/output-schema.json && printf isolated-proof"}}}
raw=subprocess.check_output(["/usr/bin/python3","/runtime/subscription_cli.py","proxy","workspace"],input=(json.dumps(message)+"\n").encode())
assert b"isolated-proof" in raw
if kind=="codex":
    assert "--ephemeral" not in sys.argv
    thread="01234567-89ab-cdef-0123-456789abcdef"
    folder=Path(os.environ["CODEX_HOME"])/"sessions/2026/12/01"
    folder.mkdir(parents=True)
    (folder/("rollout-fixture-"+thread+".jsonl")).write_text(json.dumps({
        "type":"event_msg","payload":{"type":"token_count","info":{
            "last_token_usage":{"input_tokens":9,"cached_input_tokens":4},
            "total_token_usage":{"input_tokens":15},"model_context_window":128000}}})+"\n")
    print(json.dumps({"type":"thread.started","thread_id":thread}),flush=True)
elif kind=="agy":
    print(json.dumps({"event":"step_update","step_update":{"step_type":"agent_response","state":"DONE",
        "usage":{"input_tokens":7,"cache_read_tokens":2},"text_delta":"private-step"}}),flush=True)
else:
    print(json.dumps({"type":"assistant","message":{"usage":{
        "input_tokens":6,"cache_read_input_tokens":2,"cache_creation_input_tokens":1}}}),flush=True)
# Wait for the test Host to see live counters before emitting terminal totals.
import time
until=time.monotonic()+8
while not Path("/sessions/test-sampled").exists() and time.monotonic()<until:
    time.sleep(.02)
if kind=="codex":
    print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":ANSWER}}))
    print(json.dumps({"type":"turn.completed","usage":{"input_tokens":15,"cached_input_tokens":4,"output_tokens":5}}))
elif kind=="agy":
    print(json.dumps({"event":"result","result":{"status":"SUCCESS","response":ANSWER,"num_turns":1,
        "usage":{"input_tokens":15,"cache_read_tokens":98,"thinking_tokens":3,"output_tokens":5,"total_tokens":20}}}))
else:
    print(json.dumps({"type":"result","subtype":"success","result":ANSWER,"num_turns":1,
        "modelUsage":{"claude-native":{"contextWindow":200000}},
        "usage":{"input_tokens":11,"cache_read_input_tokens":4,"output_tokens":5}}))
"""


@pytest.mark.parametrize(
    "adapter,failure",
    [
        ("codex", None),
        ("codex", "unsupported_model"),
        ("codex", "tool_startup"),
        ("codex", "interrupted_turn"),
        ("claude", None),
        ("antigravity", None),
        ("antigravity", "usage"),
        ("antigravity", "sign_in"),
        ("antigravity", "login_network"),
        ("antigravity", "login_expired"),
        ("antigravity", "login_region"),
        ("antigravity", "subscription_proxy_unavailable"),
        ("antigravity", "subscription_proxy_tunnel_failed"),
        ("antigravity", "client_exit"),
        ("antigravity", "region"),
        ("antigravity", "result_only"),
        ("antigravity", "token_limit"),
    ],
)
def test_native_client_and_workspace_are_separate_sandboxes(tmp_path, adapter, failure, monkeypatch):
    dummy, req, workspace = prepare(tmp_path, "codex", "/usr/bin/true", AgentCommand.LEADER)
    dummy.close_diagnostics()
    login = tmp_path / "login"
    login.write_text("fictional-login-content")
    login.chmod(0o600)
    cli = tmp_path / "fixture-cli"
    script = _CLI
    if adapter == "codex":
        helper = tmp_path / "codex-code-mode-host"
        helper.write_text("#!/bin/bash\nprintf helper")
        helper.chmod(0o700)
        (tmp_path / "unrelated").touch()
    provider = {"auth": "subscription", "login_file": str(login)}
    if failure == "usage":
        script = script.replace('"total_tokens":20', '"total_tokens":1,"private":"do-not-forward"')
    elif failure == "token_limit":
        script = script.replace('"total_tokens":20', '"total_tokens":80001')
    elif failure == "sign_in":
        script = script.replace("sys.exit(0)", "sys.exit('do-not-forward')")
    elif failure and failure.startswith("login_"):
        marker = {"login_network": "dial tcp: connection reset by peer", "login_expired": "invalid_grant",
                  "login_region": "User location is not supported for the API use"}[failure]
        script = script.replace("sys.exit(0)", f"sys.exit('do-not-forward {marker}')")
    elif failure and failure.startswith("subscription_proxy_"):
        from hypoloom.network_proxy import PublicNetworkTransport

        provider["subscription_proxy_url"] = "http://127.0.0.1:7891"
        monkeypatch.setattr(PublicNetworkTransport, "resolve", lambda *args: ["142.250.1.1"])

        def fail_connect(connection):
            assert (connection.host, connection.port) == ("127.0.0.1", 7891)
            if failure == "subscription_proxy_unavailable":
                raise ConnectionRefusedError("do-not-forward")
            raise OSError("do-not-forward")

        monkeypatch.setattr("http.client.HTTPConnection.connect", fail_connect)
        script = script.replace("sys.exit(0)", """import http.client
    from urllib.parse import urlsplit
    relay = urlsplit(os.environ["HTTPS_PROXY"])
    client = http.client.HTTPConnection(relay.hostname, relay.port, timeout=3)
    client.request("CONNECT", "oauth2.googleapis.com:443")
    assert client.getresponse().status == 502
    sys.exit("do-not-forward")""")
    elif failure == "tool_startup":
        script = script.replace('assert "LEADER"', '''
print(json.dumps({"type":"item.completed","item":{"type":"error","message":
    "Code Mode is unavailable because failed to spawn code-mode host /runtime/codex-code-mode-host: host executable was not found. do-not-forward"}}))
assert "LEADER"''')
    elif failure == "unsupported_model":
        script = script.replace('assert "LEADER"', '''
message = "The model is not supported when using Codex with a ChatGPT account. do-not-forward"
print(json.dumps({"type":"error","message":message}))
print(json.dumps({"type":"turn.failed","error":{"message":message}}))
sys.exit(1)
assert "LEADER"''')
    elif failure == "interrupted_turn":
        script = script.replace('assert "LEADER"', '''
print('{"type":"turn.started"}')
print('{"type":"item.completed","item":{"type":"agent_message","text":"do-not-forward"}}')
sys.exit("do-not-forward")
assert "LEADER"''')
    elif failure == "client_exit":
        script = script.replace('assert "LEADER"', "sys.exit('do-not-forward')\nassert 'LEADER'")
    elif failure in ("region", "result_only"):
        # A full stderr pipe must not block a client that has not read stdin yet.
        script = script.replace('assert "LEADER"', '''
print("do-not-forward" * 100000, file=sys.stderr)
message = "INVALID_ARGUMENT (code 400): User location is not supported for the API use. do-not-forward"
if MARKER:
    print("AGY_ERROR: " + json.dumps(dict(short_error=message, status="INVALID_ARGUMENT",
        code_kind="http", error_code=400, retryable=False, error_id="do-not-forward")), file=sys.stderr)
assert "LEADER" in sys.stdin.read()
print(json.dumps({"event":"result","result":{"status":"ERROR","error":message,"response":"do-not-forward"}}))
sys.exit(3 if MARKER else 0)
assert "LEADER"'''.replace("MARKER", str(failure == "region")))
    cli.write_text(
        script.replace("LOGIN", repr("/home/agent/" + LOGIN_FILES[adapter])).replace(
            "ANSWER", repr(ANSWER.replace("PAPER_READ", "LEADER"))
        )
    )
    cli.chmod(0o700)
    model = MODELS.get(adapter, "claude-native")
    cfg = tmp_path / "subscription.json"
    cfg.write_text(
        json.dumps(
            {
                "default_model": model,
                "models": {model: {"adapter": adapter, "executable": str(cli)}},
                "providers": {adapter: provider},
            }
        )
    )
    runtime = RoutedRuntime(cfg)
    handle = None
    try:
        version, profile = runtime.identity(model)
        req = replace(
            req,
            required_model_identity=model,
            required_adapter_version=version,
            tool_permission_profile=profile,
        )
        handle = runtime.start(
            req,
            model=model,
            provider_environment={},
            tool_workspace=workspace,
            bind_process_group=lambda _: None,
            diagnostics_root=tmp_path,
        )
        live = tmp_path / "diagnostics/agents" / req.run_id / req.attempt_id / "subscription-context.json"
        while (observed := runtime.poll(handle)) is None:
            runtime.service_tools()
            if live.is_file() and json.loads(live.read_text()).get("input_tokens") == 9:
                (workspace.session_root / "test-sampled").touch()
            time.sleep(0.02)
        if failure:
            assert not observed.response and "do-not-forward" not in repr(observed.diagnostics)
            if failure == "usage":
                assert observed.failure_code == "invalid_subscription_usage"
                assert observed.diagnostics["subscription_usage_error"]["total_tokens"] == 1
                assert "provider_accounting" not in observed.diagnostics
            elif failure == "token_limit":
                assert observed.failure_code == "token_budget_exceeded"
                assert observed.diagnostics["provider_accounting"]["token_usage"]["total_tokens"] == 80001
            elif failure == "tool_startup":
                assert observed.failure_code == "codex_tool_runtime_unavailable"
                assert observed.diagnostics["provider_accounting"]["token_usage"]["total_tokens"] == 20
                assert not any(b"do-not-forward" in f.read_bytes() for f in tmp_path.rglob("*.log"))
                assert "native_output_delivery" not in observed.diagnostics
            elif failure == "unsupported_model":
                assert observed.failure_code == "subscription_model_unavailable"
                error = observed.diagnostics["subscription_client_error"]
                assert error["source"] == "turn.failed" and error["retryable"] is False
                assert "Codex" in observed.diagnostics["provider_diagnostic"]
                assert not any(b"do-not-forward" in f.read_bytes() for f in tmp_path.rglob("*.log"))
            elif failure in ("region", "result_only"):
                assert observed.failure_code == "subscription_region_unsupported"
                error = observed.diagnostics["subscription_client_error"]
                assert error["http_status"] == 400 and error["code"] == observed.failure_code
                assert error["source"] == ("AGY_ERROR" if failure == "region" else "result")
                if failure == "region":
                    assert error["exit_code"] == 3 and error["status"] == "INVALID_ARGUMENT"
                    assert error["retryable"] is False
                assert "HTTP 400" in observed.diagnostics["provider_diagnostic"]
                assert "location" in observed.diagnostics["provider_diagnostic"]
                assert "provider_accounting" not in observed.diagnostics
                assert not any(b"do-not-forward" in f.read_bytes() for f in tmp_path.rglob("*.log"))
            elif failure in ("sign_in", "login_network", "login_expired", "login_region"):
                code = {"sign_in": "subscription_login_unavailable", "login_network": "subscription_network_error",
                        "login_expired": "subscription_login_required", "login_region": "subscription_region_unsupported"}[failure]
                assert observed.failure_code == code
                assert observed.diagnostics["subscription_client_error"]["source"] == "login_status"
                if failure == "login_region":
                    assert "provider_failure" not in observed.diagnostics
                else:
                    assert observed.diagnostics["provider_failure"] == {"code": code, "source": "antigravity_login"}
                assert "sign-in" in observed.diagnostics["provider_diagnostic"]
                assert not any(b"do-not-forward" in f.read_bytes() for f in tmp_path.rglob("*.log"))
            elif failure.startswith("subscription_proxy_"):
                from hypoloom.agent_context import (
                    RETRYABLE_AGENT_FAILURES,
                    agent_failure_stage,
                    agent_retry_class,
                    operational_agent_failure,
                )

                assert observed.failure_code == observed.diagnostics["subscription_proxy_error"] == failure
                assert observed.diagnostics["subscription_proxy_mode"] == "domain"
                diagnostic = observed.diagnostics["provider_diagnostic"]
                assert "sign-in" not in diagnostic and "proxy" in diagnostic
                assert agent_failure_stage(failure, {}) == "provider_transport"
                assert operational_agent_failure({"failure_code": failure})
                if failure == "subscription_proxy_unavailable":
                    assert "127.0.0.1:7891" in diagnostic
                    assert failure not in RETRYABLE_AGENT_FAILURES
                    assert agent_retry_class(failure, {}, retryable=True) is None
                else:
                    assert failure in RETRYABLE_AGENT_FAILURES
                    assert agent_retry_class(failure, {}, retryable=True) == "INFRASTRUCTURE"
            else:
                assert observed.failure_code == "nonzero_exit"
                message = "exited with code 1"
                assert message in observed.diagnostics["provider_diagnostic"]
                if failure == "interrupted_turn":
                    assert observed.diagnostics["codex_exit"] == {
                        "phase": "during_turn", "stderr_present": True, "exit_code": 1}
                    assert "provider_failure" not in observed.diagnostics
                    assert not any(b"do-not-forward" in f.read_bytes() for f in tmp_path.rglob("*.log"))
            return
        if not observed.response:
            for p in tmp_path.rglob("stderr.log"):
                print(p.read_text()[-1300:])
        assert observed.response, observed.failure_code
        assert observed.response.adapter_version == version
        assert observed.response.token_usage["total_tokens"] == 20
        assert observed.response.cost == "0"
        assert observed.diagnostics["usage_source"] == "native_cli"
        assert (workspace.session_root / "test-sampled").exists()
        assert observed.diagnostics["context"]["input_tokens"] == 9
        assert observed.diagnostics["context"]["source"] == {
            "antigravity": "antigravity_step", "claude": "claude_assistant", "codex": "codex_last_usage"
        }[adapter]
        assert observed.diagnostics["context"].get("reported_context_window_tokens") == {
            "antigravity": None, "claude": 200000, "codex": 128000
        }[adapter]
        assert "private-step" not in live.read_text() + repr(observed.diagnostics)
        assert "01234567-89ab" not in live.read_text() + repr(observed.diagnostics)
        assert not list(tmp_path.rglob("rollout-*.jsonl"))
        assert observed.diagnostics["auth_mode"] == "subscription"
        assert observed.diagnostics["cost_source"] == "tokens_only"
        assert set(observed.diagnostics["provider_accounting"]) == {"token_usage", "turn_count"}
        from hypoloom.provider_observation import measured_usage

        counts = measured_usage({"diagnostics": observed.diagnostics})
        assert counts == {
            "native_attempts": 1,
            "native_input_tokens": 15,
            "native_output_tokens": 5,
            "total_tokens": 20,
        }
        if adapter == "antigravity":
            assert observed.diagnostics["native_token_counts"]["cache_read_tokens"] == 98
        assert workspace.finish_node()["transcript_complete"]
        assert "fictional-login-content" not in repr(handle.launch_argv)
        assert all(b"fictional-login-content" not in f.read_bytes() for f in tmp_path.rglob("*.log"))
    finally:
        if handle:
            runtime.cleanup(handle)
        runtime.close_diagnostics()


@pytest.mark.parametrize(
    "adapter,domain",
    [("codex", "chatgpt.com"), ("claude", "api.anthropic.com"), ("antigravity", "oauth2.googleapis.com")],
)
def test_subscription_network_accepts_only_this_provider_tls(tmp_path, adapter, domain):
    from hypoloom.network_proxy import _Rejected
    from hypoloom.subscription_runtime import SubscriptionNetwork

    network = SubscriptionNetwork(
        tmp_path / "account.sock",
        SimpleNamespace(adapter=adapter),
        SimpleNamespace(max_turns=5),
        time.monotonic() + 10,
        None,
    )
    try:
        assert network._destination("CONNECT", domain + ":443")[:2] == (domain, 443)
        for address in ("example.org", "chatgpt.com", "api.anthropic.com", "oauth2.googleapis.com"):
            if address != domain:
                with pytest.raises(_Rejected):
                    network._destination("CONNECT", address + ":443")
        with pytest.raises(_Rejected):
            network._destination("GET", "http://" + domain)
    finally:
        network.close()


@pytest.mark.parametrize("invalid", [
    None, 7891, "https://127.0.0.1:7891", "http://127.0.0.1:0", "http://127.0.0.1:65536",
    "http://private@127.0.0.1:7891", "http://localhost:7891", "http://192.168.0.1:7891",
    "http://127.0.0.1:7891/?private", "http://[::1]:443/path", "http://127.0.0.1:80\n",
])
def test_subscription_proxy_requires_an_explicit_loopback_origin(tmp_path, invalid):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    spec["providers"]["antigravity"] = {"subscription_proxy_url": invalid}
    path.write_text(json.dumps(spec))
    with pytest.raises(ValueError, match="subscription_proxy_url") as exc:
        RoutingPlan(path)
    assert "private" not in str(exc.value)


def test_subscription_proxy_mode_requires_a_local_proxy(tmp_path):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    spec["providers"]["antigravity"] = {"subscription_proxy_mode": "domain"}
    path.write_text(json.dumps(spec))
    with pytest.raises(ValueError, match="subscription_proxy_mode requires subscription_proxy_url"):
        RoutingPlan(path)


@pytest.mark.parametrize("mode", [None, True, "auto", "IP", "private", {}, []])
def test_subscription_proxy_rejects_unknown_modes(tmp_path, mode):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    spec["providers"]["antigravity"] = {
        "subscription_proxy_url": "http://127.0.0.1:7891", "subscription_proxy_mode": mode,
    }
    path.write_text(json.dumps(spec))
    with pytest.raises(ValueError, match="subscription_proxy_mode must be domain or ip") as exc:
        RoutingPlan(path)
    assert "private" not in str(exc.value)


def test_subscription_proxy_is_scoped_to_provider_and_sign_in_mode(tmp_path, monkeypatch):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    spec["providers"]["antigravity"] = {"subscription_proxy_url": "http://[::1]:7891/"}
    path.write_text(json.dumps(spec))
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:80")
    for mode in ("api", "subscription"):
        runtime = RoutedRuntime(path, auth_mode=mode)
        try:
            expected = ("::1", 7891) if mode == "subscription" else None
            assert runtime.route(MODELS["antigravity"]).subscription_proxy == expected
            assert runtime.route(MODELS["antigravity"]).subscription_proxy_mode == ("domain" if expected else None)
            assert runtime.route(MODELS["codex"]).subscription_proxy is None
            assert runtime.route(MODELS["codex"]).subscription_proxy_mode is None
            assert runtime.route(runtime.default_model).subscription_proxy is None
        finally:
            runtime.close_diagnostics()


def test_proxy_preflight_checks_only_distinct_selected_subscription_listeners(tmp_path, monkeypatch):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    for adapter in ("antigravity", "codex"):
        spec["providers"][adapter] = {"subscription_proxy_url": "http://[::1]:7891/"}
    spec["providers"]["codex"]["subscription_proxy_mode"] = "ip"
    path.write_text(json.dumps(spec))
    calls = []

    def connect(address, timeout):
        calls.append((address, timeout))
        return socket.socket()

    monkeypatch.setattr(socket, "create_connection", connect)
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1234")
    assert RoutingPlan(path, provider="claude", auth_mode="subscription").check_subscription_proxies() == []
    assert RoutingPlan(path, auth_mode="api").check_subscription_proxies() == []
    assert not calls
    plan = RoutingPlan(path, auth_mode="subscription")
    assert plan.check_subscription_proxies() == ["antigravity", "codex"]
    assert plan.subscription_proxy_modes == {"antigravity": "domain", "codex": "ip"}
    assert calls == [(("::1", 7891), 1.0)]


@pytest.mark.parametrize("adapter,domain,mode", [
    ("antigravity", "daily-cloudcode-pa.googleapis.com", None),
    ("antigravity", "daily-cloudcode-pa.googleapis.com", "ip"),
    ("codex", "chatgpt.com", None),
    ("claude", "api.anthropic.com", "domain"),
])
def test_subscription_connect_uses_only_the_selected_proxy_policy(tmp_path, monkeypatch, adapter, domain, mode):
    from hypoloom.network_proxy import _Rejected
    from hypoloom.subscription_runtime import SubscriptionNetwork

    requests = []

    class Relay(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_CONNECT(self):
            requests.append((self.path, dict(self.headers)))
            status = self.server.status
            self.send_response_only(status)
            self.end_headers()
            if status == 200 and self.rfile.read(4) == b"ping":
                self.wfile.write(b"ok")

    with ThreadingHTTPServer(("127.0.0.1", 0), Relay) as relay:
        relay.status = 200
        path = registry(tmp_path)
        spec = json.loads(path.read_text())
        provider = spec["providers"].setdefault(adapter, {})
        provider["subscription_proxy_url"] = f"http://127.0.0.1:{relay.server_port}"
        if mode:
            provider["subscription_proxy_mode"] = mode
        path.write_text(json.dumps(spec))
        runtime = RoutedRuntime(path, provider=adapter, auth_mode="subscription")
        try:
            route = runtime.route(runtime.default_model)
            assert route.subscription_proxy_mode == (mode or "domain")
        finally:
            runtime.close_diagnostics()
        thread = threading.Thread(target=relay.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        network = SubscriptionNetwork(tmp_path / "account.sock", route, SimpleNamespace(max_turns=3),
                                      time.monotonic() + 10, None)
        try:
            addresses = [f"142.250.1.{i}" for i in range(1, 9)]
            if adapter == "antigravity":
                addresses.extend(f"2607:f8b0:4000::{i}" for i in range(1, 9))
            monkeypatch.setattr(network.transport, "resolve", lambda *a: addresses)
            monkeypatch.setattr(network.transport, "connect", lambda *a, **kw: pytest.fail("direct dial"))
            assert network._destination("CONNECT", domain + ":443")[:2] == (domain, 443)
            with pytest.raises(_Rejected):
                network._destination("CONNECT", "other.googleapis.com:443")
            with closing(socket.socket(socket.AF_UNIX)) as client:
                client.settimeout(3)
                client.connect(str(network.socket_path))
                client.sendall(f"CONNECT {domain}:443 HTTP/1.1\r\nProxy-Authorization: test\r\n\r\n".encode())
                with client.makefile("rb") as stream:
                    assert stream.readline().startswith(b"HTTP/1.1 200 ")
                    assert stream.readline() == b"\r\n"
                    client.sendall(b"ping")
                    assert stream.read(2) == b"ok"
            target = "142.250.1.1:443" if mode == "ip" else f"{domain}:443"
            assert requests == [(target, {"Host": target})]
            # Validate the complete answer set even when the proxy resolves the domain.
            original = addresses[-1]
            addresses[-1] = "127.0.0.1"
            with pytest.raises(_Rejected) as rejected:
                network._connect(domain, 443)
            assert rejected.value.status == 403 and len(requests) == 1
            addresses[-1] = original
            relay.status = 407
            with pytest.raises(_Rejected) as rejected:
                network._connect(domain, 443)
            assert rejected.value.status == 502
            expected = [f"142.250.1.{i}:443" for i in range(1, 9)] if mode == "ip" else [target]
            assert [path for path, _ in requests[1:]] == expected
            assert network.proxy_failure is None  # A working tunnel rules out a conclusive diagnosis.
        finally:
            network.close()
            relay.shutdown()
            thread.join(timeout=2)


@pytest.mark.parametrize("adapter", ["codex", "claude", "antigravity"])
def test_subscription_rejects_failed_login_and_api_credentials(monkeypatch, adapter):
    from subprocess import CompletedProcess

    from hypoloom import subscription_cli

    result = CompletedProcess([], 1, stdout=b"", stderr=b"authentication expired")
    monkeypatch.setattr(subscription_cli.subprocess, "run", lambda *a, **kw: result)
    with pytest.raises(ValueError, match="unavailable"):
        subscription_cli.check_account(adapter, {})
    if adapter != "antigravity":
        result.returncode = 0
        result.stdout = (
            b'{"loggedIn":true,"authMethod":"api_key"}'
            if adapter == "claude"
            else b"Logged in using an API key"
        )
        with pytest.raises(ValueError):
            subscription_cli.check_account(adapter, {})


def test_mixed_login_file_hidden_from_every_worker(tmp_path):
    config = registry(tmp_path)
    spec = json.loads(config.read_text())
    spec["providers"]["codex"] = {
        "auth": "subscription",
        "login_file": str(tmp_path / "personal" / "codex-login"),
    }
    config.write_text(json.dumps(spec))
    runtime = RoutedRuntime(config)
    try:
        assert all(
            tmp_path / "personal" / "codex-login" in host.protected_paths
            for host in runtime.instances.values()
        )
        with pytest.raises(ValueError, match="stage_models"):
            runtime.plan.project({"stage_models": "invalid"})
    finally:
        runtime.close_diagnostics()


@pytest.mark.parametrize("provider", ["mixed", "claude"])
def test_explicit_whole_stage_replaces_old_substage_and_is_stable(tmp_path, provider):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    spec["stage_providers"] = {"literature_review.main": "claude"}
    path.write_text(json.dumps(spec))
    plan = RoutingPlan(
        path, provider=provider, stage_provider=["literature_review=codex", "verifier=antigravity"]
    )
    roster = {
        "stage_models": {"literature_review.query_plan": "custom-v1"},
        "verifier": {"model": "previous-unregistered-verifier"},
    }
    plan.project(roster)
    assert roster["stage_models"] == {"literature_review": "gpt-5.4"}
    plan.validate_projected(roster)
    roster["stage_models"]["literature_review"] = "custom-v1"
    with pytest.raises(ValueError, match="assignments"):
        plan.validate_projected(roster)


def test_unregistered_stage_provider_is_rejected_at_configuration_time(tmp_path):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    spec["models"].pop(MODELS["codex"])
    path.write_text(json.dumps(spec))
    with pytest.raises(ValueError, match="registered model"):
        RoutingPlan(path, provider="mixed", stage_provider=["inner_loop.run=codex"])


def test_profile_routing_priority_and_mode_specific_models(tmp_path):
    config = registry(tmp_path)
    spec = json.loads(config.read_text())
    spec["default_provider"] = "antigravity"
    spec["stage_providers"] = {"literature_review.main": "claude", "inner_loop.run": "claude"}
    spec["models"]["second-gpt"] = route("codex", "/usr/bin/true")
    spec["providers"]["codex"] = {
        "auth": "api",
        "api_model": MODELS["codex"],
        "subscription_model": MODELS["codex"],
    }
    config.write_text(json.dumps(spec))
    profile = {
        "provider": "mixed",
        "auth_mode": "subscription",
        "providers": {
            "claude": {"auth": "api", "model": "custom-v1", "subscription_model": "claude-native"},
            "codex": {"model": "second-gpt"},
        },
        "stage_providers": {"literature_review": "antigravity", "inner_loop.code": "codex"},
    }
    saved = RoutingPlan(config, profile_runtime=profile)
    assert saved.provider == "mixed"
    assert saved.modes == {"codex": "subscription", "claude": "api", "antigravity": "subscription"}
    assert saved.primary["codex"] == "second-gpt"
    assert saved.stages == {
        "literature_review": "antigravity",
        "inner_loop.run": "claude",
        "inner_loop.code": "codex",
    }
    cli = RoutingPlan(
        config,
        profile_runtime=profile,
        auth_mode="api",
        provider_auth=["claude=subscription"],
        stage_provider=["literature_review=codex", "inner_loop.code=claude"],
    )
    assert cli.modes == {"codex": "api", "claude": "subscription", "antigravity": "api"}
    assert cli.default_model == "claude-native"
    assert cli.stage_models == {
        "literature_review": "second-gpt",
        "inner_loop.run": "claude-native",
        "inner_loop.code": "claude-native",
    }
    only = RoutingPlan(config, profile_runtime=profile, provider="codex")
    assert only.stages == {} and set(only.active) == {"second-gpt"}
    assert only.modes == {"codex": "subscription"}
    assert RoutingPlan(config).provider == "antigravity"


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        {},
        {"provider": "other"},
        {"auth_mode": "unknown"},
        {"providers": {"codex": {"auth": "oauth"}}},
        {"providers": {"codex": {"model": MODELS["antigravity"]}}},
        {"stage_providers": {"invalid-stage": "codex"}},
        {"providers": {"codex": {"api_key": "fictional-private-value"}}},
        {"providers": {"claude": {"login_file": "/fictional-private-value"}}},
        {"providers": {"antigravity": {"executable": "/fictional-private-value"}}},
    ],
)
def test_profile_accepts_only_portable_choices(tmp_path, bad):
    from hypoloom.agent_routing import profile_runtime

    with pytest.raises(ValueError) as error:
        settings = profile_runtime({"schema_version": 4, "agent_runtime": bad})
        RoutingPlan(registry(tmp_path), profile_runtime=settings)
    assert "fictional-private-value" not in str(error.value)


def test_profile_routing_does_not_apply_to_old_profiles_or_duplicate_keys(tmp_path):
    from hypoloom.agent_routing import read_profile_runtime

    with pytest.raises(ValueError, match="v4"):
        read_profile_runtime(
            tmp_path, {"methodology.yaml": "schema_version: 3\nagent_runtime: {provider: claude}\n"}
        )
    with pytest.raises(ValueError, match="source values omitted"):
        read_profile_runtime(
            tmp_path,
            {"methodology.yaml": "schema_version: 4\nagent_runtime: {provider: codex, provider: claude}\n"},
        )


def test_command_line_verifier_model_wins_over_saved_stage(tmp_path):
    plan = RoutingPlan(
        registry(tmp_path),
        profile_runtime={"provider": "mixed", "stage_providers": {"verifier": "antigravity"}},
        verifier_model=MODELS["codex"],
    )
    roster = {"experts": [], "verifier": {"model": "custom-v1"}}
    plan.project(roster)
    assert roster["verifier"]["model"] == MODELS["codex"]
    assert "verifier" not in plan.stages
    plan.validate_projected(roster)


def test_verifier_uses_its_own_api_model_and_inherits_subscription_primary(tmp_path):
    path = registry(tmp_path)
    spec = json.loads(path.read_text())
    spec["models"]["review-only"] = {"adapter": "claude", "executable": "/usr/bin/true"}
    path.write_text(json.dumps(spec))
    profile = {
        "provider": "mixed",
        "stage_providers": {
            "verifier": {"provider": "claude", "api_model": "review-only"},
            "inner_loop.code": "codex",
        },
    }
    for options, expected in [
        ({}, "review-only"),
        ({"provider_auth": ["claude=subscription"]}, "claude-native"),
        ({"provider": "codex"}, MODELS["codex"]),
        ({"provider": "claude"}, "custom-v1"),
        ({"stage_provider": ["verifier=claude"]}, "custom-v1"),
        ({"stage_provider": ["verifier=antigravity"]}, MODELS["antigravity"]),
        ({"verifier_model": MODELS["codex"]}, MODELS["codex"]),
    ]:
        plan = RoutingPlan(path, profile_runtime=profile, **options)
        roster = {"verifier": {"model": "previous", "effort": "low"}}
        plan.project(roster)
        assert roster["verifier"] == {"model": expected, "effort": "low"}
        plan.validate_projected(roster)
        assert expected in plan.active
    assert RoutingPlan(path, profile_runtime=profile).default_model == "custom-v1"


def test_stage_specific_subscription_model_does_not_change_primary_or_other_roles(tmp_path):
    path = registry(tmp_path)
    profile = {
        "provider": "mixed",
        "providers": {"claude": {"auth": "subscription"}},
        "stage_providers": {
            "verifier": {"provider": "claude", "subscription_model": "custom-v1"},
            "inner_loop.code": {"provider": "codex", "model": MODELS["codex"]},
        },
    }
    runtime = RoutedRuntime(path, profile_runtime=profile)
    try:
        assert runtime.default_model == "claude-native"
        assert runtime.route("custom-v1").auth == "subscription"
        roster = {"experts": [{"model": "custom-v1"}]}
        runtime.plan.project(roster)
        assert roster["experts"][0]["model"] == "claude-native"
        assert roster["verifier"] == {"model": "custom-v1"}
        assert runtime.selection["stage_models"] == {
            "verifier": "custom-v1",
            "inner_loop.code": MODELS["codex"],
        }
        assert runtime.selection["stage_providers"] == {"verifier": "claude", "inner_loop.code": "codex"}
        runtime.plan.validate_projected(roster)
    finally:
        runtime.close_diagnostics()


@pytest.mark.parametrize(
    "bad",
    [
        {"model": "custom-v1"},
        {"provider": "unknown"},
        {"provider": "claude", "model": MODELS["codex"]},
        {"provider": "claude", "api_model": "unknown"},
        {"provider": "codex", "subscription_model": None},
        {"provider": "claude", "auth": "subscription"},
        {"provider": "codex", "api_key": "fictional-private-value"},
    ],
)
def test_stage_requires_a_registered_model_of_the_selected_provider(tmp_path, bad):
    with pytest.raises(ValueError, match="stage_providers.verifier") as exc:
        RoutingPlan(registry(tmp_path), profile_runtime={"stage_providers": {"verifier": bad}})
    assert "fictional-private-value" not in str(exc.value)
