"""Native Stop wiring preserves sandbox, Bash policy and admitted budgets."""

from dataclasses import replace
import json
from pathlib import Path
import shlex

import pytest

from hypoloom.agent_aci import EmbeddedInput
from hypoloom.fake_agent import default_request
from hypoloom import full_cc_runtime, native_output

from test_full_cc_runtime import _workspace


@pytest.mark.parametrize("cap", [1, 3, 11])
def test_native_stop_block_cap_follows_admitted_correction_cap(cap):
    environment = full_cc_runtime.full_cc_environment(structured_output_failed_validation_cap=cap)
    assert environment["CLAUDE_CODE_STOP_HOOK_BLOCK_CAP"] == str(cap)
    assert environment["MAX_STRUCTURED_OUTPUT_RETRIES"] == str(cap)
    assert "ANTHROPIC_AUTH_TOKEN" not in environment


def _argv(tmp_path, *, endpoint=True, patterns=(), max_output_bytes=65536, schema_version=None):
    request = default_request()
    if schema_version is not None:
        request = replace(request, schema_version=schema_version)
    request = replace(request, budget=replace(request.budget, max_output_bytes=max_output_bytes, wall_seconds=37.5),
        input_artifacts=(EmbeddedInput.from_bytes("node--expert-config", "application/json",
            json.dumps({"node_runtime": {"safety": {"bash": {"deny_patterns": list(patterns)}}}}).encode()),))
    schema = {"type": "object", "required": ["typed_candidate"]}
    schema_path = tmp_path / "output-schema.json"
    schema_path.write_text(json.dumps(schema))
    return full_cc_runtime.full_cc_argv(
        bwrap=Path("/usr/bin/bwrap"), executable=tmp_path / "claude", request=request,
        model="mimo-v2.5-pro", workspace=_workspace(tmp_path), provider_socket=tmp_path / "provider.sock",
        host_socket=None, output_socket=tmp_path / "output.sock" if endpoint else None,
        output_schema=schema, output_schema_path=schema_path, extra_paths=()), schema


def test_aci25_advisory_preserves_bash_denial_and_stop_hook(tmp_path):
    argv, _ = _argv(tmp_path, patterns=("forbidden-command",), schema_version=25)
    hooks = json.loads(argv[argv.index("--settings") + 1])["hooks"]
    assert hooks["PreToolUse"][0]["matcher"] == "Bash"
    assert "forbidden-command" in hooks["PreToolUse"][0]["hooks"][0]["command"]
    advisory = hooks["PreToolUse"][1]
    assert advisory["matcher"] == "*"
    assert "--context-notice" in shlex.split(advisory["hooks"][0]["command"])
    assert "--context-notice" not in shlex.split(hooks["Stop"][0]["hooks"][0]["command"])
    assert advisory["hooks"][0]["timeout"] == 3


@pytest.mark.parametrize("patterns", [(), ("forbidden-command",)])
@pytest.mark.parametrize("max_bytes", [65536, 3 * 1024 * 1024])
def test_native_output_socket_hooks_and_budgeted_stdlib_client(tmp_path, patterns, max_bytes):
    argv, _ = _argv(tmp_path, patterns=patterns, max_output_bytes=max_bytes)
    assert "--json-schema" not in argv
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    triples = tuple(zip(argv, argv[1:], argv[2:]))
    for source, destination in ((str(Path(native_output.__file__).resolve()), "/runtime/native_output.py"),
                                (str(tmp_path / "output-schema.json"), "/runtime/output-schema.json"),
                                (str(tmp_path / "output.sock"), "/output-validation.sock")):
        assert ("--ro-bind", source, destination) in triples
        assert ("--bind", source, destination) not in triples
    settings = json.loads(argv[argv.index("--settings") + 1])
    hook = settings["hooks"]["Stop"][0]["hooks"][0]
    assert hook["type"] == "command" and hook["timeout"] == 37.5
    command = shlex.split(hook["command"])
    assert command == ["/usr/bin/python3", "/runtime/native_output.py", "--socket", "/output-validation.sock",
                       "--max-bytes", str(max(4 * 1024 * 1024, max_bytes * 2)), "--timeout-seconds", "37.5"]
    if patterns:
        bash = settings["hooks"]["PreToolUse"][0]
        assert bash["matcher"] == "Bash"
        assert shlex.split(bash["hooks"][0]["command"])[-1] == json.dumps(list(patterns))
    else:
        assert "PreToolUse" not in settings["hooks"]
    assert argv[argv.index("--tools") + 1] == ",".join(full_cc_runtime.FULL_CC_TOOLS)
    assert "--session-id" in argv and "--unshare-all" in argv


def test_legacy_helper_without_output_endpoint_keeps_native_schema(tmp_path):
    argv, schema = _argv(tmp_path, endpoint=False)
    assert json.loads(argv[argv.index("--json-schema") + 1]) == schema
    assert "/runtime/native_output.py" not in argv and "/output-validation.sock" not in argv
    assert "Stop" not in json.loads(argv[argv.index("--settings") + 1]).get("hooks", {})


