"""Project a non-secret provider selection into the ordinary v4 research contract."""

from __future__ import annotations

import argparse
import copy
import json
import socket
from pathlib import Path

from .network_config import (
    ADAPTERS,
    DEFAULT_SUBSCRIPTION_PROXY_MODE,
    NetworkConfig,
    Proxy,
    interactive_proxy,
    local_network,
    loopback,
)

AUTH = ("api", "subscription")
_MODEL_FIELDS = frozenset({"model", "api_model", "subscription_model"})
STAGES = frozenset(
    {
        "grounding",
        "verifier",
        "literature_review",
        "literature_review.query_plan",
        "literature_review.main",
        "hypothesis_proposal",
        "hypothesis_proposal.forward",
        "hypothesis_proposal.backward",
        "hypothesis_proposal.synthesis",
        "inner_loop.code",
        "inner_loop.run",
        "inner_loop.analysis",
        "hypothesis_update",
        "cycle_report",
        "self_evolve",
        "observer",
        "debate",
        "leader",
        "adjudicate",
        "graph_evolve",
        "debate_judge",
        "final_report",
    }
)
STAGE_NAMES = {
    "experiment_design_implement": "inner_loop.code",
    "experiment_execution": "inner_loop.run",
    "result_analysis": "inner_loop.analysis",
}
LOGIN_FILES = {
    "codex": ".codex/auth.json",
    "claude": ".claude/.credentials.json",
    "antigravity": ".gemini/antigravity-cli/antigravity-oauth-token",
}


class AgentProxyUnavailable(ValueError):
    code = "api_proxy_unavailable"

    def __init__(self, provider, endpoint, source="registry"):
        self.location = {
            "registry": f"providers.{provider}.subscription_proxy_url",
            "provider": f"network.yaml.proxy.providers.{provider}",
            "environment": "network.yaml.proxy.url (environment)",
            "shared": "network.yaml.proxy.url",
        }[source]
        host, port = endpoint
        address = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        super().__init__(
            f"Cannot connect to {self.location} at {address}. "
            "Start the local HTTP CONNECT proxy or correct the configured port."
        )


class SubscriptionProxyUnavailable(AgentProxyUnavailable):
    code = "subscription_proxy_unavailable"


def add_arguments(parser):
    parser.add_argument("--agent-config", help="Non-secret JSON registry of agent runtimes")
    parser.add_argument("--network-config", help="Host network YAML for the selected agent registry")
    # Only the non-secret, validated Profile choices travel with the reviewed
    # commands. The detached Host never has to open a private methodology file.
    parser.add_argument(
        "--reviewed-agent-runtime", dest="profile_runtime", type=_reviewed_runtime, help=argparse.SUPPRESS
    )
    add_selection_arguments(parser)


def add_selection_arguments(parser):
    parser.add_argument(
        "--provider",
        choices=(*ADAPTERS, "mixed"),
        help="Use one provider throughout, or follow the mixed Profile",
    )
    parser.add_argument(
        "--stage-provider",
        action="append",
        metavar="STAGE=PROVIDER",
        help="Explicit stage exception (repeatable)",
    )
    parser.add_argument(
        "--auth-mode", choices=AUTH, help="Default credential mode for the selected providers"
    )
    parser.add_argument(
        "--provider-auth",
        action="append",
        metavar="PROVIDER=MODE",
        help="Override api or subscription per provider",
    )


def options(args):
    values = {
        k: getattr(args, k, None)
        for k in ("provider", "stage_provider", "auth_mode", "provider_auth", "profile_runtime", "network_config")
        if getattr(args, k, None)
    }

    if getattr(args, "agent_config", None) and getattr(args, "verifier_model", None):
        values["verifier_model"] = args.verifier_model
    return values


def reviewed_runtime_json(runtime):
    """One wire format for inspect replies, previews and detached processes."""
    return json.dumps(runtime, sort_keys=True, separators=(",", ":"))


