"""Token efficiency never weakens evidence, validation or accounting boundaries."""
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import time

import pytest

from hypoloom import native_output, portable_cli
from hypoloom.agent_budget import fold_agent_attempts, stage_token_budget, validate_stage_tokens
from hypoloom.claude_agent_host import _instruction, _native_candidate_check, _output_schema, _prompt
from hypoloom.domain import AgentCommand
from hypoloom.fake_agent import default_request
from hypoloom.input_views import prior_response_view, verification_focus
from hypoloom.observer_scope import attempt_scopes
from hypoloom.observer_summary import _logical_stages, _stage_accounting, research_efficiency
from hypoloom.subscription_runtime import subscription_failure
from hypoloom.verification_contract import apply_probe_edits, context, probe_repair_plan
from test_expert_roster import bindings as bindings, preview, roster_source
from test_verification_recovery import embedded, review_request
from test_verifier_submission import _prepare, _stop


def _attempt(adapter="antigravity", *, ident="one", state="CLOSED", error="sign_in"):
    request = {"command": "VERIFY_IMPLEMENTATION", "command_id": "inspect-1", "role": "verifier",
               "required_adapter_version": f"{adapter}-subscription-bwrap/1",
               "budget": {"max_tokens": 1000, "max_turns": 5, "token_enforcement_mode": "observe"}}
    packet = {"subscription_failure": error, "code": "subscription_login_timeout", "exit_code": 1}
    diagnostics = subscription_failure(json.dumps(packet), SimpleNamespace(adapter=adapter))
    observation = {"request": request, "diagnostics": diagnostics, "failure_stage": "provider_admission",
                   "failure_code": diagnostics.get("subscription_client_error", {}).get("code", "nonzero_exit")}
    return ({"attempt_id": ident, "state": state, "started_at": 1, "ended_at": 2,
             "terminal_reason": "FAILED", "kind": "AGENT", "observation": observation}, observation, request)


def _charge(attempt):
    row, observation, _ = attempt
    return fold_agent_attempts([{**row, "observation_json": json.dumps(observation)}])[0]


@pytest.mark.parametrize("adapter", ["antigravity", "codex", "claude"])
def test_only_proven_subscription_preflight_is_free(adapter):
    attempt = _attempt(adapter)
    charge = _charge(attempt)
    assert (charge.source, charge.tokens, charge.turns, charge.cost) == ("pre_model", 0, 0, None)
    assert research_efficiency([attempt], {}, 1)["measured_usage"] == {"pre_model_attempts": 1}
    assert _charge(_attempt(adapter, state="OPEN")).source == "declared"
    assert _charge(_attempt(adapter, error="client_exit")).tokens == 1000
    _, obs, request = attempt
    obs["diagnostics"]["provider_observed_usage"] = {"total_tokens": 1500}
    assert _charge(attempt).tokens == 1500
    del obs["diagnostics"]["provider_observed_usage"]
    request["required_adapter_version"] = "api"
    assert _charge(attempt).tokens == 1000
    request["required_adapter_version"] = f"{adapter}-subscription-bwrap/1"
    obs["response"] = {"token_usage": {"total_tokens": 71}, "turn_count": 2}
    assert _charge(attempt).tokens == 71


def test_stage_metrics_split_preflight_actual_usage_and_reservations(tmp_path):
    opened = _attempt(state="OPEN", ident="open")
    unknown = _attempt(error="client_exit", ident="unknown")
    used = _attempt(ident="used")
    used[1]["response"] = {"token_usage": {"total_tokens": 1002}, "turn_count": 1}
    used[2]["command_id"] = "review-1"
    attempts = [_attempt(), unknown, opened, used]
    commands = [{"command_id": f"{phase}-1", "request": {"implementation_verification": {"phase": phase}}}
                for phase in ("review", "inspect")]
    scopes = attempt_scopes([a[0] for a in attempts], commands, include_run_group=True)
    stages = _logical_stages(attempts, 3, tmp_path, "test", scopes=scopes)
    inspect, review = _stage_accounting(stages)
    assert inspect["subkind"] == "inspect" and review["subkind"] == "review"
    assert inspect["efficiency"] == {"pre_model_attempts": 1, "reported_attempts": 0,
        "open_reserved_tokens": 1000, "unknown_closed_reserved_tokens": 1000, "over_target_attempts": 0}
    assert inspect["accounting"]["reserved_tokens"] == 2000
    assert review["efficiency"]["over_target_attempts"] == review["efficiency"]["reported_attempts"] == 1
    assert review["accounting"]["reported_tokens"] == 1002


