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


@pytest.mark.parametrize("paired", [True, False])
def test_parser_review_matches_the_host_comparison_boundary(paired):
    from hypoloom.verification_contract import instructions
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    ctx = dict(context(req), paired_measurement=paired,
               dynamic_workflow={"required_assertions": ["parser_behavior"], "parser_files": ["parse.py"]})
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    prompt = instructions(req)
    assert ("absolute value and baseline" in prompt) == paired
    assert ("Host computes each delta" in prompt) == paired
    assert "malformed input" in prompt


def test_local_review_recomputes_declared_reduction_without_exposing_acceptance():
    from hypoloom.dynamic_workflow import verification_arithmetic
    from hypoloom.verification_contract import instructions
    measurement = {"metric": {"direction": "MAXIMIZE", "target": "0.5", "name": "private"},
                   "success_operator": "GT", "comparison": "VALUE", "parse_rule": "private",
                   "evidence": {"reduction": "WORST", "units": ["a", "b"], "replicates": ["s0", "s1"]}}
    candidate = {"measurement": measurement, "evaluation_scope": "LOCAL"}
    arithmetic = verification_arithmetic(candidate)
    assert arithmetic == {"comparison": "VALUE", "reduction": "WORST", "direction": "MAXIMIZE",
                          "unit_count": 2, "replicates_per_unit": 2}
    assert verification_arithmetic({**candidate, "evaluation_scope": "GOAL"}) is None
    assert verification_arithmetic({"measurement": {"comparison": "VALUE"}}) is None
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    ctx = dict(context(req), dynamic_workflow={"measurement_arithmetic": arithmetic, "required_negative_case": "dip"})
    prompt = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert '"reduction": "WORST"' in prompt and "within each unit first" in prompt
    assert "every case, unit and seed" in prompt and "work/cases/dip/" in prompt
    assert "minimum for MAXIMIZE" in prompt and "maximum for MINIMIZE" in prompt
    assert "metric_value = min(unit_means)" in prompt
    arithmetic["direction"] = "MINIMIZE"
    prompt = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "metric_value = max(unit_means)" in prompt
    arithmetic.pop("direction")
    arithmetic["reduction"] = "MEAN"
    prompt = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "metric_value = mean(unit_means)" in prompt


@pytest.mark.parametrize("device", ["GPU", "CPU"])
def test_dynamic_review_distinguishes_a_granted_gpu_from_the_local_author_environment(device):
    from hypoloom.verification_contract import instructions
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    ctx = dict(context(req), resource_intent={"kind": device}, dynamic_workflow={})
    prompt = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert ("Host GPU grant" in prompt) == (device == "GPU")


