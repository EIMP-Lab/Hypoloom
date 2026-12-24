"""Automatic init membership must not broaden the initial run or operate a pool."""
import copy
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from types import SimpleNamespace

import pytest
import yaml

from hypoloom import bootstrap, bootstrap_gpu, bootstrap_inspect, bootstrap_questions
from hypoloom.bootstrap_review import gpu_selection_summary
from hypoloom.compute_resources import ComputeCapabilities, ResourceUnavailable
from hypoloom.profile_admission import admit_profile
from test_live_gpu_selection import A, B, C, inventory


ROOT = Path(__file__).resolve().parents[1]


def contract(selection="auto"):
    return {"methodology": {"controls": {"product": {"safety": {"gpus": selection}}}}}


def arguments(**updates):
    return SimpleNamespace(**{**dict(allow_gpu=True, managed_pool=False, nonpooled=False,
        gpu_pool_socket=None, gpu_pool_server_uid=None, gpu_device_uuid=None,
        pool_device_uuid=None), **updates})


@pytest.fixture
def devices(monkeypatch):
    monkeypatch.setattr(bootstrap_gpu, "_nvml_inventory", inventory)
    monkeypatch.setattr("hypoloom.compute_resources._nvml_inventory", inventory)
    monkeypatch.setattr(bootstrap_gpu, "_device_access", lambda path: True)


@pytest.mark.parametrize("selection,expected", [("auto", [A, B, C]), ([1], [B]), ([A, C], [A, C])])
def test_default_full_pool_is_independent_of_profile_run_subset(devices, selection, expected):
    args = arguments()
    document = contract(selection)
    original = copy.deepcopy(document)
    bootstrap_gpu.default_scheduling(args)
    result = bootstrap_gpu.resolve(args, document)
    assert args.managed_pool and args.pool_device_uuid == [A, B, C]
    assert args.gpu_device_uuid == expected
    assert result["pool_membership_source"] == "all_usable_devices"
    assert document == original


def test_explicit_run_subset_does_not_shrink_automatic_membership(devices):
    args = arguments()
    args.gpu_device_uuid = [B]
    bootstrap_gpu.default_scheduling(args)
    bootstrap_gpu.resolve(args, contract())
    assert args.gpu_device_uuid == [B] and args.pool_device_uuid == [A, B, C]


def test_permissions_filter_membership_but_busy_memory_does_not(devices, monkeypatch):
    monkeypatch.setattr(bootstrap_gpu, "_device_access", lambda path: path.name != "nvidia1")
    observed = bootstrap_gpu.inventory()
    assert [gpu["uuid"] for gpu in observed["devices"]] == [A, C]
    assert observed["excluded_devices"] == [{"uuid": B, "index": 1, "reason": "gpu_device_access_denied"}]
    from dataclasses import replace
    monkeypatch.setattr(bootstrap_gpu, "_nvml_inventory", lambda: ComputeCapabilities(
        gpus=tuple(replace(gpu, free_memory_mib=0) for gpu in inventory().gpus)))
    args = arguments()
    bootstrap_gpu.default_scheduling(args)
    bootstrap_gpu.resolve(args, contract())
    assert args.pool_device_uuid == [A, C]


def test_device_check_observes_permissions_without_cuda_context(tmp_path, monkeypatch):
    # A regular file cannot masquerade as a GPU device; /dev/null is only an
    # isolated character-device permission probe, not GPU hardware.
    regular = tmp_path / "not-a-device"
    regular.touch()
    assert not bootstrap_gpu._device_access(regular)
    assert not bootstrap_gpu._device_access(tmp_path / "absent")
    assert bootstrap_gpu._device_access(Path("/dev/null"))
    def denied(*args): raise PermissionError("device cgroup denied")
    monkeypatch.setattr(bootstrap_gpu.os, "open", denied)
    assert not bootstrap_gpu._device_access(Path("/dev/null"))


def test_unavailable_inventory_and_cpu_only_profile_do_not_silently_fallback(devices, monkeypatch):
    args = arguments()
    bootstrap_gpu.default_scheduling(args)
    with pytest.raises(ValueError, match="CPU-only"):
        bootstrap_gpu.resolve(args, contract([]))
    assert args.gpu_device_uuid is None and args.pool_device_uuid is None
    def unavailable(): raise ResourceUnavailable("driver unavailable")
    monkeypatch.setattr(bootstrap_gpu, "_nvml_inventory", unavailable)
    assert bootstrap_gpu.inventory()["status"] == "unavailable"
    with pytest.raises(ValueError, match="inventory unavailable"):
        bootstrap_gpu.resolve(args, contract())
    assert args.allow_gpu and args.gpu_device_uuid is None


def test_pinned_review_is_not_expanded_when_another_gpu_appears(devices, monkeypatch):
    monkeypatch.setattr(bootstrap_gpu, "_nvml_inventory", lambda: ComputeCapabilities(gpus=inventory().gpus[:2]))
    args = arguments()
    bootstrap_gpu.default_scheduling(args)
    bootstrap_gpu.resolve(args, contract())
    assert args.pool_device_uuid == [A, B]
    monkeypatch.setattr(bootstrap_gpu, "_nvml_inventory", inventory)
    bootstrap_gpu.resolve(args, contract())
    assert args.pool_device_uuid == [A, B] and args.gpu_device_uuid == [A, B]
    monkeypatch.setattr(bootstrap_gpu, "_device_access", lambda path: path.name != "nvidia1")
    with pytest.raises(ValueError, match="inspect again"):
        bootstrap_gpu.resolve(args, contract())


def test_external_pool_default_is_limited_to_existing_membership(devices, monkeypatch):
    from hypoloom.gpu_pool_client import PoolClient
    calls = []
    def snapshot(self, operation, values):
        calls.append(operation)
        return {"devices": [{"gpu_uuid": B}], "capabilities": ["resource_replanning/1"]}
    monkeypatch.setattr(PoolClient, "request", snapshot)
    args = arguments()
    args.gpu_pool_socket = "/external/pool.sock"
    bootstrap_gpu.default_scheduling(args)
    bootstrap_gpu.resolve(args, contract())
    assert not args.managed_pool and args.pool_device_uuid is None
    assert args.gpu_device_uuid == [B] and calls == ["snapshot"]


