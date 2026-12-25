"""Offline contracts and opt-in, real binary checks against loopback providers."""

import json
import os
import shutil
import threading
import time
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hypoloom.agent_aci import AgentBudget, EmbeddedInput, required_output_schema
from hypoloom.agent_runtime import KEYS, VERSIONS, RoutedRuntime
from hypoloom.agent_sessions import AgentSessions
from hypoloom.artifacts import ArtifactPublisher
from hypoloom.domain import AgentCommand
from hypoloom.fake_agent import FakeAgent, default_request
from hypoloom.portable_provider import PortableProtocol

MODELS = {"codex": "gpt-5.4", "antigravity": "gemini-3.1-pro-preview"}
ANSWER = json.dumps(
    {
        "typed_candidate": {
            "task_kind": "PAPER_READ",
            "summary": "Offline fixture",
            "supporting_refs": ["R1"],
        },
        "declared_effects": [{"effect": "PAPER_READ_CANDIDATE_PRODUCED"}],
    }
)


def route(adapter, exe):
    return {
        "adapter": adapter,
        "executable": str(exe),
        "context_tokens": 128000,
        "usd_per_million": {"input": "2", "cached_input": "1", "output": "8"},
        **(
            {"selectors": {"default": "Gemini 3.1 Pro (High)", "high": "Gemini 3.1 Pro (High)"}}
            if adapter == "antigravity"
            else {}
        ),
    }


def prepare(tmp_path, adapter, executable, command):
    cfg = tmp_path / "routes.json"
    model = MODELS[adapter]
    cfg.write_text(json.dumps({"default_model": model, "models": {model: route(adapter, executable)}}))
    runtime = RoutedRuntime(cfg, adapter=adapter)
    base = default_request(command)
    version, profile = runtime.identity(model)
    inputs = base.input_artifacts
    if command == AgentCommand.ADJUDICATE:
        from test_measurement_adjudication import adjudication_request
        base, _ = adjudication_request(version=48)
        config = EmbeddedInput.from_bytes(
            f"{base.run_id}--{base.component_id}--expert-config", "application/json",
            json.dumps({"node_runtime": {"model": model, "effort": "high",
                "output_correction": {"max_failed_validations": 3}}}).encode(),
        )
        inputs = (*base.input_artifacts, config,
                  *(EmbeddedInput.from_bytes(f"history-{i}", "text/plain", b"prior") for i in range(15)))
        base = replace(base, immutable_context_refs=tuple(item.ref for item in inputs))
    if command == AgentCommand.LEADER:
        inputs = (
            *inputs,
            EmbeddedInput.from_bytes(
                "fixture--expert-config",
                "application/json",
                json.dumps({"node_runtime": {"model": model, "effort": "high"}}).encode(),
            ),
        )
    req = replace(
        base,
        schema_version=48,
        required_model_identity=model,
        input_artifacts=inputs,
        required_output_schema=required_output_schema(command, base.task_context, schema_version=48),
        budget=AgentBudget(
            max_turns=5, max_tokens=80000, max_output_bytes=131072, wall_seconds=30, max_cost="1"
        ),
        required_adapter_version=version,
        tool_permission_profile=profile,
    )
    workspace = AgentSessions(tmp_path, ArtifactPublisher(tmp_path / "artifacts")).prepare(req, None)
    return runtime, req, workspace


