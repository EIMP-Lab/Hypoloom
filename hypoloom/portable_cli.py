"""Stdlib-only CLI runner inside the per-attempt Linux sandbox.

API clients use the Host relay. A signed-in client has only its own login file
and reaches research tools through a separate workspace sandbox.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

_HOME = Path("/home/agent")
_LIMIT = 64 * 1024 * 1024


def workspace_tools(options):
    from engineering_budget import budget_decision
    from host_tools_server import serve_mcp
    from profile_permissions import permission_decision

    os.chdir("/workspace")

    def tool(name, field, description):
        return {
            "name": name,
            "description": description,
            "inputSchema": {
                "type": "object",
                "properties": {field: {"type": "string"}},
                "required": [field],
                "additionalProperties": False,
            },
        }

    tools = [
        tool(
            "read", "path", "Read a UTF-8 text file or list a directory in the mounted workspace or inputs."
        )
    ]
    tools[0]["inputSchema"]["properties"]["offset"] = {
        "type": "integer",
        "minimum": 0,
        "description": "Byte offset in a file or first entry in a directory.",
    }
    if not options["read_only"]:
        tools.append(
            tool(
                "shell", "command", "Run a bounded Bash command in /workspace. Use heredocs to write files."
            )
        )

    def invoke(name, arguments):
        if name == "read":
            if not isinstance(arguments, dict) or not isinstance(arguments.get("path"), str):
                raise ValueError("read requires a path")
            offset = arguments.get("offset", 0)
            if type(offset) is not int or not 0 <= offset < 2**63:
                raise ValueError("offset must be a nonnegative integer")
            path = Path(arguments["path"]).resolve(strict=True)
            if not any(
                (path == Path(root) or Path(root) in path.parents) for root in options["read_roots"]
            ):
                raise ValueError("path is outside mounted research inputs")
            if path.is_dir():
                entries = sorted(os.listdir(path))[offset : offset + 1001]
                return {
                    "entries": entries[:1000],
                    "next_offset": offset + 1000 if len(entries) > 1000 else None,
                }
            if not path.is_file():
                raise ValueError("not a regular file")
            with path.open("rb") as stream:
                stream.seek(offset)
                data = stream.read(131073)
            return {
                "text": data[:131072].decode(errors="replace"),
                "truncated": len(data) > 131072,
                "next_offset": offset + 131072 if len(data) > 131072 else None,
            }
        if name != "shell" or options["read_only"]:
            raise ValueError("unsupported workspace operation")
        if (
            not isinstance(arguments, dict)
            or set(arguments) != {"command"}
            or not isinstance(arguments["command"], str)
        ):
            raise ValueError("shell requires a command")
        event = {"tool_name": "Bash", "tool_input": arguments}
        if permission_decision(event, options["deny_patterns"]):
            raise ValueError("command rejected by Profile Bash policy")
        budget = budget_decision(event, deadline=options["deadline"], wall_seconds=options["wall"])
        policy = budget.get("hookSpecificOutput", {})
        if policy.get("permissionDecision") == "deny":
            raise ValueError(policy["permissionDecisionReason"])
        timeout = policy["updatedInput"]["timeout"] / 1000
        with tempfile.TemporaryFile() as buffer:
            try:
                result = subprocess.run(
                    ["/bin/bash", "-c", arguments["command"]],
                    stdin=subprocess.DEVNULL,
                    stdout=buffer,
                    stderr=subprocess.STDOUT,
                    timeout=timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                raise ValueError("workspace command timed out") from None
            buffer.seek(0)
            data = buffer.read(65537)
            return {
                "exit_code": result.returncode,
                "output": data[:65536].decode(errors="replace"),
                "truncated": len(data) > 65536,
            }

    return serve_mcp(tools, invoke, max_request_bytes=4194304, server_name="workspace")


def workspace_server(options):
    workspace_options = {
        key: options[key] for key in ("read_only", "deny_patterns", "wall", "read_roots", "deadline")
    }
    return {
        "command": "/usr/bin/python3",
        "args": ["/runtime/portable_cli.py", "workspace", json.dumps(workspace_options)],
    }


def configure(options, url, environment):
    servers = options["mcp"]
    native = options.get("subscription", False)
    if native:
        for key in (*servers, "workspace"):
            servers[key] = {
                "command": "/usr/bin/python3",
                "args": ["/runtime/subscription_cli.py", "proxy", key],
            }
        if options["adapter"] == "claude":
            from subscription_cli import claude_command

            return claude_command(options, servers, environment)
    else:
        from provider_bridge import LOCAL_PROVIDER_KEY

        servers["workspace"] = workspace_server(options)
    effort = options["effort"]
    if options["adapter"] == "codex":
        home = _HOME / ".codex"
        home.mkdir(exist_ok=True)
        environment.update(CODEX_HOME=str(home))
        lines = [
            'approval_policy = "never"',
            'web_search = "disabled"',
            'sandbox_mode = "read-only"',
            "check_for_update_on_startup = false",
        ]
        if native:
            lines.extend(
                [
                    'forced_login_method = "chatgpt"',
                    'cli_auth_credentials_store = "file"',
                    "[features]",
                    "shell_tool = false",
                    "unified_exec = false",
                    "shell_snapshot = false",
                    "multi_agent = false",
                    "multi_agent_v2 = false",
                    "apps = false",
                ]
            )
        else:
            environment.update(OPENAI_API_KEY=LOCAL_PROVIDER_KEY)
            lines.extend(
                [
                    'model_provider = "hypoloom"',
                    "[model_providers.hypoloom]",
                    'name = "Hypoloom"',
                    'wire_api = "responses"',
                    'env_key = "OPENAI_API_KEY"',
                    "request_max_retries = 0",
                    "stream_max_retries = 0",
                    "supports_websockets = false",
                    "base_url = " + json.dumps(url + "/v1"),
                ]
            )
        for name, server in servers.items():
            lines.extend(
                [
                    f"[mcp_servers.{name}]",
                    "required = true",
                    'default_tools_approval_mode = "approve"',
                    "command = " + json.dumps(server["command"]),
                    "args = " + json.dumps(server["args"]),
                    'cwd = "/workspace"',
                    'env_vars = ["PATH","GIT_DIR","GIT_COMMON_DIR","GIT_WORK_TREE","GIT_CONFIG_NOSYSTEM","GIT_OPTIONAL_LOCKS","HYPOLOOM_DRAFT_SESSION","HYPOLOOM_DRAFT_MAX_BYTES","HYPOLOOM_READ_ROOTS","HTTPS_PROXY","HTTP_PROXY","NO_PROXY"]',
                    "tool_timeout_sec = " + str(int(options["wall"]) + 1),
                ]
            )
        (home / "config.toml").write_text("\n".join(lines) + "\n")
        return [
            "/runtime/codex",
            "exec",
            "--json",
            "--skip-git-repo-check",
            # A subscription uses the last_token_usage in its own rollout.
            # CODEX_HOME lives on the account sandbox's per-attempt tmpfs.
            *([] if native else ["--ephemeral"]),
            "--model",
            options["selector"],
            *(["-c", "model_reasoning_effort=" + json.dumps(effort)] if effort else []),
            "-",
        ]
    if not native:
        environment.update(GEMINI_API_KEY=LOCAL_PROVIDER_KEY, GOOGLE_GEMINI_BASE_URL=url)
    environment["AGY_CLI_DISABLE_AUTO_UPDATE"] = "true"
    root = _HOME / ".gemini"
    for folder in ("antigravity-cli", "config"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    permissions = {
        "allow": [f"mcp({name}/*)" for name in servers],
        "deny": ["command(*)", "write_file(*)", "read_url(*)", "execute_url(*)"],
    }
    if native:
        permissions["deny"].append("read_file(*)")
    (root / "antigravity-cli/settings.json").write_text(
        json.dumps(
            {"permissions": permissions}
            if native
            else {"modelProvider": "gemini", "permissions": permissions}
        )
    )
    (root / "config/mcp_config.json").write_text(json.dumps({"mcpServers": servers}))
    return [
        "/runtime/agy",
        "--model",
        options["selector"],
        "--output-format",
        "stream-json",
        "--disable-slash-commands",
        "--print-timeout",
        str(int(options["wall"]) + 1) + "s",
        *(["--effort", effort] if effort and not options["named_selector"] else []),
        "--input-format",
        "stream-json",
    ]


def codex_tool_unavailable(events, stderr=b""):
    """Codex can report a startup error and still return a successful turn."""
    def failed(message):
        if not isinstance(message, str):
            return False
        return ("failed to spawn code-mode host /runtime/codex-code-mode-host:" in message
                or "failed to spawn exec server /runtime/codex-exec-server:" in message)

    # Check the startup notices even when a long turn pushed them out of the tail.
    # Never interpret assistant messages or tool output as a runtime diagnostic.
    size = events.seek(0, os.SEEK_END)
    limit = 64 * 1024
    try:
        for start in dict.fromkeys((0, max(0, size - limit))):
            events.seek(start)
            for line in events.read(limit).splitlines()[int(bool(start)):]:
                try:
                    row = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict):
                    continue
                item = row.get("item") if row.get("type") == "item.completed" else None
                if isinstance(item, dict) and item.get("type") == "error" and failed(item.get("message")):
                    return True
                error = row.get("error") if row.get("type") == "turn.failed" else None
                if isinstance(error, dict) and failed(error.get("message")):
                    return True
        return any(line.startswith(b"error:") and failed(line.decode(errors="replace"))
                   for line in bytes(stderr[-limit:]).splitlines())
    finally:
        events.seek(size)


def completion(events, adapter):
    final = None
    done = False
    for line in events:
        event = json.loads(line)
        if not isinstance(event, dict) or done:
            raise ValueError("invalid CLI event order")
        if adapter == "codex":
            kind = event.get("type")
            if kind in ("turn.failed", "error"):
                raise ValueError("Codex turn failed")
            if kind == "item.completed":
                item = event["item"]
                if item.get("type") == "agent_message":
                    final = item["text"]
            if kind == "turn.completed":
                done = True
        elif event.get("event") == "result":
            result = event["result"]
            if result.get("status") != "SUCCESS" or result.get("error"):
                raise ValueError("Antigravity turn failed")
            final = result["response"]
            done = True
    if not done or not isinstance(final, str) or not final.strip():
        raise ValueError("missing terminal CLI response")
    return final


def tool_instructions(options):
    text = (
        "Use only this attempt's MCP tools. workspace.read takes path and optional offset, "
        "reads a file or lists a directory. Use next_offset to continue. "
        "Read /runtime/output-schema.json for the output contract. "
        "When available, workspace.shell takes command, runs Bash in /workspace and supports heredocs, "
        "Git and checks. Use these equivalents for native tools. Read available Skills under "
        "/expert-plugin/skills. The adapter invokes the Stop check. Return only the required final JSON. "
    )
    if options["adapter"] == "claude":
        return text + " Use the MCP server and tool names supplied, including mcp__workspace__read."
    if options["adapter"] == "codex":
        return text + (
            "Map host-tools to mcp__host_tools and verifier-output to mcp__verifier_output. "
            "Use mcp__workspace for read and shell when available."
        )
    # Antigravity exposes one lazy dispatcher. Its usual schema lookup needs a
    # built-in file tool. Ask the scoped stdio servers for those same schemas.
    catalogue = {}
    for name, server in options["mcp"].items():
        listing = subprocess.run(
            [server["command"], *server["args"]],
            input=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n',
            stdout=subprocess.PIPE,
            check=True,
            timeout=options["wall"],
        )
        catalogue[name] = json.loads(listing.stdout)["result"]["tools"]
    return (
        text + 'Use call_mcp_tool with {"ServerName":"workspace","ToolName":"read",'
        '"Arguments":{"path":"/workspace"}}. Map mcp__SERVER__TOOL to ServerName and ToolName. '
        "Available servers and tools follow.\n" + json.dumps(catalogue, separators=(",", ":"))
    )


def _subscription_failure(kind, **details):
    # The Host consumes this small envelope on nonzero exit. Never forward
    # native stderr, account details, the response, or arbitrary event fields.
    print(json.dumps({"subscription_failure": kind, **details}))
    raise SystemExit(1)


def run(options):
    from contextlib import ExitStack, nullcontext

    from native_output import call_validator

    environment = dict(os.environ)
    with ExitStack() as stack:
        native = options.get("subscription", False)
        meter = {}
        url = None
        if native:
            from network_proxy import NetworkBridge
            from subscription_cli import (
                SubscriptionLoginError,
                SubscriptionUsageError,
                antigravity_failure,
                check_account,
                codex_exit_context,
                codex_failure,
                diagnostic_stderr,
                observe,
            )
            from subscription_context import track_context

            proxy = stack.enter_context(NetworkBridge("/account.sock", timeout_seconds=options["wall"]))
            environment.update(
                HTTP_PROXY=proxy.proxy_url,
                HTTPS_PROXY=proxy.proxy_url,
                http_proxy=proxy.proxy_url,
                https_proxy=proxy.proxy_url,
                NO_PROXY="localhost,127.0.0.1",
                SSL_CERT_FILE="/etc/ssl/certs/ca-certificates.crt",
            )
        else:
            from provider_bridge import ProviderBridge

            bridge = stack.enter_context(
                ProviderBridge("/provider.sock", path=options["path"], timeout_seconds=options["wall"])
            )
            url = bridge.base_url
        if os.path.exists("/network.sock"):
            from network_proxy import NetworkBridge

            proxy = stack.enter_context(NetworkBridge("/network.sock"))
            environment.update(
                HTTP_PROXY=proxy.proxy_url, HTTPS_PROXY=proxy.proxy_url, NO_PROXY="localhost,127.0.0.1"
            )
        command = configure(options, url, environment)
        if native:
            try:
                check_account(options["adapter"], environment)
            except SubscriptionLoginError as exc:
                _subscription_failure("sign_in", **exc.detail)
            except (ValueError, subprocess.TimeoutExpired):
                _subscription_failure("sign_in")
        text = sys.stdin.read()
        base_prompt = "\n".join((options["instructions"], tool_instructions(options), text))
        prompt = base_prompt
        transcript = Path("/sessions") / (options["session"] + ".jsonl")
        for i in range(options["corrections"] + 1):
            with tempfile.TemporaryFile() as events:
                payload = (
                    prompt
                    if options["adapter"] in ("codex", "claude")
                    else json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
                )
                classify = ({"antigravity": antigravity_failure, "codex": codex_failure}.get(options["adapter"])
                            if native else None)
                capture = diagnostic_stderr(bool(classify)) if native else nullcontext((None, None))
                context = track_context(events, options, prompt) if native else nullcontext()
                with capture as (stderr, tail), context:
                    proc = subprocess.run(
                        command,
                        input=payload.encode(),
                        stdout=events,
                        env=environment,
                        cwd=("/workspace" if native else _HOME),
                        check=False,
                        stderr=stderr,
                    )
                quota = []
                if native and options["adapter"] == "claude" and events.tell() <= _LIMIT:
                    from subscription_quota import claude_windows
                    try:
                        events.seek(0)
                        quota, rejected = claude_windows(events)
                        if rejected:
                            _subscription_failure("client_exit", exit_code=proc.returncode,
                                source="rate_limit_event", code="subscription_rate_limited", quota_windows=quota)
                    except (ValueError, KeyError, TypeError):
                        pass  # Missing optional telemetry cannot reject a completion.
                    events.seek(0, 2)
                if options["adapter"] == "codex" and codex_tool_unavailable(events, tail or b""):
                    # Preserve measured usage, but never validate or retry the draft
                    # as a research result when the CLI could not run its tools.
                    if native and not proc.returncode and events.tell() <= _LIMIT:
                        events.seek(0)
                        try:
                            observe(events, options, meter)
                        except (ValueError, KeyError, TypeError):
                            pass
                    print(json.dumps({"adapter": "codex", "tool_runtime_unavailable": True, "final": "",
                                      **({"meter": meter, "model": options["model"]} if native else {})}))
                    raise SystemExit(1)
                if classify and (failure := classify(events, tail, proc.returncode)):
                    _subscription_failure("client_exit", exit_code=proc.returncode, **failure)
                if native and proc.returncode:
                    context_detail = ({"codex_exit": codex_exit_context(events, tail)}
                                      if options["adapter"] == "codex" else {})
                    _subscription_failure("client_exit", exit_code=proc.returncode, **context_detail)
                if proc.returncode or events.tell() > _LIMIT:
                    raise ValueError(f"{options['adapter']} failed (exit {proc.returncode})")
                events.seek(0)
                if native:
                    try:
                        final = observe(events, options, meter)
                    except SubscriptionUsageError as exc:
                        _subscription_failure("usage", counts=exc.counts)
                else:
                    final = completion(events, options["adapter"])
                events.seek(0)
                with transcript.open("a") as archive:
                    if native:
                        # Never archive native account events, identifiers, or provider logs.
                        archive.write(
                            json.dumps(
                                {
                                    "sessionId": options["session"],
                                    "adapter": options["adapter"],
                                    "usage_source": "native_cli",
                                    "usage": meter,
                                    "type": "assistant",
                                    "message": {
                                        "role": "assistant",
                                        "content": [{"type": "text", "text": final}],
                                    },
                                }
                            )
                            + "\n"
                        )
                    for row in () if native else events:
                        archive.write(
                            json.dumps(
                                {
                                    "sessionId": options["session"],
                                    "adapter": options["adapter"],
                                    "event": json.loads(row),
                                }
                            )
                            + "\n"
                        )
            verdict = call_validator(
                "/output-validation.sock",
                session_id=options["session"],
                last_assistant_message=final,
                max_request_bytes=options["max_bytes"],
                timeout_seconds=options["wall"],
            )
            if not verdict:
                print(
                    json.dumps(
                        {
                            "adapter": options["adapter"],
                            "final": final,
                            **({"meter": meter, "model": options["model"]} if native else {}),
                            **({"quota_windows": quota} if quota else {}),
                        }
                    )
                )
                return
            if native and (
                meter["turns"] >= options["max_turns"]
                or options["enforce_tokens"]
                and sum(meter[k] for k in ("cached", "created", "input", "output")) >= options["max_tokens"]
            ):
                raise ValueError("subscription correction budget exhausted")
            # Each validation replaces the previous draft. Replaying superseded
            # drafts wastes context and can reintroduce already corrected errors.
            prompt = base_prompt + (
                "\nPrevious output:\n"
                + final
                + "\nHost validation rejected it. Correct it:\n"
                + verdict["reason"]
            )
        raise ValueError("Host rejected the final output")


if __name__ == "__main__":
    if sys.argv[1] == "workspace":
        sys.exit(workspace_tools(json.loads(sys.argv[2])))
    run(json.loads(sys.argv[1]))