def test_cpu_only_and_explicit_nonpooled_modes_remain_explicit():
    args = arguments()
    args.allow_gpu = False
    bootstrap_gpu.default_scheduling(args)
    assert not args.managed_pool
    args.allow_gpu, args.nonpooled = True, True
    bootstrap_gpu.default_scheduling(args)
    assert not args.managed_pool


def test_nonpooled_gpu_mode_uses_profile_without_building_a_pool(devices):
    args = arguments(nonpooled=True)
    bootstrap_gpu.default_scheduling(args)
    bootstrap_gpu.resolve(args, contract([B]))
    assert not args.managed_pool and args.pool_device_uuid is None
    assert args.gpu_device_uuid == [B]


def test_missing_common_device_nodes_block_gpu_init(devices, monkeypatch):
    monkeypatch.setattr(bootstrap_gpu, "_device_access", lambda path: path.name != "nvidia-uvm")
    args = arguments(managed_pool=True)
    with pytest.raises(ValueError, match="no usable GPUs"):
        bootstrap_gpu.resolve(args, contract())
    assert args.gpu_device_uuid is None and args.pool_device_uuid is None


@pytest.fixture
def prepared(tmp_path, devices, monkeypatch):
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / ".gitignore").write_text("profiles/local/\nstate/\n.local/\n")
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True, capture_output=True)
    target = tmp_path / "target"
    target.mkdir()
    (target / "README.md").write_text("Disposable initialization target.\n")
    for args in (("init", "--quiet"), ("add", "README.md"),
                 ("-c", "user.name=Hypoloom Tests", "-c", "user.email=tests@invalid.example", "commit", "--quiet", "-m", "fixture")):
        subprocess.run(["git", *args], cwd=target, check=True, capture_output=True)
    profile = repository / "profiles/local/topic"
    profile.mkdir(parents=True)
    for path in (ROOT / "profiles/templates/multi-expert-en").glob("*.yaml"):
        document = yaml.safe_load(path.read_text())
        if path.stem == "safety":
            document.update(gpus=[A], allow_read_paths=[str(target)])
        if path.stem == "methodology":
            document["runtime"].update(target_repo=str(target), conda_env=str(Path(sys.prefix).resolve()))
            document["budget"]["min_vram_per_experiment"] = 1024
        (profile / path.name).write_text(yaml.safe_dump(document, allow_unicode=True))
    args = bootstrap.build_parser().parse_args(["inspect", "topic", "--repository", str(repository),
        "--allow-gpu", "--auth-transport", "none", "--institutional-browser-mode", "off", "--run-id", "run", "--offline", "--verifier-model", "exact-review-model"])
    monkeypatch.setattr(bootstrap_inspect, "_gpu_inventory", lambda repository: bootstrap_gpu.inventory())
    monkeypatch.setattr(bootstrap_inspect, "_pools", lambda repository: {"status": "absent"})
    monkeypatch.setattr(bootstrap_inspect, "supervisor_check", lambda: {"status": "ready"})
    monkeypatch.setattr("hypoloom.version_check.check_updates", lambda *a, **kw: {"status": "offline"})
    monkeypatch.setattr(bootstrap, "_literature_preflight", lambda args: {"qualified": True})
    reports = []
    def review(plan):
        reports.append(plan)
        uuids = plan.member[0].split("=", 1)[1].split(",")
        return {"action": "create", "prepare_available": True, "members": {str(os.geteuid()): uuids},
            "reserve_mib": plan.reserve_mib, "socket_path": plan.socket_path, "pool_root": plan.pool_root}
    monkeypatch.setattr("hypoloom.managed_gpu_pool.review", review)
    def forbidden(*a, **kw): raise AssertionError("inspection must not operate services")
    monkeypatch.setattr(bootstrap, "start_fresh", forbidden)
    monkeypatch.setattr(bootstrap, "_invoke", forbidden)
    return repository, profile, args, reports


def test_inspect_resolves_full_membership_without_device_questions_or_effects(prepared):
    repository, profile, args, reports = prepared
    before = {path.name: path.read_bytes() for path in profile.iterdir()}
    result = bootstrap_inspect.inspect(args, repository)
    assert result["status"] == "ready_for_review", result
    assert args.managed_pool and args.pool_device_uuid == [A, B, C] and args.gpu_device_uuid == [A]
    assert reports[-1].member == [f"{os.geteuid()}={A},{B},{C}"]
    questions = bootstrap_questions.interaction(args, result, repository)["questions"]
    assert not questions
    argv = result["launch_argv"]
    resolved = bootstrap.build_parser().parse_args(argv[argv.index("launch"):])
    assert resolved.pool_device_uuid == [A, B, C] and resolved.gpu_device_uuid == [A]
    report = admit_profile(profile, run_id="run", allow_gpu=True, verifier_model=resolved.verifier_model)
    commands = bootstrap.launch_arguments(resolved, repository, report)
    assert commands["pool_action_reviewed"]
    assert f"{os.geteuid()}={A},{B},{C}" in commands["pool_prepare"]
    host_argv = commands["host_start"]
    assert host_argv.count("--gpu-device-uuid") == 1 and B not in host_argv and C not in host_argv
    assert {path.name: path.read_bytes() for path in profile.iterdir()} == before
    assert not (repository / "state").exists() and not (repository / ".local").exists()


def test_old_subset_pool_reports_required_maintenance_without_cancellation(prepared, monkeypatch):
    repository, profile, args, _ = prepared
    def blocked(plan):
        return {"action": "reconfigure", "prepare_available": False, "members": {str(os.geteuid()): [A, B, C]},
            "reserve_mib": 512, "previous_configuration": {"members": {str(os.geteuid()): [A]}, "reserve_mib": 512},
            "dependencies": {"quiescent": False, "blockers": [{"reason": "run_depends_on_pool", "run_id": "existing"}]},
            "reason": "dependencies_active_or_unknown"}
    monkeypatch.setattr("hypoloom.managed_gpu_pool.review", blocked)
    result = bootstrap_inspect.inspect(args, repository)
    assert result["status"] == "blocked", result
    gpu = result["effective_configuration"]["gpu"]
    assert gpu["pool"]["membership_change"] == {"added": [B, C], "removed": [], "requires_maintenance": True}
    assert "launch_argv" not in result and args.pool_cancel_run is None
    assert "maintenance required" in " ".join(gpu_selection_summary(gpu))
    assert "旧池需要维护" in " ".join(gpu_selection_summary(gpu, "zh-CN"))