@pytest.mark.parametrize("phase", ["inspect", "review"])
def test_dynamic_draft_identifies_omitted_required_checks_before_spending_a_probe(phase):
    from hypoloom.claude_agent_host import _native_candidate_check
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    probe = report["probe"]
    expected = ["formal_entrypoint", "parser_behavior", "training", "runtime"]
    probe["checks"] = [dict(probe["checks"][0], id=k) for k in expected]
    probe["checks"].append(dict(probe["checks"][0], id="extra", required=False))
    path = probe["argv"][1]
    probe["files"][path] = """from hypoloom_probe import check as verify
with verify("parser_behavior") as c:
    c.equal(1, 1)
"""
    ctx = {**context(req), "phase": phase, "entrypoint_smoke": {"args": ["--tiny"], "outputs": ["sample"]},
           "dynamic_workflow": {"required_assertions": expected} if phase == "inspect" else {}}
    if phase == "review":
        prior = deepcopy(probe)
        prior["files"][path] += "# prior draft\n"
        ctx.update(probe_plan=prior, probe_repairs_remaining=1, probe_evidence={"usable": False})
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    # Replay uses the recorded observations, including historical NOT_RUN rows.
    validate_review(req, report)
    recorded_refs = report["supporting_refs"]
    report["supporting_refs"] = ["R1"]
    validate_draft = _native_candidate_check(req, None)
    with pytest.raises(ValueError, match=r"missing check\(\).*runtime, training") as exc:
        validate_draft({"typed_candidate": report})
    assert "formal_entrypoint" not in str(exc.value) and "extra" not in str(exc.value)
    original = probe["files"][path]
    for registration in [
        "import hypoloom_probe as p\np.check(key='training')\np.check('runtime')",
        "for key in ['training', 'runtime']:\n    verify(key)",
        "register = verify\nregister('training')\nregister('runtime')",
        "import hypoloom_probe as p\nother = p\nother.check('training')\nother.check('runtime')",
    ]:
        probe["files"][path] = original + registration
        validate_draft({"typed_candidate": report})
    # Independent single-file drafts can pass the required-ID presence check
    # and still abort at the first undeclared or duplicate registration.
    complete = original + """with verify("training") as c:
    c.true(model.training)
with verify(key="runtime") as c:
    c.equal(settings, expected)
"""
    for key, reason in [("smoke_output_contents", "undeclared"), ("training", "duplicate")]:
        probe["files"][path] = complete + f"with verify('{key}') as c:\n    c.true(observed)\n"
        validate_review(req, {**report, "supporting_refs": recorded_refs})
        with pytest.raises(ValueError, match=rf"line 8.*{reason}.*{key}"):
            validate_draft({"typed_candidate": report})
    for flag in ("True", "False"):
        probe["files"][path] = complete.replace("c.true(model.training)", f"c.true({flag}, 'needs fit')")
        validate_review(req, {**report, "supporting_refs": recorded_refs})
        with pytest.raises(ValueError, match="line 4.*training.*constant"):
            validate_draft({"typed_candidate": report})
        loop = original + ("for cid in ('training','runtime','formal_entrypoint'):\n"
                           f"    with verify(cid) as c: c.true({flag}, 'not observed')\n")
        probe["files"][path] = loop
        validate_review(req, {**report, "supporting_refs": recorded_refs})
        with pytest.raises(ValueError, match="training.*constant.*runtime.*constant"):
            validate_draft({"typed_candidate": report})
    for keys in ["['training','runtime']", "all_checks"]:
        probe["files"][path] = original + (f"for key in {keys}:\n"
                                          "    with verify(key) as c: c.true(actual[key])\n")
        validate_draft({"typed_candidate": report})
    wrapped = original + """from hypoloom_probe import observe_calls as watch, replay_sample as play
with watch(Trainer, "fit") as calls, play() as output:
    with verify("training") as c:
        c.equal(len(calls), 2)
with verify("runtime") as c:
    c.true(actual)
"""
    probe["files"][path] = wrapped
    validate_draft({"typed_candidate": report})
    repeated = wrapped + "with verify('training') as c: c.true(actual)\n"
    probe["files"][path] = repeated
    validate_review(req, {**report, "supporting_refs": recorded_refs})
    with pytest.raises(ValueError, match="line 10.*duplicate.*training.*line 6"):
        validate_draft({"typed_candidate": report})
    # Code under a branch might never register, so let the runner decide.
    probe["files"][path] = repeated.replace('    with verify("training")', '    if enabled:\n        with verify("training")').replace(
        '        c.equal(len(calls)', '            c.equal(len(calls)')
    validate_draft({"typed_candidate": report})
    probe["files"][path] = complete.replace("c.true(model.training)",
        "if model.training: c.true(True)\n    else: c.true(False)")
    validate_draft({"typed_candidate": report})
    probe["files"][path] = complete.replace("c.true(model.training)",
        "run = c.call_public(api, 'runtime', trainer, train_loader, val_loader, device=device)\n"
        "    c.true(run.enabled)")
    validate_review(req, {**report, "supporting_refs": recorded_refs})
    with pytest.raises(ValueError, match="line 5.*named inputs"):
        validate_draft({"typed_candidate": report})
    probe["files"][path] = (probe["files"][path].replace("trainer, train_loader, val_loader,",
        "trainer=trainer, train=train_loader, val=val_loader,") + "other.call_public(a, b, c)\n")
    validate_draft({"typed_candidate": report})
    for extra in [
        "with verify('extra') as c:\n    c.true(observed)\n",
        "if first:\n    with verify('extra'): pass\nelse:\n    with verify('extra'): pass\n",
    ]:
        probe["files"][path] = complete + extra
        validate_draft({"typed_candidate": report})
    probe["files"][path] = original + "import supplemental"
    probe["files"]["verification/supplemental.py"] = "from hypoloom_probe import check\ncheck('training')\ncheck('runtime')"
    validate_draft({"typed_candidate": report})


@pytest.mark.parametrize("call", ["watch(entry.load_checkpoint)", "watch(Trainer)", "play('sample.json')"])
def test_draft_catches_observation_helper_signature_errors_before_launch(call):
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    ctx = {**context(req), "dynamic_workflow": {}}
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    probe = report["probe"]
    source = ("from hypoloom_probe import check, observe_calls as watch, replay_sample as play\n"
              "with check('fixture') as c:\n"
              f"    with {call} as calls:\n        c.true(len(calls) == 1)\n")
    probe["files"][probe["argv"][1]] = source
    validate_review(req, report)
    with pytest.raises(ValueError, match=r"line 3.*observe_calls.*call_public.*replay_sample"):
        validate_review(req, report, draft=True)
    for valid in ["watch(Trainer, 'fit', capture=observe)", "play()", "watch(*args)", "other.observe_calls(x)"]:
        probe["files"][probe["argv"][1]] = source.replace(call, valid)
        validate_review(req, report, draft=True)


def test_dynamic_draft_flags_private_literal_before_public_call_only():
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    ctx = {**context(req), "dynamic_workflow": {}}
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    probe = report["probe"]
    source = ("from hypoloom_probe import check\n"
              "with check('fixture') as c:\n"
              "    device = c.call_public(entry, '_device')\n"
              "    c.true(device is not None)\n")
    probe["files"][probe["argv"][1]] = source
    validate_review(req, report)
    with pytest.raises(ValueError, match=r"line 3.*call_public.*public function name"):
        validate_review(req, report, draft=True)
    for expr in ["'device'", "export_name"]:
        probe["files"][probe["argv"][1]] = source.replace("'_device'", expr)
        validate_review(req, report, draft=True)


