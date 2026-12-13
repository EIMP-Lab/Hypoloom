"""Review one exact pause or resume, with the same checks as the CLI skill."""
from __future__ import annotations

import asyncio

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Static

from .research_control import ERRORS, apply_review, review
from .ui_i18n import format_local_time, tr


def title(action, legacy):
    if legacy:
        return tr("Resume exploration") if action == "resume" else tr("Pause exploration")
    return tr("Resume research") if action == "resume" else tr("Pause research")


def blocked_message(result):
    messages = {
        "credentials_unavailable": "Check your original sign-in or credentials.",
        "provider_waiting_operator": "Review provider recovery with p.",
        "subscription_quota_exhausted": "Check subscription quota before resuming.",
        "proxy_unavailable": "Check the configured proxy listener.",
        "gpu_unavailable": "Check the selected GPUs and their pool.",
        "independent_operator_holds": "Use scoped controls for individually paused experts.",
        "original_bundle_unavailable": "The original runtime could not be verified.",
        "stale_status": "Refresh and review the latest run.",
        "review_changed": "Refresh and review the latest run.",
        "host_offline": "The Host is offline.",
        "dispatch_error": "Check the Host dispatch error.",
    }
    reasons = result.get("blockers") or [result.get("reason") or result["status"]]
    return tr("Cannot proceed · {0}", " ".join(tr(messages.get(key, key)) for key in reasons))


def description(item):
    lines = [item["run_id"], item["state_root"]]
    if item.get("provider"):
        lines.append(f'{item["provider"]} · {item.get("auth") or "—"}')
    lines.append(tr("Recorded outcomes {0} · open attempts {1}", item["outcomes"], item["open_attempts"]))
    if item["remaining_seconds"] is not None:
        lines.append(tr("Research time left {0} h", f'{max(0, item["remaining_seconds"]) / 3600:.2f}'))
    tokens = item.get("tokens") or {}
    if tokens.get("charged_or_reserved") is not None:
        lines.append(tr("Tokens used or reserved {0}", f'{tokens["charged_or_reserved"]:,}'))
    if item.get("since") is not None:
        lines.append(tr("Paused since {0}", format_local_time(item["since"])))
    lines.append("")
    if item["mode"] == "legacy":
        lines.append(tr("Older Host. This controls new exploration only. Model calls and the research clock can continue."))
    elif item.get("action") == "pause":
        lines.append(tr("Stop new dispatch and freeze research time. Running agents and experiments can finish and still use quota."))
    elif item["requested"]:
        lines.append(tr("Continue this run with its original configuration. Other holds stay in effect."))
        if item["host"] == "offline":
            lines.append(tr("Host offline. Confirmation also starts the original managed Host and checks it before resuming."))
        checks = item["checks"]
        if "credentials" in checks:
            lines.append(tr("Local credentials checked. Weekly quota and remote login validity are unverified."))
        if "proxies" in checks:
            lines.append(tr("Reachable proxies {0}", len(checks["proxies"])))
        if checks.get("provider") and checks["provider"] != "ready":
            lines.append(tr("Provider state · {0}", checks["provider"]))
        if checks.get("gpu_selection_paused"):
            lines.append(tr("GPU dispatch will remain paused."))
        if "gpu_count" in checks:
            lines.append(tr("Selected GPUs {0}", checks["gpu_count"]))
    return "\n".join(lines)


class ResearchControlScreen(ModalScreen):
    BINDINGS = [("escape", "close", "Keep monitoring")]
    DEFAULT_CSS = """
    ResearchControlScreen { align: center middle; background: $background 70%; }
    #research-form { width: 90%; max-width: 92; height: 85%; max-height: 26;
        border: round #70e1c1; padding: 1 2; background: $surface; }
    #research-scroll { height: 1fr; }
    #research-form Static { height: auto; margin-bottom: 1; }
    #research-status { color: #ffce85; }
    #research-actions { height: auto; }
    #research-actions Button { width: 1fr; min-width: 8; }
    """

    def __init__(self, action, draft):
        super().__init__()
        self.action = action
        self.draft = draft
        self.item = None
        self.busy = False
        self.summary = Static("", markup=False)
        self.message = Static(tr("Checking the run and its Host…"), markup=False, id="research-status")
        self.confirm = Button(tr("Confirm"), id="research-confirm", variant="primary", disabled=True)

    def compose(self) -> ComposeResult:
        with Vertical(id="research-form"):
            with VerticalScroll(id="research-scroll"):
                yield self.summary
                yield self.message
            with Horizontal(id="research-actions"):
                yield Button(tr("Keep monitoring"), id="research-close")
                yield self.confirm

    async def on_mount(self):
        self.query_one("#research-close", Button).focus()
        try:
            pending = self.draft.get("pending")
            self.item = pending or await asyncio.to_thread(review, self.app.state_root, self.app.run_id, self.action)
            self.summary.update(description(self.item))
        except ERRORS:
            self.message.update(tr("Run check failed. Refresh and review again."))
            return
        if self.item["status"] != "ready_for_review":
            self.message.update(blocked_message(self.item))
            return
        self.confirm.label = tr("Retry same request") if pending else title(self.action, self.item["mode"] == "legacy")
        self.message.update(tr("Previous Host reply was not confirmed. Retry sends the same request.") if pending else "")
        self.confirm.disabled = False

    def update_status(self, status):
        if (self.item and not self.busy and not self.confirm.disabled and not self.draft.get("pending")
                and status.get("run_revision", 0) > self.item["revision"]):
            self.confirm.disabled = True
            self.message.update(tr("The run changed. Close and reopen this form to review its current state."))

    async def on_button_pressed(self, event):
        event.stop()
        if event.button.id == "research-close":
            self.action_close()
            return
        if self.busy or self.confirm.disabled or event.button is not self.confirm:
            return
        self.draft["pending"] = self.item
        self.busy = self.confirm.disabled = True
        self.message.update(tr("Resuming research…") if self.item["action"] == "resume"
                            else tr("Waiting for the Host reply…"))
        try:
            result = await asyncio.to_thread(apply_review, self.item)
        except ERRORS:
            result = {"status": "unknown"}
        finally:
            self.busy = False
        self.app.action_refresh()
        if result["status"] == "unknown":
            self.message.update(tr("Previous Host reply was not confirmed. Retry sends the same request."))
            self.confirm.label = tr("Retry same request")
            self.confirm.disabled = False
            return
        self.draft.pop("pending", None)
        if result["status"] == "accepted":
            self.app.notify(tr("Host accepted the request. Refreshing research status."))
            self.dismiss()
        else:
            self.message.update(blocked_message(result))

    def action_close(self):
        if not self.busy and self.is_mounted and self.app.screen is self:
            self.dismiss()
