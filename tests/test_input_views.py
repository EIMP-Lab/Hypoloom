from dataclasses import replace
import json

import pytest

from hypoloom.agent_aci import EmbeddedInput
from hypoloom.claude_agent_host import _prompt
from hypoloom.domain import AgentCommand
from hypoloom.fake_agent import default_request
from hypoloom.input_views import PAGE_BYTES, input_views


def request_for(suffix, value, version=38):
    item = EmbeddedInput.from_bytes("job" + suffix, "application/json",
        json.dumps(value, ensure_ascii=False).encode())
    base = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    inputs = (item,) + tuple(i for i in base.input_artifacts if not i.ref.endswith(suffix))
    return replace(base, schema_version=version, max_input_bytes=1024 * 1024,
        input_artifacts=inputs, immutable_context_refs=tuple(i.ref for i in inputs))


def read_pages(files, descriptor):
    return b"".join(files[path.removeprefix("/inputs/")] for path in descriptor["reading_pages"])


def overview(files, ad):
    index = json.loads(files[ad["index_path"].removeprefix("/inputs/")])
    return json.loads(read_pages(files, index["overview"])), index


@pytest.mark.parametrize("source", ["", "def f():\n    return 42\n" * 6000,
    "一😀行" * 19000, "a\r\nb\n" * 15000])
def test_source_pages_reconstruct_exact_text_with_safe_names(source):
    request = request_for("--implementation-source", {"../../outside.py": source})
    before = request.to_dict()
    files, ads = input_views(request)
    view, index = overview(files, ads[0])
    assert read_pages(files, view["../../outside.py"]) == source.encode()
    assert all("/" not in path and ".." not in path for path in files)
    assert all(len(data) <= PAGE_BYTES for data in files.values())
    assert all(data.decode() is not None for data in files.values())
    assert index["original_input"] == "/inputs/0000.txt"
    assert index["evidence_ref"] == request.input_artifacts[0].ref
    assert request.to_dict() == before and input_views(request) == (files, ads)


@pytest.mark.parametrize("version", [40, 41])
def test_review_overview_preserves_missing_checks_and_raw_observations(version):
    evidence = {"usable": False, "observation": {"stderr": "failed to finish",
        "check_results": {"checks": [{"id": "write", "status": "ERROR"}]}}}
    request = request_for("--verification-context", {"phase": "review", "probe_evidence": evidence,
        "probe_plan": {"checks": [{"id": "write"}, {"id": "read"}]}}, version=version)
    files, ads = input_views(request)
    entry = overview(files, ads[0])[0]["probe_evidence"]
    assert json.loads(read_pages(files, entry)) == evidence
    if version == 41:
        assert entry["usable"] is False and entry["check_status"] == {"write": "ERROR", "read": None}
    else:
        assert "check_status" not in entry


def test_nested_probe_logs_and_plan_code_are_readable_without_escaped_json():
    source = "assert 2 + 2 == 4\n" * 4000
    logs = "PASS step\n" * 8000
    request = request_for("--verification-context", {"phase": "review",
        "probe_plan": {"files": {"probe.py": source}},
        "probe_evidence": {"observation": {"stdout": logs, "returncode": 0}},
        "prior_reports": [{"report_ref": "old", "report": {"verdict": "probe_required", "summary": source}}]})
    files, ads = input_views(request)
    view, _ = overview(files, ads[0])
    plan = json.loads(read_pages(files, view["probe_plan"]))
    evidence = json.loads(read_pages(files, view["probe_evidence"]))
    assert read_pages(files, plan["files"]["probe.py"]) == source.encode()
    assert read_pages(files, evidence["observation"]["stdout"]) == logs.encode()
    assert evidence["observation"]["returncode"] == 0
    assert all(len(data) <= PAGE_BYTES for data in files.values())


