"""Shared, private Host proxy settings. No credentials or CLI environment passthrough."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

ADAPTERS = ("claude", "codex", "antigravity")
DEFAULT_SUBSCRIPTION_PROXY_MODE = "domain"
HOST_PROXY_ENV = "HYPOLOOM_INTERACTIVE_PROXY"


def loopback(value, location="subscription_proxy_url"):
    match = isinstance(value, str) and re.fullmatch(
        r"http://(127\.0\.0\.1|\[::1\]):([1-9][0-9]{0,4})/?", value
    )
    if not match or int(match[2]) > 65535:
        raise ValueError(f"{location} requires http://127.0.0.1:PORT or http://[::1]:PORT")
    return match[1].strip("[]"), int(match[2])


def origin(endpoint):
    host, port = endpoint
    return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"


def interactive_proxy():
    """Prefer HTTPS settings. Ignore credentials and remote origins even in a preview."""
    for keys in ((HOST_PROXY_ENV,), ("HTTPS_PROXY", "https_proxy"), ("HTTP_PROXY", "http_proxy")):
        values = [os.environ[key] for key in keys if os.environ.get(key)]
        if values:
            try:
                endpoints = {loopback(value) for value in values}
            except ValueError:
                return None
            return endpoints.pop() if len(endpoints) == 1 else None
    return None


def local_network(registry):
    for parent in Path(registry).parents:
        if parent.name == ".local":
            path = parent / "network.yaml"
            return path if path.exists() or path.is_symlink() else None
    return None


def _mode(value):
    if value not in ("domain", "ip"):
        raise ValueError("network.yaml proxy mode must be domain or ip")
    return value


@dataclass(frozen=True)
class Proxy:
    endpoint: tuple[str, int]
    mode: str
    source: str


class NetworkConfig:
    def __init__(self, path=None):
        self.path = Path(path).absolute() if path else None
        self.content = None
        self.default = None
        self.overrides = {}
        self.api = ()
        if self.path is None:
            return
        import yaml

        from .profile_admission import _UniqueKeyLoader

        try:
            if self.path.is_symlink() or not self.path.is_file() or self.path.stat().st_size > 16384:
                raise ValueError
            self.content = self.path.read_bytes()
            doc = yaml.load(self.content.decode("utf-8"), Loader=_UniqueKeyLoader)
        except (OSError, ValueError, yaml.YAMLError, RecursionError):
            raise ValueError("Cannot read network.yaml. Check the path, size and YAML keys.") from None
        if not isinstance(doc, dict) or set(doc) != {"proxy"}:
            raise ValueError("network.yaml requires a proxy object")
        cfg = doc["proxy"]
        if (not isinstance(cfg, dict) or set(cfg) - {"enabled", "url", "mode", "providers", "api"}
                or type(cfg.get("enabled", True)) is not bool):
            raise ValueError("Invalid network.yaml proxy settings")
        if not cfg.get("enabled", True):
            return
        mode = _mode(cfg.get("mode", DEFAULT_SUBSCRIPTION_PROXY_MODE))
        if cfg.get("url") == "auto":
            endpoint = interactive_proxy()
            if endpoint is None:
                raise ValueError("network.yaml proxy.url auto requires one unambiguous loopback HTTP proxy")
            self.default = Proxy(endpoint, mode, "environment")
        else:
            self.default = Proxy(loopback(cfg.get("url"), "network.yaml proxy.url"), mode, "shared")
        providers = cfg.get("providers", {})
        api = cfg.get("api", [])
        if (not isinstance(providers, dict) or set(providers) - set(ADAPTERS)
                or not isinstance(api, list) or any(key not in ADAPTERS for key in api)
                or len(api) != len(set(api))):
            raise ValueError("Invalid network.yaml proxy.providers or proxy.api selection")
        self.api = tuple(api)
        for key, value in providers.items():
            if value == "inherit":
                continue
            if value == "direct":
                self.overrides[key] = None
                continue
            if not isinstance(value, dict) or not value or set(value) - {"url", "mode"}:
                raise ValueError(f"Invalid network.yaml proxy.providers.{key}")
            endpoint = (loopback(value["url"], f"network.yaml proxy.providers.{key}.url")
                        if "url" in value else self.default.endpoint)
            self.overrides[key] = Proxy(endpoint, _mode(value.get("mode", mode)), "provider")

    def for_provider(self, key, auth):
        if auth == "api" and key not in self.api:
            return None
        choice = self.overrides.get(key, self.default)
        if choice and auth == "api" and choice.mode != "domain":
            raise ValueError("Proxied API connections require domain mode for HTTPS verification")
        return choice

    def check_current(self):
        if self.path and (self.path.is_symlink() or not self.path.is_file()
                          or self.path.stat().st_size != len(self.content) or self.path.read_bytes() != self.content):
            raise ValueError("network.yaml changed after loading. Inspect again.")


def profile_proxy(path):
    """An explicit proxy_url: inherit in private YAML shares only the local endpoint."""
    root = Path(path).parent
    if root.parent.name != "local" or root.parent.parent.name != "profiles":
        raise ValueError("Inherited proxy requires a private profiles/local Profile")
    cfg = NetworkConfig(root.parents[2] / ".local" / "network.yaml")
    if cfg.default is None:
        raise ValueError("Inherited proxy requires an enabled network.yaml proxy")
    return origin(cfg.default.endpoint)
