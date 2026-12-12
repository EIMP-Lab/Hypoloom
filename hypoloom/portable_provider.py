"""Host-side Responses and Gemini wire contracts for isolated CLI processes.

Only the Host knows the actual provider key. Prices are operator-supplied USD
per million tokens. Missing usage never becomes a free successful invocation.
"""

from __future__ import annotations

import json
from decimal import Decimal
from urllib.parse import urlsplit

from .agent_runtime import KEYS
from .provider_observation import summarize_exchanges


class StreamUsage:
    """Observe only terminal provider usage. Cached input is included in prompt counts."""

    def __init__(self, adapter):
        self.adapter = adapter
        self.pending = b""
        self.usage = None
        self.models = set()
        self.complete = False
        self.invalid = False

    def feed(self, chunk):
        *lines, self.pending = (self.pending + chunk).split(b"\n")
        for line in lines:
            if not line.startswith(b"data:"):
                continue
            value = line[5:].strip()
            if value == b"[DONE]":
                continue
            try:
                self.event(json.loads(value))
            except (AttributeError, KeyError, ValueError, TypeError):
                self.invalid = True

    def event(self, message):
        if message.get("error"):
            self.invalid = True
        if self.adapter == "codex":
            if message.get("type") != "response.completed":
                return
            response = message["response"]
            if self.complete or response.get("status") != "completed":
                self.invalid = True
            self.complete = True
            model = response.get("model")
            usage = response["usage"]
            total_in, out = usage["input_tokens"], usage["output_tokens"]
            cached = (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)
            total = usage["total_tokens"]
        else:
            candidates = message.get("candidates") or []
            if any(c.get("finishReason") == "STOP" for c in candidates):
                self.complete = True
            # Intermediate Gemini snapshots need not include all billable
            # categories. Only accept usage at or after the terminal chunk.
            if not self.complete or "usageMetadata" not in message:
                return
            model = message.get("modelVersion")
            usage = message["usageMetadata"]
            total_in = usage["promptTokenCount"]
            cached = usage.get("cachedContentTokenCount", 0)
            total = usage.get("totalTokenCount")
            if total is None:
                return
            # Includes billed thought tokens, even when the CLI omits them from its reply.
            out = total - total_in
        if model and isinstance(model, str):
            self.models.add(model)
        if (
            any(type(x) is not int or x < 0 for x in (total_in, out, cached, total))
            or total_in < cached
            or total_in + out != total
            or not total
        ):
            self.invalid = True
            return
        self.usage = {
            "input_tokens": total_in - cached,
            "output_tokens": out,
            "cache_read_input_tokens": cached,
            "cache_creation_input_tokens": 0,
        }

    def finish(self):
        valid = self.complete and self.usage is not None and not self.invalid
        return {
            "message_complete": valid,
            "usage_valid": valid,
            "usage": self.usage or {},
            "served_models": sorted(self.models),
            "stop_reason": "end_turn" if valid else None,
        }


class PortableProtocol:
    def __init__(self, route, budget, effort):
        self.route = route
        self.budget = budget
        self.effort = effort
        self.spent = Decimal(0)
        self.unmeasured = False
        self.codex = route.adapter == "codex"
        self.endpoint = (
            "https://api.openai.com" if self.codex else "https://generativelanguage.googleapis.com"
        )
        self.path = (
            "/v1/responses" if self.codex else f"/v1beta/models/{route.model}:streamGenerateContent?alt=sse"
        )

    def connection(self, environment):
        key = KEYS[self.route.adapter]
        secret = environment.get(key)
        if (
            not secret
            or set(environment) != {key}
            or not secret.isascii()
            or any(ord(c) <= 32 or ord(c) >= 127 for c in secret)
        ):
            raise ValueError(f"expected a single Host credential {key}")
        return urlsplit(self.endpoint), {key: secret}

    def headers(self, credentials):
        key = credentials[KEYS[self.route.adapter]]
        return {"Authorization": "Bearer " + key} if self.codex else {"x-goog-api-key": key}

    def parameters(self, document):
        """Allowlist observed settings. A UI selector is not proof of wire effort."""
        config = document.get("generationConfig") or {}
        reasoning = document.get("reasoning") if self.codex else config.get("thinkingConfig")
        effort = (reasoning or {}).get("effort" if self.codex else "thinkingLevel")
        maximum = document.get("max_output_tokens") if self.codex else config.get("maxOutputTokens")
        if maximum is not None and (type(maximum) is not int or maximum <= 0):
            raise ValueError("invalid maximum output tokens")
        return {
            "model": self.route.model,
            "max_tokens": maximum,
            "effort": effort.lower()
            if isinstance(effort, str)
            and effort.lower() in {"minimal", "low", "medium", "high", "xhigh", "max"}
            else None,
            "thinking_sent": reasoning is not None,
        }

    def request(self, document):
        """Advertise only the MCP servers created for this attempt.

        Both CLIs also offer built-in command, delegation and remote search
        tools. They have no part in the frozen stage's capability profile.
        """
        names = (
            "mcp__workspace",
            "mcp__host_tools",
            "mcp__verifier_output",
            "mcp__host-tools",
            "mcp__verifier-output",
        )
        tools = document.get("tools", [])
        if not isinstance(tools, list):
            raise TypeError("invalid tool declarations")
        if self.codex:
            if document.get("model") != self.route.model or document.get("stream") is not True:
                raise ValueError("Responses model or stream mismatch")
            if self.effort and (document.get("reasoning") or {}).get("effort") != self.effort:
                raise ValueError("Responses effort mismatch")
            selected = [
                tool
                for tool in tools
                if tool.get("type") in {"namespace", "function"}
                and any(
                    tool.get("name") == prefix or tool.get("name", "").startswith(prefix + "__")
                    for prefix in names
                )
            ]
        else:
            if not isinstance(document.get("contents"), list) or "model" in document:
                raise ValueError("invalid Gemini request")
            declarations = [
                d
                for tool in tools
                for d in tool.get("functionDeclarations", [])
                if d.get("name") == "call_mcp_tool"
            ]
            selected = [{"functionDeclarations": declarations}] if declarations else []
        if not selected:
            raise ValueError("no scoped MCP tools advertised")
        document["tools"] = selected
        return json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()

    def charge(self, usage):
        return (
            sum(
                rate * usage[name]
                for rate, name in zip(
                    self.route.prices, ("input_tokens", "cache_read_input_tokens", "output_tokens")
                )
            )
            / 1000000
        )

    def record(self, data):
        if data.get("upstream_status") == 200:
            if data.get("message_complete") and data.get("response_body_complete"):
                self.spent += self.charge(data["usage"])
            else:
                self.unmeasured = True

    def exhausted(self):
        return self.unmeasured or (
            self.budget.max_cost is not None and self.spent >= Decimal(self.budget.max_cost)
        )

    def normalize(self, output, exchanges):
        """Translate a validated CLI completion to the shared Host result envelope."""
        result = json.loads(output)
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("final"), str)
            or result.get("adapter") != self.route.adapter
        ):
            raise ValueError("invalid CLI completion")
        usage = summarize_exchanges(exchanges or [])
        turns = usage["completed_requests"]
        if (
            not turns
            or usage["unmeasured_requests"]
            or self.unmeasured
            or any(row.get("requested_model") != self.route.model for row in exchanges)
        ):
            raise ValueError("incomplete provider usage")
        return json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": result["final"],
                "num_turns": turns,
                "usage": usage,
                "modelUsage": {self.route.model: {}},
                "total_cost_usd": format(self.charge(usage), "f"),
            }
        ).encode()
