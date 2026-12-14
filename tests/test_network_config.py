"""All endpoints and accounts in these tests are local fixtures."""

import json
import runpy
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_agent_runtimes import MODELS
from test_provider_modes import registry

from hypoloom.agent_context import agent_retry_class
from hypoloom.agent_routing import RoutingPlan, SubscriptionProxyUnavailable
from hypoloom.agent_runtime import AgentHostError, RoutedRuntime
from hypoloom.credentials import (
    LITERATURE_PROXY_KEY,
    NOTIFICATION_PROXY_KEY,
    CredentialError,
    read_credentials_file,
)
from hypoloom.diagnostics import agent_proxy_mode
from hypoloom.network_config import HOST_PROXY_ENV
from hypoloom.provider_relay import ProviderRelay, validate_proxy_target
from hypoloom.subscription_cli import codex_failure
from hypoloom.subscription_runtime import subscription_failure


def private_registry(tmp_path, extra=""):
    folder = tmp_path / ".local" / "agent-runtimes" / "overrides" / "fixture"
    folder.mkdir(parents=True)
    config = tmp_path / ".local" / "network.yaml"
    config.write_text("proxy:\n  url: http://127.0.0.1:7893\n" + extra)
    return registry(folder), config


def test_shared_endpoints_are_deduplicated_across_selected_providers(tmp_path, monkeypatch):
    path, cfg = private_registry(tmp_path, "  providers:\n    codex: inherit\n    claude: {mode: ip}\n")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7893")
    monkeypatch.delenv("https_proxy", raising=False)
    calls = []

    def connect(endpoint, timeout):
        calls.append(endpoint)
        return socket.socket()

    monkeypatch.setattr(socket, "create_connection", connect)
    runtime = RoutedRuntime(path, auth_mode="subscription")
    try:
        assert cfg in runtime.runtime_files
        assert runtime.plan.check_agent_proxies() == ["antigravity", "claude", "codex"]
        assert calls == [("127.0.0.1", 7893)]
        for route in runtime.routes.values():
            assert route.subscription_proxy == calls[0]
            assert route.subscription_proxy_mode == ("ip" if route.adapter == "claude" else "domain")
        review = runtime.plan.network_review()
        failure = subscription_failure(
            '{"subscription_failure":"sign_in"}', runtime.route(MODELS["codex"]),
            proxy_failure="subscription_proxy_unavailable",
        )
        assert "network.yaml.proxy.url" in failure["provider_diagnostic"]
        assert review["codex"] == {"source": "shared", "port": 7893, "mode": "domain", "matches_interactive": True}
        cfg.write_text("proxy: {enabled: false}\n")
        with pytest.raises(AgentHostError, match="network.yaml"):
            runtime.preflight(model=runtime.default_model, provider_environment={})
    finally:
        runtime.close_diagnostics()


def test_override_direct_and_legacy_precedence(tmp_path):
    path, config = private_registry(tmp_path, """  mode: ip
  providers:
    codex: {url: 'http://[::1]:3128', mode: domain}
    claude: direct
""")
    doc = json.loads(path.read_text())
    doc["providers"]["antigravity"] = {"subscription_proxy_url": "http://127.0.0.1:8001"}
    doc["providers"]["codex"] = {"subscription_proxy_url": "inherit"}
    path.write_text(json.dumps(doc))
    plan = RoutingPlan(path, auth_mode="subscription")
    assert plan.subscription_proxies == {"antigravity": ("127.0.0.1", 8001), "codex": ("::1", 3128)}
    assert plan.proxy_sources == {"codex": "provider", "antigravity": "registry"}
    assert plan.proxy_mode("claude") == "direct" and plan.proxy_mode("codex") == "domain"
    default = RoutingPlan(path, auth_mode="api")
    assert not default.api_proxies and not default.subscription_proxies
    config.unlink()
    with pytest.raises(ValueError, match="inherit requires"):
        RoutingPlan(path, provider="codex", auth_mode="subscription")
    # Missing settings for another provider do not block this route.
    assert RoutingPlan(path, provider="antigravity", auth_mode="subscription").proxy_mode("antigravity") == "domain"


