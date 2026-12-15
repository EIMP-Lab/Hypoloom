"""Behavioral checks on captured entrypoints, matched controls and repair budgets."""
from copy import deepcopy
from dataclasses import replace

import pytest

from hypoloom.domain import AgentCommand
from hypoloom.entrypoint_validation import validate_entrypoint
from hypoloom.fake_agent import FakeAgent, default_request
from hypoloom.verification_contract import (context, paired_measurement, probe_repair_plan,
                                             probe_time_limit, review_schema, validate_review)
from hypoloom.verification_observation import _delivered_refs
from test_verification_recovery import embedded, review_request


def submit(script, *args):
    validate_entrypoint(["python", "/input/run.py", *args], {"run.py": script.encode()})


@pytest.mark.parametrize("source", [
    "raise NotImplementedError()",
    "def main(): raise RuntimeError('unfinished')\nif __name__ == '__main__': main()",
    "def main(): raise RuntimeError()\nif __name__ == '__main__': raise SystemExit(main())",
    "if __name__ == '__main__': raise ValueError('missing adapter')",
])
def test_obvious_stub_rejected_without_executing_the_submission(source):
    with pytest.raises(ValueError, match="run.py line"):
        submit(source)


@pytest.mark.parametrize("flag", ["smoke", "check-runtime"])
def test_smoke_success_cannot_mask_an_unimplemented_formal_command(flag):
    script = f"""import argparse
def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--{flag}', action='store_true')
    args = parser.parse_args(argv)
    if args.{flag.replace('-', '_')}:
        return 0
    raise RuntimeError('no implementation')
if __name__ == '__main__':
    raise SystemExit(main())
"""
    with pytest.raises(ValueError, match="formal execution"):
        submit(script, "--device", "auto")
    submit(script, "--" + flag)
    submit(script.replace("store_true", "store_false"))
    submit(script.replace("    if args.", "    args." + flag.replace("-", "_") + " = True\n    if args."))
    submit(script.replace("parser.parse_args(argv)", "parser.parse_args(['--smoke'])"))
    submit(script.replace("argv=None", f"argv=('--{flag}',)"))
    submit(script.replace("    args =", f"    argv = ['--{flag}']\n    args ="))
    submit(script.replace("argparse.ArgumentParser()", "configure_parser()"))
    submit(script.replace("argparse.ArgumentParser()", "argparse.ArgumentParser(argument_default=True)"))


@pytest.mark.parametrize("source", [
    "def unused(): raise NotImplementedError()\nprint('ok')",
    "def main():\n if valid(): return run()\n raise ValueError()\nmain()",
    "def main():\n if missing(): raise RuntimeError()\n run()\nmain()",
    "def main():\n if ready(): sys.exit(0)\n raise RuntimeError()\nmain()",
    "def main(): raise RuntimeError()\nif __name__ != '__main__': main()",
    "def main(): raise RuntimeError()\nmain = actual_driver\nmain()",
    "def main(): raise RuntimeError()\nif __name__ == '__main__':\n if ready(): sys.exit(0)\n main()",
    "import sys\nsys.exit(0)",
])
def test_do_not_guess_about_conditional_or_unrelated_errors(source):
    submit(source)


