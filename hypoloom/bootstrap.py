"""Deterministic preparation and explicit managed launch for /autoresearch init.

The six Profile files and ordinary CLI arguments remain the only inputs.
Preview data is not a saved launch manifest or authority to start a run.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time

import yaml

from . import agent_routing
from .cli import _SAFE_PROFILE_NAME, _add_profile_arguments, _literature_preflight
from .profile_admission import ProfileBlocker, _UniqueKeyLoader, admit_profile
from .profile_v3 import PROFILE_V3_FILES


def _git(repository: Path, *arguments: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repository), *arguments],
                          capture_output=True, text=True, check=False)


def _repository(value: str) -> Path:
    root = Path(value).expanduser().resolve(strict=True)
    found = _git(root, "rev-parse", "--show-toplevel")
    if found.returncode or Path(found.stdout.strip()) != root:
        raise ValueError("repository must be the root of the selected Git checkout")
    return root


def _child(root: Path, name: str) -> Path:
    if _SAFE_PROFILE_NAME.fullmatch(name) is None:
        raise ValueError("profile/template name must be one safe path component")
    path = root / name
    if path.is_symlink() or path.resolve().parent != root:
        raise ValueError("profile/template must be an immediate real child")
    return path


def _ignored(repository: Path, path: Path) -> None:
    if _git(repository, "check-ignore", "--no-index", "-q", "--", str(path)).returncode:
        raise ValueError("private Profile/state path must be Git-ignored")


def _path_info(path: Path) -> dict:
    result = {"path": str(path), "exists": path.exists()}
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return result
    return {**result, "mode": format(stat.S_IMODE(mode), "04o"),
            "regular_file": stat.S_ISREG(mode), "symlink": stat.S_ISLNK(mode)}


def _credentials_reference(document: object, *parents: str) -> str | None:
    for key in (*parents, "credentials_file"):
        if not isinstance(document, dict):
            raise ValueError("Profile credential reference parent must be a YAML object")
        if key not in document:
            return None
        document = document[key]
    if document is not None and (not isinstance(document, str) or not Path(document).is_absolute()):
        raise ValueError("Profile credentials reference must be an absolute path")
    return document


def locations(repository: Path, profile: str | None = None) -> dict:
    """Show locations and metadata, never credentials or research contents."""
    local = repository / "profiles/local"
    templates = repository / "profiles/templates"
    result = {
        "credential_storage": "Private Profile methodology.yaml and notify.yaml; no separate env required.",
        "credentials": _path_info(repository / ".local/credentials/hypoloom.env"),
        "credentials_template": _path_info(repository / "config/hypoloom.env.example"),
        "profiles_root": str(local), "templates_root": str(templates),
        "state_root": str(repository / "state"),
        "model_auth": "Separate: selected environment or existing Claude settings; not this dotenv file.",
        "legacy_credentials_note": "credentials and credentials_template describe optional legacy dotenv compatibility only.",
    }
    for key, root in (("local_profiles", local), ("profile_templates", templates)):
        result[key] = sorted(p.name for p in root.iterdir()
            if p.is_dir() and not p.is_symlink() and _SAFE_PROFILE_NAME.fullmatch(p.name)) if root.is_dir() else []
    if profile:
        selected = _child(local, profile)
        result["profile"] = _path_info(selected)
        result["profile_credentials"] = {name: _path_info(selected / name)
            for name in ("methodology.yaml", "notify.yaml")}
        declared = {}
        for name in ("methodology.yaml", "notify.yaml"):
            path = selected / name
            if not path.is_file() or path.is_symlink():
                continue
            document = yaml.load(path.read_text(), Loader=_UniqueKeyLoader)
            parents = ("literature",) if name == "methodology.yaml" else ("sinks", "telegram")
            value = _credentials_reference(document, *parents)
            if value is not None:
                declared[name] = _path_info(Path(value))
        result["declared_credentials"] = declared
    return result


def candidate(repository: Path, profile: str, template: str | None, overrides: list[str]) -> tuple[Path, dict[str, str] | None]:
    destination = _child(repository / "profiles/local", profile)
    _ignored(repository, destination)
    if template is None:
        if overrides:
            raise ValueError("existing Profiles are read-only; --set requires a new template destination")
        return destination, None
    if os.path.lexists(destination):
        raise ValueError("Profile destination already exists; never overwrite or merge it")
    source = _child(repository / "profiles/templates", template)
    if {p.name for p in source.iterdir()} != set(PROFILE_V3_FILES):
        raise ValueError("template must contain exactly the six YAML files")
    texts = {}
    for name in PROFILE_V3_FILES:
        path = source / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("template files must be regular and not symlinks")
        if _git(repository, "ls-files", "--error-unmatch", "--", str(path)).returncode:
            raise ValueError("template files must be tracked by Git")
        texts[name] = path.read_text(encoding="utf-8")
    seen = set()
    for override in overrides:
        field, separator, raw = override.partition("=")
        parts = field.split(".")
        name = parts.pop(0) + ".yaml"
        if name == "methodology.yaml" and parts[:2] == ["agent_runtime", "stage_providers"] and len(parts) > 3:
            # A dotted stage name is one YAML key, optionally followed by a model field.
            if ".".join(parts[2:]) in agent_routing.STAGES:
                parts = [*parts[:2], ".".join(parts[2:])]
            elif ".".join(parts[2:-1]) in agent_routing.STAGES:
                parts = [*parts[:2], ".".join(parts[2:-1]), parts[-1]]
        if not separator or not parts or any(not part for part in parts) or name not in texts or field in seen:
            raise ValueError("--set requires a unique section.field=YAML-value")
        seen.add(field)
        document = yaml.load(texts[name], Loader=_UniqueKeyLoader)
        node = document
        for part in parts[:-1]:
            if not isinstance(node, dict):
                raise ValueError("--set parent must be a YAML object")
            node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise ValueError("--set parent must be a YAML object")
        node[parts[-1]] = yaml.load(raw, Loader=_UniqueKeyLoader)
        texts[name] = yaml.safe_dump(document, allow_unicode=True, sort_keys=False)
    methodology = yaml.load(texts["methodology.yaml"], Loader=_UniqueKeyLoader)
    if not isinstance(methodology, dict) or methodology.get("schema_version") != 4:
        raise ValueError("new Profiles must use a v4 template; no format migration")
    from .credentials import profile_has_credentials
    for name in ("methodology.yaml", "notify.yaml"):
        if profile_has_credentials(yaml.load(texts[name], Loader=_UniqueKeyLoader), name):
            raise ValueError("fill credentials directly in the private Profile after prepare; never put values in --set or public templates")
    return destination, texts


def write_profile(destination: Path, texts: dict[str, str]) -> None:
    """Exclusive creation only; leave any partial result for explicit review."""
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.mkdir(mode=0o700)
    for name in PROFILE_V3_FILES:
        descriptor = os.open(destination / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(texts[name])


def _literature_arguments(args) -> list[str]:
    names = ("literature_adapter", "credentials_file", "openalex_api_key_file", "unpaywall_email_file",
             "literature_pdf_fallback", "literature_pdfinfo", "literature_pdftotext", "literature_timeout",
             "literature_max_response_bytes", "literature_max_pdf_bytes", "literature_max_pdf_pages", "literature_search_fallback", "literature_default_route")
    return [value for name in names if getattr(args, name, None) is not None
            for value in ("--" + name.replace("_", "-"), str(getattr(args, name)))] + [
                value for name in ("literature_proxy_domain", "literature_direct_domain")
                for domain in getattr(args, name, ()) for value in ("--" + name.replace("_", "-"), domain)]


def model_review(contract: dict, host_model: str) -> dict:
    """An ephemeral explanation using the same resolver as actual Agent requests."""
    from .profile_language import PROFILE_LANGUAGE_ROUTES
    from .profile_v4 import resolve_node_runtime
    roster = contract.get("methodology", {}).get("controls", {}).get("product", {}).get("experts", {})
    if not roster:
        return {"host_default_model": host_model, "routes": [], "profile_models_overriding_host_default": [],
                "note": "Legacy Profile: all Agent routes use the Host model; interactive session model is not inherited."}
    rows = []
    def add(role, route, **options):
        sources = {}
        runtime = resolve_node_runtime(contract, role, route, sources=sources, **options)
        rows.append({"role": role, "route": route, **options,
            "model": runtime.get("model", None if route == "verifier" else host_model), "effort": runtime.get("effort"),
            "sources": {"model": sources.get("model", "requires explicit init selection" if route == "verifier" else "Host --claude-model"),
                        "effort": sources.get("effort", "native CLI default (not inherited from interactive session)")}})
    for route in ("grounding", "verifier", "graph_evolve", "observer", "debate_judge", "final_report"):
        add(None, route)
    for expert in roster.get("experts", ()):
        role = expert["name"]
        for route in (*PROFILE_LANGUAGE_ROUTES[1:], "self_evolve", "adjudicate", "debate", "leader"):
            add(role, route)
        add(None, "observer", observer_source_role=role)
        add(role, "hypothesis_proposal.synthesis", designated_leader=True)
    different = sorted({row["model"] for row in rows if row["model"] is not None and row["model"] != host_model})
    return {"host_default_model": host_model, "routes": rows,
        "profile_models_overriding_host_default": different,
        "note": "All possible routes, including conditional roles. Profile overrides take precedence; interactive session model is not inherited."}


def launch_arguments(args, repository: Path, report, *, review: dict | None = None) -> dict:
    """Project admitted budgets and one literature vector into existing commands."""
    if not report.admitted:
        raise ValueError("launch arguments require an admitted Profile")
    review = {} if review is None else review
    payload = report.create_run_payload
    contract = payload["research_contract"]
    roster = contract.get("methodology", {}).get("controls", {}).get("product", {}).get("experts", {})
    if roster and not roster.get("verifier", {}).get("model"):
        raise ValueError("Choose --verifier-model or experts.yaml.verifier.model explicitly before launch")
    review["budget"] = contract["budget"]
    from .dynamic_workflow import settings as workflow_settings
    if workflow := workflow_settings(contract):
        review["max_submissions"] = workflow["max_submissions"]
    from .bootstrap_gpu import default_scheduling
    default_scheduling(args)
    if getattr(args, "nonpooled", False) and (not args.allow_gpu or args.gpu_pool_socket):
        raise ValueError("--nonpooled requires GPU authorization and cannot include a pool endpoint")
    if not getattr(args, "managed_pool", False) and any(getattr(args, name, None) is not None
        for name in ("pool_action", "pool_device_uuid", "pool_reserve_mib", "pool_retired_owner", "pool_cancel_run", "pool_retire_run")):
        raise ValueError("pool maintenance arguments require --managed-pool")
    if args.state_root is None:
        args.state_root = str(repository / "state" / args.run_id)
    if getattr(args, "managed_pool", False):
        if not args.allow_gpu:
            raise ValueError("managed pool requires explicit GPU authorization")
        socket_path = str(repository / ".local/gpu-pools/shared/control.sock")
        if args.gpu_pool_socket not in (None, socket_path):
            raise ValueError("managed pool cannot replace an external pool selection")
        args.gpu_pool_socket = socket_path
        args.gpu_pool_namespace = args.gpu_pool_namespace or args.run_id
        args.gpu_pool_server_uid = os.geteuid() if args.gpu_pool_server_uid is None else args.gpu_pool_server_uid
        if args.gpu_pool_server_uid != os.geteuid():
            raise ValueError("managed pool must belong to the invoking UID")
        if Path(args.state_root).resolve().parent != repository / "state":
            raise ValueError("managed pool requires repository-local state roots")
    if args.allow_gpu and not args.gpu_runtime_prefix:
        args.gpu_runtime_prefix = payload["execution"]["runtime_prefix"]
    python = Path(args.control_python)
    if not python.is_absolute() or not python.is_file() or not os.access(python, os.X_OK):
        raise ValueError("control Python must be an absolute executable file")
    state = Path(args.state_root)
    if not state.is_absolute() or os.path.lexists(state):
        raise ValueError("state root must be an absent absolute path")
    state = state.resolve()
    if state.is_relative_to(repository):
        if state.parent != repository / "state" or _SAFE_PROFILE_NAME.fullmatch(state.name) is None:
            raise ValueError("repository-local state root must be an immediate safe child of state/")
        _ignored(repository, state)
    request_id = args.request_id or args.run_id + "-create-1"
    if _SAFE_PROFILE_NAME.fullmatch(request_id) is None:
        raise ValueError("request ID must be one safe path component")
    if not 0 < args.ready_timeout <= 300:
        raise ValueError("ready timeout must be greater than zero and at most 300 seconds")
    if (args.gpu_pool_socket is None) != (args.gpu_pool_namespace is None):
        raise ValueError("pool socket and namespace must be selected together")
    if args.gpu_pool_server_uid is not None and (args.gpu_pool_socket is None or args.gpu_pool_server_uid < 0):
        raise ValueError("pool server UID requires a pool socket and nonnegative UID")
    if args.gpu_pool_socket is not None:
        from .gpu_pool import RequestKey
        from .gpu_pool_lifecycle import managed_repository
        if not Path(args.gpu_pool_socket).is_absolute():
            raise ValueError("pool socket must be an absolute path")
        RequestKey(os.getuid(), args.gpu_pool_namespace, "run", "execution", "attempt")
        owner = managed_repository(Path(args.gpu_pool_socket))
        if owner is not None and state.parent != owner.resolve() / "state":
            raise ValueError("canonical managed pool requires state roots under its repository/state; select an external service for external roots")
    if args.allow_gpu:
        if not args.gpu_runtime_prefix:
            raise ValueError("GPU launch needs the admitted runtime prefix")
        from .bootstrap_gpu import resolve
        discovery = resolve(args, contract)
        from .compute_resources import LocalComputeResources, ComputeResourceError, gpu_memory_reserve_mib
        from .profile_v4 import restrict_profile_capabilities, validate_gpu_pool_budget
        prefix = Path(args.gpu_runtime_prefix)
        if not prefix.is_absolute() or str(prefix.resolve()) != payload["execution"]["runtime_prefix"]:
            raise ValueError("Host GPU runtime must match the admitted Profile runtime.conda_env")
        validate_gpu_pool_budget(contract, pooled=args.gpu_pool_socket is not None)
        resources = LocalComputeResources(allowed_gpu_uuids=tuple(args.gpu_device_uuid), gpu_runtime_prefix=prefix)
        try:
            inventory = resources.snapshot()
        except ComputeResourceError as exc:
            raise ValueError(str(exc)) from exc
        if {gpu.uuid for gpu in inventory.gpus} != set(args.gpu_device_uuid):
            raise ValueError("Host-authorized GPU UUIDs must all be present in the observed inventory")
        selected = restrict_profile_capabilities(contract, inventory)
        if not selected.gpus:
            raise ValueError("GPU launch conflicts with Profile safety.gpus=[]; select CPU-only or review the prospective Profile")
        review["gpu"] = {"host_authorized_uuids": list(resources.allowed_gpu_uuids),
                         "profile_effective_uuids": [gpu.uuid for gpu in selected.gpus],
                         "runtime_prefix": str(prefix.resolve()), "pooled": args.gpu_pool_socket is not None,
                         "discovery": discovery}
        budget = contract["budget"]
        review["gpu"]["concurrency"] = {"max_active_processes": budget["max_active_processes"],
            "authorized_device_count": len(selected.gpus), "scope": "whole_run",
            "below_device_count": budget["max_active_processes"] is not None and budget["max_active_processes"] < len(selected.gpus)}
        workload = max(budget.get("min_vram_per_experiment", 0), budget.get("initial_vram_per_experiment", 0))
        reserve = gpu_memory_reserve_mib(budget, workload)
        review["gpu"]["memory_budget"] = {
            "workload_floor_mib": budget.get("min_vram_per_experiment", 0),
            "initial_workload_mib": workload,
            "reserve_floor_mib": gpu_memory_reserve_mib(budget, 0),
            "reserve_percent": budget.get("gpu_vram_reserve_percent", 0),
            "initial_reserve_mib": reserve,
            "initial_request_required_free_mib": workload + reserve,
        }
        if args.gpu_pool_socket is not None:
            if getattr(args, "managed_pool", False):
                from . import managed_gpu_pool
                pool_args = _pool_arguments(args, repository, contract)
                proposal = managed_gpu_pool.review(pool_args)
                review["gpu"]["pool"] = {**proposal, "namespace": args.gpu_pool_namespace,
                    "start_available": proposal["prepare_available"] or proposal.get("cancellation", {}).get("prepare_after_cleanup", False)}
                previous = proposal.get("previous_configuration")
                before = set((previous or {}).get("members", {}).get(str(os.geteuid()), ()))
                after = set(proposal.get("members", {}).get(str(os.geteuid()), ()))
                if previous is not None and before != after:
                    review["gpu"]["pool"]["membership_change"] = {"added": sorted(after - before),
                        "removed": sorted(before - after), "requires_maintenance": True}
            else:
                _external_pool_review(args, selected, review)
        from .bootstrap_review import gpu_reserve_summary, gpu_selection_summary
        review["gpu"]["selection_explanation"] = gpu_selection_summary(
            review["gpu"], getattr(args, "ui_language", "en"))
        review["gpu"]["reserve_explanation"] = gpu_reserve_summary(
            review["gpu"], getattr(args, "ui_language", "en"))
    elif args.gpu_device_uuid or args.gpu_runtime_prefix or args.gpu_pool_socket:
        raise ValueError("CPU-only launch cannot contain GPU or pool options")
    if args.web_search_fallback is not None and args.literature_adapter != "openalex":
        raise ValueError("web fallback requires the reviewed OpenAlex adapter")
    from .institutional_options import preview as institutional_preview
    review.update(institutional_preview(args, repository))
    if "institutional_access" in review:
        from .institutional_options import launch_arguments as institutional_arguments, preparation_literature_arguments
        selected = review["institutional_preparation"]["selected"]
        if selected:
            review["institutional_preparation_argv"] = [str(python), "-m", "hypoloom", "institutional", "prepare",
                "--agent-session", "--repository", str(repository),
                *(["--state-root", str(state), "--run-id", args.run_id, "--request-id", request_id]
                  if args.institutional_browser_mode == "client" else []),
                *institutional_arguments(args, include_connection=True, include_preparation=True),
                *preparation_literature_arguments(args),
                *[part for provider in selected for part in ("--provider", provider)]]
        if args.institutional_browser_mode:
            review["institutional_connection_argv"] = [str(python), "-B", "-m", "hypoloom", "institutional", "connections",
                "--state-root", str(state), "--run-id", args.run_id, "--request-id", request_id]
        if args.institutional_browser_mode == "client":
            from .institutional_instructions import client_entry
            review["institutional_client_entry"] = client_entry(repository, python,
                target={"state_root": str(state), "run_id": args.run_id, "request_id": request_id})
    real = args.auth_transport != "none"
    if getattr(args, "agent_config", None):
        from .agent_runtime import RoutedRuntime, AgentHostError
        from .context_window import window_policy
        if args.auth_transport != "environment" or args.literature_adapter != "openalex":
            raise ValueError("agent-config requires environment authentication and OpenAlex")
        if args.claude_model or args.claude_executable or args.claude_settings:
            raise ValueError("agent-config replaces Claude-specific model, executable and settings")
        adapter = RoutedRuntime(args.agent_config, bwrap=args.claude_bwrap, **agent_routing.options(args))
        try:
            args.agent_config = str(adapter.path)
            args.agent_adapter = adapter.adapter
            environment = adapter.environment(os.environ)
            adapter.preflight(model=adapter.default_model, provider_environment=environment)
            checked = adapter.plan.check_agent_proxies()
            proxy_checks = [key for key in checked if key in adapter.plan.subscription_proxies]
            review["models"] = model_review(contract, adapter.default_model)
            review["models"]["network"] = adapter.plan.network_review()
            if not review["models"]["routes"]:
                raise ValueError("routed agents require a v4 expert-loop Profile")
            for row in review["models"]["routes"]:
                route = adapter.route(row["model"])
                row["adapter"] = route.adapter
                row["auth"] = route.auth
                row["selector"] = route.selector(row.get("effort"))
                if row["sources"]["model"] == "Host --claude-model":
                    row["sources"]["model"] = "agent-config default_model"
            review["models"]["selection"] = adapter.selection
            if adapter.codex_tools:
                review["models"]["codex_tools"] = adapter.codex_tools
            if "subscription" in adapter.selection["auth"].values():
                review["models"]["subscription"] = {
                    "preflight": "login_file_and_loopback_tcp" if proxy_checks else "login_file_only",
                    "proxy_tcp_checked": proxy_checks,
                    "proxy_modes": {key: adapter.plan.subscription_proxy_modes[key] for key in proxy_checks},
                    "access_check": "official_cli_at_invocation",
                    "usage_source": "native_cli",
                    "accounting": "tokens_only",
                    "excluded_from_usd_budget": ["plan_fees", "overages", "automatic_purchases"],
                    "api_fallback": False,
                }
                if codex := adapter.codex_review():
                    review["models"]["subscription"]["codex"] = codex
            review["models"]["runtimes"] = {name: route.adapter for name, route in adapter.routes.items()}
            memory = contract.get("methodology", {}).get("controls", {}).get("product", {}).get("methodology", {}).get("memory", {})
            review["context_windows"] = {name: window_policy(memory,
                adapter.resolve_context_window(name, memory, environment)) for name in adapter.routes}
        except AgentHostError as exc:
            raise ValueError(str(exc)) from exc
        finally:
            adapter.close_diagnostics()
    elif real:
        if not args.claude_model or not args.claude_executable or args.literature_adapter != "openalex":
            raise ValueError("real launch requires an exact model, Claude executable and OpenAlex")
        if (args.auth_transport == "settings") != (args.claude_settings is not None):
            raise ValueError("settings and environment authentication cannot be mixed")
        from .model_options import inspect_environment, inspect_settings, ResolverError
        try:
            auth = inspect_settings(Path(args.claude_settings), repository=repository) if args.claude_settings else inspect_environment()
        except ResolverError as exc:
            raise ValueError("selected model authentication source is not qualified: " + exc.code) from None
        review["models"] = model_review(contract, args.claude_model)
        for row in review["models"]["routes"]:
            if row["route"] == "verifier":
                for key in ("model", "effort"):
                    if getattr(args, "verifier_" + key, None) is not None: row["sources"][key] = "launch --verifier-" + key
        review["models"]["selected_auth_source_default"] = auth.get("configured_default")
        from .claude_agent_host import ClaudeAgentHost, AgentHostError
        from .context_window import context_environment, window_policy
        try:
            adapter = ClaudeAgentHost(claude_executable=args.claude_executable, settings_path=args.claude_settings,
                context_environment=context_environment(os.environ) if args.claude_settings is None else {},
                bwrap_path=args.claude_bwrap)
            adapter.preflight(model=args.claude_model)
            memory = contract.get("methodology", {}).get("controls", {}).get("product", {}).get("methodology", {}).get("memory", {})
            environment = {key: os.environ[key] for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL") if key in os.environ} if args.claude_settings is None else {}
            models = {args.claude_model, *(row["model"] for row in review["models"]["routes"])}
            review["context_windows"] = {model: window_policy(memory, adapter.resolve_context_window(model, memory, environment)) for model in sorted(models)}
            review["provider_metadata_queries"] = 3 - adapter._context_resolver.queries_remaining
        except AgentHostError as exc:
            raise ValueError(str(exc)) from exc
    elif args.claude_model or args.claude_executable or args.claude_settings:
        raise ValueError("fake launch cannot contain Claude authentication or model options")
    return _launch_commands(args, repository, report, review, python, state, request_id, real)


def _pool_arguments(args, repository: Path, contract: dict):
    from .compute_resources import gpu_memory_reserve_mib
    return argparse.Namespace(repository=str(repository),
        pool_root=str(repository / ".local/gpu-pools/shared"), socket_path=args.gpu_pool_socket,
        member=[f"{os.geteuid()}=" + ",".join(sorted(args.pool_device_uuid or args.gpu_device_uuid or ()))],
        reserve_mib=args.pool_reserve_mib if args.pool_reserve_mib is not None else gpu_memory_reserve_mib(contract["budget"], 0),
        pool_retired_owner=getattr(args, "pool_retired_owner", None),
        pool_cancel_run=getattr(args, "pool_cancel_run", None),
        pool_retire_run=getattr(args, "pool_retire_run", None),
        ready_timeout=min(args.ready_timeout, 60), reviewed_action=args.pool_action)


def _external_pool_review(args, selected, review):
    from .agent_aci import CURRENT_EXPERT_LOOP_ACI_SCHEMA_VERSION
    from .gpu_pool_client import PoolClient, validate_pool_snapshot
    from .gpu_pool import PoolError
    try:
        snapshot = PoolClient(args.gpu_pool_socket, expected_server_uid=args.gpu_pool_server_uid).request("snapshot", {})
        validate_pool_snapshot(snapshot, aci_version=CURRENT_EXPERT_LOOP_ACI_SCHEMA_VERSION,
                               allowed_gpu_uuids=[gpu.uuid for gpu in selected.gpus], require_resource_selection=True)
    except PoolError as exc:
        review["gpu"]["pool"] = {"socket_path": args.gpu_pool_socket, "namespace": args.gpu_pool_namespace,
            "status": "blocked", "code": exc.code, "reason": str(exc), "start_ready": False}
    else:
        review["gpu"]["pool"] = {"socket_path": args.gpu_pool_socket, "namespace": args.gpu_pool_namespace,
            "status": "compatible", "capabilities": snapshot.get("capabilities", []), "start_ready": True,
            "device_reserves": [{"gpu_uuid": device["gpu_uuid"],
                "pool_reserve_memory_mib": device.get("pool_reserve_memory_mib"),
                "reserve_memory_mib": device.get("reserve_memory_mib")}
                for device in snapshot["devices"] if device["gpu_uuid"] in {gpu.uuid for gpu in selected.gpus}]}


def _launch_commands(args, repository, report, review, python, state, request_id, real):
    from .institutional_options import launch_arguments as institutional_arguments
    contract = report.create_run_payload["research_contract"]
    from .notification_tailer import notification_environment, notification_preflight
    product = contract.get("methodology", {}).get("controls", {}).get("product", {})
    if args.notification_output_root is not None and not Path(args.notification_output_root).is_absolute():
        raise ValueError("notification output root must be absolute")
    notification_env = notification_environment(args.notification_credentials_file, environ={})
    try:
        review["notifications"] = notification_preflight(product.get("notify", {}), state_root=state,
            output_root=None if args.notification_output_root is None else Path(args.notification_output_root),
            environ=notification_env, proxy_env=args.notification_proxy_env,
            report_language=product.get("language", {}).get("report_language", contract.get("goal", {}).get("language", "en")),
            control_python=str(python))
    except ValueError as exc:
        raise ValueError(str(exc) + "; fill notification credentials in the private notify.yaml; "
                         "legacy file sources remain supported, but managed init does not inherit the interactive environment") from None
    review["notifications"]["credentials_file"] = args.notification_credentials_file
    literature = _literature_arguments(args)
    cli = [str(python), "-B", "-m", "hypoloom.cli"]
    # manage_host validates the established Python -m hypoloom.cli serve shape;
    # bytecode suppression is carried in the subprocess environment below.
    serve = [str(python), "-m", "hypoloom.cli", "serve", "--state-root", str(state),
             "--exit-when-terminal", "--agent-adapter", getattr(args, "agent_adapter", "claude") if real else "fake", *literature]
    if getattr(args, "quota_auto_resume", False):
        serve += ["--quota-auto-resume"]
        review["quota_auto_resume"] = True
    if real:
        budget = report.create_run_payload["research_contract"]["budget"]["agent_invocation"]
        if getattr(args, "agent_config", None):
            serve += ["--agent-config", args.agent_config, *agent_routing.flags(args, host=True)]
        else:
            serve += ["--claude-executable", args.claude_executable, "--claude-model", args.claude_model]
        serve += ["--claude-bwrap", args.claude_bwrap]
        for key, flag in (("max_turns", "--agent-max-turns"), ("max_tokens", "--agent-max-tokens"),
                          ("max_output_bytes", "--agent-max-output-bytes"), ("wall_seconds", "--agent-wall-seconds"),
                          ("max_cost", "--agent-max-cost-usd")):
            serve += [flag, "null" if budget[key] is None else str(budget[key])]
    for name in ("claude_settings", "gpu_runtime_prefix", "gpu_pool_socket", "gpu_pool_namespace",
                 "gpu_pool_server_uid", "web_search_fallback", "notification_output_root", "notification_proxy_env",
                 "notification_credentials_file"):
        if getattr(args, name) is not None:
            serve += ["--" + name.replace("_", "-"), str(getattr(args, name))]
    serve += institutional_arguments(args, include_connection=True)
    for uuid in args.gpu_device_uuid or ():
        serve += ["--gpu-device-uuid", uuid]
    common = [args.profile, "--profiles-root", str(repository / "profiles/local"), "--run-id", args.run_id,
              "--process-delay", str(args.process_delay), "--allow-gpu" if args.allow_gpu else "--cpu-only", *literature]
    if getattr(args, "agent_config", None):
        common += ["--agent-config", args.agent_config, *agent_routing.flags(args)]
    for field in ("verifier_model", "verifier_effort"):
        if getattr(args, field, None) is not None: common += ["--" + field.replace("_", "-"), getattr(args, field)]
    helper = [str(python), "-B", str(repository / ".claude/skills/autoresearch/scripts/manage_host.py")]
    commands = {"working_directory": str(repository),
            "environment": {"PYTHONDONTWRITEBYTECODE": "1", "HYPOLOOM_RUNTIME_FAMILY": "hypoloom"},
            "profile_check": [*cli, "profile-check", *common],
            "host_start": [*helper, "start", "--state-root", str(state), "--working-directory", str(repository),
                "--ready-timeout", str(args.ready_timeout), "--auth-transport", args.auth_transport, "--", *serve],
            "start": [*cli, "start", *common, "--state-root", str(state), "--request-id", request_id],
            "status": [*cli, "status", "--state-root", str(state), "--run-id", args.run_id],
            "host_stop": [*helper, "stop", "--state-root", str(state), "--auth-transport", args.auth_transport]}
    # Run resources are created inside the sole Host, not detached before it.
    if args.gpu_pool_socket:
        commands["pool_status"] = [*cli, "gpu-pool-status", "--socket-path", args.gpu_pool_socket,
            *(["--expected-server-uid", str(args.gpu_pool_server_uid)] if args.gpu_pool_server_uid is not None else [])]
        commands["pool_preflight_available"] = review["gpu"]["pool"].get("prepare_available",
            review["gpu"]["pool"].get("start_ready", False))
        commands["pool_preflight_available"] |= review["gpu"]["pool"].get("cancellation", {}).get("prepare_after_cleanup", False)
    if getattr(args, "managed_pool", False):
        pool = _pool_arguments(args, repository, contract)
        commands["pool_prepare"] = [str(python), "-B", "-m", "hypoloom.managed_gpu_pool", "ensure",
            "--repository", str(repository), "--pool-root", pool.pool_root, "--socket-path", pool.socket_path,
            "--member", pool.member[0], "--reserve-mib", str(pool.reserve_mib), "--ready-timeout", str(pool.ready_timeout)]
        if args.pool_action is not None:
            commands["pool_prepare"] += ["--reviewed-action", args.pool_action]
        for owner in pool.pool_retired_owner or ():
            commands["pool_prepare"] += ["--pool-retired-owner", owner]
        for run in pool.pool_cancel_run or ():
            commands["pool_prepare"] += ["--pool-cancel-run", run]
        for run in pool.pool_retire_run or ():
            commands["pool_prepare"] += ["--pool-retire-run", run]
        commands["pool_action_reviewed"] = args.pool_action is not None
        commands["pool_prepare_available"] = commands["pool_preflight_available"]
    return commands


def _invoke(argv: list[str], environment: dict[str, str], *, cwd: str | Path) -> tuple[int, dict]:
    try:
        completed = subprocess.run(argv, cwd=cwd, env={**os.environ, **environment}, capture_output=True,
                                   text=True, timeout=360, check=False)
        document = json.loads(completed.stdout or completed.stderr)
        if not isinstance(document, dict):
            raise ValueError("command result must be an object")
        return completed.returncode, document
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 3, {"status": "transport_error"}


def start_fresh(commands: dict, payload: dict) -> dict:
    """Use existing managed Host/CLI lifecycle; never delete or reuse a root.

    Ambiguous CREATE_RUN results are reconciled with STATUS before any action.
    An automatic transport retry is deliberately unnecessary here.
    """
    timings = []
    connection = None
    def call(name):
        before = time.monotonic()
        value = _invoke(commands[name], commands["environment"], cwd=commands["working_directory"])
        timings.append({"phase": name, "seconds": round(time.monotonic() - before, 3), "exit_code": value[0]})
        return value
    def finish(status, **values):
        return {"status": status, **values, "phases": timings,
                **({"institutional_connection": connection} if connection is not None else {})}

    def check_profile(changed_status="profile_changed_before_host"):
        code, result = call("profile_check")
        if code == 0 and result.get("admitted") is True and result.get("create_run_payload") == payload:
            return None
        for blocker in result.get("blockers") or ():
            if isinstance(blocker, dict) and blocker.get("code") in (
                    agent_routing.SubscriptionProxyUnavailable.code, agent_routing.AgentProxyUnavailable.code):
                return finish(blocker["code"], blocker=blocker)
        return finish(changed_status)

    if failure := check_profile():
        return failure
    if commands.get("pool_preflight_available") is False:
        return finish("pool_review_required", next_actions=["recheck", "revise_selection", "prepare_only", "cancel"])
    if "institutional_connect" in commands:
        code, connection = call("institutional_connect")
        if code or connection.get("status") not in {"ready", "reused", "started"}:
            return finish("institutional_connection_failed",
                next_actions=["retry_connection", "revise_connection", "select_public_only", "cancel"])
    prepared_pool = None
    if "pool_prepare" in commands:
        if not commands.get("pool_action_reviewed") or not commands.get("pool_prepare_available"):
            return finish("pool_review_required")
        cleanup_deadline = time.monotonic() + 300
        while True:
            code, prepared_pool = call("pool_prepare")
            if prepared_pool.get("status") != "dependency_cleanup_pending" or time.monotonic() >= cleanup_deadline:
                break
            time.sleep(1)
            if failure := check_profile():
                return {**failure, "pool": prepared_pool}
        if code or prepared_pool.get("status") not in {"ready", "reused", "restored", "upgraded", "reconfigured"}:
            return finish("dependency_cleanup_pending" if prepared_pool.get("status") == "dependency_cleanup_pending" else "pool_prepare_failed", pool=prepared_pool,
                next_actions=["recheck", "revise_selection", "prepare_only", "cancel"])
    if "pool_status" in commands:
        code, pool = call("pool_status")
        if code:
            return finish("pool_unavailable", pool=pool)
    code, host = call("host_start")
    if code or host.get("status") != "ready":
        return finish("host_start_failed" if code == 2 else "host_start_uncertain", host=host, pool=prepared_pool)
    if failure := check_profile("profile_changed_before_create"):
        _, stopped = call("host_stop")
        return {**failure, "host": host, "cleanup": stopped, "pool": prepared_pool}
    code, created = call("start")
    status_code, observed = call("status")
    if code == 0 and created.get("status") == "accepted":
        return finish("started", host=host, creation=created, observation=observed, pool=prepared_pool)
    if status_code == 0 and observed.get("status") == "accepted":
        return finish("started", host=host, creation_reconciled=True, observation=observed, pool=prepared_pool)
    if observed.get("status") == "rejected" and observed.get("error", {}).get("code") == "not_found":
        _, stopped = call("host_stop")
        return finish("create_failed", host=host, creation=created, cleanup=stopped, pool=prepared_pool)
    return finish("creation_uncertain", host=host, creation=created, observation=observed, pool=prepared_pool)


def compact_result(result: dict) -> dict:
    """Allowlisted interactive projection; complete command/payload data stays internal."""
    admission = result.get("admission", {})
    payload = admission.get("create_run_payload") or {}
    contract = payload.get("research_contract", {})
    review = result.get("effective_configuration", {})
    models = review.get("models", {})
    routes = models.get("routes", [])
    compact = {key: result[key] for key in ("profile_written", "provider_probe_performed", "literature_preflight") if key in result}
    compact["admission"] = {key: admission[key] for key in (
        "profile_name", "profile_path", "admitted", "blockers", "warnings", "resource_visibility") if key in admission}
    compact["run_id"] = payload.get("run_id")
    compact["effective_configuration"] = {
        "budget": review.get("budget", contract.get("budget")),
        "execution": payload.get("execution"),
        "models": {"host_default_model": models.get("host_default_model"),
            **({"selection": models["selection"]} if "selection" in models else {}),
            **({"codex_tools": models["codex_tools"]} if "codex_tools" in models else {}),
            **({"subscription": models["subscription"]} if "subscription" in models else {}),
            **({"network": models["network"]} if "network" in models else {}),
            **({"runtimes": models["runtimes"]} if "runtimes" in models else {}),
            "profile_models_overriding_host_default": models.get("profile_models_overriding_host_default", []),
            "overrides": [r for r in routes if r.get("route") == "verifier" or r.get("model") != models.get("host_default_model") or r.get("effort") is not None]},
        **{key: review[key] for key in ("gpu", "max_submissions", "notifications", "quota_auto_resume", "context_windows", "provider_metadata_queries", "institutional_access",
                                      "institutional_preparation", "institutional_preparation_argv", "institutional_connection",
                                      "institutional_connection_argv", "institutional_client_entry") if key in review},
    }
    if "launch" in result:
        launch = result["launch"]
        compact["launch"] = {k: launch[k] for k in ("status", "blocker", "phases", "pool", "host", "cleanup", "next_actions", "creation_reconciled", "institutional_connection") if k in launch}
        for name in ("creation", "observation"):
            if name in launch:
                item = launch[name]
                compact["launch"][name] = {k: item[k] for k in ("status", "error", "revision") if k in item}
    if "monitor" in result:
        compact["monitor"] = result["monitor"]
    return compact


def build_parser() -> argparse.ArgumentParser:
    from .version_check import DEFAULT_TIMEOUT
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    inventory = commands.add_parser("inventory", help="read-only GPU device observation (no authorization)")
    inventory.add_argument("--repository", default=str(Path.cwd()))
    paths = commands.add_parser("paths", help="show private data and template locations without reading secrets")
    paths.add_argument("--repository", default=str(Path.cwd()))
    paths.add_argument("--profile")
    paths.add_argument("--offline", action="store_true", help="skip the advisory remote version check")
    paths.add_argument("--version-timeout", type=float, default=DEFAULT_TIMEOUT, help="total version-check deadline in seconds (maximum 30)")
    for action in ("prepare", "launch", "inspect", "session"):
        command = commands.add_parser(action, help=("prepare client access, then await explicit launch reply" if action == "session"
            else "preview Profile preparation" if action == "prepare" else "derive reviewed CLI arguments without starting anything"))
        command.add_argument("--repository", default=str(Path.cwd()))
        _add_profile_arguments(command)
        command.add_argument("--summary", action="store_true", help="emit the compact non-secret interactive view")
        command.add_argument("--template", help="tracked v4 template for a new local Profile")
        command.add_argument("--set", dest="overrides", action="append", default=[], metavar="SECTION.FIELD=YAML")
        if action == "prepare":
            command.add_argument("--write", action="store_true", help="explicitly create the reviewed six-file destination; never start a run")
        else:
            command.add_argument("--quota-auto-resume", action="store_true", help="Automatically resume confirmed subscription quota pauses after recovery")
            command.add_argument("--start", action="store_true", help="explicitly authorize this fresh managed Host and run; default is preview only")
            command.add_argument("--state-root")
            command.add_argument("--request-id")
            command.add_argument("--control-python", default=sys.executable)
            command.add_argument("--ready-timeout", type=float, default=30)
            command.add_argument("--auth-transport", choices=("none", "settings", "environment"), required=False)
            for name in ("claude-executable", "claude-model", "claude-settings", "gpu-runtime-prefix",
                         "gpu-pool-socket", "gpu-pool-namespace", "notification-output-root", "notification-proxy-env",
                         "notification-credentials-file"):
                command.add_argument("--" + name)
            command.add_argument("--claude-bwrap", default="/usr/bin/bwrap")
            command.add_argument("--gpu-device-uuid", action="append", help="explicit initial run subset; otherwise derive from the Profile and usable GPU inventory")
            command.add_argument("--gpu-pool-server-uid", type=int)
            command.add_argument("--web-search-fallback", choices=("openalex",))
            from .institutional_options import add_arguments as add_institutional_arguments
            add_institutional_arguments(command, connection=True)
            from .institutional_options import add_preparation_argument
            add_preparation_argument(command)
            scheduling = command.add_mutually_exclusive_group()
            scheduling.add_argument("--managed-pool", action="store_true", help="default GPU mode: manage all usable local GPUs in this project's shared pool")
            scheduling.add_argument("--nonpooled", action="store_true", help="explicitly select GPU scheduling without a pool")
            command.add_argument("--pool-action", choices=("create", "reuse", "restore", "upgrade", "reconfigure"))
            command.add_argument("--pool-device-uuid", action="append", help="reviewed full pool membership, independent of this run's subset")
            command.add_argument("--pool-reserve-mib", type=int)
            command.add_argument("--pool-retired-owner", action="append", metavar="NAMESPACE/RUN_ID",
                help="review an absent run as retired, not relocated or resumable; none defers this review")
            command.add_argument("--pool-cancel-run", action="append", metavar="RUN_ID:REVISION",
                help="review ending exactly this stopped run before pool maintenance; Start now still required")
            command.add_argument("--pool-retire-run", action="append", metavar="RUN_ID:REVISION",
                help="review offline closure of this legacy run, without a new model report; Start now still required")
        if action == "inspect":
            command.add_argument("--ui-language", choices=("en", "zh-CN"), default="en")
            command.add_argument("--answers-file", help="inspect one complete page of native replies or an answers object without starting a run")
            command.add_argument("--offline", action="store_true")
            command.add_argument("--version-timeout", type=float, default=DEFAULT_TIMEOUT)
            for option in command._actions:
                if option.dest == "profile": option.nargs = "?"
                if option.dest == "run_id": option.required = False
            for group in command._mutually_exclusive_groups:
                group.required = False
            command.set_defaults(allow_gpu=None)
    return parser


def main(argv=None, *, check_launch=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if os.environ.get("HYPOLOOM_RUNTIME_FAMILY") not in (None, "", "hypoloom"):
            raise ValueError("conflicting runtime family")
        repository = _repository(args.repository)
        if args.action == "session" and (args.start or args.template or args.overrides):
            raise ValueError("session requires an existing Profile; Start now is a separate live reply")
        if args.action in ("launch", "session", "prepare"):
            destination, texts = candidate(repository, args.profile, args.template, args.overrides)
            agent_routing.prepare(args, repository, destination, texts)
            if args.action in ("launch","session") and not args.auth_transport:
                raise ValueError("provide --auth-transport or a provider registry")
            if args.agent_config:
                args.literature_adapter = "openalex"
        if args.action == "inventory":
            from .bootstrap_gpu import inventory
            print(json.dumps(inventory()))
            return 0
        elif args.action == "inspect":
            if args.start:
                raise ValueError("inspect is read-only; review and use launch --start")
            from .bootstrap_inspect import inspect
            result = inspect(args, repository)
            from .bootstrap_questions import apply_answers, interaction, read_answers
            if args.answers_file:
                response = read_answers(args.answers_file)
                apply_answers(args, result, response)
                args.answers_file = None
                result = inspect(args, repository)
            result["interaction"] = interaction(args, result, repository)
            print(json.dumps(result, ensure_ascii=False, sort_keys=True))
            return 0
        elif args.action == "paths":
            result = locations(repository, args.profile)
            from .version_check import check_updates
            result["version_check"] = check_updates(repository, offline=args.offline, timeout=args.version_timeout)
        else:
            if args.profiles_root is not None and Path(args.profiles_root).resolve() != repository / "profiles/local":
                raise ValueError("bootstrap profiles root must be repository/profiles/local")
            report = admit_profile(destination, run_id=args.run_id, allow_gpu=args.allow_gpu,
                                   delay_seconds=args.process_delay, source_texts=texts,
                                   verifier_model=args.verifier_model, verifier_effort=args.verifier_effort, routing=agent_routing.from_args(args))
            result = {"admission": report.to_dict(), "profile_written": False,
                      "provider_probe_performed": False, "paths": locations(repository)}
            try:
                from .cli import _profile_literature_source
                _profile_literature_source(args, report)
                result["literature_preflight"] = _literature_preflight(args)
            except ValueError as exc:
                result["literature_preflight"] = {"qualified": False, "network_probe_performed": False, "error": str(exc)}
                report = replace(report, blockers=(*report.blockers,
                    ProfileBlocker("literature_preflight_failed", "operator.literature", str(exc))), create_run_payload=None)
                result["admission"] = report.to_dict()
            if args.action == "prepare":
                if args.write:
                    if texts is None:
                        raise ValueError("--write requires a new template destination")
                    write_profile(destination, texts)
                    result["profile_written"] = True
                result["candidate_files"] = texts
            elif report.admitted:
                result["effective_configuration"] = {}
                result["commands"] = launch_arguments(args, repository, report, review=result["effective_configuration"])
                if args.action == "launch" and check_launch is not None:
                    # Check the actual admitted launch, including all conditional model routes.
                    check_launch(args, result["effective_configuration"])
                if args.action == "session":
                    from .bootstrap_session import run
                    return run(args, repository, report, result)
                if args.start:
                    if texts is not None:
                        raise ValueError("prepare the reviewed Profile before --start; templates cannot launch directly")
                    result["launch"] = start_fresh(result["commands"], report.create_run_payload)
                    if result["launch"]["status"] == "started":
                        from .monitor_launch import monitor_commands
                        result["monitor"] = monitor_commands(python=Path(args.control_python), working_directory=repository,
                            state_root=Path(args.state_root), run_id=args.run_id)
                    print(json.dumps(compact_result(result) if args.summary else result, ensure_ascii=False, sort_keys=True))
                    return 0 if result["launch"]["status"] == "started" else 2
            print(json.dumps(compact_result(result) if args.summary else result, ensure_ascii=False, sort_keys=True))
            return 0 if report.admitted else 2
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except yaml.YAMLError:
        print(json.dumps({"error": "invalid YAML in Profile or --set value"}), file=sys.stderr)
        return 2
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