@pytest.mark.parametrize("invalid", [None, [], {"VERIFY_IMPLEMENTATION.other": 5},
                                     {"GROUNDING": False}, {"GROUNDING": 0}, {"LEADER": 2.5}])
def test_invalid_stage_targets_rejected(invalid):
    with pytest.raises(ValueError, match="stage_tokens"):
        validate_stage_tokens({"stage_tokens": invalid})


@pytest.mark.parametrize("mode", ["observe", "enforce"])
def test_stage_target_survives_admission_and_cannot_raise_invocation_limit(bindings, mode):
    source = roster_source(2)
    limits = {"VERIFY_IMPLEMENTATION": 80, "VERIFY_IMPLEMENTATION.review": 50, "LEADER": 1000}
    source["methodology"]["budget"]["stage_tokens"] = limits
    source["methodology"]["budget"]["agent_invocation"]["token_enforcement_mode"] = mode
    report = preview(source, bindings)
    assert report.admitted, report.blockers
    profile = report.create_run_payload["research_contract"]["budget"]
    assert profile["stage_tokens"] == limits
    req, _ = review_request(version=48)
    base = replace(req.budget, max_tokens=90, token_enforcement_mode=mode)
    assert stage_token_budget(profile, req.command, req.input_artifacts, base) == replace(base, max_tokens=50)
    assert stage_token_budget(profile, req.command, (), base) == replace(base, max_tokens=80)
    assert stage_token_budget(profile, AgentCommand.LEADER, (), base) is base
    assert stage_token_budget({}, req.command, req.input_artifacts, base) is base
    source["methodology"]["budget"]["stage_tokens"]["LEADER"] = -1
    assert not preview(source, bindings).admitted


def _failed_probe(**overrides):
    request, report = review_request(version=48)
    ctx = context(request)
    ctx["probe_attempt_id"] = ctx["probe_evidence"]["attempt_id"]
    ctx["probe_evidence"]["terminal_reason"] = "FAILED"
    ctx.update(overrides)
    report.pop("task_kind")
    report["supporting_refs"] = ["R1"]
    return replace(request, input_artifacts=(embedded(request.input_artifacts[0].ref, ctx),)), report


def test_only_bound_failed_probes_advertise_edits():
    request, _ = _failed_probe()
    plan = probe_repair_plan(request)
    assert plan and probe_repair_plan(replace(request, schema_version=47)) is None
    focus = verification_focus(context(request))
    assert focus["failed_or_missing"] == [c["id"] for c in plan["checks"]]
    for fields in ({"probe_attempt_id": "other"}, {"probe_report_ref": None}, {"probe_repairs_remaining": 0},
                   {"probe_actions": {"author_entrypoint": True}}, {"probe_actions": {"repeated_fixtures": ["old"]}},
                   {"probe_evidence": {"usable": True, "attempt_id": "failed-probe"}}):
        assert probe_repair_plan(_failed_probe(**fields)[0]) is None


def test_amendment_guidance_only_for_supported_verifier_tools():
    request, _ = _failed_probe()
    assert "offers amendment" in _instruction(request, tool_workspace=True)
    assert "offers amendment" not in _instruction(request, tool_workspace=False)
    assert "submit_review" not in _instruction(replace(request, schema_version=38), tool_workspace=True)
    other = replace(default_request(AgentCommand.EXPERIMENT_EXECUTION), schema_version=48)
    assert "submit_review" not in _instruction(other, tool_workspace=True)


def test_exact_edits_cannot_remove_checks_override_timeout_or_target_external_files():
    path = "verification/probe.py"
    plan = {"files": {path: "aaa"}, "argv": ["python", path], "checks": [{"id": "x"}], "timeout_seconds": 5}
    edit = {"path": path, "old": "aaa", "new": "ok"}
    patch = {"edits": [edit, {**edit, "old": "ok", "new": "final"}]}
    assert apply_probe_edits(plan, patch) == {**plan, "files": {path: "final"}}
    assert plan["files"][path] == "aaa"
    for invalid in ({"edits": []}, {"edits": [edit] * 65}, {**patch, "checks": []}, {**patch, "timeout_seconds": 6},
                    *({"edits": [{**edit, **changes}]} for changes in ({"path": "external.py"}, {"old": "aa"},
                         {"old": "absent"}, {"old": ""}, {"new": "aaa"}, {"new": "x" * 262145}))):
        with pytest.raises(ValueError, match="probe"):
            apply_probe_edits(plan, invalid)
    with pytest.raises(ValueError, match="current probe plan"):
        apply_probe_edits(None, patch)


