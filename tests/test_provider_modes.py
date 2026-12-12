"""Provider policy and signed-in CLI contracts. All account data here is fictitious."""

from __future__ import annotations

import json
import socket
import threading
import time
from contextlib import closing
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from test_agent_runtimes import ANSWER, MODELS, prepare, route

from hypoloom.agent_routing import LOGIN_FILES, RoutingPlan
from hypoloom.agent_runtime import RoutedRuntime
from hypoloom.domain import AgentCommand
from hypoloom.subscription_cli import observe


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


_CLI = r"""#!/usr/bin/python3
import sys, os, subprocess, json
from pathlib import Path
kind=Path(sys.argv[0]).name
assert not any(os.environ.get(name) for name in ("ANTHROPIC_API_KEY","GEMINI_API_KEY","OPENAI_API_KEY","ANTHROPIC_AUTH_TOKEN"))
assert not Path("/inputs").exists()
assert not Path("/provider.sock").exists()
assert not Path("/network.sock").exists()
assert Path(LOGIN).read_text()=="fictional-login-content"
if "login" in sys.argv or "auth" in sys.argv:
    print('{"loggedIn":true,"authMethod":"claude.ai"}' if kind=="claude" else "Logged in using ChatGPT")
    sys.exit(0)
assert "LEADER" in sys.stdin.read()
message={"jsonrpc":"2.0","method":"tools/call","id":1,"params":{"name":"shell","arguments":{"command":
    "test ! -e "+LOGIN+" && test ! -e /account.sock && test -f /runtime/output-schema.json && printf isolated-proof"}}}
raw=subprocess.check_output(["/usr/bin/python3","/runtime/subscription_cli.py","proxy","workspace"],input=(json.dumps(message)+"\n").encode())
assert b"isolated-proof" in raw
if kind=="codex":
    print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":ANSWER}}))
    print(json.dumps({"type":"turn.completed","usage":{"input_tokens":15,"cached_input_tokens":4,"output_tokens":5}}))
elif kind=="agy":
    print(json.dumps({"event":"result","result":{"status":"SUCCESS","response":ANSWER,"num_turns":1,
        "usage":{"input_tokens":15,"cache_read_tokens":4,"output_tokens":5,"total_tokens":20}}}))
else:
    print(json.dumps({"type":"result","subtype":"success","result":ANSWER,"num_turns":1,
        "usage":{"input_tokens":11,"cache_read_input_tokens":4,"output_tokens":5}}))
"""


@pytest.mark.parametrize("adapter", ["codex", "claude", "antigravity"])
def test_native_client_and_workspace_are_separate_sandboxes(tmp_path, adapter):
    dummy, req, workspace = prepare(tmp_path, "codex", "/usr/bin/true", AgentCommand.LEADER)
    dummy.close_diagnostics()
    login = tmp_path / "login"
    login.write_text("fictional-login-content")
    login.chmod(0o600)
    cli = tmp_path / "fixture-cli"
    cli.write_text(
        _CLI.replace("LOGIN", repr("/home/agent/" + LOGIN_FILES[adapter])).replace(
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
                "providers": {adapter: {"auth": "subscription", "login_file": str(login)}},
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
        while (observed := runtime.poll(handle)) is None:
            runtime.service_tools()
            time.sleep(0.02)
        if not observed.response:
            for p in tmp_path.rglob("stderr.log"):
                print(p.read_text()[-1300:])
        assert observed.response, observed.failure_code
        assert observed.response.adapter_version == version
        assert observed.response.token_usage["total_tokens"] == 20
        assert observed.response.cost == "0"
        assert observed.diagnostics["usage_source"] == "native_cli"
        assert observed.diagnostics["auth_mode"] == "subscription"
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
            assert runtime.route(MODELS["codex"]).subscription_proxy is None
            assert runtime.route(runtime.default_model).subscription_proxy is None
        finally:
            runtime.close_diagnostics()


def test_google_subscription_tunnel_pins_public_ip_and_rejects_failed_proxy(tmp_path, monkeypatch):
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

    domain = "daily-cloudcode-pa.googleapis.com"
    with ThreadingHTTPServer(("127.0.0.1", 0), Relay) as relay:
        relay.status = 200
        thread = threading.Thread(target=relay.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        route = SimpleNamespace(adapter="antigravity", subscription_proxy=relay.server_address)
        network = SubscriptionNetwork(tmp_path / "account.sock", route, SimpleNamespace(max_turns=3),
                                      time.monotonic() + 10, None)
        try:
            addresses = [f"142.250.1.{i}" for i in range(1, 9)]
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
            assert requests == [("142.250.1.1:443", {"Host": "142.250.1.1:443"})]
            # A private address outside the first eight results must still fail.
            addresses[-1] = "127.0.0.1"
            with pytest.raises(_Rejected) as rejected:
                network._connect(domain, 443)
            assert rejected.value.status == 403 and len(requests) == 1
            addresses[-1] = "2607:f8b0:4000::8"
            relay.status = 407
            with pytest.raises(_Rejected) as rejected:
                network._connect(domain, 443)
            assert rejected.value.status == 502
            assert len(requests[1:]) == 8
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