def flags(args, *, host=False):
    values = options(args)
    if not host:
        # Profile commands already carry the verifier option independently.
        values.pop("verifier_model", None)
    runtime = values.pop("profile_runtime", None)
    result = [
        item
        for name, raw in values.items()
        for value in (raw if isinstance(raw, list) else [raw])
        for item in ("--" + name.replace("_", "-"), value)
    ]
    if runtime:
        result.extend(["--reviewed-agent-runtime", reviewed_runtime_json(runtime)])
    return result


def _validate_models(fields, location):
    from .claude_agent_host import validate_claude_model_selector

    for key in _MODEL_FIELDS.intersection(fields):
        value = fields[key]
        if not isinstance(value, str) or len(value) > 256 or not value.isprintable():
            raise ValueError(f"invalid {location}.{key}")
        validate_claude_model_selector(value)


def _mode_model(fields, mode):
    return fields.get(mode + "_model") or fields.get("model")


def validate_profile_runtime(data):
    """Allow only portable choices. Never include private YAML values in errors."""
    if (
        not isinstance(data, dict)
        or not data
        or set(data) - {"provider", "auth_mode", "providers", "stage_providers"}
    ):
        raise ValueError("agent_runtime accepts provider, auth_mode, providers and stage_providers")
    if data.get("provider", "mixed") not in (*ADAPTERS, "mixed"):
        raise ValueError("invalid agent_runtime.provider")
    if data.get("auth_mode", "api") not in AUTH:
        raise ValueError("invalid agent_runtime.auth_mode")
    stages = data.get("stage_providers", {})
    if not isinstance(stages, dict) or set(stages) - STAGES:
        raise ValueError("invalid agent_runtime.stage_providers")
    for stage, choice in stages.items():
        if isinstance(choice, str) and choice in ADAPTERS:
            continue
        location = f"agent_runtime.stage_providers.{stage}"
        if (
            not isinstance(choice, dict)
            or choice.get("provider") not in ADAPTERS
            or set(choice) - _MODEL_FIELDS - {"provider"}
        ):
            raise ValueError(f"{location} requires a provider and optional model settings")
        _validate_models(choice, location)
    providers = data.get("providers", {})
    if not isinstance(providers, dict) or set(providers) - set(ADAPTERS):
        raise ValueError("invalid agent_runtime.providers")
    for name, fields in providers.items():
        if (
            not isinstance(fields, dict)
            or not fields
            or set(fields) - _MODEL_FIELDS - {"auth"}
            or fields.get("auth", "api") not in AUTH
        ):
            raise ValueError(f"invalid agent_runtime.providers.{name} settings")
        _validate_models(fields, f"agent_runtime.providers.{name}")
    return data


def _reviewed_runtime(text):
    try:
        return validate_profile_runtime(json.loads(text, object_pairs_hook=_unique))
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("invalid reviewed agent runtime") from exc


def profile_runtime(methodology):
    if "agent_runtime" not in methodology:
        return None
    if methodology.get("schema_version") != 4:
        raise ValueError("agent_runtime requires a v4 Profile")
    return validate_profile_runtime(methodology["agent_runtime"])


def read_profile_runtime(profile_dir, source_texts=None):
    """Select before inspecting credentials, including prospective templates."""
    import yaml

    from .profile_admission import _UniqueKeyLoader

    path = Path(profile_dir) / "methodology.yaml"
    if source_texts is None:
        if path.is_symlink() or not path.is_file():
            return None  # Admission will report missing or unsafe Profile files.
        text = path.read_text(encoding="utf-8")
    else:
        text = source_texts.get("methodology.yaml", "")
    try:
        document = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.YAMLError:
        raise ValueError("invalid methodology.yaml, source values omitted") from None
    return profile_runtime(document) if isinstance(document, dict) else None