@pytest.mark.parametrize("value", [
    "proxy: {url: 'http://private:pass@127.0.0.1:8000'}",
    "proxy: {url: 'http://10.1.2.3:80'}",
    "proxy: {url: 'http://127.0.0.1:80', url: private}",
    "proxy: {url: 'http://127.0.0.1:80', mode: private}",
    "proxy: {url: 'http://127.0.0.1:80', providers: {codex: {bad: private}}}",
    "proxy: {url: 'http://127.0.0.1:80', api: [private]}",
    "proxy: {url: 'http://127.0.0.1:80', enabled: 'true'}",
])
def test_invalid_shared_config_is_rejected_without_values(tmp_path, value):
    path, config = private_registry(tmp_path)
    config.write_text(value)
    with pytest.raises(ValueError) as error:
        RoutingPlan(path)
    assert "private" not in str(error.value)


def test_auto_is_explicit_loopback_only_and_rejects_ambiguous_values(tmp_path, monkeypatch):
    path, config = private_registry(tmp_path)
    config.write_text("proxy: {url: auto}")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7892")
    monkeypatch.delenv("https_proxy", raising=False)
    plan = RoutingPlan(path, provider="codex", auth_mode="subscription")
    assert plan.subscription_proxies["codex"] == ("127.0.0.1", 7892)
    assert plan.proxy_sources["codex"] == "environment"
    for value in ("http://127.0.0.1:8001", "http://private:secret@127.0.0.1:7892", "http://example.org:3128"):
        monkeypatch.setenv("https_proxy", value)
        with pytest.raises(ValueError, match="unambiguous"):
            RoutingPlan(path)
    config.unlink()
    assert not RoutingPlan(path, auth_mode="subscription").subscription_proxies


def test_shared_preflight_fails_closed_and_names_the_source(tmp_path):
    path, config = private_registry(tmp_path)
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        config.write_text(f"proxy:\n  url: http://127.0.0.1:{bound.getsockname()[1]}\n")
        with pytest.raises(SubscriptionProxyUnavailable) as error:
            RoutingPlan(path, provider="codex", auth_mode="subscription").check_agent_proxies()
        assert error.value.location == "network.yaml.proxy.url"


