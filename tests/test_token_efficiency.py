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
from hypoloom.verification_contract import apply_probe_edits, context, dynamic_review, probe_repair_plan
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
    for before, after, feedback in (("not here", "real", "no match"), ("aa", "ok", "multiple matches"),
                                    ("aaa", "aaa", "unchanged")):
        with pytest.raises(ValueError, match=feedback) as error:
            apply_probe_edits(plan, {"edits": [dict(edit, old=before, new=after)]})
        assert "/probe/edits/0" in str(error.value) and "complete" in str(error.value)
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
        dynamic_review=dynamic_review(request),
        probe_repair_plan=probe_repair_plan(request), candidate_check=_native_candidate_check(request, None))


def test_dynamic_repair_restores_frozen_fields_and_accepts_only_matching_envelope(tmp_path):
    request, report = _failed_probe(dynamic_workflow={})
    server = _validator(tmp_path, request)
    compact = {**report, "probe": {"source": report["probe"]["files"]["verification/probe.py"]}}
    try:
        assert _prepare(server, compact)["prepared"]
        assert _stop(server) == {}
        envelope = json.loads(server.accepted_text())
        assert envelope["typed_candidate"] == {"task_kind": "VERIFY_IMPLEMENTATION", **report}
        assert _prepare(server, envelope)["prepared"]
        assert not _prepare(server, {**envelope, "declared_effects": []})["prepared"]
        assert not _prepare(server, {**compact, "task_kind": "WRONG"})["prepared"]
        assert not _prepare(server, {**compact, "probe": {**compact["probe"], "checks": []}})["prepared"]
    finally:
        server.close()


@pytest.mark.parametrize("stop", [{"probe_repairs_remaining": 0},
                                  {"probe_actions": {"author_entrypoint": True}},
                                  {"probe_actions": {"repeated_fixtures": ["fixture"]}}])
def test_final_dynamic_review_gives_one_consistent_task(stop):
    from hypoloom.verification_contract import instructions, review_schema
    request, _ = _failed_probe(dynamic_workflow={}, **stop)
    text = instructions(request)
    assert "probe_required" not in review_schema(request)["properties"]["verdict"]["enum"]
    assert "Set probe.argv" not in text and "Return an independent Python probe" not in text
    assert "For probe_required" not in text and "Rerun all checks" not in text
    assert "Omit probe" in text and "one ID per row" in text and "resolved_refs" in text
    assert "Successful exit alone is insufficient" in text and "remaining unmeasured paths" in text
    assert "supporting_refs" in text and '{"review_submitted":true}' in text
    assert "within each assertion" in text and "current_probe_logs" in text
    assert "unrelated sound assertions" not in text
    earlier, _ = _failed_probe(dynamic_workflow={})
    assert "Set probe.argv" not in instructions(earlier) and "probe_required" in instructions(earlier)
    assert "A complete probe needs checks" not in instructions(earlier)
    assert "include your repair" in instructions(earlier)
    assert "unrelated sound assertions" in instructions(earlier)


@pytest.mark.parametrize("phase", ["inspect", "review"])
def test_dynamic_sample_paths_and_author_notes_share_the_remaining_verifier_budget(phase, monkeypatch):
    from hypoloom import context_management
    from hypoloom.input_views import INLINE_MEMORY_BYTES
    from hypoloom.verification_contract import instructions
    smoke = {"args": ["--tiny", "2"], "outputs": ["sample/run.json", "best.pt"]}
    args = ["python", "/input/entry.py"]
    notes = "Compare both arms at score_pair.\nCheck 编号."
    req, _ = _failed_probe(dynamic_workflow={}, phase=phase, entrypoint_smoke=smoke, argv=args,
                           implementation_description=notes, environment=[["HIDDEN", "not-for-preview"]])
    req = replace(req, schema_version=51, immutable_context_refs=tuple(i.ref for i in req.input_artifacts))

    def display(request):
        before, manifest = request.to_dict(), {}
        prompt = json.loads(_prompt(request, tool_workspace=True, manifest=manifest))
        view = prompt["rendered_inputs"][0]["reading_view"]
        assert request.to_dict() == before and view["start_here"]
        assert "not-for-preview" not in json.dumps(view)
        assert manifest["inline_input_bytes"] <= manifest["context_policy"]["max_inline_input_bytes"]
        return view, manifest["inline_input_bytes"]

    view, used = display(req)
    assert view["argv"] == args and view["entrypoint_smoke"] == smoke
    assert view["implementation_description"] == notes and notes not in instructions(req)
    assert "file Path" in instructions(req) and "directory" in instructions(req)
    assert "without sample flags" in instructions(req) and "LOCAL test split" in instructions(req)
    if phase == "review":
        assert view["current_probe_files"] == context(req)["probe_plan"]["files"]
    data = context(req)
    def changed(**patch):
        return replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, {**data, **patch}),))
    big = display(changed(implementation_description="图" * INLINE_MEMORY_BYTES))[0]
    assert "implementation_description" not in big and big["entrypoint_smoke"] == smoke
    assert "entrypoint_smoke" not in display(changed(entrypoint_smoke=None))[0]
    policy = context_management.context_policy
    monkeypatch.setattr(context_management, "context_policy", lambda r: {**policy(r), "max_inline_input_bytes": used - 1})
    tight = display(req)[0]
    assert tight["entrypoint_smoke"] == smoke and "implementation_description" not in tight
    assert tight.get("current_probe_files") == view.get("current_probe_files")