def test_gpu_mode_question_explains_default_without_an_extra_card_choice(prepared):
    repository, _, args, _ = prepared
    args.allow_gpu = None
    result = bootstrap_inspect.inspect(args, repository)
    rows = bootstrap_questions.questions(args, result)
    assert [field for field, _, _ in rows] == ["execution_mode"]
    assert "Manage all usable GPUs" in json.dumps(rows)
    assert "gpu_device_uuid" not in result["missing"] and "gpu_scheduling_mode" not in result["missing"]


def test_cpu_inspect_never_discovers_or_operates_gpu_resources(prepared, monkeypatch):
    repository, _, args, reports = prepared
    args.allow_gpu = False
    def forbidden(*a, **kw): raise AssertionError("CPU-only init must not inspect GPU devices or pools")
    monkeypatch.setattr(bootstrap_inspect, "_gpu_inventory", forbidden)
    monkeypatch.setattr(bootstrap_inspect, "_pools", forbidden)
    monkeypatch.setattr(bootstrap_gpu, "inventory", forbidden)
    result = bootstrap_inspect.inspect(args, repository)
    assert result["status"] == "ready_for_review", result
    assert not reports and not args.managed_pool
    assert "gpu" not in result["effective_configuration"]
    assert "--cpu-only" in result["launch_argv"] and "--managed-pool" not in result["launch_argv"]


def test_direct_launch_preview_gets_same_automatic_defaults(prepared):
    repository, profile, _, reports = prepared
    args = bootstrap.build_parser().parse_args(["launch", "topic", "--repository", str(repository),
        "--allow-gpu", "--auth-transport", "none", "--institutional-browser-mode", "off", "--run-id", "run", "--verifier-model", "exact-review-model"])
    report = admit_profile(profile, run_id="run", allow_gpu=True, verifier_model=args.verifier_model)
    commands = bootstrap.launch_arguments(args, repository, report)
    assert args.pool_device_uuid == [A, B, C] and args.gpu_device_uuid == [A]
    assert reports[-1].member == [f"{os.geteuid()}={A},{B},{C}"]
    # A preview can resolve defaults, but cannot supply Start now or silently
    # authorize the maintenance action that inspection must expose for review.
    assert not commands["pool_action_reviewed"]
    assert not (repository / ".local").exists() and not (repository / "state").exists()


def test_selection_capability_is_required_for_new_init_without_changing_legacy_validation():
    from hypoloom.gpu_pool import PoolError
    from hypoloom.gpu_pool_client import validate_pool_snapshot
    snapshot = {"devices": [{"gpu_uuid": A}], "capabilities": ["resource_replanning/1"]}
    assert validate_pool_snapshot(snapshot, aci_version=27) == (A,)
    with pytest.raises(PoolError, match="resource_selection/1"):
        validate_pool_snapshot(snapshot, aci_version=27, require_resource_selection=True)


@pytest.mark.parametrize("supported,quiescent,action", [
    (True, False, "reuse"), (False, True, "upgrade"), (False, False, "upgrade"),
])
def test_managed_init_requires_selection_capability_before_reusing_a_full_pool(
        tmp_path, monkeypatch, supported, quiescent, action):
    from hypoloom import managed_gpu_pool as managed
    root = tmp_path / ".local/gpu-pools/shared"
    plan = managed.PoolPlan(tmp_path, root, root / "control.sock",
        ((os.geteuid(), (A, B, C)),), 512)
    capabilities = ["resource_replanning/1"] + (["resource_selection/1"] if supported else [])
    snapshot = {"devices": [{"gpu_uuid": uuid, "pool_reserve_memory_mib": 512} for uuid in (A, B, C)],
        "capabilities": capabilities}
    monkeypatch.setattr(managed, "_unit_properties", lambda *a: {"LoadState": "loaded", "ActiveState": "active"})
    monkeypatch.setattr(managed, "_socket_state", lambda *a: "socket")
    monkeypatch.setattr(managed, "_probe_snapshot", lambda *a: ("live", snapshot))
    monkeypatch.setattr(managed, "_configuration", lambda *a: plan)
    monkeypatch.setattr(managed, "_no_conflicts", lambda *a: None)
    monkeypatch.setattr(managed, "inspect_dependencies", lambda *a, **kw: {"quiescent": quiescent})
    def forbidden(*a, **kw): raise AssertionError("pool review must never start or stop a service")
    monkeypatch.setattr(managed, "_launch_pool", forbidden)
    monkeypatch.setattr(managed, "_stop_unit", forbidden)
    result, target = managed._observe(plan, None, {})
    assert target == plan and result["action"] == action
    assert result["start_ready"] is supported
    assert result["prepare_available"] is (supported or quiescent)
    if not supported:
        assert result["reason"] == ("incompatible_pool" if quiescent else "dependencies_active_or_unknown")
    assert not root.exists()


@pytest.mark.parametrize("supported", [False, True])
def test_external_init_reports_selection_compatibility_without_operating_pool(devices, monkeypatch, supported):
    from hypoloom.gpu_pool_client import PoolClient
    calls = []
    def snapshot(self, operation, values):
        calls.append(operation)
        return {"devices": [{"gpu_uuid": A}],
            "capabilities": ["resource_replanning/1"] + (["resource_selection/1"] if supported else [])}
    monkeypatch.setattr(PoolClient, "request", snapshot)
    args = arguments(gpu_pool_socket="/external/pool.sock", gpu_pool_namespace="test")
    result = {"gpu": {}}
    bootstrap._external_pool_review(args, ComputeCapabilities(gpus=inventory().gpus[:1]), result)
    assert calls == ["snapshot"]
    assert result["gpu"]["pool"]["start_ready"] is supported
    if not supported:
        assert result["gpu"]["pool"]["code"] == "incompatible_pool"
        assert "resource_selection/1" in result["gpu"]["pool"]["reason"]