def test_managed_host_only_receives_validated_auto_address(tmp_path, monkeypatch):
    path, config = private_registry(tmp_path)
    script = Path(__file__).resolve().parents[1] / ".claude/skills/autoresearch/scripts/manage_host.py"
    env_for = runpy.run_path(str(script))["_proxy_environment"]
    argv = ["--agent-config", str(path), "--network-config", str(config)]
    monkeypatch.delenv(HOST_PROXY_ENV, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://[::1]:7893")
    monkeypatch.delenv("https_proxy", raising=False)
    monkeypatch.setenv("HTTP_PROXY", "http://private:key@example.org:9000")
    assert env_for(argv, tmp_path) == {}
    config.write_text("proxy: {url: auto}")
    forwarded = env_for(argv, tmp_path)
    assert forwarded == {HOST_PROXY_ENV: "http://[::1]:7893"}
    assert env_for(argv[:2], tmp_path) == forwarded
    assert env_for(["--credentials-file", "fixture"], tmp_path) == forwarded
    monkeypatch.delenv("HTTPS_PROXY")
    monkeypatch.setenv(HOST_PROXY_ENV, forwarded[HOST_PROXY_ENV])
    plan = RoutingPlan(path, provider="codex", auth_mode="subscription")
    assert plan.subscription_proxies["codex"] == ("::1", 7893)


@pytest.mark.parametrize("name,body,key", [
    ("methodology.yaml", "literature:\n  proxy_url: inherit\n", LITERATURE_PROXY_KEY),
    ("notify.yaml", "proxy_url: inherit\n", NOTIFICATION_PROXY_KEY),
])
def test_profile_proxy_inherit_resolves_only_the_endpoint(tmp_path, name, body, key):
    _, config = private_registry(tmp_path, "  providers: {codex: direct}\n")
    folder = tmp_path / "profiles/local/fixture"
    folder.mkdir(parents=True)
    path = folder / name
    path.write_text(body)
    path.chmod(0o600)
    assert read_credentials_file(str(path)) == {key: "http://127.0.0.1:7893"}
    config.unlink()
    with pytest.raises(CredentialError, match="network.yaml"):
        read_credentials_file(str(path))


def test_api_proxy_is_opt_in_and_no_credentials_reach_failed_connect(tmp_path):
    tunnels = []

    class Reject(BaseHTTPRequestHandler):
        def do_CONNECT(self):
            tunnels.append((self.path, dict(self.headers)))
            self.send_response_only(407)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Reject) as server:
        path, config = private_registry(tmp_path)
        config.write_text(f"proxy:\n  url: http://127.0.0.1:{server.server_port}\n  api: [claude]\n")
        rt = RoutedRuntime(path, auth_mode="api")
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        relay = None
        try:
            assert rt.plan.check_agent_proxies() == ["claude"]
            assert rt.instances[MODELS["codex"]].api_proxy is None
            proxy = rt.instances[rt.default_model].api_proxy
            assert proxy == server.server_address
            with pytest.raises(ValueError, match="HTTPS"):
                validate_proxy_target("http://127.0.0.1:4000")
            path = tmp_path / "api.sock"
            relay = ProviderRelay(path, base_url="https://api.anthropic.com",
                provider_environment={"ANTHROPIC_API_KEY": "fake-private-key"}, model="custom-v1",
                max_request_bytes=8192, max_response_bytes=8192, max_requests=1,
                deadline_at=time.monotonic() + 6, api_proxy=proxy)
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(4)
                client.connect(str(path))
                body = json.dumps({"model": "custom-v1", "messages": [], "max_tokens": 1}).encode()
                client.sendall(b"POST /v1/messages HTTP/1.0\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                assert b"502" in client.recv(200)
            assert tunnels == [("api.anthropic.com:443", {"Host": "api.anthropic.com:443"})]
        finally:
            if relay:
                relay.close()
            server.shutdown()
            rt.close_diagnostics()


@pytest.mark.parametrize("message,code,retryable", [
    ("The model is not supported when using Codex with a ChatGPT account.", "model_unavailable", False),
    ("unsupported_country_region_territory", "region_unsupported", False),
    ("unexpected status 401 Unauthorized", "access_denied", False),
    ("You have hit your usage limit", "quota_exhausted", False),
    ("unexpected status 429", "rate_limited", True),
    ("unexpected status 503", "service_unavailable", True),
    ("stream disconnected", "network_error", True),
    ("stream closed before response.completed", "network_error", True),
    ("websocket connection failed", "network_error", True),
])
def test_codex_diagnostics_are_redacted_and_drive_retry_policy(message, code, retryable):
    event = {"type": "turn.failed", "error": {"message": message + " private-token"}}
    fields = codex_failure(BytesIO(json.dumps(event).encode()), b"", 1)
    packet = {"subscription_failure": "client_exit", "exit_code": 1, **fields}
    result = subscription_failure(json.dumps(packet), SimpleNamespace(adapter="codex"))
    assert "private-token" not in repr((fields, result))
    assert fields["code"] == "subscription_" + code
    assert result["subscription_client_error"]["retryable"] is retryable
    assert agent_retry_class(fields["code"], {}, retryable=True) == ("INFRASTRUCTURE" if retryable else None)


def test_codex_ignores_assistant_text_and_recovered_errors():
    forged = b'{"type":"item.completed","item":{"type":"agent_message","text":"model not supported"}}'
    assert codex_failure(BytesIO(forged), b"", 1) == {}
    recovered = b'{"type":"error","message":"stream disconnected"}\n{"type":"turn.completed"}'
    assert codex_failure(BytesIO(recovered), b"", 0) == {}
    assert not codex_failure(BytesIO(b""), b"error: model not supported\n" + b"x" * 70000, 1)


@pytest.mark.parametrize("label,expected", [
    ("rate_limit_exceeded", "subscription_rate_limited"),
    ("server_error", "subscription_service_unavailable"),
    ("model_not_found", "subscription_model_unavailable"),
])
def test_codex_terminal_error_uses_only_allowlisted_codes(label, expected):
    event = {"type": "turn.failed", "error": {"code": label, "message": "private detail"}}
    result = codex_failure(BytesIO(json.dumps(event).encode()), b"", 1)
    assert result["code"] == expected and "private" not in repr(result)


def test_codex_unknown_exit_does_not_forward_provider_text():
    packet = {"subscription_failure": "client_exit", "exit_code": 1,
              "codex_exit": {"phase": "private detail", "stderr_present": True}}
    result = subscription_failure(json.dumps(packet), SimpleNamespace(adapter="codex"))
    assert "private" not in str(result) and "codex_exit" not in result
    packet["codex_exit"].update(phase="before_turn", detail="private detail")
    result = subscription_failure(json.dumps(packet), SimpleNamespace(adapter="codex"))
    assert result["codex_exit"] == {"phase": "before_turn", "stderr_present": True, "exit_code": 1}
    assert "private" not in str(result)
    assert "codex_exit" not in subscription_failure(json.dumps(packet), SimpleNamespace(adapter="antigravity"))


def test_codex_backoff_is_scoped_to_consecutive_infrastructure_attempts():
    from hypoloom.provider_recovery import codex_retry_at

    def failed(end, *, adapter="codex", auth="subscription", retry="INFRASTRUCTURE", code="nonzero_exit"):
        return {"started_at": end - 5, "ended_at": end, "terminal_reason": "FAILED",
                "observation_json": json.dumps({"retry_class": retry, "failure_code": code,
                    "diagnostics": {"runtime_adapter": adapter, "auth_mode": auth,
                                    "codex_exit": {"phase": "during_turn"}}})}

    assert codex_retry_at([failed(10)]) == 70
    assert codex_retry_at([failed(10), failed(80, code="subscription_network_error")]) == 200
    assert codex_retry_at([failed(10), failed(80)], cleared_at=25) == 140
    assert codex_retry_at([failed(10)], cleared_at=20) is None
    for row in (failed(10, adapter="antigravity"), failed(10, auth="api"),
                failed(10, retry="MODEL"), failed(10, code="invalid_candidate")):
        assert codex_retry_at([row]) is None
        assert codex_retry_at([row, failed(30)]) == 90


def test_only_known_modes_enter_monitor_views():
    assert agent_proxy_mode({"preflight_diagnostics": {"proxy_mode": "direct"}}) == "direct"
    assert agent_proxy_mode({"diagnostics": {"subscription_proxy_mode": "ip"}}) == "ip"
    assert agent_proxy_mode({"preflight_diagnostics": {"proxy_mode": "direct"}, "diagnostics": {"proxy_mode": "domain"}}) == "domain"
    assert agent_proxy_mode({"preflight_diagnostics": {"proxy_mode": "secret"}}) is None
    assert agent_proxy_mode({}) is None


def test_codex_review_uses_only_cache_membership_and_cli_match(tmp_path, monkeypatch):
    path, _ = private_registry(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    root = tmp_path / ".codex"
    root.mkdir()
    monkeypatch.setattr("shutil.which", lambda _: "/usr/bin/true")
    runtime = RoutedRuntime(path, provider="codex", auth_mode="subscription")
    try:
        model = runtime.default_model
        assert runtime.codex_review()[model]["local_catalog"] == "unknown"
        for slug, state in (("unrelated", "not_listed"), (model, "listed")):
            (root / "models_cache.json").write_text(json.dumps({"identity": "private", "models": [{"slug": slug}]}))
            assert runtime.codex_review() == {model: {"local_catalog": state, "matches_path_cli": True}}
    finally:
        runtime.close_diagnostics()