def test_dynamic_repair_shows_only_current_exact_bounded_source_and_preserves_page_access(monkeypatch):
    from hypoloom import context_management
    from hypoloom.input_views import PAGE_BYTES
    def display(request):
        request = replace(request, immutable_context_refs=tuple(i.ref for i in request.input_artifacts))
        before = request.to_dict()
        manifest = {}
        prompt = json.loads(_prompt(request, tool_workspace=True, manifest=manifest))
        view = prompt["rendered_inputs"][0]["reading_view"]
        assert view["probe_plan"].startswith("/inputs/") and request.to_dict() == before
        return view.get("current_probe_files"), manifest["inline_input_bytes"]
    request, _ = _failed_probe(dynamic_workflow={})
    files, used = display(request)
    assert files == probe_repair_plan(request)["files"]
    assert display(_failed_probe()[0])[0] is None
    for missing in ({"probe_attempt_id": "older"}, {"probe_repairs_remaining": 0}, {"probe_report_ref": None}):
        assert display(_failed_probe(dynamic_workflow={}, **missing)[0])[0] is None
    larger = context(request)
    larger["probe_plan"]["files"] = {"verification/probe.py": "𠮷" * (PAGE_BYTES // 3)}
    assert display(replace(request, input_artifacts=(embedded(request.input_artifacts[0].ref, larger),)))[0] is None
    policy = context_management.context_policy
    monkeypatch.setattr(context_management, "context_policy", lambda r: {**policy(r), "max_inline_input_bytes": used - 1})
    assert display(request)[0] is None


@pytest.mark.parametrize("verdict", ["inconclusive", "changes_required", "passed"])
def test_dynamic_inspection_pairs_prior_script_with_its_own_later_review(verdict):
    from hypoloom.verification_contract import instructions
    plan = {"experiment_id": "base", "report_ref": "base-script", "phase": "inspect", "verdict": "probe_required"}
    review = {**plan, "phase": "review", "report_ref": "base-decision", "verdict": verdict}
    def render(rows):
        request, _ = _failed_probe(phase="inspect", dynamic_workflow={"previous_probe": "base-script"},
                                   source_delta={"base_experiment_id": "base"}, prior_reports=rows,
                                   probe_plan=None, probe_attempt_id=None, probe_evidence=None)
        original = request.to_dict()
        text = instructions(request)
        assert original == request.to_dict()
        return text
    other = {**review, "experiment_id": "other", "report_ref": "out-of-scope"}
    text = render([plan, review, other])
    assert "read_verification_report" in text and "out-of-scope" not in text
    assert "base-decision" in text and text.index("base-decision") < text.index("base-script")
    assert verdict in text and "rerun" in text
    for rows in ([plan], [review, plan], [plan, other], [review], [plan, {**review, "verdict": "probe_required"}]):
        fallback = render(rows)
        assert "base-decision" not in fallback and "out-of-scope" not in fallback


def test_dynamic_repair_reports_independent_finding_errors_on_the_first_rejection(tmp_path):
    request, report = _failed_probe(dynamic_workflow={})
    server = _validator(tmp_path, request)
    try:
        finding = {"id": "training", "severity": "blocker", "message": "private_text",
                   "evidence_refs": ["R1"], "resolution_condition": "Observe the formal path."}
        first = {**report, "probe": {**report["probe"], "edits": []},
                 "findings": [{"private_key": "untrusted"}, finding],
                 "coverage": {"covered": [{"check_ids": ["training", "losses"]}], "uncovered": []}}
        error = _prepare(server, first)
        assert not error["prepared"] and error["remaining_corrections"] == 2
        message = error["error"]
        assert "edits require" in message and "one ID per row" in message
        assert "followup_of" in message and "null" in message and "severity" in message
        assert "changes_required" in message and "coverage.uncovered" in message
        assert "private_" not in message and "untrusted" not in message
        still_bad = _prepare(server, {"amend_rejection": 1, "probe": report["probe"], "coverage": report["coverage"],
                                      "findings": [{**finding, "followup_of": None}]})
        assert not still_bad["prepared"] and still_bad["remaining_corrections"] == 1
        assert still_bad["error"].count("Proven candidate blockers") == 1
        assert _prepare(server, {"amend_rejection": 2, "findings": report["findings"]})["prepared"]
        assert _stop(server) == {}
        assert json.loads(server.accepted_text())["typed_candidate"]["probe"] == report["probe"]
    finally:
        server.close()


@pytest.mark.parametrize("findings", [None, 1, {"severity": "blocker"}, [None, [], {"severity": "advisory"}]])
def test_invalid_finding_shape_does_not_crash_or_invent_a_blocker(tmp_path, findings):
    request, report = _failed_probe(dynamic_workflow={})
    server = _validator(tmp_path, request)
    try:
        error = _prepare(server, {**report, "findings": findings, "probe": []})
        assert not error["prepared"] and "amend_rejection=1" in error["error"]
        assert "Proven candidate blockers" not in error["error"]
    finally:
        server.close()


def test_incomplete_dynamic_repair_returns_all_missing_fields_and_inherits_the_frozen_plan(tmp_path):
    request, report = _failed_probe(dynamic_workflow={})
    server = _validator(tmp_path, request)
    try:
        incomplete = {k: v for k, v in report.items() if k not in ("probe", "resolved_refs")}
        result = _prepare(server, incomplete)
        assert not result["prepared"] and result["remaining_corrections"] == 2
        message = result["error"]
        assert "resolved_refs" in message and "amend_rejection=1" in message
        assert "probe.edits" in message and "probe.source" in message and "numeric timeout_seconds" not in message
        assert "review_submitted" in message
        change = {"source": report["probe"]["files"]["verification/probe.py"]}
        assert _prepare(server, {"amend_rejection": 1, "probe": change, "resolved_refs": report["resolved_refs"]})["prepared"]
        assert _stop(server) == {}
        assert json.loads(server.accepted_text())["typed_candidate"]["probe"] == report["probe"]
    finally:
        server.close()


def test_final_dynamic_tool_advertises_only_the_null_probe_and_uses_the_same_stop(tmp_path):
    request, report = _failed_probe(dynamic_workflow={}, probe_repairs_remaining=0)
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps(_output_schema(request, tool_workspace=True)))
    server = _validator(tmp_path, request)
    try:
        report.pop("probe")
        report["verdict"] = "inconclusive"
        calls = [{"method": "tools/list"},
                 {"method": "tools/call", "params": {"name": "submit_review", "arguments": report}}]
        result = subprocess.run([sys.executable, str(Path(native_output.__file__)), "--review-tool",
            "--socket", str(server.socket_path), "--output-schema", str(schema), "--session-id", "review-session",
            "--max-bytes", "1048576", "--timeout-seconds", "5", "--compact-review", "--verdict-scoped-review",
            "--review-edits", "--dynamic-review"],
            input="".join(json.dumps({"id": i, "jsonrpc": "2.0", **call}) + "\n" for i, call in enumerate(calls)),
            text=True, capture_output=True, timeout=10, check=True)
        listing, sent = [json.loads(line)["result"] for line in result.stdout.splitlines()]
        fields = listing["tools"][0]["inputSchema"]["properties"]
        assert fields["probe"]["type"] == "null" and "properties" not in fields["probe"]
        assert "probe_required" not in fields["verdict"]["enum"]
        assert not sent["isError"] and _stop(server) == {}
        assert json.loads(server.accepted_text())["typed_candidate"]["probe"] is None
    finally:
        server.close()


def test_amendment_can_retain_a_probe_without_resubmitting_any_source(tmp_path):
    request, report = _failed_probe(dynamic_workflow={})
    server = _validator(tmp_path, request)
    try:
        rejected = _prepare(server, dict(report, summary=""))
        assert not rejected["prepared"]
        assert "Omit probe" in rejected["error"] and "unavailable" not in rejected["error"]
        assert _prepare(server, {"amend_rejection": 1, "summary": report["summary"]})["prepared"]
        assert _stop(server) == {}
        assert json.loads(server.accepted_text())["typed_candidate"]["probe"] == report["probe"]
    finally:
        server.close()


def test_dynamic_review_corrects_exhausted_repairs_and_grouping_without_echoing_or_changing_the_draft(tmp_path):
    request, report = _failed_probe(dynamic_workflow={}, probe_repairs_remaining=0)
    server = _validator(tmp_path, request)
    broken = {**report, "verdict": "inconclusive", "coverage": {
        "covered": [{"condition": "private detail", "check_ids": ["private_id", "fixture"]}],
        "uncovered": []}}
    try:
        rejected = _prepare(server, broken)
        assert not rejected["prepared"] and rejected["remaining_corrections"] == 2
        message = rejected["error"]
        assert "probe=null" in message and "probe_required is unavailable" in message
        assert "one ID per row" in message and "private" not in message
        again = _prepare(server, {"amend_rejection": 1, "verdict": "probe_required"})
        assert not again["prepared"] and again["remaining_corrections"] == 1
        assert "probe=null" in again["error"] and "Omit probe" not in again["error"]
        amended = {"amend_rejection": 2, "verdict": "inconclusive", "probe": None, "coverage": report["coverage"]}
        assert _prepare(server, amended)["prepared"]
        assert _stop(server) == {}
        assert json.loads(server.accepted_text())["typed_candidate"]["probe"] is None
    finally:
        server.close()


def test_top_level_review_extra_cannot_be_removed_by_a_shallow_amendment(tmp_path):
    request, report = _failed_probe(dynamic_workflow={})
    server = _validator(tmp_path, request)
    try:
        first = _prepare(server, {**report, "summary": ""})
        assert not first["prepared"] and "amend_rejection=1" in first["error"]
        extra = _prepare(server, {"amend_rejection": 1, "summary": report["summary"],
                                  "probe_required": True, "private_name": "private_value"})
        assert not extra["prepared"] and extra["remaining_corrections"] == 1
        message = extra["error"]
        assert "complete report" in message and "without amend_rejection" in message
        assert "amend_rejection=2" not in message and "private_" not in message
        assert _prepare(server, report)["prepared"]
        assert _stop(server) == {}
        assert json.loads(server.accepted_text())["typed_candidate"] == {"task_kind": "VERIFY_IMPLEMENTATION", **report}
    finally:
        server.close()


def test_edit_conflict_names_the_required_omissions_without_changing_the_plan(tmp_path):
    request, report = _failed_probe(dynamic_workflow={})
    server = _validator(tmp_path, request)
    path = "verification/probe.py"
    old = context(request)["probe_plan"]["files"][path]
    edits = [{"path": path, "old": old, "new": report["probe"]["files"][path]}]
    try:
        invalid = _prepare(server, {**report, "probe": {"edits": edits, "argv": report["probe"]["argv"],
                                                       "timeout_seconds": report["probe"]["timeout_seconds"]}})
        assert not invalid["prepared"]
        assert "omit checks, argv and timeout_seconds" in invalid["error"]
        assert _prepare(server, {"amend_rejection": 1, "probe": {"edits": edits}})["prepared"]
        assert _stop(server) == {}
        assert json.loads(server.accepted_text())["typed_candidate"]["probe"] == report["probe"]
    finally:
        server.close()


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


@pytest.mark.parametrize("dynamic", [False, True])
def test_standalone_tool_advertises_and_delivers_amendment(tmp_path, dynamic):
    request, report = _failed_probe(**({"dynamic_workflow": {}} if dynamic else {}))
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps(_output_schema(request, tool_workspace=True)))
    server = _validator(tmp_path, request)
    try:
        path = "verification/probe.py"
        old = context(request)["probe_plan"]["files"][path]
        probe = {"edits": [{"path": path, "old": old, "new": report["probe"]["files"][path]}]}
        if dynamic:
            probe = {"source": report["probe"]["files"][path]}
        calls = [{"method": "tools/list"}]
        for value in ({**report, "probe": probe, "summary": ""}, {"amend_rejection": 1, "summary": "Repaired import."}):
            calls.append({"method": "tools/call", "params": {"name": "submit_review", "arguments": value}})
        payload = "".join(json.dumps({"id": i, "jsonrpc": "2.0", **call}) + "\n" for i, call in enumerate(calls))
        result = subprocess.run([sys.executable, str(Path(native_output.__file__)), "--review-tool",
            "--socket", str(server.socket_path), "--output-schema", str(schema), "--session-id", "review-session",
            "--max-bytes", "1048576", "--timeout-seconds", "5", "--compact-review", "--verdict-scoped-review",
            "--probe-repair", "--review-edits", *(["--dynamic-review"] if dynamic else [])],
            input=payload, text=True, capture_output=True, timeout=10, check=True)
        listing, error, corrected = [json.loads(line)["result"] for line in result.stdout.splitlines()]
        fields = listing["tools"][0]["inputSchema"]["properties"]
        assert "amend_rejection" in fields and "edits" in fields["probe"]["properties"]
        assert ({"required": ["source"]} in fields["probe"]["anyOf"]) == dynamic
        assert ("include your repair" in fields["verdict"].get("description", "")) == dynamic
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