@pytest.mark.parametrize("registered", [0, 5, None, True, "5", -1])
def test_final_report_separates_registration_from_one_refused_submission(monkeypatch, registered):
    from hypoloom import context_management
    outcome = {"fact_counts": {"ExperimentPreregistered": registered},
               "submission_time_limits": [{"attempt_id": "one-author"}]}
    item = EmbeddedInput.from_bytes("run--final-report-context", "application/json",
        json.dumps({"run_outcome": outcome, "facts": [], "stop_reason": "budget"}).encode())
    request = replace(default_request(AgentCommand.FINAL_REPORT), schema_version=51,
        input_artifacts=(item,), immutable_context_refs=(item.ref,))
    manifest = {}
    msg = json.loads(_prompt(request, tool_workspace=True, manifest=manifest))
    assert "No experiment was submitted." not in msg["instruction"]
    assert "only that request" in msg["instruction"] and "fact_counts.ExperimentPreregistered" in msg["instruction"]
    row, = msg["rendered_inputs"]
    assert row["path"] and "content_utf8" not in row
    if type(registered) is not int or registered < 0:
        assert "reading_view" not in row
        return
    assert row["reading_view"] == {"fact_counts": {"ExperimentPreregistered": registered}}
    policy = context_management.context_policy(request)
    limit = manifest["inline_input_bytes"] - 1
    monkeypatch.setattr(context_management, "context_policy", lambda _: {**policy, "max_inline_input_bytes": limit})
    restricted = json.loads(_prompt(request, tool_workspace=True))["rendered_inputs"][0]
    assert "reading_view" not in restricted and restricted["path"] == row["path"]


def test_large_input_prompt_advertises_views_without_embedding_original():
    request = request_for("--implementation-source", {"candidate.py": "x = 1\n" * 30000})
    before = request.to_dict()
    prompt = json.loads(_prompt(request, tool_workspace=True))
    rendered = prompt["rendered_inputs"][0]
    assert rendered["path"] == "/inputs/0000.txt"
    assert rendered["reading_view"]["index_path"] == "/inputs/0000.view.txt"
    assert "content_utf8" not in rendered and len(json.dumps(rendered)) < 1000
    assert rendered["ref"] == request.input_artifacts[0].ref
    assert request.to_dict() == before


def test_verifier_gets_small_known_answers_and_raw_examples_together_or_reads_the_index(monkeypatch):
    from hypoloom import context_management
    raw = {"work/measurement-cases.json": '{"baseline":{"metric_value":"0.25"}}',
           "smoke/work/obs.json": '["样例", 0.25]', "work/cases/other/work/obs.json": '["样例", -0.25]'}
    files = {**raw, "entry.py": "pass\n" * 5000, "work/obs.json": "unrelated"}
    req = request_for("--implementation-source", files, version=51)
    before = req.to_dict()
    def render(request):
        manifest = {}
        msg = json.loads(_prompt(request, tool_workspace=True, manifest=manifest))
        return msg["rendered_inputs"][0]["reading_view"], manifest["inline_input_bytes"]
    first, used = render(req)
    assert first["measurement_examples"] == raw
    large = request_for("--implementation-source", {**files, "smoke/work/obs.json": "X" * PAGE_BYTES}, version=51)
    assert "measurement_examples" not in render(large)[0]
    policy = context_management.context_policy(req)
    monkeypatch.setattr(context_management, "context_policy", lambda _: {**policy, "max_inline_input_bytes": used - 1})
    fallback, cost = render(req)
    assert "measurement_examples" not in fallback and cost < used
    views, ads = input_views(req)
    assert fallback["index_path"] == ads[0]["index_path"]
    source, _ = overview(views, ads[0])
    for key, value in raw.items():
        assert read_pages(views, source[key]).decode() == value
    assert req.to_dict() == before