def stream(adapter, model, answer, tool=None):
    if tool:
        server, name, arguments = tool
    if adapter == "codex":
        response = {
            "id": "resp_fixture",
            "object": "response",
            "created_at": 1716666000,
            "model": model,
            "status": "in_progress",
            "output": [],
        }
        yield {"type": "response.created", "response": response}
        item = {
            "type": "message",
            "id": "msg_fixture",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": answer, "annotations": []}],
        }
        if tool:
            item = {
                "type": "function_call",
                "namespace": "mcp__" + server.replace("-", "_"),
                "name": name,
                "id": "fc_" + name,
                "call_id": "call_" + name,
                "status": "completed",
                "arguments": json.dumps(arguments),
            }
        yield {"type": "response.output_item.added", "item": {**item, "content": []}, "output_index": 0}
        if not tool:
            yield {
                "type": "response.output_text.delta",
                "delta": answer,
                "item_id": item["id"],
                "output_index": 0,
                "content_index": 0,
            }
        yield {"type": "response.output_item.done", "item": item, "output_index": 0}
        yield {
            "type": "response.completed",
            "response": {
                **response,
                "status": "completed",
                "output": [item],
                "usage": {
                    "input_tokens": 84,
                    "output_tokens": 16,
                    "total_tokens": 100,
                    "input_tokens_details": {"cached_tokens": 10},
                    "output_tokens_details": {"reasoning_tokens": 0},
                },
            },
        }
    else:
        part = (
            {
                "functionCall": {
                    "name": "call_mcp_tool",
                    "args": {"ServerName": server, "ToolName": name, "Arguments": arguments},
                }
            }
            if tool
            else {"text": answer}
        )
        yield {
            "modelVersion": model,
            "candidates": [
                {"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}
            ],
            "usageMetadata": {
                "promptTokenCount": 84,
                "cachedContentTokenCount": 10,
                "candidatesTokenCount": 16,
                "totalTokenCount": 100,
            },
        }


@pytest.mark.parametrize("adapter,command", [("codex", "codex"), ("antigravity", "agy")])
@pytest.mark.parametrize(
    "task", [AgentCommand.PAPER_READ, AgentCommand.VERIFY_IMPLEMENTATION, AgentCommand.LEADER, AgentCommand.ADJUDICATE]
)
def test_real_cli_with_offline_provider(tmp_path, monkeypatch, adapter, command, task):
    if not os.environ.get("HYPOLOOM_TEST_AGENT_BINARIES") or not shutil.which(command):
        pytest.skip("requires local CLI and opt-in to run installed binaries")
    runtime, req, workspace = prepare(tmp_path, adapter, shutil.which(command), task)
    key = "offline-fixture-not-a-real-key"
    received = []
    documents = []
    if task == AgentCommand.ADJUDICATE:
        from test_measurement_adjudication import adjudication_request
        _, candidate = adjudication_request(version=48)
        answer = json.dumps({"typed_candidate": candidate,
                             "declared_effects": [{"effect": "ADJUDICATE_CANDIDATE_PRODUCED"}]})
        tool, marker = None, "Replace this verdict"
    elif task == AgentCommand.VERIFY_IMPLEMENTATION:
        review = FakeAgent().invoke(default_request(task)).typed_candidate
        report = {k: v for k, v in review.items() if k != "task_kind"}
        report["supporting_refs"] = ["R1"]
        if adapter == "antigravity":
            probe = dict(report["probe"])
            probe["source"] = probe.pop("files")["verification/probe.py"]
            report["probe"] = probe
        tool = ("verifier-output", "submit_review", report)
        answer, marker = '{"review_submitted":true}', "prepared"
    elif task == AgentCommand.LEADER:
        tool = ("workspace", "shell", {"command": "printf host-shell-fixture"})
        answer, marker = ANSWER.replace("PAPER_READ", "LEADER"), "host-shell-fixture"
    else:
        tool = ("workspace", "read", {"path": "/runtime/output-schema.json"})
        answer, marker = ANSWER, "PAPER_READ_CANDIDATE_PRODUCED"

    actions = [tool]
    if task == AgentCommand.VERIFY_IMPLEMENTATION:
        actions.insert(0, ("host-tools", "read_verification_report", {"report_ref": "fixture"}))
    turns = len(actions) + 1
    calls = []

    def host_tool(attempt, name, args):
        calls.append((attempt, name, args))
        return {"text": "fixture-report-content"}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            doc = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(
                (self.path, self.headers.get("Authorization") or self.headers.get("x-goog-api-key"))
            )
            documents.append(doc)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            reply = answer
            if task == AgentCommand.ADJUDICATE and len(documents) == 1:
                reply = answer.replace("out-positive", "unbound-reference")
            for row in stream(
                adapter, req.required_model_identity, reply, tool=actions.pop(0) if actions else None
            ):
                self.wfile.write(("data: " + json.dumps(row) + "\n\n").encode())
                self.wfile.flush()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        old_init = PortableProtocol.__init__

        def local(self, *args):
            old_init(self, *args)
            self.endpoint = f"http://127.0.0.1:{server.server_port}"

        monkeypatch.setattr(PortableProtocol, "__init__", local)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        handle = None
        try:
            handle = runtime.start(
                req,
                model=req.required_model_identity,
                provider_environment={KEYS[adapter]: key},
                tool_workspace=workspace,
                bind_process_group=lambda _: None,
                diagnostics_root=tmp_path,
                host_tool_handler=host_tool,
            )
            while (result := runtime.poll(handle)) is None:
                runtime.service_tools()
                time.sleep(0.01)
            if not result.response:
                print(result.failure_code, str(result.diagnostics)[-1800:])
                for log in tmp_path.rglob("*.log"):
                    print(log.name, log.read_text()[-1200:])
            assert task.value in json.dumps(documents[0])
            if adapter == "codex":
                for helper in runtime.route(req.required_model_identity).codex_helpers:
                    index = handle.launch_argv.index("/runtime/" + helper.name)
                    assert handle.launch_argv[index - 2:index] == ("--ro-bind", str(helper))
                assert received[0][0] == "/v1/responses"
                if task == AgentCommand.LEADER:
                    assert documents[0]["reasoning"]["effort"] == "high"
                assert all(entry["name"].startswith("mcp__") for entry in documents[0]["tools"])
            else:
                assert received[0][0] == f"/v1beta/models/{MODELS[adapter]}:streamGenerateContent?alt=sse"
                declarations = documents[0]["tools"][0]["functionDeclarations"]
                assert [tool["name"] for tool in declarations] == ["call_mcp_tool"]
            if task == AgentCommand.VERIFY_IMPLEMENTATION:
                assert calls == [(req.attempt_id, "read_verification_report", {"report_ref": "fixture"})]
                assert "fixture-report-content" in str(
                    documents[1].get("contents", documents[1].get("input"))[-1]
                )
            assert marker in str(documents[-1].get("contents", documents[-1].get("input"))[-1])
            assert result.response
            if task == AgentCommand.VERIFY_IMPLEMENTATION:
                assert result.response.typed_candidate["probe"] == review["probe"]
            assert result.diagnostics["context"]["last_observed_input_tokens"] == 84
            assert result.diagnostics["model_runtime"]["generation_count"] == turns
            assert result.response.adapter_version == VERSIONS[adapter]
            assert result.response.token_usage["total_tokens"] == turns * 100
            assert result.response.cost == ("0.000572" if turns == 2 else "0.000858")
            if task == AgentCommand.ADJUDICATE:
                assert result.response.typed_candidate == candidate
                correction = result.diagnostics["structured_output_correction"]
                assert correction["rejected_count"] == 1 and correction["status"] == "recovered"
            else:
                assert result.response.typed_candidate["supporting_refs"] == ["goal-1"]
            assert len(received) == turns and received[0][1].endswith(key)
            assert key not in repr(handle.launch_argv)
            assert workspace.finish_node()["transcript_complete"]
        finally:
            server.shutdown()
            if handle:
                runtime.cleanup(handle)
            runtime.close_diagnostics()


@pytest.mark.parametrize("adapter", MODELS)
def test_stream_budget_and_protocol_boundary(adapter):
    from decimal import Decimal

    from hypoloom.agent_runtime import Route
    from hypoloom.portable_provider import StreamUsage

    model = MODELS[adapter]
    selected = Route.parse(model, route(adapter, "/usr/bin/true"))
    budget = AgentBudget(
        max_turns=2, max_tokens=400, max_output_bytes=8192, wall_seconds=20, max_cost="0.00028"
    )
    protocol = PortableProtocol(selected, budget, None)
    collector = StreamUsage(adapter)
    data = b"".join(
        b"data: " + json.dumps(row).encode() + b"\r\n\r\n" for row in stream(adapter, model, ANSWER)
    )
    for index in range(0, len(data), 11):
        collector.feed(data[index : index + 11])
    measured = collector.finish()
    assert measured["message_complete"]
    assert measured["usage"] == {
        "input_tokens": 74,
        "cache_read_input_tokens": 10,
        "cache_creation_input_tokens": 0,
        "output_tokens": 16,
    }
    protocol.record({**measured, "upstream_status": 200, "response_body_complete": True})
    assert protocol.spent == Decimal("0.000286")
    assert protocol.exhausted()
    assert not StreamUsage(adapter).finish()["message_complete"]
    with pytest.raises(ValueError):
        protocol.normalize(json.dumps({"final": ANSWER, "adapter": adapter}), [])
    with pytest.raises(ValueError):
        protocol.request({"model": "other", "stream": True})
    with pytest.raises(ValueError):
        protocol.connection({KEYS[adapter]: "has\nnewline"})


def test_registry_scopes_environment_and_freezes_routing(tmp_path):
    registry = tmp_path / "agent.json"
    models = {model: route(adapter, "/usr/bin/true") for adapter, model in MODELS.items()}
    models["claude-local"] = {"adapter": "claude", "executable": "/usr/bin/true"}
    registry.write_text(json.dumps({"default_model": MODELS["codex"], "models": models}))
    env = {key: "fixture-" + key for key in KEYS.values()}
    runtime = RoutedRuntime(registry)
    try:
        runtime.preflight(model=runtime.default_model, provider_environment=env)
        for adapter, model in {**MODELS, "claude": "claude-local"}.items():
            assert runtime.identity(model)[0] == VERSIONS[adapter]
            assert runtime._env(model, env) == {KEYS[adapter]: env[KEYS[adapter]]}
        with pytest.raises(ValueError, match="unregistered"):
            runtime.route("unknown")
        with pytest.raises(ValueError, match="GEMINI_API_KEY"):
            runtime.environment({**env, "GEMINI_API_KEY": ""})
        registry.write_text("{}")
        from hypoloom.claude_agent_host import AgentHostError

        with pytest.raises(AgentHostError, match="changed"):
            runtime.preflight(model=runtime.default_model, provider_environment=env)
    finally:
        runtime.close_diagnostics()


def test_claude_gateway_token_is_confined_to_its_registered_models(tmp_path):
    models = {model: route(adapter, "/usr/bin/true") for adapter, model in MODELS.items()}
    models["claude-gateway"] = {"adapter": "claude", "executable": "/usr/bin/true"}
    config = tmp_path / "routes.json"
    config.write_text(json.dumps({"default_model": "claude-gateway", "models": models}))
    runtime = RoutedRuntime(config)
    try:
        gateway = {
            "ANTHROPIC_BASE_URL": "https://gateway.example.invalid",
            "ANTHROPIC_AUTH_TOKEN": "fixture",
        }
        source = {**gateway, "GEMINI_API_KEY": "agy", "OPENAI_API_KEY": "codex"}
        env = runtime.environment(source)
        assert env == source
        runtime.preflight(model="claude-gateway", provider_environment=env)
        assert runtime._env("claude-gateway", env) == gateway
        assert runtime._env(MODELS["codex"], env) == {"OPENAI_API_KEY": "codex"}
        assert runtime._env(MODELS["antigravity"], env) == {"GEMINI_API_KEY": "agy"}
        with pytest.raises(ValueError, match="ANTHROPIC_BASE_URL"):
            runtime.environment({**source, "ANTHROPIC_BASE_URL": ""})
        with pytest.raises(ValueError, match="endpoint"):
            runtime.environment({**source, "ANTHROPIC_BASE_URL": "https://user:pass@example.invalid"})
        assert "ANTHROPIC_AUTH_TOKEN" not in runtime.environment({**source, "ANTHROPIC_API_KEY": "api-key"})
    finally:
        runtime.close_diagnostics()


def test_registry_cannot_carry_credentials_or_implicit_prices():
    from hypoloom.agent_runtime import Route

    entry = route("codex", "/usr/bin/true")
    with pytest.raises(ValueError, match="credentials"):
        Route.parse("gpt-test", {**entry, "api_key": "invalid"})
    del entry["usd_per_million"]
    with pytest.raises(ValueError, match="USD"):
        Route.parse("gpt-test", entry)


@pytest.mark.parametrize(
    "adapter,events",
    [
        ("codex", [{"type": "item.completed", "item": {"type": "agent_message", "text": ANSWER}}]),
        ("codex", [{"type": "turn.failed"}, {"type": "turn.completed"}]),
        ("antigravity", [{"event": "result", "result": {"status": "WAITING", "response": ANSWER}}]),
        (
            "antigravity",
            [{"event": "result", "result": {"status": "SUCCESS", "response": ANSWER, "error": "denied"}}],
        ),
    ],
)
def test_incomplete_or_rejected_events_cannot_close_a_request(adapter, events):
    from hypoloom.portable_cli import completion

    with pytest.raises(ValueError):
        completion(map(json.dumps, events), adapter)


def test_gemini_partial_usage_cannot_pay_for_an_unmeasured_completion():
    from hypoloom.portable_provider import StreamUsage

    collector = StreamUsage("antigravity")
    collector.event({"usageMetadata": {"promptTokenCount": 1, "totalTokenCount": 2}})
    collector.event({"candidates": [{"finishReason": "STOP"}]})
    assert not collector.finish()["usage_valid"]
    collector.event(
        {
            "usageMetadata": {
                "promptTokenCount": 12,
                "cachedContentTokenCount": 4,
                "candidatesTokenCount": 2,
                "thoughtsTokenCount": 3,
                "totalTokenCount": 17,
            }
        }
    )
    measured = collector.finish()
    assert measured["message_complete"]
    assert measured["usage"]["input_tokens"] == 8
    assert measured["usage"]["output_tokens"] == 5


@pytest.mark.parametrize("adapter", MODELS)
def test_partial_usage_and_tool_mismatch_fail_closed(adapter):
    from hypoloom.agent_runtime import Route
    from hypoloom.portable_provider import StreamUsage

    selected = Route.parse(MODELS[adapter], route(adapter, "/usr/bin/true"))
    protocol = PortableProtocol(selected, None, "high")
    missing_tools = (
        {"model": selected.model, "stream": True, "reasoning": {"effort": "high"}}
        if adapter == "codex"
        else {"contents": []}
    )
    with pytest.raises(ValueError, match="scoped MCP"):
        protocol.request({**missing_tools, "tools": [{"type": "function", "name": "shell"}]})
    if adapter == "antigravity":
        with pytest.raises(ValueError, match="selector"):
            selected.selector("medium")
    else:
        with pytest.raises(ValueError, match="effort"):
            protocol.request({**missing_tools, "reasoning": {"effort": "low"}})
    collector = StreamUsage(adapter)
    collector.feed(b'data: {"error":{"message":"provider refused"}}\n\n')
    protocol.record({**collector.finish(), "upstream_status": 200, "response_body_complete": True})
    assert protocol.exhausted()


def test_documented_registry_with_local_binaries_and_explicit_rates(tmp_path):
    from pathlib import Path

    from hypoloom.context_window import validate_window

    root = Path(__file__).resolve().parents[1]
    sample = json.loads((root / "config/agent-runtimes.example.json").read_text())
    config = tmp_path / "agent-runtimes.json"
    for entry in sample["models"].values():
        entry["executable"] = "/usr/bin/true"
        if entry["adapter"] != "claude":
            entry["usd_per_million"] = dict.fromkeys(entry["usd_per_million"], "1.25")
    config.write_text(json.dumps(sample))
    runtime = RoutedRuntime(config, provider="mixed")
    try:
        assert {r.adapter for r in runtime.routes.values()} == {"claude", "codex", "antigravity"}
        for name, entry in runtime.routes.items():
            if entry.adapter == "claude":
                assert not entry.prices
                continue
            window = validate_window(runtime.resolve_context_window(name, {}), name)
            assert window["cc_context_tokens"] == 128000
            assert entry.selector("high")
    finally:
        runtime.close_diagnostics()