def test_offloaded_goal_exposes_only_first_lines_in_remaining_space(monkeypatch):
    from hypoloom import context_management
    req = replace(default_request(AgentCommand.EXPERIMENT_EXECUTION), schema_version=51, max_input_bytes=250000)
    required = {"loader": "Observe the real loader.\nRead the second condition too.",
                "reload": {"description": "检查重载模型。\nFurther details.", "public_call": "module.load"}}
    controls = {"product": {"goal": {"implementation_requirements": required}}}
    contract = {"methodology": {"controls": controls}, "context": "hidden" * 17000}
    ref = req.run_id + "--fact-goal"
    goal = embedded(ref, {"fact_id": ref, "fact_type": "GoalDefined", "payload": {"research_contract": contract}})
    flow = {"local_submission": {"implementation_checks": ["loader", "reload"]}}
    config = embedded(f"{req.run_id}--{req.component_id}--expert-config", {"dynamic_workflow": flow,
        "required_experiment_spec": {"metric": None, "evaluator_version": "test/1", "artifact_requirements": []}})
    fact = embedded("stage--fact-hypothesis", {"claim": "Keep the original controls."})
    items = (goal, config, fact)
    req = replace(req, input_artifacts=items, immutable_context_refs=tuple(x.ref for x in items))
    def render():
        manifest = {}
        prompt = _prompt(req, tool_workspace=True, manifest=manifest)
        view, _, proposal = json.loads(prompt)["rendered_inputs"]
        assert "second condition" not in str(view) and "hidden" not in str(view)
        assert json.loads(proposal["content_utf8"])["claim"] == "Keep the original controls."
        assert view["path"] == "/inputs/0000.txt" and ref in manifest["offloaded_refs"]
        return view.get("reading_view", {}), manifest["inline_input_bytes"]
    view, used = render()
    assert view["check_first_lines"] == {"loader": "Observe the real loader.", "reload": "检查重载模型。"}
    policy = context_management.context_policy(req)
    monkeypatch.setattr(context_management, "context_policy", lambda _: {**policy, "max_inline_input_bytes": used - 1})
    fallback, used_less = render()
    assert not fallback and used_less < used