@pytest.mark.parametrize("with_example", [False, True])
def test_verifier_gets_complete_rules_within_inline_budget_or_the_existing_pages(monkeypatch, with_example):
    from hypoloom import context_management
    rules = {"reload": {"description": "二次加载\n" * 120, "public_call": "package.reader.load"},
             "fit": "train this batch\n" * 40}
    if with_example:
        rules["reload"]["probe_example"] = "use the public loader\n" * 150
    req = request_for("--verification-context", {"phase": "inspect", "dynamic_workflow": {}, "max_probe_seconds": 30,
        "implementation_requirements": rules, "prior_reports": ["old" * 5000]}, version=51)
    before = req.to_dict()
    def render():
        manifest = {}
        raw = _prompt(req, tool_workspace=True, manifest=manifest)
        view = json.loads(raw)["rendered_inputs"][0]
        assert "content_utf8" not in view and b"old" * 5000 not in raw
        return view["reading_view"], manifest["inline_input_bytes"]
    view, used = render()
    assert view["implementation_requirements"] == rules
    policy = context_management.context_policy(req)
    monkeypatch.setattr(context_management, "context_policy", lambda _: {**policy, "max_inline_input_bytes": used - 1})
    fallback, small = render()
    assert "implementation_requirements" not in fallback and small < used
    files, _ = input_views(req)
    focus = json.loads(read_pages(files, {"reading_pages": fallback["start_here"]}))
    assert read_pages(files, focus["implementation_requirements"]["fit"]).decode() == rules["fit"]
    if with_example:
        example = focus["implementation_requirements"]["reload"]["probe_example"]
        assert read_pages(files, example).decode() == rules["reload"]["probe_example"]
    assert req.to_dict() == before


def test_only_bound_final_review_inlines_complete_short_logs_as_evidence(monkeypatch):
    from hypoloom import context_management
    from hypoloom.input_views import INLINE_MEMORY_BYTES
    stdout = 'phase: matched 386076 / 386076\n' * 40
    def render(*, limit=0, wrong=False, stale=False, short=False, text=stdout):
        obs = {"attempt_id": "probe-1", "stdout": text, "stderr": "diagnostic",
               "stdout_truncated": short, "stderr_truncated": False,
               "check_results": {"attempt_id": "probe-1", "report_ref": "old" if wrong else "review", "checks": []}}
        req = request_for("--verification-context", {
            "phase": "review", "dynamic_workflow": {}, "probe_plan": {"checks": []},
            "probe_evidence": {"usable": True, "attempt_id": "probe-1", "terminal_reason": "SUCCEEDED", "observation": obs},
            "probe_attempt_id": "old" if stale else "probe-1", "probe_report_ref": "review",
            "probe_repairs_remaining": limit, "max_probe_seconds": 30}, version=51)
        before = req.to_dict()
        manifest = {}
        raw = _prompt(req, tool_workspace=True, manifest=manifest)
        view = json.loads(raw)["rendered_inputs"][0]["reading_view"]
        assert req.to_dict() == before and view["probe_evidence"].startswith("/inputs/")
        return view.get("current_probe_logs"), manifest["inline_input_bytes"]
    data, used = render()
    assert data == {"stdout": stdout, "stderr": "diagnostic"}
    for changed in ({"limit": 1}, {"wrong": True}, {"stale": True}, {"short": True},
                    {"text": "字" * (INLINE_MEMORY_BYTES // 2)}):
        assert render(**changed)[0] is None
    policy = context_management.context_policy
    monkeypatch.setattr(context_management, "context_policy", lambda req: {**policy(req), "max_inline_input_bytes": used - 1})
    assert render()[0] is None


def test_large_memory_is_offloaded_but_reconstructs_all_evidence():
    entries = [{"covered": ["measured condition " * 500], "checks": [{"status": "MEASURED"}]}] * 4
    request = request_for("--verified-engineering-memory", {"entries": entries, "omitted_entries": 0})
    prompt = json.loads(_prompt(request, tool_workspace=True))
    assert prompt["rendered_inputs"][0]["path"] == "/inputs/0000.txt"
    files, ads = input_views(request)
    view, _ = overview(files, ads[0])
    for descriptor, original in zip(view["entries"], entries):
        entry = json.loads(read_pages(files, descriptor))
        assert read_pages(files, entry["covered"][0]).decode() == original["covered"][0]
        assert entry["checks"] == original["checks"]


def test_retained_aci_has_no_new_files_or_prompt_paths():
    request = request_for("--implementation-source", {"candidate.py": "x=1\n"}, version=37)
    assert input_views(request) == ({}, {})
    assert "reading_view" not in json.loads(_prompt(request, tool_workspace=True))["rendered_inputs"][0]
    unrelated = request_for("--unrelated", {"value": "x" * 100000})
    assert 0 not in input_views(unrelated)[1]