@pytest.mark.parametrize("version", [38, 39, 40])
def test_verifier_submission_tool_uses_same_schema_session_and_readonly_mounts(tmp_path, version):
    from hypoloom.domain import AgentCommand
    from hypoloom.claude_agent_host import _output_schema, _prompt
    request = replace(default_request(AgentCommand.VERIFY_IMPLEMENTATION), schema_version=version)
    workspace = _workspace(tmp_path)
    workspace.binding = {"session_id": "test-session"}
    workspace.writable = False
    schema = _output_schema(request, tool_workspace=True)
    argv = full_cc_runtime.full_cc_argv(bwrap=Path("/usr/bin/bwrap"), executable=tmp_path / "claude",
        request=request, model="review-model", workspace=workspace, provider_socket=tmp_path / "provider.sock",
        host_socket=None, output_socket=tmp_path / "output.sock", output_schema=schema,
        output_schema_path=tmp_path / "schema.json", extra_paths=())
    servers = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]
    assert argv[argv.index("--tools") + 1] == "Read,Glob,Grep"
    assert ("--ro-bind", str(workspace.worktree_root), "/workspace") in tuple(zip(argv, argv[1:], argv[2:]))
    prompt = json.loads(_prompt(request, tool_workspace=True))["instruction"]
    if version >= 39:
        args = servers["verifier-output"]["args"]
        assert ("--compact-review" in args) is (version >= 40)
        assert ("HYPOLOOM_OUTPUT_SCHEMA_JSON" in prompt) is (version == 39)
        assert args[args.index("--session-id") + 1] == "test-session"
        assert args[args.index("--output-schema") + 1] == "/runtime/output-schema.json"
        assert "mcp__verifier-output__submit_review" in argv
        assert "submit_review" in prompt and "Do not repeat the report" in prompt
        assert "submit_review" in argv[argv.index("--system-prompt") + 1]
    else:
        assert not servers and "submit_review" not in prompt


@pytest.mark.parametrize("dynamic", [False, True])
def test_synthesis_prepare_proposal_uses_current_socket_in_dynamic_runs_only(tmp_path, dynamic):
    from hypoloom.agent_aci import required_output_schema
    from hypoloom.claude_agent_host import _output_schema, _prompt
    from hypoloom.expert_loop import ResearchNodeSubkind
    from test_claude_agent_host import _claude_pincer_request
    request = _claude_pincer_request(ResearchNodeSubkind.SYNTHESIS)
    config = {"dynamic_workflow": {"next_action": "test_smallest_discriminating_case"}} if dynamic else {}
    item = EmbeddedInput.from_bytes(f"{request.run_id}--{request.component_id}--expert-config", "application/json",
                                    json.dumps(config).encode())
    inputs = (*request.input_artifacts, item)
    request = replace(request, schema_version=51, input_artifacts=inputs,
        immutable_context_refs=tuple(i.ref for i in inputs),
        required_output_schema=required_output_schema(request.command, request.task_context, schema_version=51))
    workspace = _workspace(tmp_path)
    workspace.binding = {"session_id": "synthesis-session"}
    workspace.writable = False
    argv = full_cc_runtime.full_cc_argv(bwrap=Path("/usr/bin/bwrap"), executable=tmp_path / "claude",
        request=request, model="proposal-model", workspace=workspace, provider_socket=tmp_path / "provider.sock",
        host_socket=None, output_socket=tmp_path / "output.sock", output_schema=_output_schema(request, tool_workspace=True),
        output_schema_path=tmp_path / "schema.json", extra_paths=())
    env = {key: value for flag, key, value in zip(argv, argv[1:], argv[2:]) if flag == "--setenv"}
    assert (env.get("HYPOLOOM_DRAFT_SESSION") == "synthesis-session") == dynamic
    assert (env.get("HYPOLOOM_DRAFT_MAX_BYTES") == str(request.budget.max_output_bytes)) == dynamic
    assert (b"--prepare-proposal" in _prompt(request, tool_workspace=True)) == dynamic
    assert "Bash" in argv[argv.index("--tools") + 1]
    assert ("--ro-bind", str(tmp_path / "output.sock"), "/output-validation.sock") in zip(argv, argv[1:], argv[2:])


def test_profile_cannot_shadow_output_validation_socket(tmp_path, monkeypatch):
    root = Path("/output-validation.sock")
    monkeypatch.setattr(Path, "is_dir", lambda self: True)
    with pytest.raises(ValueError, match="shadows sandbox"):
        full_cc_runtime._profile_mounts(_workspace(tmp_path), None, (root,), ())


def test_instruction_requires_normal_final_json_without_reducing_capabilities():
    instruction = full_cc_runtime.full_cc_instruction(default_request())
    assert "ordinary final text" in instruction
    assert "one complete JSON object" in instruction
    assert "Read/Write/Edit/Glob/Grep/Bash/Skill" in instruction
    assert "declared_effects" in instruction
    assert "Let the normal Stop hook validate that final message" in instruction
    assert "do not manually call internal validation sockets or hook clients" in instruction
    assert "without introductory or trailing prose" in instruction
    assert "StructuredOutput" not in instruction


def test_design_stop_forwards_to_host_without_agent_parser_mounts(tmp_path):
    from hypoloom.domain import AgentCommand
    from test_claude_measurement_capture import _deferred
    request = _deferred(default_request(AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT))
    argv = full_cc_runtime.full_cc_argv(bwrap=Path("/usr/bin/bwrap"), executable=tmp_path / "claude",
        request=request, model="mimo-v2.5-pro", workspace=_workspace(tmp_path),
        provider_socket=tmp_path / "provider.sock", host_socket=None,
        output_socket=tmp_path / "output.sock", output_schema={}, extra_paths=())
    command = shlex.split(json.loads(argv[argv.index("--settings") + 1])["hooks"]["Stop"][0]["hooks"][0]["command"])
    assert "--measurement-smoke" not in command and "--acceptance-smoke" not in command
    assert not {"/input", "/raw", "/parsed", "/acceptance-smoke", "/runtime/measurement_driver.py"} & set(argv)
    instruction = full_cc_runtime.full_cc_instruction(request)
    assert "/workspace/smoke/<relative-path>" in instruction and "at most 15 seconds" in instruction
    assert "same isolated CPU runtime as production parsing" in instruction
    assert "does not inherit HYPOLOOM_READ_ROOTS" in instruction