@pytest.mark.parametrize("shared", [False, True])
def test_subscription_proxy_blocks_stale_port_before_run_and_rechecks(prepared, monkeypatch, capsys, shared):
    from hypoloom import agent_routing, cli

    repo, profile, args, _ = prepared
    login = repo.parent / "login"
    login.write_text("private-fixture")
    login.chmod(0o600)
    path = repo / "registry.json"
    args.agent_config = str(path)
    args.allow_gpu = False
    args.auth_transport = "environment"
    args.provider = "antigravity"
    args.verifier_model = None
    with socket.socket() as relay:
        relay.bind(("127.0.0.1", 0))
        port = relay.getsockname()[1]
        if shared:
            config = repo / ".local/network.yaml"
            config.parent.mkdir(exist_ok=True)
            config.write_text(f"proxy:\n  url: http://127.0.0.1:{port}\n")
        path.write_text(json.dumps({
            "default_model": "gemini-local",
            "models": {"gemini-local": {"adapter": "antigravity", "executable": sys.executable}},
            "providers": {"antigravity": {"auth": "subscription", "login_file": str(login),
                "subscription_proxy_url": "inherit" if shared else f"http://127.0.0.1:{port}"}},
        }))
        blocked = bootstrap_inspect.inspect(copy.deepcopy(args), repo)
        assert blocked["status"] == "blocked" and "launch_argv" not in blocked
        blocker, = blocked["blockers"]
        assert blocker["code"] == "subscription_proxy_unavailable"
        assert blocker["location"] == ("network.yaml.proxy.url" if shared else "providers.antigravity.subscription_proxy_url")
        assert str(port) in blocker["message"] and "private-fixture" not in repr(blocked)

        relay.listen()
        relay.settimeout(2)
        ready = bootstrap_inspect.inspect(copy.deepcopy(args), repo)
        assert ready["status"] == "ready_for_review", ready["blockers"]
        connection, _ = relay.accept()
        with connection:
            assert connection.recv(1) == b""
        assert not ready["provider_probe_performed"]
        assert ready["effective_configuration"]["models"]["subscription"]["proxy_tcp_checked"] == ["antigravity"]
        assert ready["effective_configuration"]["models"]["subscription"]["proxy_modes"] == {"antigravity": "domain"}
        network = ready["effective_configuration"]["models"]["network"]["antigravity"]
        assert network["source"] == ("shared" if shared else "registry")
        assert network["port"] == port
        argv = ready["launch_argv"]
        resolved = bootstrap.build_parser().parse_args(argv[argv.index("launch"):])
        report = admit_profile(profile, run_id="run", allow_gpu=False, routing=agent_routing.from_args(resolved))
        commands = bootstrap.launch_arguments(resolved, repo, report, review={})
        if shared:
            for command in (argv, commands["profile_check"], commands["host_start"], commands["start"]):
                assert command.count("--network-config") == 1
                assert command[command.index("--network-config") + 1] == str(config)
                assert f"http://127.0.0.1:{port}" not in repr(command)

    with pytest.raises(agent_routing.SubscriptionProxyUnavailable):
        bootstrap.launch_arguments(resolved, repo, report, review={})
    monkeypatch.setattr(cli, "_literature_preflight", lambda args: {"qualified": True})
    monkeypatch.setattr(cli, "_submit", lambda *a, **kw: pytest.fail("unexpected CREATE_RUN"))
    for name, action in (("profile_check", "profile-check"), ("start", "start")):
        command = commands[name]
        assert cli.main(command[command.index(action):]) == 2
        result = json.loads(capsys.readouterr().err)
        assert not result["admitted"] and result["blockers"] == [blocker]
    assert not (repo / "state").exists()


@pytest.mark.parametrize("after_host", [False, True])
def test_managed_start_preserves_proxy_blocker_and_cleans_up(monkeypatch, after_host):
    calls = []
    blocker = {"code": "subscription_proxy_unavailable",
               "location": "providers.antigravity.subscription_proxy_url", "message": "Proxy unavailable"}
    payload = {"run_id": "demo"}
    def invoke(command, *args, **kwargs):
        calls.append(command)
        if command == "profile_check":
            if after_host and len(calls) == 1:
                return 0, {"admitted": True, "create_run_payload": payload}
            return 2, {"admitted": False, "blockers": [blocker]}
        return 0, {"status": "ready"}

    monkeypatch.setattr(bootstrap, "_invoke", invoke)
    commands = {name: name for name in ("profile_check", "host_start", "host_stop", "environment", "working_directory")}
    result = bootstrap.start_fresh(commands, payload)
    assert result["status"] == blocker["code"]
    assert bootstrap.compact_result({"launch": result})["launch"]["blocker"] == blocker
    assert calls == (["profile_check", "host_start", "profile_check", "host_stop"] if after_host else ["profile_check"])


def test_mixed_runtime_inspect_and_launch_do_not_require_claude(prepared, monkeypatch):
    repository, profile, args, _ = prepared
    args.allow_gpu = False
    args.auth_transport = "environment"
    args.agent_config = str(repository / "routes.json")
    prices = {"input": "2", "cached_input": "1", "output": "3"}
    Path(args.agent_config).write_text(json.dumps({
        "default_model": "gemini-local", "models": {
            "gemini-local": {"adapter": "antigravity", "executable": sys.executable, "usd_per_million": prices},
            args.verifier_model: {"adapter": "codex", "executable": sys.executable, "usd_per_million": prices},
        }}))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "offline-codex-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "offline-gemini-secret")
    result = bootstrap_inspect.inspect(args, repository)
    assert result["status"] == "ready_for_review", result.get("blockers")
    argv = result["launch_argv"]
    assert "--agent-config" in argv and "--claude-executable" not in argv
    resolved = bootstrap.build_parser().parse_args(argv[argv.index("launch"):])
    report = admit_profile(profile, run_id="run", allow_gpu=False, verifier_model=resolved.verifier_model)
    review = {}
    commands = bootstrap.launch_arguments(resolved, repository, report, review=review)
    assert review["models"]["runtimes"] == {"gemini-local": "antigravity", args.verifier_model: "codex"}
    host = commands["host_start"]
    assert host[host.index("--agent-adapter") + 1] == "antigravity"
    assert host[host.index("--agent-config") + 1] == args.agent_config
    import runpy
    from hypoloom.cli import build_parser as cli_parser
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    launcher = runpy.run_path(str(ROOT / ".claude/skills/autoresearch/scripts/manage_host.py"))
    validated = launcher["_validate_host_argv"](host[host.index("--") + 1:], Path(resolved.state_root), "environment")
    parsed = cli_parser().parse_args(validated[3:])
    assert parsed.agent_adapter == "antigravity" and parsed.agent_config == args.agent_config
    with pytest.raises(launcher["ManagedHostError"]):
        launcher["_validate_host_argv"](validated, Path(resolved.state_root), "settings")
    assert "offline-codex-secret" not in repr((result, commands)) and "offline-gemini-secret" not in repr((result, commands))
    assert not (repository / "state").exists()