def local_registry(repository, profile):
    candidates = [repository / ".local" / "agent-runtimes.json"]
    if profile and Path(profile).name == profile:
        candidates.insert(0, repository / ".local" / "agent-runtimes" / (profile + ".json"))
    for path in candidates:
        if path.is_file():
            return path
    raise ValueError("provider selection requires --agent-config or a local agent registry")


def repository_for(profile_dir):
    root = Path(profile_dir).resolve()
    if root.parent.name == "local" and root.parent.parent.name == "profiles":
        return root.parents[2]
    return Path.cwd()


def prepare(args, repository, profile_dir=None, source_texts=None):
    if profile_dir is not None:
        runtime = read_profile_runtime(profile_dir, source_texts)
        reviewed = getattr(args, "profile_runtime", None)
        if reviewed is not None and reviewed != runtime:
            raise ValueError("agent_runtime changed since review, inspect the Profile again")
        args.profile_runtime = runtime
    if options(args) and not getattr(args, "agent_config", None):
        args.agent_config = str(local_registry(repository, getattr(args, "profile", None)))
    if getattr(args, "agent_config", None):
        args.agent_config = str(Path(args.agent_config).resolve(strict=True))
        network = getattr(args, "network_config", None)
        default = Path(repository) / ".local" / "network.yaml"
        if network or default.exists() or default.is_symlink():
            args.network_config = str(Path(network or default).absolute())
        if getattr(args, "auth_transport", None) is None:
            args.auth_transport = "environment"


def project_profile(profile_dir, methodology, experts, routing, verifier_model=None):
    """Compile portable choices into a fresh roster and check the reviewed selection."""
    current = profile_runtime(methodology)
    if routing is None:
        if current is None:
            return experts
        if profile_dir is None:
            raise ValueError("agent_runtime needs a local registry or a routing plan")
        registry = local_registry(repository_for(profile_dir), Path(profile_dir).name)
        routing = RoutingPlan(registry, profile_runtime=current, verifier_model=verifier_model)
    else:
        if routing.profile_runtime is not None and routing.profile_runtime != current:
            raise ValueError("agent_runtime changed since review, inspect the Profile again")
        # Direct admission may supply the registry, Profile and verifier separately.
        overrides = dict(routing.overrides)
        if verifier_model is not None:
            overrides["verifier_model"] = verifier_model
        if routing.profile_runtime != current or overrides != routing.overrides:
            routing = RoutingPlan(routing.path, profile_runtime=current, **overrides)
    roster = copy.deepcopy(experts)
    routing.project(roster)
    return roster