def _validator(tmp_path, request):
    return native_output.NativeOutputValidator(tmp_path / "output.sock",
        output_schema=_output_schema(request, tool_workspace=True), session_id="review-session",
        max_failed_validations=3, max_request_bytes=1024 * 1024, deadline_at=time.monotonic() + 20,
        structured_submission=True, compact_review=True, verdict_scoped_review=True, review_edits=True,
        probe_repair_plan=probe_repair_plan(request), candidate_check=_native_candidate_check(request, None))


def test_review_patch_revalidates_schema_and_syntax_then_requires_stop(tmp_path):
    request, report = _failed_probe()
    server = _validator(tmp_path, request)
    path = "verification/probe.py"
    old = context(request)["probe_plan"]["files"][path]
    edit = {"path": path, "old": old, "new": report["probe"]["files"][path]}
    try:
        invalid = _prepare(server, {**report, "probe": {"edits": [{**edit, "new": "def broken("}]}})
        assert not invalid["prepared"] and "amend_rejection=1" in invalid["error"]
        wrong = _prepare(server, {"amend_rejection": 1, "probe": {"edits": [edit]}, "summary": 0})
        assert "amend_rejection=2" in wrong["error"] and wrong["remaining_corrections"] == 1
        repaired = _prepare(server, {"amend_rejection": 2, "summary": report["summary"]})
        assert repaired["prepared"], repaired
        assert not server.snapshot()["accepted"]
        assert _stop(server) == {}
        stored = json.loads(server.accepted_text())["typed_candidate"]
        assert stored == {"task_kind": "VERIFY_IMPLEMENTATION", **report}
        assert server.snapshot()["rejected_count"] == 2
        assert not _prepare(server, {"amend_rejection": 2, "summary": "stale"})["prepared"]
    finally:
        server.close()


def test_full_probe_replacement_still_accepts_changed_timeout(tmp_path):
    request, report = _failed_probe()
    server = _validator(tmp_path, request)
    try:
        report["probe"]["timeout_seconds"] = 45 if report["probe"]["timeout_seconds"] != 45 else 55
        assert _prepare(server, report)["prepared"]
        assert _stop(server) == {}
        assert json.loads(server.accepted_text())["typed_candidate"]["probe"] == report["probe"]
    finally:
        server.close()


def test_standalone_tool_advertises_and_delivers_amendment(tmp_path):
    request, report = _failed_probe()
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps(_output_schema(request, tool_workspace=True)))
    server = _validator(tmp_path, request)
    try:
        path = "verification/probe.py"
        old = context(request)["probe_plan"]["files"][path]
        probe = {"edits": [{"path": path, "old": old, "new": report["probe"]["files"][path]}]}
        calls = [{"method": "tools/list"}]
        for value in ({**report, "probe": probe, "summary": ""}, {"amend_rejection": 1, "summary": "Repaired import."}):
            calls.append({"method": "tools/call", "params": {"name": "submit_review", "arguments": value}})
        payload = "".join(json.dumps({"id": i, "jsonrpc": "2.0", **call}) + "\n" for i, call in enumerate(calls))
        result = subprocess.run([sys.executable, str(Path(native_output.__file__)), "--review-tool",
            "--socket", str(server.socket_path), "--output-schema", str(schema), "--session-id", "review-session",
            "--max-bytes", "1048576", "--timeout-seconds", "5", "--compact-review", "--verdict-scoped-review",
            "--probe-repair", "--review-edits"], input=payload, text=True, capture_output=True, timeout=10, check=True)
        listing, error, corrected = [json.loads(line)["result"] for line in result.stdout.splitlines()]
        fields = listing["tools"][0]["inputSchema"]["properties"]
        assert "amend_rejection" in fields and "edits" in fields["probe"]["properties"]
        assert error["isError"] and "amend_rejection=1" in error["content"][0]["text"]
        assert not corrected["isError"] and _stop(server) == {}
        assert json.loads(server.accepted_text())["typed_candidate"]["probe"] == report["probe"]
    finally:
        server.close()