@pytest.mark.parametrize("subscription", [False, True])
def test_host_dispatch_uses_grounding_override_without_leaking_sibling_credentials(prepared, monkeypatch, subscription):
    from unittest.mock import Mock
    from hypoloom.literature import FixedLiteratureIO
    from hypoloom.agent_runtime import RoutedRuntime, VERSIONS
    from hypoloom.claude_agent_host import SandboxUnavailable
    from hypoloom.control_protocol import ControlRequest
    from hypoloom.workflow_host import WorkflowHost, OperationalHalt

    repo, profile, args, _ = prepared
    config = repo / "routes.json"
    roster_path = profile / "experts.yaml"
    roster = yaml.safe_load(roster_path.read_text())
    roster["grounding"] = {"model": "gemini-local", "effort": "high"}
    roster_path.write_text(yaml.safe_dump(roster))
    prices = {"input": "2", "cached_input": "1", "output": "3"}
    config.write_text(json.dumps({"default_model": args.verifier_model, "models": {
        "gemini-local": {"adapter": "antigravity", "executable": sys.executable, "usd_per_million": prices},
        args.verifier_model: {"adapter": "codex", "executable": sys.executable, "usd_per_million": prices},
    }}))
    if subscription:
        login = repo.parent / "signed-in-client"
        login.write_text("fictional")
        login.chmod(0o600)
        spec = json.loads(config.read_text())
        spec["providers"] = {"antigravity": {"login_file": str(login)}}
        config.write_text(json.dumps(spec))
    options = dict(provider="codex", stage_provider=["grounding=antigravity"],
        provider_auth=["antigravity=subscription"]) if subscription else {}
    runtime = RoutedRuntime(config, **options)
    from hypoloom import quota_control
    from hypoloom.subscription_quota import window

    reads = []
    def read_quota(bwrap, route):
        reads.append((route.model, route.auth, route.login_file))
        return [window("Gemini", 300, 70)]
    monkeypatch.setattr(quota_control, "probe", read_quota)
    report = admit_profile(profile, run_id="run", allow_gpu=False, verifier_model=args.verifier_model,
                           routing=runtime.plan if subscription else None)
    assert report.admitted
    seen = []
    def intercept(request, **kwargs):
        seen.append((request, kwargs["provider_environment"]))
        raise SandboxUnavailable("test stopped before process launch")
    for instance in runtime.instances.values():
        monkeypatch.setattr(instance, "start", intercept)
    host = WorkflowHost(repo / "state", agent_runtime=runtime, agent_model=runtime.default_model,
        provider_environment={"OPENAI_API_KEY": "codex-fixture", "GEMINI_API_KEY": "agy-fixture"},
        literature_io=FixedLiteratureIO(Mock(configuration={"adapter": "openalex"}, preflight=lambda: {})))
    try:
        host.initialize()
        creation = ControlRequest(1, "create", 0, "CREATE_RUN", report.to_dict()["create_run_payload"])
        if subscription:
            with socket.socket() as closed_port:
                closed_port.bind(("127.0.0.1", 0))
                with monkeypatch.context() as patch:
                    patch.setitem(runtime.plan.subscription_proxies, "antigravity", closed_port.getsockname())
                    denied = host.handle(creation)
                    assert denied.status == "rejected" and denied.error["code"] == "subscription_proxy_unavailable"
                    assert host.store.get_run("run") is None
        reply = host.handle(creation)
        assert reply.status == "accepted", reply.error
        if subscription:
            with monkeypatch.context() as patch:
                patch.setattr(runtime.plan, "check_agent_proxies", lambda: pytest.fail("probe on replay"))
                assert host.handle(creation) == reply
            host.tick()
            assert not seen
            host.quotas.sources["antigravity"].future.result(timeout=3)
            assert reads == [("gemini-local", "subscription", login)]
        else:
            assert not host.quotas.sources
        with pytest.raises(OperationalHalt, match="test stopped before process launch"):
            for _ in range(8):
                host.tick()
        assert seen
        request, scoped = seen[0]
        assert request.required_model_identity == "gemini-local"
        if subscription:
            assert request.required_adapter_version == "antigravity-subscription-bwrap/1"
            assert request.budget.max_cost is None
            assert scoped == {}
        else:
            assert request.required_adapter_version == VERSIONS["antigravity"]
            assert scoped == {"GEMINI_API_KEY": "agy-fixture"}
    finally:
        host.close()


@pytest.mark.parametrize("use_exceptions", [False, True])
def test_provider_choices_survive_inspect_launch_and_host_commands(prepared, monkeypatch, use_exceptions):
    from hypoloom import agent_routing, cli

    repository, profile, args, _ = prepared
    args.quota_auto_resume = use_exceptions
    before = {path.name: path.read_bytes() for path in profile.iterdir()}
    login = repository.parent / "login"
    login.write_text("fictional-login")
    login.chmod(0o600)
    args.allow_gpu = False
    args.provider = "codex"
    args.auth_transport = args.verifier_model = None
    args.auth_mode = "subscription"
    path = repository / ".local/agent-runtimes/topic.json"
    path.parent.mkdir(parents=True)
    data = {
        "default_model": "custom",
        "default_provider": "mixed",
        "providers": {"codex": {"login_file": str(login)}},
        "stage_providers": {"inner_loop.run": "claude"},
        "models": {
            "custom": {"adapter": "claude", "executable": "/absent/claude"},
            "gpt-test": {"adapter": "codex", "executable": sys.executable},
            "gemini-test": {"adapter": "antigravity", "executable": sys.executable,
                "usd_per_million": {"input": "1", "cached_input": "1", "output": "1"}},
        },
    }
    path.write_text(json.dumps(data))
    if use_exceptions:
        args.stage_provider = ["verifier=antigravity", "inner_loop.code=antigravity",
                               "final_report=antigravity", "literature_review.main=antigravity"]
        args.provider_auth = ["antigravity=api"]
        monkeypatch.setenv("GEMINI_API_KEY", "gemini-fixture")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = bootstrap_inspect.inspect(args, repository)
    assert result["status"] == "ready_for_review", result.get("blockers")
    argv = result["launch_argv"]
    resolved = bootstrap.build_parser().parse_args(argv[argv.index("launch"):])
    assert resolved.agent_config == str(path)
    assert resolved.quota_auto_resume is use_exceptions
    assert result["effective_configuration"].get("quota_auto_resume", False) is use_exceptions
    billing = result["effective_configuration"]["models"]["subscription"]
    assert billing["api_fallback"] is False and "overages" in billing["excluded_from_usd_budget"]
    assert billing["accounting"] == "tokens_only"
    assert agent_routing.options(resolved) == agent_routing.options(args)
    report = admit_profile(profile, run_id="run", allow_gpu=False, routing=agent_routing.from_args(resolved))
    assert report.admitted, report.to_dict().get("blockers")
    review = {}
    commands = bootstrap.launch_arguments(resolved, repository, report, review=review)
    rows = review["models"]["routes"]
    overrides = {"verifier", "experiment_design_implement", "final_report", "literature_review.main"}
    assert overrides <= {row["route"] for row in rows}
    for row in rows:
        expected = ("antigravity", "api") if use_exceptions and row["route"] in overrides else ("codex", "subscription")
        assert (row["adapter"], row["auth"]) == expected
    for key, action in (("profile_check", "profile-check"), ("host_start", "serve"), ("start", "start")):
        command = commands[key]
        parsed = cli.build_parser().parse_args(command[command.index(action):])
        if action == "serve":
            assert parsed.quota_auto_resume is use_exceptions
        assert agent_routing.options(parsed) == agent_routing.options(args)
    assert before == {path.name: path.read_bytes() for path in profile.iterdir()}
    assert not (repository / "state").exists()
    assert "gemini-fixture" not in repr((commands, result))
    assert "fictional-login" not in repr((commands, result))