def test_observed_sample_requirement_gives_the_verifier_one_replay_and_preserves_existing_checks():
    from hypoloom.verification_contract import instructions
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    plan = report["probe"]
    ctx = {**context(req), "dynamic_workflow": {}, "implementation_requirements": {
        "fixture": {"description": "Bounded observation", "public_call": "hypoloom_probe.observe_sample"}}}
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    text = instructions(req)
    assert "sample.calls" in text and "sample.output" in text and "replay_sample() as output" not in text
    path = plan["argv"][1]
    plan["files"][path] = ("import hypoloom_probe as hp\nfrom hypoloom_probe import check\n"
                           "with check('fixture') as c:\n    c.equal(len(summary), 1)\n")
    with pytest.raises(ValueError, match="observe_sample"):
        validate_review(req, report, draft=True)
    plan["files"][path] = plan["files"][path].replace("c.equal(len(summary), 1)",
        "sample = c.call_public(hp, 'observe_sample', cls=Model, name='train')\n    c.equal(len(sample.calls), 1)")
    validate_review(req, report, draft=True)


@pytest.mark.parametrize("prefix, helper", [
    ("import hypoloom_probe as hp", "hp.sample_output"),
    ("from hypoloom_probe import sample_output as read", "read"),
])
def test_sample_output_literal_gets_draft_feedback_without_changing_replay(prefix, helper):
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    plan = report["probe"]
    plan["checks"].append(dict(plan["checks"][0], id="formal_entrypoint"))
    smoke = {"args": ["--smoke"], "outputs": ["result.json"]}
    ctx = dict(context(req), dynamic_workflow={}, entrypoint_smoke=smoke)
    req = replace(req, schema_version=51, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    path = plan["argv"][1]
    body = "from hypoloom_probe import check\nwith check('fixture') as c:\n    c.true(path.is_file())\n"
    wrong = f"{prefix}\npath = {helper}('entrypoint_smoke')\n" + body
    plan["files"][path] = wrong
    validate_review(req, report)
    with pytest.raises(ValueError, match="line 2: sample_output.*entrypoint_smoke.outputs.*Path"):
        validate_review(req, report, draft=True)
    for valid in ["name='result.json'", "'result.json'", "pick_name()"]:
        plan["files"][path] = wrong.replace("'entrypoint_smoke'", valid)
        validate_review(req, report, draft=True)
    for other in [wrong.replace(helper+"(", "other.sample_output("),
                  wrong.replace("path = ", "if optional:\n    path = ")]:
        plan["files"][path] = other
        validate_review(req, report, draft=True)


def test_dynamic_draft_identifies_literal_empty_observer_without_rejecting_real_development_calls():
    from hypoloom.verification_contract import validate_probe_calls
    source = """import hypoloom_probe as hp
with hp.check("public_training") as c:
    sample = c.call_public(hp, "observe_sample", cls=Trainer, name="fit", run=lambda: None)
    c.equal(len(sample.calls), 0)
"""
    def errors(code):
        messages = []
        validate_probe_calls(code, "probe.py", smoke=False, dynamic=True, draft_calls=[], draft_errors=messages)
        return messages
    assert "line 3: observe_sample" in errors(source)[0]
    for real in ("run_sample", "lambda: candidate(batch)", "lambda: evaluate()"):
        assert not errors(source.replace("lambda: None", real))
    assert not errors(source.replace("call_public(hp,", "call_public(other,"))
    validate_probe_calls(source, "probe.py", smoke=False, dynamic=True)


def test_bound_sample_module_argument_keeps_missing_check_diagnostics_in_dynamic_drafts():
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    plan = report["probe"]
    plan["checks"].extend(dict(plan["checks"][0], id=key) for key in ("formal_entrypoint", "reload", "score"))
    ctx = dict(context(req), dynamic_workflow={}, entrypoint_smoke={"args": ["--tiny"], "outputs": ["out"]})
    req = replace(req, schema_version=51, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    path = plan["argv"][1]
    source = """import hypoloom_probe as hp
def main():
    with hp.check("fixture") as c:
        sample = c.call_public(hp, "observe_sample", cls=None, name="score_pair")
        c.equal(len(sample.calls), 0)
if __name__ == "__main__": main()
"""
    for cls in ("None", "Trainer"):
        plan["files"][path] = source.replace("cls=None", "cls=" + cls)
        validate_review(req, report)
        with pytest.raises(ValueError, match=r"missing check\(\).*reload, score") as exc:
            validate_review(req, report, draft=True)
        assert ("observe_sample" in str(exc.value)) == (cls == "None")
        assert "formal_entrypoint" not in str(exc.value)
    # An actual escape of the module can still register both checks in a helper.
    plan["files"][path] += "register_more(hp)\n"
    validate_review(req, report, draft=True)


def test_dynamic_draft_shows_independent_source_errors_in_one_correction():
    from hypoloom.verification_contract import instructions
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    probe = report["probe"]
    probe["checks"].append(dict(probe["checks"][0], id="formal_entrypoint"))
    ctx = {**context(req), "dynamic_workflow": {}, "entrypoint_smoke": {"args": ["--tiny"], "outputs": ["sample.json"]},
           "implementation_requirements": {"fixture": {"public_call": "example.archive.read", "description": "Reload."}}}
    req = replace(req, schema_version=51, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    path = probe["argv"][1]
    code = ("from hypoloom_probe import check, call_public\n"
            "with check('formal_entrypoint') as c: c.true(done)\n"
            "result = call_public(other, 'run', path)\n"
            "with check('fixture') as c: c.true(result.ok)\n")
    probe["files"][path] = code
    report["coverage"]["covered"] = [{"condition": "Intended reload", "check_ids": ["fixture"]}]
    with pytest.raises(ValueError) as error:
        validate_review(req, report, draft=True)
    for text in ("line 2", "Host already runs formal_entrypoint", "line 3", "named inputs",
                 "line 4", "c.call_public(example.archive", "inspect coverage.covered must be []"):
        assert text in str(error.value)
    assert "formal_entrypoint belongs only in probe.checks" in str(error.value)
    probe["files"][path] = code.replace("check('formal_entrypoint')", "check('formal_entrypoint_output')")
    with pytest.raises(ValueError) as renamed:
        validate_review(req, report, draft=True)
    assert "undeclared assertion 'formal_entrypoint_output'" in str(renamed.value)
    assert "move output assertions into an existing declared block" in str(renamed.value)
    assert "Use one block per declared ID" not in str(renamed.value)
    probe["files"][path] = code
    message = instructions(req)
    assert "coverage.covered=[]" in message and "one row per Profile check" not in message
    assert "Use probe_required to obtain" in message and "supplied replay helper" in message
    assert "or rerun that sample" not in message
    with pytest.raises(ValueError, match="named inputs"):
        validate_review(req, report)
    probe["files"][path] = code.replace("'run', path", "'run', path=path")
    with pytest.raises(ValueError, match="Host already runs formal_entrypoint"):
        validate_review(req, report)
    probe["files"][path] = ("from hypoloom_probe import check\nwith check('fixture') as c:\n"
        "    result = c.call_public(archive, 'read', path=path)\n    c.true(result.ok)\n")
    with pytest.raises(ValueError, match="inspect coverage.covered"):
        validate_review(req, report, draft=True)
    report["coverage"]["covered"] = []
    validate_review(req, report, draft=True)


@pytest.mark.parametrize("direct", [
    "from project.mix import weights, blend",
    "from project.mix import blend as helper",
    "from project.mix import *",
    "import project.mix as m\nhelper=m.blend",
    "from project import mix as helper\nexpected=helper.blend(x)",
    "import project.mix\nexpected=project.mix.weights(x)",
    "import project.mix as m\nexpected=getattr(m, 'weights')(x)",
    "import project.mix as m\nexpected=c.call_public(m, 'blend', x=x)",
    "from hypoloom_probe import call_public as run\nimport project.mix as m\nexpected=run(m, 'blend', x=x)",
])
def test_verifier_cannot_use_the_declared_candidate_helper_to_compute_its_reference(direct):
    from hypoloom.verification_contract import instructions
    base = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(base).typed_candidate)
    path = report["probe"]["argv"][1]
    code = ("from hypoloom_probe import check\nwith check('fixture') as c:\n"
            "    c.equal(c.call_public(archive, 'read', seed=3), expected)\n")
    rule = {"description": "Compare to independent reference", "public_call": "project.archive.read"}
    ctx = {**context(base), "dynamic_workflow": {}, "implementation_requirements": {"fixture": rule}}

    def request():
        return replace(base, input_artifacts=(embedded(base.input_artifacts[0].ref, ctx),))

    files = report["probe"]["files"]
    files[path] = direct + "\n" + code
    validate_review(request(), report)
    rule["exclude_probe_symbols"] = ["project.mix.blend", "project.mix.weights"]
    req = request()
    assert "project.mix.blend" in instructions(req)
    for draft in (True, False):
        with pytest.raises(ValueError, match=r"line \d+.*fixture.*project\.mix.*independent"):
            validate_review(req, report, draft=draft)
    files[path] = ("import project.mix as m\nfrom reference import blend\n"
                   "expected=blend(m.components(x))  # project.mix.blend remains in the model\n" + code)
    validate_review(req, report, draft=True)
    validate_review(req, report)
    files["verification/extra.py"] = direct
    with pytest.raises(ValueError, match="extra.py.*fixture"):
        validate_review(req, report)


def test_public_requirement_draft_guides_the_probe_without_rewriting_old_reports():
    from hypoloom.verification_contract import instructions
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    path = report["probe"]["argv"][1]
    source = ("from hypoloom_probe import check as verify\nwith verify('fixture') as c:\n"
              "    c.true(not hasattr(scorer, 'read'), 'no reload method')\n")
    report["probe"]["files"][path] = source
    ctx = {**context(req), "dynamic_workflow": {},
           "implementation_requirements": {"fixture": "Observe a real reload"}}
    def request():
        return replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    validate_review(request(), report)
    ctx["implementation_requirements"]["fixture"] = {
        "description": "Observe a real reload", "public_call": "example.archive.read"}
    assert "c.call_public(example.archive, 'read'" in instructions(request())
    with pytest.raises(ValueError, match=r"line 2.*fixture.*c.call_public\(example.archive, 'read'"):
        validate_review(request(), report, draft=True)
    for code in ("verify_actual(c)", "c.equal(c.call_public(archive, 'read', seed=3), expected)"):
        report["probe"]["files"][path] = source + "    " + code + "\n"
        validate_review(request(), report, draft=True)


@pytest.mark.parametrize("invoke", ["main()", "if __name__ == '__main__': main()"])
def test_dynamic_draft_checks_direct_main_before_spending_a_probe(invoke):
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    path = report["probe"]["argv"][1]
    rule = {"description": "Observe a real reload", "public_call": "example.archive.read"}
    ctx = dict(context(req), dynamic_workflow={}, implementation_requirements={"fixture": rule})
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    program = ("from hypoloom_probe import check\ndef main():\n"
               "    with check('fixture') as c:\n        c.true(callable(archive.read))\n")
    report["probe"]["files"][path] = program + invoke
    validate_review(req, report)
    with pytest.raises(ValueError, match=r"line 3.*fixture.*c.call_public"):
        validate_review(req, report, draft=True)
    for source in (program, program + 'if enabled: main()', program + 'main = other\n' + invoke,
                   program.replace('def main', '@decorate\ndef main') + invoke,
                   program.replace('    with', '    if other: return\n    with') + invoke,
                   program.replace('    with', '    yield 1\n    with') + invoke,
                   program + "        validate(c)\n" + invoke):
        report["probe"]["files"][path] = source
        validate_review(req, report, draft=True)


def test_standalone_public_call_cannot_be_the_last_observation_in_a_bound_check():
    from hypoloom.verification_contract import validate_probe_calls
    header = "from hypoloom_probe import check\nwith check('fusion') as c:\n"
    call = "    c.call_public(torch.testing, 'assert_close', actual=a, expected=b)\n"
    assertion = "    c.true(torch.isfinite(a).all().item())\n"
    rules = {"fusion": {"public_call": "torch.testing.assert_close"}}
    def errors(body):
        issues = []
        validate_probe_calls(header + body, "probe.py", smoke=True, dynamic=True, draft_rules=rules,
                             draft_calls=[], draft_errors=issues)
        return issues
    assert "after" in errors(assertion + call)[0]
    assert not errors(call + assertion)
    assert not errors("    verify(c)\n" + call)
    assert not errors(call + assertion + call)
    assert not errors("    c.true(c.call_public(api, 'assert_close', value=a))\n")
    validate_probe_calls(header + call, "probe.py", smoke=True, dynamic=True)


def test_explicit_empty_public_inputs_are_flagged_only_in_bound_drafts():
    from hypoloom.verification_contract import validate_probe_calls
    header = "from hypoloom_probe import check\nwith check('reload') as c:\n"
    call = "    model = c.call_public(api, 'load_checkpoint', **{})\n"
    assertion = "    c.true(model is not live)\n"
    rules = {"reload": {"public_call": "api.load_checkpoint"}}

    def errors(body, bound=rules):
        messages = []
        validate_probe_calls(header + body, "probe.py", smoke=True, dynamic=True, draft_rules=bound,
                             draft_calls=[], draft_errors=messages)
        return " ".join(messages)

    assert "load_checkpoint" in errors(call + assertion)
    assert "observed" in errors("    try:\n    " + call + "    except Exception: pass\n" + assertion)
    for inputs in ("", ", **observed.arguments", ", **{'path': path}", ", **inputs, **{}", ", path=path"):
        assert not errors(call.replace(", **{}", inputs) + assertion)
    assert not errors(call + call.replace("**{}", "path=path") + assertion)
    assert not errors(call + "    verify(c)\n" + assertion)
    assert not errors(call + assertion, {})
    validate_probe_calls(header + call + assertion, "probe.py", smoke=True, dynamic=True)


def test_public_reload_draft_does_not_accept_a_vacuous_identity_test():
    from hypoloom.verification_contract import validate_probe_calls
    source = """from hypoloom_probe import check
with check('reload') as c:
    model = c.call_public(api, 'load_checkpoint', path=path)
    c.true(model is not live or model is live)
"""
    rules = {"reload": {"public_call": "api.load_checkpoint"}}
    def errors(text):
        messages = []
        validate_probe_calls(text, "probe.py", smoke=True, dynamic=True, draft_rules=rules,
                             draft_calls=[], draft_errors=messages)
        return messages
    assert "always true" in errors(source)[0]
    assert not errors(source.replace("or model is live", "or model is original"))
    assert not errors(source.replace("model is", "next(iterator) is"))
    validate_probe_calls(source, "probe.py", smoke=True, dynamic=True)


def test_bound_comparison_draft_requires_an_independent_operand():
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    path = report["probe"]["argv"][1]
    rule = {"description": "Compare the observed tensor with an independent reference",
            "public_call": "torch.testing.assert_close"}
    ctx = {**context(req), "dynamic_workflow": {}, "implementation_requirements": {"fixture": rule}}
    bound = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    header = "from hypoloom_probe import check\nwith check('fixture') as c:\n"
    def compare(left, right):
        return (f"    out = c.call_public(torch.testing, 'assert_close', actual={left}, expected={right})\n"
                "    c.true(out is None)\n")
    for fixed in ("a", "torch.tensor([1.])", "[1.0]", "logits[batch['mask'].bool()]", "x[:, 1:]"):
        report["probe"]["files"][path] = header + compare(fixed, fixed)
        validate_review(bound, report)
        with pytest.raises(ValueError, match="line 2.*fixture.*independent"):
            validate_review(bound, report, draft=True)
    constant = "    a = torch.tensor([1.])\n"
    report["probe"]["files"][path] = header + constant + compare("a", "torch.tensor([1.])")
    with pytest.raises(ValueError, match="independent"):
        validate_review(bound, report, draft=True)
    same = constant + "    b = torch.tensor([1.])\n"
    for check in (compare("a", "b"), compare("a", "a.clone()")):
        report["probe"]["files"][path] = header + same + check
        with pytest.raises(ValueError, match="independent"):
            validate_review(bound, report, draft=True)
    for body in (compare("seen[0].result", "expected"), compare("x", "torch.tensor([1.])"),
                 compare("x[mask]", "y[mask]"), compare("x[0]", "x[1]"),
                 compare("x[next(keys)]", "x[next(keys)]"), compare("predict()[0]", "predict()[0]"),
                 compare("x[:, :2]", "x[:, 2:]"), compare("x[fn()]", "x[fn()]"),
                 same + "    mutate(a)\n" + compare("a", "b"),
                 constant + "    b = observe(a)\n" + compare("a", "b"),
                 constant + "    model(a)\n" + compare("a", "torch.tensor([1.])"),
                 compare("provider.tensor([1.])", "provider.tensor([1.])"),
                 compare("x", "x") + "    verify_actual(c)\n",
                 compare("run(batch)", "run(batch)"), compare("x", "x") + compare("x", "other")):
        report["probe"]["files"][path] = header + body
        validate_review(bound, report, draft=True)
    report["probe"]["files"][path] = header + compare("x", "x.clone()")
    validate_review(bound, report)
    with pytest.raises(ValueError, match="independent"):
        validate_review(bound, report, draft=True)


def test_finite_loss_draft_needs_a_real_batch_even_when_an_empty_control_is_present():
    from hypoloom.verification_contract import validate_probe_calls
    prefix = "from hypoloom_probe import check\nwith check('finite_losses') as c:\n"
    call = "    answer = c.call_public(api, 'evaluate_batches', batches=[])\n"
    rules = {"finite_losses": {"public_call": "api.evaluate_batches", "description": "Verify loss"}}
    def errors(source):
        messages = []
        validate_probe_calls(source, "probe.py", smoke=True, dynamic=True, draft_rules=rules,
                             draft_calls=[], draft_errors=messages)
        return messages
    assert "nonempty" in errors(prefix + call)[0]
    assert not errors(prefix + call + call.replace("[]", "[batch]"))
    assert not errors(prefix + call + "    verify_loss(bound=c)\n")
    assert not errors(prefix + call.replace("batches=[]", "**inputs"))
    assert not errors(prefix.replace("finite_losses", "empty_control") + call)
    validate_probe_calls(prefix + call, "probe.py", smoke=True, dynamic=True)


def test_dynamic_review_draft_cannot_group_distinct_profile_evidence_in_one_claim():
    from hypoloom.verification_contract import instructions
    req, report = review_request(version=51)
    ctx = context(req)
    ctx.update(dynamic_workflow={}, implementation_requirements={"reload": "Reload", "fit": "Fit"})
    ctx["probe_plan"]["checks"] = [
        dict(ctx["probe_plan"]["checks"][0], id=k) for k in ("reload", "fit")]
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    assert "one row per Profile check" in instructions(req)
    report.update(verdict="inconclusive", probe=None, coverage={
        "covered": [{"condition": "All outputs observed", "check_ids": ["reload", "fit"]}],
        "uncovered": [{"condition": "edge", "blocking": True, "reason": "Cannot reproduce one case."}]})
    validate_review(req, report)  # Replay the persisted contract using its original rules.
    with pytest.raises(ValueError, match="one Profile check"):
        validate_review(req, report, draft=True)
    amended = dict(report, verdict="probe_required", probe=deepcopy(ctx["probe_plan"]))
    amended["probe"]["checks"][0]["purpose"] = "different purpose"
    with pytest.raises(ValueError, match="preserve every declared.*one Profile check"):
        validate_review(req, amended, draft=True)
    ctx["probe_evidence"]["usable"] = True
    ctx["probe_attempt_id"] = ctx["probe_evidence"]["attempt_id"]
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    with pytest.raises(ValueError, match="preserve every declared.*one Profile check.*blocking=true.*reload"):
        validate_review(req, amended, draft=True)
    report["coverage"]["covered"] = [{"condition": "Observed two training steps", "check_ids": ["fit"]}]
    report["coverage"]["uncovered"].append(
        {"condition": "reload", "reason": "Only manual weights were loaded.", "blocking": True})
    validate_review(req, report, draft=True)


def test_closed_resources_require_captured_inputs_without_replaying_loader_or_exposing_error_text():
    from hypoloom.verification_contract import instructions
    req, _ = review_request(version=51)
    ctx = {**context(req), "dynamic_workflow": {}}
    ctx["probe_evidence"]["observation"]["stderr"] = "ValueError: private feature cache is closed"
    msg = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "batches=[call.captured]" in msg and "private feature" not in msg
    ctx["probe_evidence"]["observation"]["stderr"] = "FixtureError: undeclared entrypoint sample output: private.bin"
    msg = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "sample.output / name" in msg and "private.bin" not in msg
    obs = ctx["probe_evidence"]["observation"]
    obs["stderr"] = ""
    obs["check_results"] = {"checks": [{"status": "ERROR", "details": [
        "FixtureError: private.load requires c.call_public(private, 'load', **inputs) and an independent assertion after it returns."]}]}
    msg = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "call.arguments" in msg and "caught exception" in msg and "private.load" not in msg


@pytest.mark.parametrize("remaining", [0, 1])
@pytest.mark.parametrize("comparison", ["VALUE", "DELTA_FROM_BASELINE"])
def test_dynamic_review_identifies_the_selected_axis_and_the_registered_comparison(remaining, comparison):
    from hypoloom.verification_contract import instructions
    req, _ = review_request(version=51)
    arithmetic = {"comparison": comparison, "direction": "MAXIMIZE", "reduction": "WORST",
                  "unit_count": 2, "replicates_per_unit": 2}
    ctx = {**context(req), "phase": "review", "probe_repairs_remaining": remaining,
           "implementation_requirements": {"finite_losses": "observe losses", "training_runtime": "check both paths"},
           "dynamic_workflow": {"measurement_arithmetic": arithmetic}}
    msg = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "retrieval" in msg and "masked classes" in msg and "outside" in msg
    assert "sample and formal" in msg
    assert ("stop_before=True" in msg) == bool(remaining)
    assert ("Use VALUE as given" in msg) == (comparison == "VALUE")
    if not remaining:
        assert "only the probe" in msg and "inconclusive" in msg
        assert "probe_required" not in msg


@pytest.mark.parametrize("phase,remaining", [("inspect", 2), ("review", 1), ("review", 0)])
def test_verifier_requires_evidence_for_the_active_training_and_selection_paths(phase, remaining):
    from hypoloom.verification_contract import instructions
    req, _ = review_request(version=51)
    ctx = {**context(req), "phase": phase, "probe_repairs_remaining": remaining,
           "implementation_requirements": {"finite_losses": "check real loss", "training_runtime": "check both paths"},
           "dynamic_workflow": {"required_assertions": ["finite_losses", "training_runtime"]}}
    msg = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "Profile" in msg and "both paths" in msg and "zero fits" in msg
    assert "training history" in msg and "public losses" in msg and "nonempty" in msg
    assert "unknown" in msg and "top-k" in msg and "only when active" in msg and "missing required mechanism" in msg
    assert "each fit" in msg and "training and validation" in msg
    assert "Trace real loaders, public fit and independent reload" not in msg


@pytest.mark.parametrize("phase", ["inspect", "review"])
def test_verifier_distinguishes_a_partial_entrypoint_from_fixed_parser_cases(phase):
    from hypoloom.verification_contract import instructions
    req, _ = review_request(version=51)
    ctx = {**context(req), "phase": phase, "probe_repairs_remaining": 1,
           "entrypoint_smoke": {"args": ["--sample"], "outputs": ["result.json"]},
           "dynamic_workflow": {"parser_files": ["parse.py"], "required_negative_case": "dip"}}
    def prompt():
        return instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    msg = prompt()
    assert "partial entrypoint" in msg and "formal writer" in msg and "smoke/" in msg
    if phase == "review":
        assert "each gap" in msg and "author flags" in msg
    ctx.pop("entrypoint_smoke")
    assert "partial entrypoint" not in prompt()


def test_review_retains_parser_units_and_locates_nested_fields_without_echoing_values():
    from hypoloom.verification_contract import instructions
    req, _ = review_request(version=51)
    ctx = context(req)
    ctx.update(dynamic_workflow={}, paired_measurement=True)
    ctx["probe_plan"]["checks"] = [{"id": "parser_behavior"}]
    ctx["probe_evidence"]["observation"]["check_results"] = {"checks": [
        {"id": "runtime", "status": "ERROR", "details": ["KeyError: 'hidden_value'"]}]}
    text = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "Host computes each delta" in text
    assert "nested" in text and "KeyError" in text and "hidden_value" not in text


def test_failed_probe_guidance_targets_comparisons_and_missing_behavior_without_echoing_source():
    from hypoloom.verification_contract import instructions
    req, _ = review_request(version=51)
    ctx = context(req)
    ctx["dynamic_workflow"] = {"required_negative_case": "adverse"}
    ctx["probe_evidence"]["observation"]["check_results"] = {"checks": [
        {"id": "values", "status": "FAIL", "failures": 2, "details": ["FAIL: private_value"]},
        {"id": "training", "status": "NOT_RUN"},
    ]}
    text = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "file:line" in text and "NOT_RUN" in text and "private_value" not in text
    assert "observe_calls" in text and "call.arguments" in text and "call.result" in text
    assert "across cases" in text


def test_profile_control_in_value_measurement_keeps_value_parser_semantics():
    from hypoloom.verification_contract import instructions
    req, _ = review_request(version=51)
    ctx = context(req)
    ctx.update(dynamic_workflow={"parser_files": ["parser.py"]}, paired_measurement=False)
    ctx["implementation_requirements"] = {"paired_control": "Compare the two scoring paths on matched inputs."}
    text = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "Run both admitted scoring paths" in text
    assert "independent reconstruction of that same arm" in text
    assert "Host computes each delta" not in text
    del ctx["implementation_requirements"]
    text = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "Run both admitted scoring paths" not in text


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


def test_repair_reports_all_conflicting_coverage_ids_in_one_correction():
    req, report = review_request(version=51)
    ctx = context(req)
    ctx["probe_evidence"]["usable"] = True
    ctx["probe_attempt_id"] = ctx["probe_evidence"]["attempt_id"]
    names = ["paired_control", "public_training", "training_runtime"]
    plan = ctx["probe_plan"]
    plan["checks"].extend(dict(plan["checks"][0], id=name) for name in names)
    report["probe"]["checks"] = deepcopy(plan["checks"])
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    report["coverage"] = {"covered": [{"condition": "partial", "check_ids": [key]} for key in names],
                          "uncovered": [{"condition": key, "blocking": True, "reason": "Missing behavior"}
                                        for key in reversed(names)]}
    with pytest.raises(ValueError) as error:
        validate_review(req, report, draft=True)
    assert all(key in str(error.value) for key in names)
    assert "one check ID per covered row" in str(error.value)
    report["coverage"]["covered"] = []
    validate_review(req, report, draft=True)


def test_dynamic_repair_returns_independent_conflicts_together_without_rewriting_the_draft():
    req, report = review_request(version=51)
    ctx = dict(context(req), dynamic_workflow={})
    ctx["probe_evidence"]["usable"] = True
    ctx["probe_attempt_id"] = ctx["probe_evidence"]["attempt_id"]
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    report["findings"] = [{"id": "issue", "severity": "blocker", "message": "Incorrect scoring",
                           "evidence_refs": [req.immutable_context_refs[0]], "resolution_condition": "Rescore",
                           "followup_of": None}]
    report["probe"]["checks"][0]["id"] = "invented"
    report["coverage"] = {"covered": [], "uncovered": [
        {"condition": "invented", "blocking": True, "reason": "The parser case is missing"}]}
    original = deepcopy(report)
    with pytest.raises(ValueError) as caught:
        validate_review(req, report, draft=True)
    message = str(caught.value)
    assert "changes_required" in message and "preserve every declared" in message
    assert "blocking=true" in message and "fixture" in message and "invented" not in message
    assert report == original
    with pytest.raises(ValueError, match="candidate blockers"):
        validate_review(req, report)
    report["findings"] = []
    with pytest.raises(ValueError, match="preserve every declared.*blocking=true"):
        validate_review(req, report, draft=True)


def test_successful_probe_repair_is_versioned_and_needs_specific_missing_evidence():
    req, report = review_request(version=49)
    ctx = context(req)
    ctx["probe_evidence"]["usable"] = True
    ctx["probe_attempt_id"] = ctx["probe_evidence"]["attempt_id"]
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    assert probe_repair_plan(req) == ctx["probe_plan"]
    gap = {"condition": "unrelated", "blocking": True, "reason": "Missing assertion"}
    report["coverage"] = {"covered": [], "uncovered": [gap]}
    with pytest.raises(ValueError, match="blocking.*required.*fixture"):
        validate_review(req, report)
    gap["condition"] = "fixture"
    validate_review(req, report)
    report["coverage"]["covered"] = [{"condition": "done", "check_ids": ["fixture"]}]
    with pytest.raises(ValueError, match="blocking.*fixture.*covered"):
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

def test_profile_selects_comparison_of_observed_constructions():
    from hypoloom.verification_contract import instructions
    req, _ = review_request(version=51)
    rule = {"public_call": "hypoloom_probe.observe_configurations", "description": "Observe both settings"}
    ctx = {**context(req), "implementation_requirements": {"training_runtime": rule}, "dynamic_workflow": {}}
    msg = instructions(replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),)))
    assert "observe_configurations" in msg and "build(call)" in msg and "config(arguments)" in msg
    assert "sample.configurations" in msg and "zero calls" in msg and "stop_before=True" not in msg


@pytest.mark.parametrize("expr", ["watch(Data, '__init__')", "watch(cls=loader, name='_get')", "watch(mod, 12)"])
def test_dynamic_draft_rejects_nonpublic_observation_before_probe_only(expr):
    req = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    report = deepcopy(FakeAgent().invoke(req).typed_candidate)
    ctx = {**context(req), "dynamic_workflow": {}}
    req = replace(req, input_artifacts=(embedded(req.input_artifacts[0].ref, ctx),))
    probe = report["probe"]
    source = ("from hypoloom_probe import check, observe_calls as watch\n"
              "with check('fixture') as c:\n"
              f"    with {expr} as calls:\n        c.true(len(calls) == 1)\n")
    probe["files"][probe["argv"][1]] = source
    validate_review(req, report)
    with pytest.raises(ValueError, match=r"line 3.*observe_calls.*public.*constructor"):
        validate_review(req, report, draft=True)
    for valid in ["watch(Trainer, 'fit')", "watch(mod, 'Build')", "watch(mod, dynamic)", "other.observe_calls(mod, '_private')"]:
        probe["files"][probe["argv"][1]] = source.replace(expr, valid)
        validate_review(req, report, draft=True)