@pytest.mark.parametrize("source", [
    "from hypoloom_probe import check\ncheck('formal_entrypoint')",
    "import hypoloom_probe as p\np.check(key='formal_entrypoint')",
    "from hypoloom_probe import check as run\nrun('formal_entrypoint')",
])
def test_only_host_smoke_owns_the_entrypoint_check(source):
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = FakeAgent().invoke(req).typed_candidate
    probe = report["probe"]
    probe["files"][probe["argv"][1]] = source
    probe["checks"].append(dict(probe["checks"][0], id="formal_entrypoint"))
    validate_review(replace(req, schema_version=50), report)
    ctx = {**context(req), "entrypoint_smoke": {"args": ["--tiny"], "outputs": ["sample.json"]}}
    req = replace(req, schema_version=50, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    validate_review(replace(req, schema_version=49), report)
    with pytest.raises(ValueError, match="Host already runs formal_entrypoint"):
        validate_review(req, report)
    probe["files"][probe["argv"][1]] = "# check('formal_entrypoint')\nother.check('formal_entrypoint')"
    validate_review(req, report)
    probe["checks"].pop()
    with pytest.raises(ValueError, match="declare formal_entrypoint"):
        validate_review(req, report)


def test_dynamic_duplicate_is_a_verifier_error_without_hiding_sample_failure():
    from hypoloom.verification_contract import probe_actions
    row = {"id": "formal_entrypoint", "status": "PASS", "details": []}
    options = dict(author_smoke=True, checks=[dict(row, required=True)],
                   runner_errors=["duplicate, undeclared or wrong-kind check: formal_entrypoint"])
    first = probe_actions([row], previous={}, **options)
    assert first["fixture_only"] and not first["author_entrypoint"]
    assert probe_actions([row], previous=first, **options)["repeated_fixtures"] == ["formal_entrypoint"]
    failed = probe_actions([dict(row, status="FAIL")], previous={}, **options)
    assert failed["author_entrypoint"] and not failed["fixture_only"]


def test_measured_delta_requires_independent_control_assertion():
    assert not paired_measurement({"measurement": {"comparison": "VALUE"}})
    assert not paired_measurement({})
    for comparison in ("DELTA_FROM_BASELINE", "RELATIVE_DELTA_FROM_BASELINE"):
        assert paired_measurement({"measurement": {"comparison": comparison}})
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = FakeAgent().invoke(req).typed_candidate
    ctx = {**context(req), "paired_measurement": True}
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    with pytest.raises(ValueError, match="paired_control"):
        validate_review(req, report)
    control = dict(report["probe"]["checks"][0], id="paired_control", required=False)
    report["probe"]["checks"].append(control)
    with pytest.raises(ValueError, match="paired_control"):
        validate_review(req, report)
    control["required"] = True
    validate_review(req, report)


def test_review_cannot_pass_an_unbound_control_even_with_usable_evidence():
    req, report = review_request(version=49)
    ctx = {**context(req), "paired_measurement": True}
    ctx["probe_evidence"]["usable"] = True
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    report.update(verdict="passed", probe=None)
    with pytest.raises(ValueError, match="paired_control"):
        validate_review(req, report)


def test_gpu_probe_timeout_respects_legacy_and_execution_boundaries():
    gpu = {"resource_intent": {"kind": "GPU"}, "timeout_seconds": 108000}
    assert probe_time_limit(48, gpu) == 120
    assert probe_time_limit(49, gpu) == 300
    assert probe_time_limit(49, {**gpu, "timeout_seconds": 18000}) == 180
    assert probe_time_limit(49, {**gpu, "timeout_seconds": 30}) == 30
    assert probe_time_limit(49, {"timeout_seconds": 108000}) == 120


def test_timeout_only_repair_needs_timeout_evidence_and_a_larger_bounded_limit():
    req, report = review_request(version=49)
    ctx = context(req)
    ctx["probe_evidence"]["terminal_reason"] = "TIMED_OUT"
    ctx["max_probe_seconds"] = 300
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    report["probe"] = deepcopy(ctx["probe_plan"])
    with pytest.raises(ValueError, match="change"):
        validate_review(req, report)
    report["probe"]["timeout_seconds"] = 240
    validate_review(req, report)
    report["probe"]["timeout_seconds"] = 301
    with pytest.raises(ValueError, match="timeout"):
        validate_review(req, report)
    ctx["probe_evidence"]["terminal_reason"] = "FAILED"
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    with pytest.raises(ValueError, match="change"):
        validate_review(req, report)


def test_successful_probe_repair_is_versioned_and_needs_specific_missing_evidence():
    req, report = review_request(version=49)
    ctx = context(req)
    ctx["probe_evidence"]["usable"] = True
    ctx["probe_attempt_id"] = ctx["probe_evidence"]["attempt_id"]
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    assert probe_repair_plan(req) == ctx["probe_plan"]
    gap = {"condition": "unrelated", "blocking": True, "reason": "Missing assertion"}
    report["coverage"] = {"covered": [], "uncovered": [gap]}
    with pytest.raises(ValueError, match="blocking"):
        validate_review(req, report)
    gap["condition"] = "fixture"
    validate_review(req, report)
    report["coverage"]["covered"] = [{"condition": "done", "check_ids": ["fixture"]}]
    with pytest.raises(ValueError, match="blocking"):
        validate_review(req, report)
    report["coverage"]["covered"] = []
    with pytest.raises(ValueError, match="unsuccessful"):
        validate_review(replace(req, schema_version=48), report)
    ctx["probe_repairs_remaining"] = 0
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    assert "probe_required" not in review_schema(req)["properties"]["verdict"]["enum"]
    with pytest.raises(ValueError, match="exhausted"):
        validate_review(req, report)


def test_observer_counts_compact_action_delivery_once():
    assert _delivered_refs({"current_actions": [{"report_ref": "a"}],
                            "reports": [{"report_ref": "b"}, {"report_ref": "a"}]}) == {"a", "b"}