@pytest.fixture
def codex_topic(prepared, monkeypatch):
    repo, profile, args, _ = prepared
    args.allow_gpu = False
    args.auth_transport = args.verifier_model = None
    method = profile / "methodology.yaml"
    doc = yaml.safe_load(method.read_text())
    doc["agent_runtime"] = {
        "provider": "codex",
        "auth_mode": "subscription",
        "providers": {"codex": {"model": "gpt-topic"}},
        "stage_providers": {"verifier": "claude", "literature_review": "claude"},
    }
    method.write_text(yaml.safe_dump(doc))
    login = repo.parent / "login"
    login.write_text("fixture-login-secret")
    login.chmod(0o600)
    registry = repo / ".local/agent-runtimes/topic.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({
        "default_model": "claude-local",
        "default_provider": "claude",
        "providers": {"codex": {"login_file": str(login), "auth": "api", "api_model": "gpt-local"}},
        "models": {"claude-local": {"adapter": "claude", "executable": "/uninstalled/claude"},
                   "gpt-local": {"adapter": "codex", "executable": "/uninstalled/codex"},
                   "gpt-topic": {"adapter": "codex", "executable": sys.executable}},
    }))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return repo, profile, args, registry, login


def test_codex_tool_preflight_blocks_incomplete_cli_before_launch(codex_topic, capsys):
    repo, _, _, registry, login = codex_topic
    cli = repo.parent / "codex"
    cli.write_text('#!/bin/bash\necho "code_mode_host stable true"\n')
    cli.chmod(0o700)
    config = json.loads(registry.read_text())
    config["models"]["gpt-topic"]["executable"] = str(cli)
    registry.write_text(json.dumps(config))
    args = ["inspect", "topic", "--repository", str(repo), "--offline", "--cpu-only",
            "--institutional-browser-mode", "off"]
    bootstrap.main(args)
    result = json.loads(capsys.readouterr().out)
    assert [row["code"] for row in result["blockers"]] == ["codex_tool_runtime_unavailable"]
    assert "codex-code-mode-host" in result["blockers"][0]["message"]
    assert "launch_argv" not in result and not result["provider_probe_performed"]
    assert str(login) not in repr(result)
    helper = cli.with_name("codex-code-mode-host")
    helper.write_text('#!/bin/bash\ntest "$1" = --help\n')
    helper.chmod(0o700)
    assert bootstrap.main(args) == 0
    ready = json.loads(capsys.readouterr().out)
    assert ready["status"] == "ready_for_review"
    assert ready["effective_configuration"]["models"]["codex_tools"] == {"gpt-topic": [helper.name]}


