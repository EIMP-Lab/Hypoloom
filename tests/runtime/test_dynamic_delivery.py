"""Validate dynamic submissions through the real per-invocation socket and CLI."""
import json
import sys
from types import SimpleNamespace

import pytest

from hypoloom import native_output
from hypoloom.verification_contract import can_repair_probe, probe_actions, validate_probe_calls
from hypoloom.verification_probe import FixtureError, paired_field
from test_native_output import INVALID, VALID, _call, _server


SELECT = '{"proposal_submitted":true}'


def prepare(server, text=VALID, session="session-owned"):
    return native_output._call_endpoint(str(server.socket_path), {
        "operation": "prepare_proposal", "session_id": session, "text": text},
        max_request_bytes=4096, timeout_seconds=2)


def test_proposal_cli_rechecks_saved_file_without_rereading_agent_path(tmp_path, monkeypatch, capsys):
    checks = []
    server = _server(tmp_path, proposal_submission=True, candidate_check=lambda o: checks.append(o))
    try:
        draft = tmp_path / "proposal.json"
        draft.write_text(VALID)
        endpoint = native_output._call_endpoint
        def call(path, document, **kwargs):
            assert path == "/output-validation.sock"
            return endpoint(str(server.socket_path), document, **kwargs)
        monkeypatch.setattr(native_output, "_call_endpoint", call)
        monkeypatch.setenv("HYPOLOOM_DRAFT_SESSION", "session-owned")
        monkeypatch.setenv("HYPOLOOM_DRAFT_MAX_BYTES", "4096")
        monkeypatch.setattr(sys, "argv", ["native_output.py", "--prepare-proposal", str(draft)])
        assert native_output.main() == 0
        monkeypatch.setattr(native_output, "_call_endpoint", endpoint)
        assert json.loads(capsys.readouterr().out)["prepared"]
        draft.write_text(INVALID)
        assert not server.snapshot()["accepted"]
        with pytest.raises(ValueError, match="not accepted"):
            server.accepted_text()
        assert _call(server, SELECT) == {}
        assert checks == [json.loads(VALID)] * 2
        assert server.accepted_text(final_message=SELECT) == VALID
        with pytest.raises(ValueError, match="differs"):
            server.accepted_text(final_message=VALID)
    finally:
        server.close()


def test_proposal_cannot_cross_sessions_or_reuse_rejected_preparation(tmp_path):
    server = _server(tmp_path, proposal_submission=True)
    try:
        assert not prepare(server, session="foreign")["prepared"]
        assert _call(server, SELECT)["decision"] == "block"
        assert prepare(server)["prepared"]
        rejected = prepare(server, INVALID)
        assert not rejected["prepared"] and rejected["remaining_corrections"] == 1
        _call(server, SELECT)
        assert server.snapshot()["rejected_count"] == 3
        assert not server.snapshot()["accepted"]
    finally:
        server.close()


def test_proposal_direct_json_still_works_and_selector_is_exact(tmp_path):
    server = _server(tmp_path, proposal_submission=True)
    try:
        for invalid in ('{"proposal_submitted":1}', '{"proposal_submitted":true,"extra":0}'):
            assert prepare(server)["prepared"]
            assert _call(server, invalid)["decision"] == "block"
        assert _call(server) == {}
        assert server.accepted_text() == VALID
    finally:
        server.close()


def test_paired_field_checks_all_controls_and_detects_shared_aliases():
    batch = {"x": [0], "labels": [1], "metadata": {"order": (1, 2)}}
    left, right = paired_field(lambda: batch, "x", lambda x: x.append(2))
    assert batch == left and right == {**batch, "x": [0, 2]}
    with pytest.raises(FixtureError, match="changed the control"):
        paired_field(lambda: {"x": batch["x"], "labels": batch["x"]}, "x", lambda x: x.append(1))
    with pytest.raises(FixtureError, match="did not change"):
        paired_field(lambda: batch, "x", lambda x: None)
    with pytest.raises(FixtureError, match="existing"):
        paired_field(lambda: batch, "absent", lambda x: None)
    with pytest.raises(FixtureError, match="fixed"):
        paired_field(lambda: {"x": []}, "x", lambda x: None)


def test_paired_field_rejects_bad_literal_and_wrong_arity_before_execution():
    def validate(args):
        validate_probe_calls("from hypoloom_probe import paired_field as pair\npair(" + args + ")",
                             "verification/probe.py", smoke=True, dynamic=True)
    validate("lambda: batch, 'x', change")
    with pytest.raises(ValueError, match="string key"):
        validate("lambda: batch, 1, change")
    with pytest.raises(ValueError, match="perturb_field"):
        validate("lambda: batch, 'x'")


@pytest.mark.parametrize("dynamic,retries,limit", [(True, 0, 0), (True, 1, 1), (False, 2, 2), (True, 2, 3), (True, 5, 3)])
def test_inspection_allowance_respects_lower_profile_limits(dynamic, retries, limit):
    from hypoloom.verification import ImplementationVerification
    methodology = {"dynamic_workflow": {}} if dynamic else {}
    document = {"methodology": {"controls": {"product": {"methodology": methodology}}}}
    host = SimpleNamespace(store=SimpleNamespace(get_run=lambda _: {"agent_aci_version": 51}),
                           _research_contract=lambda _: SimpleNamespace(document=document),
                           _agent_attempt_limits=lambda _: (retries + 1, 3))
    assert ImplementationVerification(host)._repair_limit("run") == limit


def test_final_repair_is_limited_to_new_fixture_errors():
    request = SimpleNamespace(schema_version=51)
    fixture = dict(id="pair", status="ERROR", details=["FixtureError: missing target"])
    checks = [{"id": key, "required": True} for key in ("pair", "formal_entrypoint", "metric")]
    def actions(*others, previous=None):
        return probe_actions([fixture, *others], checks, previous=previous or {}, author_smoke=True)
    ctx = dict(phase="review", probe_repair_limit=3, probe_repairs_remaining=1, dynamic_workflow={},
               probe_actions=actions(), probe_evidence={"terminal_reason": "FAILED",
               "observation": {"check_results": {"errors": [], "checks": [fixture]}}})
    assert can_repair_probe(request, ctx)
    assert not can_repair_probe(request, dict(ctx, probe_evidence={"terminal_reason": "TIMED_OUT"}))
    assert not can_repair_probe(request, dict(ctx, probe_repairs_remaining=0))
    for evidence in ({"errors": ["exception"], "checks": [fixture]},
                     {"errors": [], "checks": [fixture, dict(id="optional", status="FAIL")]}, {}):
        assert not can_repair_probe(request, dict(ctx, probe_evidence={"terminal_reason": "FAILED",
            "observation": {"check_results": evidence}}))
    for blocked in (actions(previous=actions()), actions(dict(id="formal_entrypoint", status="FAIL", details=[])),
                    actions(dict(id="metric", status="FAIL", details=[])), {}):
        assert not can_repair_probe(request, dict(ctx, probe_actions=blocked))
    del ctx["dynamic_workflow"]
    assert not can_repair_probe(request, ctx)
    assert can_repair_probe(request, dict(ctx, probe_repair_limit=2))