def _unique(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError("duplicate runtime configuration key")
    return obj


def _pairs(values, keys, choices):
    pairs = {}
    for raw in values or ():
        key, _, value = raw.partition("=")
        key = STAGE_NAMES.get(key, key)
        if key not in keys or value not in choices or key in pairs:
            raise ValueError("invalid or duplicate provider selection: " + key)
        pairs[key] = value
    return pairs


def _overlay(stages, assignments):
    # Replacing a stage replaces its model too, including saved substage assignments.
    return {**{k: v for k, v in stages.items() if k.partition(".")[0] not in assignments}, **assignments}


def _map(data, keys, values):
    if not isinstance(data, dict) or any(k not in keys or v not in values for k, v in data.items()):
        raise ValueError("invalid provider or stage configuration")
    return data


def from_args(args):
    if getattr(args, "agent_config", None):
        return RoutingPlan(args.agent_config, **options(args))
    if options(args):
        raise ValueError("provider selection requires --agent-config")
    return None


class RoutingPlan:
    """Select before checking executables or credentials for any other provider."""

    def __init__(
        self,
        path,
        *,
        provider=None,
        stage_provider=None,
        auth_mode=None,
        provider_auth=None,
        profile_runtime=None,
        verifier_model=None,
        network_config=None,
    ):
        self.profile_runtime = (
            None if profile_runtime is None else validate_profile_runtime(profile_runtime)
        )
        profile = self.profile_runtime or {}
        self.overrides = dict(
            provider=provider,
            stage_provider=stage_provider,
            auth_mode=auth_mode,
            provider_auth=provider_auth,
            verifier_model=verifier_model,
            network_config=network_config,
        )
        self.path = Path(path).resolve(strict=True)
        if not self.path.is_file() or self.path.stat().st_size > 131072:
            raise ValueError("invalid agent configuration file")
        self.content = self.path.read_bytes()
        self.network = NetworkConfig(network_config or local_network(self.path))
        spec = json.loads(self.content, object_pairs_hook=_unique)
        if (
            not isinstance(spec, dict)
            or set(spec) - {"default_model", "models", "providers", "default_provider", "stage_providers"}
            or not isinstance(spec.get("models"), dict)
            or not 1 <= len(spec["models"]) <= 64
        ):
            raise ValueError("agent configuration requires default_model and models")
        self.models = spec["models"]
        default = spec.get("default_model")
        if not isinstance(default, str) or default not in self.models:
            raise ValueError("default_model must name a registered model")
        self.by_model = {}
        for name, entry in self.models.items():
            if not isinstance(entry, dict) or entry.get("adapter") not in ADAPTERS:
                raise ValueError("unsupported runtime adapter")
            self.by_model[name] = entry["adapter"]
        self.providers = spec.get("providers", {})
        if not isinstance(self.providers, dict) or set(self.providers) - set(ADAPTERS):
            raise ValueError("invalid providers")
        explicit = {}
        for key, settings in self.providers.items():
            if (
                not isinstance(settings, dict)
                or set(settings) - {
                    "auth", "api_model", "subscription_model", "login_file",
                    "subscription_proxy_url", "subscription_proxy_mode",
                }
                or settings.get("auth", "api") not in AUTH
            ):
                raise ValueError("invalid settings for " + key)
            if "subscription_proxy_url" in settings:
                url = settings["subscription_proxy_url"]
                if url != "inherit":
                    mode = settings.get("subscription_proxy_mode", DEFAULT_SUBSCRIPTION_PROXY_MODE)
                    if mode not in ("domain", "ip"):
                        raise ValueError(f"providers.{key}.subscription_proxy_mode must be domain or ip")
                    explicit[key] = Proxy(loopback(url), mode, "registry")
                elif "subscription_proxy_mode" in settings:
                    raise ValueError("Set inherited proxy modes in network.yaml")
            elif "subscription_proxy_mode" in settings:
                raise ValueError(f"providers.{key}.subscription_proxy_mode requires subscription_proxy_url")
            for field in ("api_model", "subscription_model"):
                if field in settings and (
                    not isinstance(settings[field], str) or self.by_model.get(settings[field]) != key
                ):
                    raise ValueError(f"{key}.{field} requires a registered model of that provider")
        profile_providers = profile.get("providers", {})
        for key, settings in profile_providers.items():
            self._check_models(key, settings, f"agent_runtime.providers.{key}")
        profile_stages = profile.get("stage_providers", {})
        for stage, choice in profile_stages.items():
            if isinstance(choice, dict):
                self._check_models(choice["provider"], choice, f"agent_runtime.stage_providers.{stage}")
        self.provider = provider or profile.get("provider") or spec.get("default_provider", "mixed")
        if self.provider not in (*ADAPTERS, "mixed") or auth_mode is not None and auth_mode not in AUTH:
            raise ValueError("invalid default provider or authentication mode")
        stages = _map(spec.get("stage_providers", {}), STAGES, ADAPTERS)
        choices = _overlay(stages, profile_stages) if self.provider == "mixed" else {}
        if verifier_model is not None:
            choices.pop("verifier", None)
        choices = _overlay(choices, _pairs(stage_provider, STAGES, ADAPTERS))
        self.stages = {
            stage: choice["provider"] if isinstance(choice, dict) else choice
            for stage, choice in choices.items()
        }
        modes = _pairs(provider_auth, ADAPTERS, AUTH)
        selected = set(self.by_model.values()) if self.provider == "mixed" else {self.provider}
        selected.update(self.stages.values())
        if set(modes) - selected:
            raise ValueError("authentication override for an unselected provider")
        self.modes = {
            key: (
                modes.get(key)
                or auth_mode
                or profile_providers.get(key, {}).get("auth")
                or profile.get("auth_mode")
                or self.providers.get(key, {}).get("auth", "api")
            )
            for key in sorted(selected)
        }
        self.subscription_proxies = {}
        self.subscription_proxy_modes = {}
        self.api_proxies = {}
        self.proxy_sources = {}
        for key, auth in self.modes.items():
            choice = explicit.get(key) if auth == "subscription" else None
            if (auth == "subscription" and self.providers.get(key, {}).get("subscription_proxy_url") == "inherit"
                    and self.network.path is None):
                raise ValueError(f"providers.{key}.subscription_proxy_url inherit requires network.yaml")
            choice = choice or self.network.for_provider(key, auth)
            if choice:
                self.proxy_sources[key] = choice.source
                if auth == "subscription":
                    self.subscription_proxies[key] = choice.endpoint
                    self.subscription_proxy_modes[key] = choice.mode
                else:
                    self.api_proxies[key] = choice.endpoint
        self.stage_models = {}
        for stage, choice in choices.items():
            if isinstance(choice, dict):
                model = _mode_model(choice, self.modes[choice["provider"]])
                if model:
                    self.stage_models[stage] = model
        needs_primary = {vendor for stage, vendor in self.stages.items() if stage not in self.stage_models}
        self.primary = {}
        self.active = {}
        for key in sorted(selected):
            names = [name for name in self.models if self.by_model[name] == key]
            if not names:
                raise ValueError("no registered model for provider " + key)
            settings = self.providers.get(key, {})
            mode = self.modes[key]
            requested = profile_providers.get(key, {})
            pinned = _mode_model(requested, mode) or settings.get(mode + "_model")
            if (
                not pinned
                and len(names) > 1
                and default not in names
                and (self.provider != "mixed" or key in needs_primary)
            ):
                raise ValueError(f"select providers.{key}.{mode}_model explicitly")
            self.primary[key] = pinned or (default if default in names else names[0])
            candidates = names if self.provider == "mixed" else [self.primary[key]]
            if mode == "subscription" and pinned:
                candidates = [self.primary[key]]
            elif mode == "api":
                subscription_only = {source.get("subscription_model") for source in (settings, requested)}
                candidates = [n for n in candidates if n == self.primary[key] or n not in subscription_only]
            for name in candidates:
                self.active[name] = self.models[name]
        # Explicit stage models may include a second signed-in model. Keep
        # the provider primary unchanged for all unassigned stages.
        self._inherited_models = frozenset(self.active)
        for name in self.stage_models.values():
            self.active[name] = self.models[name]
        default_key = self.by_model[default] if self.provider == "mixed" else self.provider
        preferred = profile_providers.get(default_key, {})
        self.default_model = (
            self.primary[default_key]
            if self.provider != "mixed"
            or "model" in preferred
            or self.modes[default_key] + "_model" in preferred
            else self.translate(default)
        )
        for stage, vendor in self.stages.items():
            self.stage_models.setdefault(stage, self.primary[vendor])
        if self.provider == "mixed" and verifier_model is not None and "verifier" not in self.stages:
            self.stage_models["verifier"] = self.translate(verifier_model)

    def proxy_mode(self, key):
        return self.subscription_proxy_modes.get(key, "domain" if key in self.api_proxies else "direct")

    def network_review(self):
        detected = interactive_proxy()
        proxies = self.subscription_proxies | self.api_proxies
        return {key: {
            "mode": self.proxy_mode(key),
            "source": self.proxy_sources.get(key, "direct"),
            **({"port": proxies[key][1]} if key in proxies else {}),
            **({"matches_interactive": proxies.get(key) == detected} if detected else {}),
        } for key in self.modes}

    def check_agent_proxies(self) -> list[str]:
        """Probe each selected loopback listener once, without sending HTTP or credentials."""
        return self._check_proxies(self.subscription_proxies | self.api_proxies)

    def check_subscription_proxies(self) -> list[str]:
        return self._check_proxies(self.subscription_proxies)

    def _check_proxies(self, endpoints):
        checked = set()
        providers = []
        for provider, endpoint in endpoints.items():
            if endpoint not in checked:
                try:
                    with socket.create_connection(endpoint, timeout=1.0):
                        pass
                except OSError:
                    error = SubscriptionProxyUnavailable if self.modes[provider] == "subscription" else AgentProxyUnavailable
                    raise error(provider, endpoint, self.proxy_sources.get(provider, "registry")) from None
                checked.add(endpoint)
            providers.append(provider)
        return providers

    def _check_models(self, provider, fields, location):
        for key in _MODEL_FIELDS.intersection(fields):
            if self.by_model.get(fields[key]) != provider:
                raise ValueError(f"{location}.{key} requires a registered model of that provider")

    def translate(self, name):
        if self.provider != "mixed":
            return self.primary[self.provider]
        if name not in self.by_model:
            raise ValueError(f"unregistered agent model: {name}")
        if name in self._inherited_models:
            return name
        return self.primary[self.by_model[name]]

    def login_path(self, key):
        path = self.providers.get(key, {}).get("login_file")
        if path is not None and (not isinstance(path, str) or not Path(path).expanduser().is_absolute()):
            raise ValueError("login_file requires an absolute path")
        return Path(path).expanduser() if path else Path.home() / LOGIN_FILES[key]

    def project(self, roster):
        """Edit only the in-memory YAML copy before admission and independent replay."""
        if not isinstance(roster, dict) or not isinstance(roster.get("experts", []), list):
            raise ValueError("invalid expert roster")
        for section in ("defaults", "grounding", "verifier", "stage_models"):
            if section in roster and not isinstance(roster[section], dict):
                raise ValueError("invalid expert roster section " + section)

        def rewrite(value):
            if isinstance(value, dict) and isinstance(value.get("model"), str):
                value["model"] = self.translate(value["model"])

        for key in ("defaults", "grounding", "verifier"):
            if key not in self.stage_models:
                rewrite(roster.get(key))
        for expert in roster.get("experts", []):
            if isinstance(expert, dict):
                rewrite(expert)
                if isinstance(expert.get("stage_overrides"), dict):
                    for value in expert["stage_overrides"].values():
                        rewrite(value)
        if self.provider != "mixed":
            roster.setdefault("defaults", {})["model"] = self.default_model
            roster.setdefault("verifier", {})["model"] = self.default_model
        for key in ("verifier", "grounding"):
            if key in self.stage_models:
                roster.setdefault(key, {})["model"] = self.stage_models[key]
        existing = roster.get("stage_models", {})
        if any(
            k not in STAGES - {"grounding", "verifier"} or not isinstance(v, str)
            for k, v in existing.items()
        ):
            raise ValueError("invalid stage model")
        # A whole-stage override also replaces saved substage assignments.
        models = {
            key: self.translate(value)
            for key, value in existing.items()
            if self.provider == "mixed"
            and key not in self.stage_models
            and key.partition(".")[0] not in self.stage_models
        }
        models.update({k: v for k, v in self.stage_models.items() if k not in ("verifier", "grounding")})
        if models:
            roster["stage_models"] = models
        else:
            roster.pop("stage_models", None)

    def validate_projected(self, roster):
        """Reject a run prepared with different stage flags from the serving Host."""
        projected = copy.deepcopy(roster)
        self.project(projected)
        if projected != roster:
            raise ValueError("Profile stage assignments do not match the selected providers")