def test_portable_correction_keeps_task_and_only_latest_failed_output(tmp_path, monkeypatch):
    prompts = []
    def run(command, **kwargs):
        prompts.append(kwargs["input"].decode())
        return SimpleNamespace(returncode=0)
    def validate(*args, **kwargs):
        return {"reason": f"reason-{len(prompts)}"} if len(prompts) <= 2 else {}
    class Bridge:
        def __init__(self, *args, **kwargs):
            self.base_url = "test"
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
    monkeypatch.setitem(sys.modules, "native_output", SimpleNamespace(call_validator=validate))
    monkeypatch.setitem(sys.modules, "provider_bridge", SimpleNamespace(ProviderBridge=Bridge))
    monkeypatch.setattr(portable_cli, "Path", lambda _: tmp_path)
    monkeypatch.setattr(portable_cli, "configure", lambda *args: ["test"])
    monkeypatch.setattr(portable_cli, "tool_instructions", lambda options: "tools")
    monkeypatch.setattr(portable_cli, "completion", lambda *args: f"draft-{len(prompts)}")
    monkeypatch.setattr(portable_cli.subprocess, "run", run)
    monkeypatch.setattr(sys, "stdin", StringIO("immutable input"))
    portable_cli.run({"path": "/test", "wall": 5, "adapter": "codex", "instructions": "task",
                      "corrections": 2, "max_bytes": 100000, "session": "test"})
    assert len(prompts) == 3 and all(p.startswith("task\ntools\nimmutable input") for p in prompts)
    assert "draft-1" in prompts[1] and "reason-1" in prompts[1]
    assert "draft-2" in prompts[2] and "reason-2" in prompts[2]
    assert "draft-1" not in prompts[2] and "reason-1" not in prompts[2]


def test_workspace_response_preview_keeps_candidate_and_points_to_full_files():
    req = replace(default_request(AgentCommand.EXPERIMENT_EXECUTION), schema_version=48)
    candidate = {"summary": "Preserve the scoring rules", "method": "trial"}
    value = {"command": "EXPERIMENT_DESIGN_IMPLEMENT", "status": "success", "typed_candidate": candidate,
             "proposed_workspace_artifacts": [{"path": "file", "content_base64": "a" * 12000}]}
    item = embedded("previous--response", value)
    req = replace(req, input_artifacts=(item,), immutable_context_refs=(item.ref,))
    manifest = {}
    prompt = _prompt(req, tool_workspace=True, manifest=manifest)
    rendered = json.loads(prompt)["rendered_inputs"][0]
    assert rendered["response_preview"]["typed_candidate"] == candidate
    assert rendered["path"] == "/inputs/0000.txt" and manifest["offloaded_refs"] == [item.ref]
    assert b"a" * 12000 not in prompt and json.loads(item.content_bytes()) == value


def test_prior_hypothesis_view_requires_exact_unambiguous_fact_and_keeps_original():
    req = replace(default_request(AgentCommand.EXPERIMENT_DESIGN_IMPLEMENT), schema_version=48)
    fields = {"title": "actual", "basis": "λ" * 3500}
    proposal = {"command": "HYPOTHESIS_PROPOSAL", "status": "success", "proposed_workspace_artifacts": [],
               "typed_candidate": {"schema_version": 1, "hypotheses": [{"chain_id": "x", "candidate": fields}]}}
    prior = embedded("prior--response", proposal)
    def fact(ref, **values):
        return embedded(ref, {"fact_id": ref, "fact_type": "HypothesisProposed", "payload": {
            "fact_id": ref, "fact_type": "HypothesisProposed", "run_id": req.run_id, **fields, **values}})
    accepted = fact("accepted")
    req = replace(req, input_artifacts=(prior, accepted), immutable_context_refs=(prior.ref, accepted.ref))
    assert prior_response_view(req, prior)["hypotheses"] == [{"chain_id": "x", "candidate_in_fact": "/inputs/0001.txt"}]
    assert prior_response_view(replace(req, input_artifacts=(prior, fact("accepted", title="different"))), prior) is None
    assert prior_response_view(replace(req, input_artifacts=(prior, accepted, fact("also"))), prior) is None
    config = embedded("test--expert-config", {"required_experiment_spec": {
        "evaluator_version": "test", "artifact_requirements": []}})
    req = replace(req, input_artifacts=(*req.input_artifacts, config),
                  immutable_context_refs=(*req.immutable_context_refs, config.ref))
    prompt = json.loads(_prompt(req, tool_workspace=True))
    view = prompt["rendered_inputs"][0]
    assert "response_preview" in view and "content_utf8" not in view and view["path"] == "/inputs/0000.txt"
    assert json.loads(req.input_artifacts[0].content_bytes()) == proposal
    for legacy, tools in ((replace(req, schema_version=47), True), (req, False)):
        item = json.loads(_prompt(legacy, tool_workspace=tools))["rendered_inputs"][0]
        assert json.loads(item["content_utf8"]) == proposal