def test_offloaded_design_exposes_exact_method_without_displacing_facts(monkeypatch):
    from hypoloom import context_management
    req = replace(default_request(AgentCommand.EXPERIMENT_EXECUTION), schema_version=51)
    method = "Compare both arms with fixed weights" * 8
    design = embedded("design--response", {"command": "EXPERIMENT_DESIGN_IMPLEMENT", "status": "success",
        "typed_candidate": {"method": method, "summary": "hidden field"},
        "proposed_workspace_artifacts": [{"path": "work/run.py", "content_base64": "z" * 120000}]})
    fact = embedded("stage--fact-hypothesis", {"claim": "original observed intervention"})
    inputs = (design, fact)
    req = replace(req, max_input_bytes=240000, input_artifacts=inputs, immutable_context_refs=tuple(x.ref for x in inputs))
    def render():
        manifest = {}
        prompt = _prompt(req, tool_workspace=True, manifest=manifest)
        assert b"hidden field" not in prompt and b"z" * 1024 not in prompt
        design_view, hypothesis = json.loads(prompt)["rendered_inputs"]
        assert json.loads(hypothesis["content_utf8"])["claim"] == "original observed intervention"
        assert design_view["path"] == "/inputs/0000.txt"
        return design_view.get("response_preview", {}), manifest["inline_input_bytes"]
    preview, used = render()
    assert preview["method"] == method
    policy = context_management.context_policy(req)
    monkeypatch.setattr(context_management, "context_policy", lambda _: {**policy, "max_inline_input_bytes": used - 1})
    fallback, used_less = render()
    assert not fallback and used_less < used
    assert json.loads(design.content_bytes())["typed_candidate"]["method"] == method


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