@pytest.mark.parametrize("language,native,compute,browser", [
    ("zh-CN", True, "GPU", "关闭"),
    ("en", False, "CPU only", "Off"),
])
def test_interactive_init_round_trip(codex_topic, monkeypatch, capsys, language, native, compute, browser):
    repo, profile, _, registry, login = codex_topic
    snapshot = {p: p.read_bytes() for p in (*profile.iterdir(), registry)}
    monkeypatch.setattr(bootstrap_inspect, "inspect_settings", lambda *a, **kw: pytest.fail("unselected Claude"))
    monkeypatch.setattr(bootstrap_inspect, "inspect_environment", lambda *a, **kw: pytest.fail("unselected API"))

    def inspect(argv):
        assert "--start" not in argv
        assert bootstrap.main(argv) == 0
        result = json.loads(capsys.readouterr().out)
        assert str(login) not in repr(result) and "fixture-login-secret" not in repr(result)
        return result

    def reply(result, *answers):
        page = result["interaction"]
        assert "launch_confirmation" not in page and "launch_argv" not in result
        questions = page["request_user_input"]["questions"]
        assert [q["title"] for q in questions] == [q["question"] for q in page["questions"]]
        assert all(a in q["options"] for q, a in zip(questions, answers, strict=True))
        pairs = {q["title"]: a for q, a in zip(questions, answers)}
        payload = ([{"question": q, "answer": a, "questionItemId": str(i)}
                    for i, (q, a) in enumerate(reversed(pairs.items()))]
                   if native else {"answers": pairs})
        path = repo / ".local" / "answers.json"
        path.write_text(json.dumps(payload))
        argv = page["answer_argv"]
        assert argv[4] == "inspect" and argv[-2:] == ["--answers-file", "<answers.json>"]
        return inspect([*argv[4:-1], str(path)])

    first = inspect(["inspect", "--repository", str(repo), "--ui-language", language, "--offline"])
    assert first["missing"] == ["profile"] and "identity" not in first
    assert [q["header"] for q in first["interaction"]["questions"]] == ["Profile"]
    second = reply(first, "topic")
    assert second["missing"] == ["execution_mode", "institutional_browser_mode"]
    assert second["checks"]["auth"]["selection"]["auth"] == {"codex": "subscription"}
    recheck = second["interaction"]["inspect_argv"]
    runtime = recheck[recheck.index("--reviewed-agent-runtime") + 1]
    assert json.loads(runtime) == yaml.safe_load(snapshot[profile / "methodology.yaml"])["agent_runtime"]
    assert inspect(recheck[4:])["interaction"] == second["interaction"]
    ready = reply(second, compute, browser)
    assert ready["status"] == "ready_for_review", ready["blockers"]
    assert ready["identity"] == second["identity"]
    assert ready["effective_configuration"]["models"]["selection"] == second["checks"]["auth"]["selection"]
    review = ready["interaction"]
    assert review["answer_argv"] is None and not review["questions"] and "request_user_input" not in review
    decision, = review["launch_confirmation"]["questions"]
    assert ready["identity"]["run_id"] in decision["title"]
    assert "Prepare only" in decision["options"][0] and "Start now" in decision["options"][1]
    argv = ready["launch_argv"]
    assert ("--allow-gpu" if compute == "GPU" else "--cpu-only") in argv
    assert "--start" not in argv and "--quota-auto-resume" not in argv
    assert argv[argv.index("--reviewed-agent-runtime") + 1] == runtime
    assert bootstrap.main(argv[4:]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert "launch" not in preview and preview["run_id"] == ready["identity"]["run_id"]
    assert not (repo / "state").exists() and snapshot == {p: p.read_bytes() for p in snapshot}


def test_interactive_init_pins_runtime_and_explicit_choices(codex_topic, capsys):
    repo, profile, _, _, _ = codex_topic
    args = ["inspect", "--repository", str(repo), "--offline", "--provider", "codex",
            "--cpu-only", "--stage-provider", "verifier=codex", "--stage-provider", "grounding=codex",
            "--quota-auto-resume"]
    assert bootstrap.main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["missing"] == ["profile"]
    page = first["interaction"]
    answers = repo / ".local" / "reply.json"
    answers.write_text(json.dumps({page["questions"][0]["question"]: "topic"}))
    assert bootstrap.main([*page["answer_argv"][4:-1], str(answers)]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["missing"] == ["institutional_browser_mode"]
    page = second["interaction"]
    resolved = bootstrap.build_parser().parse_args(page["inspect_argv"][4:])
    assert resolved.stage_provider == ["verifier=codex", "grounding=codex"]
    assert resolved.allow_gpu is False and resolved.quota_auto_resume and resolved.provider == "codex"
    method = profile / "methodology.yaml"
    data = yaml.safe_load(method.read_text())
    data["agent_runtime"]["auth_mode"] = "api"
    method.write_text(yaml.safe_dump(data))
    answers.write_text(json.dumps({page["questions"][0]["question"]: "Off"}))
    for argv in (page["inspect_argv"], [*page["answer_argv"][:-1], str(answers)]):
        assert bootstrap.main(argv[4:]) == 2
        assert "agent_runtime changed since review" in capsys.readouterr().err
    assert not (repo / "state").exists()


def test_interactive_init_rejects_incomplete_cancelled_and_unrelated_replies(codex_topic):
    repo, _, _, _, _ = codex_topic
    args = bootstrap.build_parser().parse_args(["inspect", "--repository", str(repo), "--offline"])
    result = bootstrap_inspect.inspect(args, repo)
    profile, = bootstrap_questions.interaction(args, result, repo)["questions"]
    with pytest.raises(ValueError, match="cancelled"):
        bootstrap_questions.apply_answers(args, result, [{"question": profile["question"], "answer": "Cancel"}])
    duplicate = repo / ".local" / "duplicate.json"
    key = json.dumps(profile["question"])
    duplicate.write_text(f'{{{key}: "Cancel", {key}: "topic"}}')
    with pytest.raises(ValueError, match="duplicate"):
        bootstrap_questions.read_answers(duplicate)
    assert args.profile is None
    args.profile = "topic"
    result = bootstrap_inspect.inspect(args, repo)
    page = bootstrap_questions.interaction(args, result, repo)
    compute, browser = page["questions"]
    cpu = {"question": compute["question"], "answer": "CPU only"}
    off = {"question": browser["question"], "answer": "Off"}
    for response in ([], [cpu], [cpu, cpu, off], [cpu, {"question": "stale", "answer": "Off"}],
                     [cpu, {"question": browser["question"], "answer": "Start now"}],
                     {"answers": {compute["question"]: "CPU only", browser["question"]: ""}}):
        with pytest.raises(ValueError):
            bootstrap_questions.apply_answers(args, result, response)
        assert args.allow_gpu is None and args.institutional_browser_mode is None
    bootstrap_questions.apply_answers(args, result, [cpu, off])
    ready = bootstrap_inspect.inspect(args, repo)
    decision, = bootstrap_questions.interaction(args, ready, repo)["launch_confirmation"]["questions"]
    with pytest.raises(ValueError):
        bootstrap_questions.apply_answers(args, ready, [{"question": decision["title"], "answer": "Start now"}])
    assert not args.start and not (repo / "state").exists()


def test_interactive_init_publisher_combinations_use_live_review(codex_topic, capsys):
    repo, _, _, _, _ = codex_topic
    args = ["inspect", "topic", "--repository", str(repo), "--offline",
            "--institutional-browser-mode", "client", "--ui-language", "zh-CN"]
    assert bootstrap.main(args) == 0
    result = json.loads(capsys.readouterr().out)
    page = result["interaction"]
    assert result["missing"] == ["execution_mode", "institutional_prepare_provider"]
    assert not page["configuration_required"]
    assert "launch_confirmation" not in page
    replies = []
    for original, projected in zip(page["questions"], page["request_user_input"]["questions"], strict=True):
        labels = [option["label"] for option in original["options"]]
        assert original["multiSelect"] and projected["title"] == original["question"]
        assert len(projected["options"]) == 2 ** (len(labels) - 1)
        assert projected["options"][0] == "本组不选"
        assert all("本组不选" not in combo for combo in projected["options"][1:])
        assert projected["options"][-1] == ", ".join(labels[:-1])
        replies.append({"question": projected["title"], "answer": projected["options"][-1]})
    answers = repo / ".local" / "reply.json"
    answers.write_text(json.dumps(replies))
    assert bootstrap.main([*page["answer_argv"][4:-1], str(answers)]) == 0
    compute = json.loads(capsys.readouterr().out)
    assert compute["missing"] == ["execution_mode"] and compute["identity"] == result["identity"]
    page = compute["interaction"]
    question, = page["questions"]
    answers.write_text(json.dumps({question["question"]: "仅 CPU"}))
    assert bootstrap.main([*page["answer_argv"][4:-1], str(answers)]) == 0
    ready = json.loads(capsys.readouterr().out)
    assert ready["status"] == "ready_for_review", ready["blockers"]
    assert len(ready["effective_configuration"]["institutional_preparation"]["selected"]) == 8
    assert ready["init_session_argv"][4] == "session" and "--start" not in ready["init_session_argv"]
    assert "launch_confirmation" not in ready["interaction"] and not (repo / "state").exists()


def test_profile_alone_routes_inspect_and_detached_host_and_rechecks_on_start(codex_topic, monkeypatch, capsys):
    from hypoloom import agent_routing, cli
    from hypoloom.agent_runtime import RoutedRuntime

    repo, profile, args, registry, login = codex_topic
    method = profile / "methodology.yaml"
    before = method.read_bytes()
    doc = yaml.safe_load(before)
    report = admit_profile(profile, run_id="run", allow_gpu=False)
    assert report.admitted, report.blockers
    product = report.create_run_payload["research_contract"]["methodology"]["controls"]["product"]
    assert product["experts"]["verifier"]["model"] == "gpt-topic"
    assert "agent_runtime" not in product["methodology"]
    result = bootstrap_inspect.inspect(args, repo)
    assert result["status"] == "ready_for_review", result["blockers"]
    selection = result["effective_configuration"]["models"]["selection"]
    assert selection == {"provider":"codex","auth":{"codex":"subscription"},
                         "stage_providers":{}, "provider_models":{"codex":"gpt-topic"}}
    argv = result["launch_argv"]
    resolved = bootstrap.build_parser().parse_args(argv[argv.index("launch"):])
    agent_routing.prepare(resolved,repo,profile)
    assert resolved.agent_config == str(registry)
    commands = bootstrap.launch_arguments(resolved, repo, report, review={})
    cmd = commands["host_start"]
    parsed = cli.build_parser().parse_args(cmd[cmd.index("serve"):])
    host = RoutedRuntime(parsed.agent_config,adapter=parsed.agent_adapter,**agent_routing.options(parsed))
    try:
        assert host.selection == selection
        assert host.environment({"OPENAI_API_KEY":"fictional-api-key"}) == {}
        host.plan.validate_projected(product["experts"])
    finally:
        host.close_diagnostics()
    assert "fixture-login-secret" not in repr((result,commands))
    assert str(login) not in repr((result,commands))
    monkeypatch.setattr(cli, "_literature_preflight", lambda args: {"qualified": True})
    check = commands["profile_check"]
    assert cli.main(check[check.index("profile-check"):]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["create_run_payload"] == report.to_dict()["create_run_payload"]
    assert method.read_bytes() == before
    doc["agent_runtime"]["auth_mode"] = "api"
    method.write_text(yaml.safe_dump(doc))
    with pytest.raises(ValueError, match="changed since review"):
        agent_routing.prepare(resolved, repo, profile)
    # Even an auth-only edit, which leaves the role models unchanged, must stop creation.
    start = commands["start"]
    monkeypatch.setattr(cli, "_submit", lambda *a, **kw: pytest.fail("unexpected CREATE_RUN"))
    with pytest.raises(SystemExit) as rejected:
        cli.main(start[start.index("start"):])
    assert rejected.value.code == 2 and "changed since review" in capsys.readouterr().err
    assert not (repo / "state").exists()


def test_bad_profile_runtime_is_a_redacted_admission_error(prepared):
    _, profile, _, _ = prepared
    texts = {p.name:p.read_text() for p in profile.iterdir()}
    texts["methodology.yaml"] += "\nagent_runtime:\n  providers:\n    codex:\n      api_key: fictional-private-value\n"
    report = admit_profile(profile,run_id="invalid",source_texts=texts)
    assert not report.admitted
    assert any(b.location == "methodology.yaml.agent_runtime" for b in report.blockers)
    assert "fictional-private-value" not in repr(report.to_dict())


def test_verifier_model_lives_in_methodology_from_inspection_to_host(prepared, monkeypatch):
    from hypoloom import agent_routing, cli

    repo, profile, args, _ = prepared
    args.allow_gpu = False
    args.auth_transport = args.verifier_model = None
    method = profile / "methodology.yaml"
    source = yaml.safe_load(method.read_text())
    source["agent_runtime"] = {"provider": "mixed", "providers": {"codex": {"model": "gpt-main"}},
        "stage_providers": {"verifier": {"provider": "codex", "api_model": "gpt-review"}}}
    method.write_text(yaml.safe_dump(source))
    assert "verifier" not in yaml.safe_load((profile / "experts.yaml").read_text())
    config = repo / ".local/agent-runtimes.json"
    config.parent.mkdir(exist_ok=True)
    config.write_text(json.dumps({"default_model": "gpt-main", "models": {
        name: {"adapter": "codex", "executable": sys.executable,
               "usd_per_million": {"input": "1", "cached_input": "1", "output": "1"}}
        for name in ("gpt-main", "gpt-review")}}))
    monkeypatch.setenv("OPENAI_API_KEY", "offline-fixture")
    result = bootstrap_inspect.inspect(args, repo)
    assert result["status"] == "ready_for_review", result.get("blockers")
    models = result["effective_configuration"]["models"]
    assert models["selection"]["stage_models"] == {"verifier":"gpt-review"}
    assert next(r for r in models["overrides"] if r["route"]=="verifier")["model"] == "gpt-review"
    argv = result["launch_argv"]
    resolved = bootstrap.build_parser().parse_args(argv[argv.index("launch"):])
    report = admit_profile(profile, run_id="run")
    assert report.admitted, report.blockers
    commands = bootstrap.launch_arguments(resolved,repo,report,review={})
    command = commands["host_start"]
    host = cli.build_parser().parse_args(command[command.index("serve"):])
    assert agent_routing.from_args(host).stage_models == {"verifier":"gpt-review"}
    direct = admit_profile(profile,run_id="run",verifier_model="gpt-main")
    roster = direct.create_run_payload["research_contract"]["methodology"]["controls"]["product"]["experts"]
    assert roster["verifier"]["model"] == "gpt-main"
    assert not (repo / "state").exists()
