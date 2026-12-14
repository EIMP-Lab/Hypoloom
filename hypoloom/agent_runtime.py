"""Pinned, non-secret model routing for the Workflow Host.

The Profile already selects a model per role/stage. Resolve that exact name once
per request, including retries. Never discover a different installed CLI on failure.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Protocol

from . import codex_tools
from .agent_routing import DEFAULT_SUBSCRIPTION_PROXY_MODE, RoutingPlan
from .claude_agent_host import (
    CLAUDE_AGENT_HOST_VERSION,
    FULL_CC_PROFILE,
    AgentHostError,
    ProcessAgentHost,
    validate_claude_model_selector,
)
from .context_management import DEFAULT_WORKING_TOKENS

VERSIONS = {
    "claude": CLAUDE_AGENT_HOST_VERSION,
    "codex": "codex-bwrap/1",
    "antigravity": "antigravity-bwrap/1",
}
KEYS = {"claude": "ANTHROPIC_API_KEY", "codex": "OPENAI_API_KEY", "antigravity": "GEMINI_API_KEY"}
PROFILES = {"claude": FULL_CC_PROFILE, "codex": "agent-codex/1", "antigravity": "agent-antigravity/1"}


class AgentRuntime(Protocol):
    settings_path: Path | None
    context_environment: Mapping[str, str]
    runtime_paths: tuple[Path, ...]

    @property
    def runtime_files(self) -> tuple[Path, ...]: ...

    def preflight(self, *, model, provider_environment): ...
    def resolve_context_window(self, model, memory, provider_environment=None): ...
    def start(self, request, **kwargs): ...
    def poll(self, handle): ...
    def service_tools(self) -> bool: ...
    def cancel(self, handle): ...
    def cleanup(self, handle): ...
    def close_diagnostics(self) -> bool: ...


@dataclass(frozen=True)
class Route:
    model: str
    adapter: str
    executable: Path
    context_tokens: int | None
    prices: tuple[Decimal, ...]
    selectors: dict[str, str]
    auth: str = "api"
    login_file: Path | None = None
    subscription_proxy: tuple[str, int] | None = None
    subscription_proxy_mode: str | None = None
    subscription_proxy_source: str = "registry"
    codex_helpers: tuple[Path, ...] = field(init=False, default=())

    def __post_init__(self):
        if self.adapter == "codex":
            object.__setattr__(self, "codex_helpers", codex_tools.discover(self.executable))

    def check_login(self):
        if self.auth != "subscription":
            return
        path = self.login_file
        try:
            info = path.lstat()
        except OSError:
            raise ValueError(
                f"{self.adapter} subscription login unavailable. Sign in with the official CLI"
            ) from None
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or not 0 < info.st_size <= 4 * 1024 * 1024
            or path.resolve() != path
        ):
            raise ValueError(
                f"{self.adapter} needs a private regular native login file owned by the current user"
            )

    @classmethod
    def parse(
        cls, model, spec, *, auth="api", login_file=None, subscription_proxy=None,
        subscription_proxy_mode=DEFAULT_SUBSCRIPTION_PROXY_MODE,
        subscription_proxy_source="registry",
    ):
        validate_claude_model_selector(model)
        if not isinstance(spec, dict) or set(spec) - {
            "adapter",
            "executable",
            "context_tokens",
            "usd_per_million",
            "selectors",
        }:
            raise ValueError("invalid runtime fields (credentials belong in the Host environment)")
        adapter = spec.get("adapter")
        if not isinstance(adapter, str) or adapter not in VERSIONS:
            raise ValueError("unsupported runtime adapter")
        path = spec.get("executable")
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise ValueError("runtime executable must be an absolute path")
        exe = Path(path).resolve(strict=True)
        if not exe.is_file() or not os.access(exe, os.X_OK):
            raise ValueError("runtime executable must be executable")
        if adapter == "claude" and auth == "api":
            if set(spec) != {"adapter", "executable"}:
                raise ValueError("Claude uses native usage and context settings")
            return cls(model, adapter, exe, None, (), {})
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,150}", model):
            raise ValueError("an exact API model ID is required")
        context = spec.get("context_tokens")
        if context is not None and (type(context) is not int or context < 1):
            raise ValueError("context_tokens must be a positive integer")
        prices = spec.get("usd_per_million")
        fields = ("input", "cached_input", "output")
        if auth == "api" and (
            not isinstance(prices, dict)
            or prices.keys() != set(fields)
            or any(not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,12})?", str(prices[f])) for f in fields)
        ):
            raise ValueError(
                "provide explicit USD rates for input, cached_input and output per million tokens"
            )
        selectors = spec.get("selectors", {})
        if (
            not isinstance(selectors, dict)
            or (adapter != "antigravity" and selectors)
            or set(selectors) - {"default", "low", "medium", "high", "xhigh", "max"}
            or any(
                not isinstance(v, str) or not re.fullmatch(r"[\w][\w .()-]{0,127}", v)
                for v in selectors.values()
            )
        ):
            raise ValueError("invalid Antigravity CLI selectors")
        return cls(
            model,
            adapter,
            exe,
            context,
            tuple(Decimal(str(prices[f])) for f in fields) if auth == "api" else (),
            selectors,
            auth,
            login_file,
            subscription_proxy if auth == "subscription" else None,
            subscription_proxy_mode if auth == "subscription" and subscription_proxy is not None else None,
            subscription_proxy_source,
        )

    def selector(self, effort):
        if self.adapter == "antigravity" and self.selectors:
            try:
                return self.selectors[effort or "default"]
            except KeyError:
                raise ValueError(
                    f"missing Antigravity selector for {self.model}, effort {effort or 'default'}"
                ) from None
        return self.model


class RoutedRuntime:
    """Dispatch by frozen model, never by the order in which agents finish."""

    settings_path = None

    def __init__(self, path, *, adapter=None, bwrap="/usr/bin/bwrap", **options):
        self.context_environment = {}
        plan = self.plan = RoutingPlan(path, **options)
        self.path, self.content = plan.path, plan.content
        self.default_model = plan.default_model
        self.selection = {"provider": plan.provider, "auth": plan.modes, "stage_providers": plan.stages}
        if plan.profile_runtime:
            self.selection["provider_models"] = plan.primary
            if plan.stage_models:
                self.selection["stage_models"] = plan.stage_models
        self.routes = {}
        for name, spec in plan.active.items():
            key = spec["adapter"]
            mode = plan.modes[key]
            self.routes[name] = Route.parse(
                name, spec, auth=mode, login_file=plan.login_path(key) if mode == "subscription" else None,
                subscription_proxy=plan.subscription_proxies.get(key),
                subscription_proxy_mode=plan.subscription_proxy_modes.get(key),
                subscription_proxy_source=plan.proxy_sources.get(key, "registry"),
            )
        self.adapter = self.routes[self.default_model].adapter
        if adapter is not None and adapter != self.adapter:
            raise ValueError("--agent-adapter must match the default model runtime")
        self.bwrap_path = Path(bwrap)
        network_files = (plan.network.path,) if plan.network.path else ()
        binaries = (path for route in self.routes.values() for path in (route.executable, *route.codex_helpers))
        self.runtime_files = tuple(dict.fromkeys((self.path, *network_files, self.bwrap_path, *binaries)))
        self.codex_tools = {}
        self.instances = {}
        protected_paths = (*network_files, *{r.login_file for r in self.routes.values() if r.login_file})
        for name, route in self.routes.items():
            kwargs = {
                "executable": route.executable,
                "bwrap_path": self.bwrap_path,
                "protected_paths": protected_paths,
                "api_proxy": plan.api_proxies.get(route.adapter),
            }
            if route.auth == "subscription":
                kwargs.update(route=route, allowed_environment_names=())
            elif route.adapter != "claude":
                kwargs.update(route=route, allowed_environment_names=(KEYS[route.adapter],))
            self.instances[name] = ProcessAgentHost(**kwargs)
        self.runtime_paths = tuple(
            dict.fromkeys(p for host in self.instances.values() for p in host.runtime_paths)
        )

    @staticmethod
    def _credential_name(adapter, source):
        # Existing Claude gateways can require a bearer token instead of x-api-key.
        if (
            adapter == "claude"
            and not source.get("ANTHROPIC_API_KEY")
            and source.get("ANTHROPIC_AUTH_TOKEN")
        ):
            if not source.get("ANTHROPIC_BASE_URL"):
                raise ValueError("ANTHROPIC_AUTH_TOKEN requires the Claude gateway ANTHROPIC_BASE_URL")
            return "ANTHROPIC_AUTH_TOKEN"
        return KEYS[adapter]

    def environment(self, source):
        env = {}
        for route in self.routes.values():
            if route.auth == "subscription":
                route.check_login()
                continue
            key = self._credential_name(route.adapter, source)
            value = source.get(key)
            if (
                not value
                or not value.strip()
                or not value.isascii()
                or any(ord(c) <= 32 or ord(c) >= 127 for c in value)
            ):
                raise ValueError(f"missing or invalid Host credential {key}")
            env[key] = value
            if route.adapter == "claude" and source.get("ANTHROPIC_BASE_URL"):
                from .provider_relay import validate_provider_connection

                validate_provider_connection(source["ANTHROPIC_BASE_URL"], {key: value})
                env["ANTHROPIC_BASE_URL"] = source["ANTHROPIC_BASE_URL"]
        return env

    def _env(self, model, env):
        if self.route(model).auth == "subscription":
            return {}
        adapter = self.route(model).adapter
        key = self._credential_name(adapter, env)
        names = (key, "ANTHROPIC_BASE_URL") if adapter == "claude" else (key,)
        return {name: env[name] for name in names if name in env}

    def route(self, model):
        if model not in self.routes:
            raise ValueError(f"unregistered agent model: {model}")
        return self.routes[model]

    def identity(self, model):
        runtime = self.route(model).adapter
        if self.route(model).auth == "subscription":
            return runtime + "-subscription-bwrap/1", "agent-" + runtime + "-subscription/1"
        return VERSIONS[runtime], PROFILES[runtime]

    def codex_review(self):
        """Read local hints only. A stale or absent cache cannot deny access."""
        routes = [r for r in self.routes.values() if r.adapter == "codex" and r.auth == "subscription"]
        if not routes:
            return {}
        slugs = set()
        root = Path.home() / ".codex"
        cache = root / "models_cache.json"
        if all(r.login_file == root / "auth.json" for r in routes):
            try:
                if not cache.is_symlink() and cache.is_file() and cache.stat().st_size <= 4 * 1024 * 1024:
                    data = json.loads(cache.read_bytes())
                    if isinstance(data, dict) and isinstance(data.get("models"), list):
                        slugs = {m["slug"] for m in data["models"]
                                 if isinstance(m, dict) and isinstance(m.get("slug"), str)}
            except (ValueError, OSError, RecursionError):
                pass
        command = shutil.which("codex")
        return {r.model: {
            "local_catalog": ("listed" if r.model in slugs else "not_listed") if slugs else "unknown",
            "matches_path_cli": Path(command).resolve() == r.executable if command else None,
        } for r in routes}

    def preflight(self, *, model, provider_environment):
        if self.path.read_bytes() != self.content:
            raise AgentHostError("agent configuration changed after loading")
        try:
            self.plan.network.check_current()
        except (ValueError, OSError):
            raise AgentHostError("network.yaml changed or disappeared after loading. Inspect again.") from None
        if "claude" in self.plan.api_proxies:
            from .provider_relay import validate_proxy_target
            validate_proxy_target(provider_environment.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com"))
        self.route(model)
        self.environment(provider_environment)
        checked = {}
        for name, instance in self.instances.items():
            instance.preflight(model=name, provider_environment=self._env(name, provider_environment))
            route = self.routes[name]
            if route.adapter == "codex":
                if route.executable not in checked:
                    checked[route.executable] = codex_tools.probe(self.bwrap_path, route)
                self.codex_tools[name] = checked[route.executable]

    def resolve_context_window(self, model, memory, provider_environment=None):
        route = self.route(model)
        if route.adapter == "claude" and route.auth == "api":
            return self.instances[model].resolve_context_window(
                model, memory, self._env(model, provider_environment or {})
            )
        return {
            "model": model,
            "cc_context_tokens": route.context_tokens or DEFAULT_WORKING_TOKENS,
            "cc_window_source": "profile_config" if route.context_tokens else "framework_fallback",
            "provider_context_tokens": None,
            "provider_input_tokens": None,
            "auto_compact_tokens": None,
            "cc_1m_requested": False,
            "metadata_status": "local_configuration",
            "cc_environment": {},
            "window_warnings": [] if route.context_tokens else ["runtime_window_unverified"],
        }

    def start(self, request, **kwargs):
        model = request.required_model_identity
        kwargs["provider_environment"] = self._env(model, kwargs["provider_environment"])
        return self.instances[model].start(request, **kwargs)

    def poll(self, handle):
        return self.instances[handle.model].poll(handle)

    def cancel(self, handle):
        return self.instances[handle.model].cancel(handle)

    def cleanup(self, handle):
        return self.instances[handle.model].cleanup(handle)

    def service_tools(self):
        # Every active server must be serviced even when an earlier one progressed.
        serviced = [instance.service_tools() for instance in self.instances.values()]
        return any(serviced)

    def close_diagnostics(self):
        closed = [instance.close_diagnostics() for instance in self.instances.values()]
        return all(closed)
