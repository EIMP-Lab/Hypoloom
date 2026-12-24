from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from hypoloom.agent_aci import EmbeddedInput
from hypoloom.domain import AgentCommand
from hypoloom.fake_agent import FakeAgent, default_request
from hypoloom.verification_probe import execution_files, RUNNER_PATH, RESULT_PATH, decode_result, validate_result
from hypoloom.verification_contract import context, validate_review, review_schema


def declared(key="values", kind="assertion", required=True):
    return {"id": key, "kind": kind, "required": required, "purpose": "Exercise captured values", "basis": "Independent hand calculation"}


def test_public_call_in_a_check_records_the_return_without_claiming_coverage(tmp_path):
    source = """from hypoloom_probe import check
class API:
    def restore(self, *, checkpoint):
        return checkpoint.upper()
api = API()
with check('verified') as c:
    value = c.call_public(api, 'restore', checkpoint='private')
    c.equal(len(value), 7)
with check('unverified') as c:
    for i in range(10):
        c.call_public(api, 'restore', checkpoint='private')
with check('failure') as c:
    for i in range(10):
        c.call_public(api, 'restore', checkpoint='private')
    c.equal(1, 0)
"""
    checks = [declared(name) for name in ("verified", "unverified", "failure")]
    _, result, assessment = run_probe(tmp_path, source, checks, dynamic=True)
    ok, empty, failed = result["checks"]
    assert not assessment["passed"]
    assert ok["status"] == "PASS" and ok["assertions"] == 1
    assert "API.restore returned" in ok["details"][0] and "verification/probe.py:7" in ok["details"][0]
    assert "private" not in str(result)
    assert empty["status"] == "ERROR" and empty["assertions"] == 0
    assert "no assertions executed" in empty["details"]
    assert failed["status"] == "FAIL" and failed["failures"] == 1
    assert failed["details"][-1].startswith("FAIL: equality")


def test_public_call_checks_signature_but_keeps_candidate_failures(tmp_path):
    from hypoloom.verification_contract import validate_probe_calls, probe_actions
    with pytest.raises(ValueError, match="named inputs"):
        validate_probe_calls("from hypoloom_probe import call_public as cp\ncp(api,'load',path)",
                             "verification/probe.py", smoke=False, dynamic=True)
    source = """
from hypoloom_probe import check, call_public
class Interface:
    def load(self, cache, checkpoint):
        if cache == 'invalid':
            raise TypeError('inside loader')
        return (cache, checkpoint)
api = Interface()
with check('valid') as c:
    c.equal(call_public(api, 'load', checkpoint='best.pt', cache='data'), ('data', 'best.pt'))
with check('wrong') as c:
    call_public(api, 'load', path='best.pt')
with check('missing') as c:
    call_public(api, 'build_model')
with check('internal') as c:
    call_public(api, 'load', cache='invalid', checkpoint='best.pt')
"""
    checks = [declared(k) for k in ("valid", "wrong", "missing", "internal")]
    process, result, checked = run_probe(tmp_path, source, checks, dynamic=True)
    assert process.returncode != 0 and not checked["passed"]
    rows = result["checks"]
    assert rows[0]["status"] == "PASS" and "inside loader" in str(rows[3]["details"])
    actions = probe_actions(rows, checks, author_smoke=False, previous={})
    assert set(actions["verifier_fixtures"]) == {"wrong", "missing"}
    assert "load(cache, checkpoint)" in actions["verifier_fixtures"]["wrong"]
    assert not actions["fixture_only"]


def run_probe(tmp_path, source, checks=None, *, smoke=None, formal_argv=None, dynamic=False, **options):
    checks = checks or [declared()]
    probe = {"checks": checks, "argv": ["python", "verification/probe.py"]}
    files = execution_files({**probe, "files": {"verification/probe.py": source}}, attempt_id="probe-1",
                            report_ref="inspection-1", smoke=smoke, formal_argv=formal_argv, dynamic=dynamic, **options)
    files["verification/probe.py"] = source.encode()
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    result = subprocess.run([sys.executable, str(tmp_path / RUNNER_PATH)], cwd=tmp_path, capture_output=True, timeout=10)
    document = decode_result((tmp_path / RESULT_PATH).read_bytes())
    return result, document, validate_result(document, checks, attempt_id="probe-1", report_ref="inspection-1")


@pytest.mark.parametrize("body,ok", [
    ("c.true(not hasattr(scorer, 'load'))", False),
    ("c.equal(reader.load(seed=2), 4)", False),
    ("c.equal(c.call_public(other, 'load', seed=2), 4)", False),
    ("c.equal(c.call_public(reader, 'other', seed=2), 4)", False),
    ("c.equal(2, 2)\n    c.call_public(reader, 'load', seed=2)", False),
    ("c.equal(c.call_public(reader, 'load', seed=2), 4)", True),
    ("for i in range(10): c.equal(i, i)\n    c.equal(c.call_public(reader, 'load', seed=2), 4)", True),
])
def test_specific_public_call_must_return_in_its_own_check_before_assertion(tmp_path, body, ok):
    from types import MappingProxyType
    for module in ("reader", "other"):
        (tmp_path / "verification").mkdir(exist_ok=True)
        (tmp_path / "verification" / (module + ".py")).write_text(
            "def load(*, seed): return 2 * seed\nother = load\n")
    source = f"""from hypoloom_probe import check
import reader, other
scorer = object()
with check('unrelated') as c:
    c.equal(c.call_public(reader, 'load', seed=2), 4)
with check('reload') as c:
    {body}
"""
    requirements = {"reload": MappingProxyType({"description": "Reload the actual artifact.",
                                               "public_call": "reader.load"}),
                    "unrelated": "Existing text checks still work."}
    child, result, assessment = run_probe(tmp_path, source, [declared("unrelated"), declared("reload")],
                                          dynamic=True, requirements=requirements)
    assert (child.returncode == 0) is ok
    assert assessment["passed"] is ok
    first, second = result["checks"]
    assert first["status"] == "PASS"
    if ok:
        assert second["status"] == "PASS"
        assert any(line.startswith("CALL: reader.load returned") for line in second["details"])
    else:
        assert second["status"] == "ERROR"
        assert any(line.startswith("FixtureError: ") and "reader.load" in line for line in second["details"])


@pytest.mark.parametrize("mode", ["train", "frozen", "bypass", "error", "summary", "no_assertion"])
def test_bound_sample_observation_reuses_outputs_and_requires_behavior(tmp_path, mode):
    entry = tmp_path / "entry.py"
    (tmp_path / "engine.py").write_text("class Engine:\n    def fit(self, *, batch): return 2 * batch\n")
    entry.write_text("""import sys
from pathlib import Path
from engine import Engine
assert sys.argv[1:] == ["--smoke"]
if "hypoloom_probe" in sys.modules and MODE == "error":
    raise RuntimeError("broken replay")
if MODE not in ("frozen", "bypass"):
    Engine().fit(batch=3)
Path("result").write_text("complete")
""".replace("MODE", repr(mode)))
    source = """import sys
from pathlib import Path
import hypoloom_probe as hp
sys.path.insert(0, str(Path.cwd()))
from engine import Engine
original = Engine.fit
sample = None
with hp.check("observed") as c:
    if MODE == "summary":
        c.equal(hp.sample_output("result").read_text(), "complete")
    else:
        sample = c.call_public(hp, "observe_sample", cls=Engine, name="fit",
                               capture=lambda call: call.arguments["batch"])
        if MODE != "no_assertion":
            c.equal(len(sample.calls), 0 if MODE == "frozen" else 1)
            if sample.calls:
                c.equal((sample.calls[0].captured, sample.calls[0].result), (3, 6))
with hp.check("reload") as c:
    c.true(Engine.fit is original)
    if sample is not None:
        c.true(sample.output != Path.cwd())
        c.equal((sample.output / "result").read_text(), "complete")
        Path("replay-dir").write_text(str(sample.output))
""".replace("MODE", repr(mode))
    process, report, assessment = run_probe(tmp_path, source,
        [declared(k) for k in ("formal_entrypoint", "observed", "reload")], dynamic=True,
        smoke={"args": ["--smoke"], "outputs": ["result"]}, formal_argv=["python", str(entry)],
        requirements={"observed": {"public_call": "hypoloom_probe.observe_sample",
                                   "description": "Observe the admitted fit boundary."}})
    smoke, observed, reload = report["checks"]
    assert smoke["status"] == reload["status"] == "PASS"
    assert (process.returncode == 0) is assessment["passed"] is (mode in {"train", "frozen"})
    if mode in {"error", "summary", "no_assertion"}:
        assert observed["status"] == "ERROR"
        assert ("broken replay" if mode == "error" else "hypoloom_probe.observe_sample") in str(observed["details"])
    else:
        assert observed["status"] == ("FAIL" if mode == "bypass" else "PASS")
        assert "CALL: hypoloom_probe.observe_sample returned" in str(observed["details"])
    if mode not in {"error", "summary"}:
        assert not Path((tmp_path / "replay-dir").read_text()).exists()
    assert (tmp_path / "result").read_text() == "complete"


@pytest.mark.parametrize("smoke,operation", [(False, True), (False, False), (True, True)])
def test_probe_supplied_operation_is_required_only_without_a_submitted_sample(tmp_path, smoke, operation):
    script = tmp_path / "sample.py"
    script.write_text("from pathlib import Path\nPath('sample').write_text('ok')\n")
    source = """import hypoloom_probe as hp
class Reader:
    def load(self, n): return n + 1
with hp.check("calls") as c:
    result = c.call_public(hp, "observe_sample", cls=Reader, name="load", run=OPERATION)
    c.equal(result.output, 6)
    c.equal(result.calls[0].arguments["n"], 5)
""".replace("OPERATION", "(lambda: Reader().load(5))" if operation else "None")
    checks = ([declared("formal_entrypoint")] if smoke else []) + [declared("calls")]
    child, report, assessment = run_probe(tmp_path, source, checks,
        formal_argv=["python", str(script)], dynamic=True,
        smoke={"args": ["--smoke"], "outputs": ["sample"]} if smoke else None,
        requirements={"calls": {"description": "Run a bounded development example.",
                                "public_call": "hypoloom_probe.observe_sample"}})
    assert (child.returncode == 0) is assessment["passed"] is (not smoke and operation)
    if not assessment["passed"]:
        assert "bounded run callable" in str(report["checks"][-1]["details"])


@pytest.mark.parametrize("mode", ["ok", "failure", "bypass"])
def test_replay_sample_observes_the_captured_python_command_in_a_fresh_directory(tmp_path, mode):
    entry = tmp_path / "scripts" / "entry.py"
    entry.parent.mkdir()
    (entry.parent / "training.py").write_text(
        "class Trainer:\n    def fit(self, *, batch): return batch * 3\n")
    entry.write_text("""import sys
from pathlib import Path
from training import Trainer
assert sys.argv[1:] == ["--config", "frozen", "--smoke"]
assert not Path("sample").exists()
if "hypoloom_probe" in sys.modules and MODE == "failure":
    raise SystemExit(7)
if MODE != "bypass":
    assert Trainer().fit(batch=4) == 12
Path("sample").write_text("fit: yes")
sys.path.append("temporary-path")
raise SystemExit(0)
""".replace("MODE", repr(mode)))
    source = """import sys
from pathlib import Path
from hypoloom_probe import check, observe_calls, replay_sample, sample_output
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from training import Trainer
before = (Path.cwd(), list(sys.argv), list(sys.path), Trainer.fit)
with check("observed") as c:
    with observe_calls(Trainer, 'fit') as calls, replay_sample() as output:
        c.true(output != Path.cwd())
        c.equal((output / "sample").read_text(), "fit: yes")
        c.equal(len(calls), 1, "observed fits")
        if calls:
            c.equal(calls[0].arguments["batch"], 4)
            c.equal(calls[0].result, 12)
    c.true(not output.exists())
with check("cleanup") as c:
    c.equal(before, (Path.cwd(), sys.argv, sys.path, Trainer.fit))
    c.equal(sample_output("sample").read_text(), "fit: yes")
"""
    checks = [declared(k) for k in ("formal_entrypoint", "observed", "cleanup")]
    process, report, assessment = run_probe(tmp_path, source, checks, dynamic=True,
        smoke={"args": ["--smoke"], "outputs": ["sample"]},
        formal_argv=["python", str(entry), "--config", "frozen"])
    smoke, observation, cleanup = report["checks"]
    assert smoke["status"] == cleanup["status"] == "PASS"
    assert (process.returncode == 0) is assessment["passed"] is (mode == "ok")
    if mode == "failure":
        assert "7" in str(observation["details"])
    elif mode == "bypass":
        assert observation["status"] == "FAIL" and "observed fits" in str(observation["details"])


@pytest.mark.parametrize("mode", ["no_sample", "failed", "outside", "shell", "no_assertions"])
def test_sample_replay_requires_a_successful_captured_script_and_independent_assertions(tmp_path, mode):
    work = tmp_path / "capture"
    work.mkdir()
    script = (tmp_path if mode == "outside" else work) / "entry.py"
    script.write_text("from pathlib import Path\nPath('result').write_text('ok')\n"
                      + ("raise SystemExit(9)" if mode == "failed" else ""))
    argv = ["/bin/sh", "-c", "echo ok > result"] if mode == "shell" else ["python", str(script)]
    source = """from hypoloom_probe import check, replay_sample
with check("replay") as c:
    with replay_sample() as output:
        value = (output / "result").read_text()
"""
    checks = [declared("replay")]
    smoke = None
    if mode != "no_sample":
        smoke = {"args": ["--small"], "outputs": ["result"]}
        checks.insert(0, declared("formal_entrypoint"))
    _, report, assessment = run_probe(work, source, checks, dynamic=True, smoke=smoke, formal_argv=argv)
    assert not assessment["passed"]
    row = report["checks"][-1]
    assert row["status"] == "ERROR" and row["assertions"] == 0
    if mode == "no_assertions":
        assert "no assertions executed" in row["details"]
    else:
        assert "FixtureError: replay_sample" in str(row["details"])


def test_late_assertion_failures_displace_passes_without_weakening_equality(tmp_path):
    source = """
from hypoloom_probe import check
with check("values") as c:
    for i in range(12):
        c.true(True, f"control {i}")
    delta = 0.609 - 0.603
    c.equal(delta, 0.006, "raw difference")
    c.close(delta, 0.006, rtol=0, atol=1e-12)
    c.close(delta, 0.003, rtol=0, atol=1e-12, message="adjusted margin")
"""
    proc, result, checked = run_probe(tmp_path, source, dynamic=True)
    assert proc.returncode and not checked["passed"]
    row = result["checks"][0]
    assert (row["status"], row["assertions"], row["failures"]) == ("FAIL", 15, 2)
    assert len(row["details"]) == 8
    assert row["details"][-2].startswith("FAIL: raw difference: actual=0.006000000000000005")
    assert row["details"][-1].startswith("FAIL: adjusted margin:")


def test_failed_assertions_locate_the_actual_comparison_in_a_loop(tmp_path):
    from hypoloom.verification_contract import probe_actions
    source = """from hypoloom_probe import check
with check("values") as c:
    for parsed in (0.25, -0.25, 0.25):
        c.true(abs(parsed) == 0.25)
    for seed, (base, changed) in enumerate([(0.25, 0.75), (0.5, 0.5)]):
        c.equal(base, changed, f"raw control seed={seed}")
        c.equal(changed, 0.75)
    c.true(False, "x" * 600)
"""
    proc, result, assessed = run_probe(tmp_path, source, dynamic=True)
    row, = result["checks"]
    assert proc.returncode and not assessed["passed"] and row["failures"] == 3
    failed = [s for s in row["details"] if s.startswith("FAIL: ")]
    assert failed[:2] == [
        "FAIL: raw control seed=0: actual=0.25, expected=0.75 [verification/probe.py:6 #4]",
        "FAIL: equality: actual=0.5, expected=0.75 [verification/probe.py:7 #7]",
    ]
    assert len(failed[2]) == 512 and failed[2].endswith(" [verification/probe.py:8 #8]")
    assert not probe_actions([row], [declared()], author_smoke=False, previous={})
    _, legacy, _ = run_probe(tmp_path, source)
    assert legacy["checks"][0]["details"][3] == failed[0].split(" [")[0]


def test_missing_key_locates_the_lookup_without_assuming_fixture_ownership(tmp_path):
    (tmp_path / "candidate.py").write_text("value = {}['missing']\n")
    source = """import runpy
from hypoloom_probe import check
with check("local"):
    value = {"settings": {"workers": 0}}["workers"]
with check("remote"):
    runpy.run_path("candidate.py")
"""
    _, result, _ = run_probe(tmp_path, source, [declared("local"), declared("remote")], dynamic=True)
    local, remote = result["checks"]
    assert local["status"] == remote["status"] == "ERROR"
    assert local["details"] == ["KeyError: 'workers' [verification/probe.py:4]"]
    assert remote["details"] == ["KeyError: 'missing'"]


def test_assert_diagnostics_do_not_label_candidate_frames_as_verifier_code(tmp_path):
    (tmp_path / "candidate.py").write_text("assert False, 'in candidate'\n")
    source = """import runpy
from hypoloom_probe import check
with check("local"):
    assert False, 'in verifier'
with check("remote"):
    runpy.run_path('candidate.py')
"""
    _, result, _ = run_probe(tmp_path, source, [declared("local"), declared("remote")], dynamic=True)
    local, remote = result["checks"]
    assert local["details"] == ["AssertionError: in verifier [verification/probe.py:4]"]
    assert remote["details"] == ["AssertionError: in candidate"]


@pytest.mark.parametrize("source,fixture", [
    ("ast.parse('missing')", True),
    ("exec(compile('cache_split_hash', '<extracted>', 'exec'), {})", True),
    ("state, model = (1, 2, 3, 4)", True),
    ("exec(compile('a,b = (1,2,3)', '<extracted>', 'exec'), {})", False),
    ("import runpy; runpy.run_path('candidate.py')", False),
    ("exec(compile('cache_split_hash', 'candidate.py', 'exec'), {})", False),
    ("exec(compile('def f(): return missing\\nf()', '<extracted>', 'exec'), {})", False),
])
def test_unscoped_error_is_attributed_only_to_verifier_setup(tmp_path, source, fixture):
    from hypoloom.verification_contract import probe_actions, can_repair_probe
    (tmp_path / "candidate.py").write_text("exec('missing_dependency')\n")
    process, result, checked = run_probe(tmp_path, source, dynamic=True)
    assert process.returncode and not checked["passed"]
    assert result["checks"][0]["status"] == "NOT_RUN"
    def actions(previous):
        return probe_actions(result["checks"], [declared()], author_smoke=False, previous=previous,
                             runner_errors=result["errors"])
    ctx = {"phase": "review", "probe_repairs_remaining": 1, "probe_repair_limit": 3, "dynamic_workflow": {},
           "probe_actions": actions({}), "probe_evidence": {"terminal_reason": "FAILED", "observation": {"check_results": result}}}
    request = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    assert can_repair_probe(request, ctx) == fixture
    assert not can_repair_probe(request, dict(ctx, probe_actions=actions(ctx["probe_actions"])))
    if fixture:
        result["checks"][0]["status"] = "FAIL"
        assert not can_repair_probe(request, dict(ctx, probe_actions=actions({})))


@pytest.mark.parametrize("operation,fixture", [
    ("saved, model = load()", True),
    ("saved, model, manifest, split, extra = load()", True),
    ("a,b,c,d,e,*rest = load()", True),
    ("broken_loader()", False),
    ("saved, model = broken_iterator()", False),
    ("saved, model = zip([1, 2], [1], strict=True)", False),
    ("raise ValueError('too many values to unpack (expected 2)')", False),
    ("c.true(False, 'candidate assertion failed')\n    saved, model = load()", False),
])
def test_only_unpacking_in_the_verifier_can_use_the_fixture_repair(tmp_path, operation, fixture):
    from hypoloom.verification_contract import can_repair_probe, probe_actions
    # Import the loader beside the runner, outside the verifier's declared files.
    (tmp_path / "verification").mkdir()
    (tmp_path / "verification/api.py").write_text("""
def load():
    return 'saved', 'model', 'manifest', 'split'
def broken_loader():
    saved, model = load()
def broken_iterator():
    yield 'saved'
    raise ValueError('too many values to unpack (expected 2)')
""")
    source = f"""from hypoloom_probe import check
from api import load, broken_loader, broken_iterator
with check('reload') as c:
    for _ in range(8):
        c.true(True, 'prior observation')
    {operation}
"""
    checks = [declared("reload")]
    process, result, checked = run_probe(tmp_path, source, checks, dynamic=True)
    assert process.returncode and not checked["passed"]
    row, = result["checks"]
    assert row["status"] == "ERROR"
    actions = probe_actions([row], checks, author_smoke=False, previous={})
    assert bool(actions.get("fixture_only")) == fixture
    ctx = {"phase": "review", "probe_repairs_remaining": 1, "probe_repair_limit": 3, "dynamic_workflow": {},
           "probe_actions": actions, "probe_evidence": {"terminal_reason": "FAILED", "observation": {"check_results": result}}}
    request = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    assert can_repair_probe(request, ctx) == fixture
    if fixture:
        assert "FixtureError: ValueError:" in row["details"][-1]
        repeated = probe_actions([row], checks, author_smoke=False, previous=actions)
        assert not can_repair_probe(request, dict(ctx, probe_actions=repeated))
        _, legacy, _ = run_probe(tmp_path, source, checks, dynamic=False)
        assert not probe_actions(legacy["checks"], checks, author_smoke=False, previous={})


@pytest.mark.parametrize("train,validation,status,failures", [
    ("1.5", "2.0", "PASS", 0), ("float('inf')", "2.0", "FAIL", 1),
    ("1.5", "float('inf')", "FAIL", 1), ("float('-inf')", "float('nan')", "FAIL", 2),
    ("True", "1", "ERROR", 0), ("0.25", "None", "ERROR", 0),
])
def test_probe_checks_both_actual_losses(tmp_path, train, validation, status, failures):
    from hypoloom.verification_contract import probe_actions
    source = f"""from hypoloom_probe import check
with check('values') as c:
    c.finite_losses(train={train}, validation={validation})
"""
    process, result, checked = run_probe(tmp_path, source, dynamic=True)
    row, = result["checks"]
    assert (process.returncode == 0) == checked["passed"] == (status == "PASS")
    assert (row["status"], row["failures"]) == (status, failures)
    if status != "ERROR":
        assert row["assertions"] == 2
        assert "train loss=" in row["details"][0] and "validation loss=" in row["details"][1]
    assert not probe_actions([row], [declared()], author_smoke=False, previous={})


def test_observe_calls_tracks_real_fit_inputs_and_reuses_returned_losses(tmp_path):
    source = """from hypoloom_probe import check, observe_calls
class Base:
    def fit(self, train_loader, *, val_loader, epochs=1):
        self.steps += epochs
        return [{"train": sum(train_loader), "validation": sum(val_loader)}]
class Trainer(Base):
    steps = 0
def public_entry(trainer, train, val):
    return trainer.fit(train, val_loader=val)
trainer, train, val = Trainer(), [1., 2.], [float("inf")]
with check("training") as c:
    with observe_calls(Trainer, "fit") as calls:
        history = public_entry(trainer, train, val)
    c.equal(len(calls), 1)
    call, = calls
    c.true(call.arguments["self"] is trainer and call.arguments["train_loader"] is train)
    c.true(call.arguments["val_loader"] is val and call.arguments["epochs"] == 1)
    c.true(call.result is history and trainer.steps == 1)
    c.true("fit" not in vars(Trainer))
with check("loss") as c:
    c.finite_losses(**call.result[0])
with check("unobserved") as c:
    with observe_calls(Trainer, "fit") as unused:
        assert callable(trainer.fit)
    c.equal(len(unused), 1)
"""
    checks = [declared(k) for k in ("training", "loss", "unobserved")]
    proc, result, assessed = run_probe(tmp_path, source, checks, dynamic=True)
    assert proc.returncode and not assessed["passed"]
    assert [(r["status"], r["failures"]) for r in result["checks"]] == [
        ("PASS", 0), ("FAIL", 1), ("FAIL", 1)]
    assert "validation loss=inf" in result["checks"][1]["details"][1]


@pytest.mark.parametrize("mode,status", [
    ("ok", "PASS"), ("wrong", "FAIL"), ("alias", "FAIL"), ("empty", "ERROR"), ("no_return", "ERROR"),
    ("no_build", "ERROR"), ("no_fit", "ERROR"), ("zero", "PASS"), ("frozen_as_train", "ERROR"),
    ("wrong_helper", "ERROR"), ("no_assertion", "ERROR"), ("shared_dict", "FAIL"),
])
def test_observe_configurations_reaches_each_pre_fit_boundary(tmp_path, mode, status):
    source = """import hypoloom_probe as hp
mode = MODE
fits, builds = [], []
class Train:
    def __init__(self, arm):
        self.arm = arm
    def fit(self, *, rate):
        fits.append(self.arm)
        return 'history'

def sample():
    if mode not in ('zero', 'frozen_as_train'):
        for arm in ('left', 'right'):
            Train(arm).fit(rate=1)

def build(call):
    arm = call.arguments['self'].arm
    builds.append(arm)
    if mode != 'no_return':
        target = 'left' if mode == 'alias' else arm
        Train(target).fit(rate=2 if mode in ('wrong', 'shared_dict') and arm == 'right' else 1)

shared = {}
def config(a):
    if mode == 'shared_dict':
        shared.update(arm=a['self'].arm, rate=a['rate'])
        return shared
    return {} if mode == 'empty' else {'arm': a['self'].arm, 'rate': a['rate']}

key = 'observe_sample' if mode == 'wrong_helper' else 'observe_configurations'
args = {} if mode in ('zero', 'no_build', 'wrong_helper') else dict(build=build, config=config)
if mode == 'no_fit':
    args = dict(config=config)
original = Train.fit
with hp.check('settings') as c:
    observed = c.call_public(hp, key, cls=Train, name='fit', run=sample, **args)
    if mode != 'no_assertion':
        c.equal([a.result for a in observed.calls], [] if mode == 'zero' else ['history', 'history'])
        if mode != 'wrong_helper':
            c.equal(len(observed.configurations), len(observed.calls))
            c.true(all(set(a) == set(b) == {"arm","rate"} for a,b in observed.configurations))
with hp.check('clean') as c:
    c.true(Train.fit is original)
    c.equal(fits, [] if mode in ('zero', 'frozen_as_train') else ['left','right'])
    if mode == 'ok':
        c.equal(builds, ['left', 'right'])
""".replace('MODE', repr(mode))
    _, report, assessed = run_probe(tmp_path, source, [declared('settings'), declared('clean')], dynamic=True,
        requirements={'settings': {'public_call': 'hypoloom_probe.observe_configurations'}})
    observed, clean = report['checks']
    assert clean['status'] == 'PASS' and observed['status'] == status, report
    assert assessed['passed'] == (status == "PASS")
    if mode in ("wrong", "alias", "shared_dict"):
        assert observed["failures"] == 1 and observed["assertions"] >= 4
        assert "sample vs formal settings #2" in str(observed['details'])


def test_stop_before_compares_actual_construction_without_running_formal_training(tmp_path):
    source = """from hypoloom_probe import check, observe_calls
fits, cleaned = [], []
class Base:
    def fit(self, loader, *, loss='ce'):
        fits.append(loader)
        return 0.25
class Trainer(Base):
    def __init__(self, width):
        self.width = width
def unit(arm, smoke):
    try:
        trainer = Trainer(64 if smoke or arm == 'control' else 32)
        return trainer.fit('small' if smoke else 'all')
    except Exception:
        raise RuntimeError('unexpected training failure')
    finally:
        cleaned.append(arm)
def config(call):
    return {'width': call.arguments['self'].width, 'loss': call.arguments['loss']}
for arm in ('control', 'candidate'):
    with check(arm) as c:
        with observe_calls(Trainer, 'fit') as sample:
            unit(arm, True)
        c.equal(sample[0].result, 0.25)
        with observe_calls(Trainer, 'fit', stop_before=True) as formal:
            unit(arm, False)
        c.equal(formal[0].arguments['loader'], 'all')
        c.true(not hasattr(formal[0], 'result'))
        c.same_config(config(sample[0]), config(formal[0]))
with check('restore') as c:
    c.equal(fits, ['small', 'small'])
    c.equal(cleaned, ['control', 'control', 'candidate', 'candidate'])
    c.true('fit' not in vars(Trainer))
"""
    checks = [declared(k) for k in ("control", "candidate", "restore")]
    _, result, assessed = run_probe(tmp_path, source, checks, dynamic=True)
    rows = result["checks"]
    assert not assessed["passed"] and [r["status"] for r in rows] == ["PASS", "FAIL", "PASS"]
    assert "width 64 vs 32" in rows[1]["details"][-1]


def test_stop_before_distinguishes_missing_calls_and_construction_errors(tmp_path):
    source = """from hypoloom_probe import check, observe_calls
class Trainer:
    def fit(self):
        raise AssertionError('unexpected training')
original = Trainer.fit
with check('missing') as c:
    with observe_calls(Trainer, 'fit', stop_before=True):
        c.true(True)
with check('swallowed'):
    with observe_calls(Trainer, 'fit', stop_before=True):
        try: Trainer().fit()
        except BaseException: pass
with check('error'):
    with observe_calls(Trainer, 'fit', stop_before=True):
        raise ValueError('bad config')
with check('capture'):
    with observe_calls(Trainer, 'fit', stop_before=True, capture=lambda call: call.result):
        Trainer().fit()
with check('restore') as c:
    c.true(Trainer.fit is original)
"""
    checks = [declared(k) for k in ("missing", "swallowed", "error", "capture", "restore")]
    _, result, assessed = run_probe(tmp_path, source, checks, dynamic=True)
    rows = result["checks"]
    assert not assessed["passed"] and [r["status"] for r in rows] == ["ERROR"] * 4 + ["PASS"]
    assert all("FixtureError" in str(rows[i]["details"]) for i in (0, 1, 3))
    assert rows[2]["details"] == ["ValueError: bad config"]


def test_stopping_before_a_required_public_call_cannot_prove_a_return(tmp_path):
    site = tmp_path / "verification"
    site.mkdir()
    (site / "entry.py").write_text("def train(*, width): return width\n")
    source = """import entry
from hypoloom_probe import check, observe_calls
with check('train') as c:
    with observe_calls(entry, 'train', stop_before=True) as calls:
        c.call_public(entry, 'train', width=16)
    c.equal(calls[0].arguments['width'], 16)
"""
    req = {"train": {"description": "Exercise training.", "public_call": "entry.train"}}
    _, result, assessed = run_probe(tmp_path, source, [declared("train")], dynamic=True, requirements=req)
    row, = result["checks"]
    assert not assessed["passed"] and row["status"] == "ERROR"
    assert row["assertions"] == 1 and "after it returns" in str(row["details"])


def test_capture_observes_return_before_the_sample_closes_its_loader(tmp_path):
    source = """from hypoloom_probe import check, observe_calls
class Loader:
    closed = False
    def __iter__(self):
        if self.closed: raise ValueError("feature cache is closed")
        return iter([(2, 3)])
class Trainer:
    def fit(self, val_loader):
        return sum(next(iter(val_loader)))
def sample():
    loader = Loader()
    try: return Trainer().fit(loader)
    finally: loader.closed = True
def capture(call):
    batch = next(iter(call.arguments["val_loader"]))
    return batch, call.result
original = Trainer.fit
with check("observed") as c:
    with observe_calls(Trainer, "fit", capture=capture) as calls:
        c.equal(sample(), 5)
    call, = calls
    c.equal(call.captured, ((2, 3), 5))
    c.true(call.arguments["val_loader"].closed)
    try: capture(call)
    except ValueError as e: c.equal(str(e), "feature cache is closed")
    else: c.true(False, "late read unexpectedly succeeded")
with check("broken"):
    with observe_calls(Trainer, "fit", capture=lambda call: call.arguments["missing"]):
        sample()
with check("restored") as c:
    c.true(Trainer.fit is original)
    c.equal(sample(), 5)
"""
    _, result, assessment = run_probe(tmp_path, source, [declared(k) for k in ("observed", "broken", "restored")],
                                      dynamic=True)
    assert not assessment["passed"]
    observed, broken, after = result["checks"]
    assert observed["status"] == after["status"] == "PASS"
    assert observed["assertions"] == 4 and broken["status"] == "ERROR"
    assert "FixtureError" in str(broken["details"]) and "missing" in str(broken["details"])


def test_observe_module_calls_tracks_import_site_and_restores_it_even_after_error(tmp_path):
    site = tmp_path / "verification"
    site.mkdir()
    (site / "reader.py").write_text("def load(*, seed=1): return 2 * seed\n")
    (site / "entry.py").write_text("from reader import load\ndef predict(): return load(seed=2)\n")
    source = """from hypoloom_probe import check, observe_calls
import entry, reader
with check("path") as c:
    try:
        with observe_calls(entry, "load") as calls, observe_calls(reader, "load") as origin:
            c.equal(entry.predict(), 4)
            raise LookupError("stop")
    except LookupError:
        pass
    c.equal(len(calls), 1)
    c.equal(calls[0].arguments["seed"], 2)
    c.equal(calls[0].result, 4)
    c.equal(len(origin), 0)
    c.true(entry.load is reader.load)
with check("reload") as c:
    with observe_calls(reader, "load") as calls:
        c.equal(reader.load(), 2)
    c.equal(len(calls), 1)
"""
    requirements = {"reload": {"description": "Independent reload.", "public_call": "reader.load"}}
    _, result, assessment = run_probe(tmp_path, source, [declared("path"), declared("reload")],
                                      dynamic=True, requirements=requirements)
    observed, required = result["checks"]
    assert observed["status"] == "PASS"
    assert not assessment["passed"] and required["status"] == "ERROR"
    assert any("reader.load" in detail for detail in required["details"])


def test_observe_calls_restores_method_and_keeps_candidate_errors(tmp_path):
    from hypoloom.verification_contract import probe_actions
    source = """from hypoloom_probe import check, observe_calls
class Trainer:
    def fit(self):
        raise TypeError("inside fit")
original = Trainer.fit
with check("training"):
    with observe_calls(Trainer, "fit", capture=lambda _: 1 / 0) as calls:
        Trainer().fit()
with check("after") as c:
    c.true(Trainer.fit is original)
    c.equal(len(calls), 1)
    c.true(not hasattr(calls[0], "result"))
with check("unknown"):
    with observe_calls(Trainer, "missing"):
        pass
"""
    checks = [declared(k) for k in ("training", "after", "unknown")]
    _, result, assessed = run_probe(tmp_path, source, checks, dynamic=True)
    rows = result["checks"]
    assert not assessed["passed"] and rows[0]["details"] == ["TypeError: inside fit"]
    assert rows[1]["status"] == "PASS" and rows[2]["status"] == "ERROR"
    actions = probe_actions(rows, checks, author_smoke=False, previous={})
    assert not actions["fixture_only"] and set(actions["verifier_fixtures"]) == {"unknown"}


def test_finite_top_k_logits_can_overflow_both_reduced_losses_on_cpu(tmp_path):
    pytest.importorskip("torch")
    source = """import torch
from torch.nn.functional import cross_entropy
from hypoloom_probe import check
base = torch.tensor([[3., 2., 1., 0.]] * 2, dtype=torch.float32, device='cpu')
labels = torch.tensor([3, 3], device='cpu')
selected = torch.zeros_like(base, dtype=torch.bool).scatter_(-1, base.topk(3).indices, True)
masked = base.masked_fill(~selected, torch.finfo(base.dtype).min)
correction = torch.ones_like(base).masked_fill(~selected, 0.)
corrected = base + correction
for key, train, validation in [('both', masked, masked), ('eval', corrected, masked),
                               ('fixed', corrected, corrected)]:
    with check(key) as c:
        c.true(torch.isfinite(train).all() and torch.isfinite(validation).all())
        c.finite_losses(train=cross_entropy(train, labels, weight=base.new_ones(4)).item(),
                        validation=cross_entropy(validation, labels).item())
"""
    checks = [declared(key) for key in ("both", "eval", "fixed")]
    process, result, checked = run_probe(tmp_path, source, checks, dynamic=True)
    assert process.returncode and not checked["passed"]
    assert [(row["status"], row["failures"]) for row in result["checks"]] == [
        ("FAIL", 2), ("FAIL", 1), ("PASS", 0)]
    assert result["checks"][1]["details"][-1].startswith("FAIL: validation loss=inf [verification/probe.py:")


@pytest.mark.parametrize("mode,passed", [("normal", True), ("missing", False), ("import_failure", False),
    ("empty", False), ("symlink", False), ("stale", False)])
def test_formal_entrypoint_checks_real_command_and_new_output(tmp_path, monkeypatch, mode, passed):
    entry = tmp_path / "app" / "main.py"
    entry.parent.mkdir()
    (entry.parent / "dependency.py").write_text("VALUE = 'expected'\n")
    entry.write_text("""import os, sys
from pathlib import Path
from dependency import VALUE
assert os.environ['SAMPLE_SETTING'] == VALUE
assert sys.argv[1:3] == ['--config', 'frozen']
assert sys.argv[3:5] == ['--fixture', 'tiny']
mode = sys.argv[5]
if mode == 'import_failure': import absent_sample_dependency
if mode == 'normal': Path('sample.json').write_text('42')
if mode == 'empty': Path('sample.json').touch()
if mode == 'symlink': Path('sample.json').symlink_to(__file__)
""")
    monkeypatch.setenv("SAMPLE_SETTING", "expected")
    if mode == "stale": (tmp_path / "sample.json").write_text("42")
    checks = [declared("formal_entrypoint"), declared()]
    smoke = {"args": ["--fixture", "tiny", mode], "outputs": ["sample.json"]}
    process, report, assessment = run_probe(tmp_path, "from hypoloom_probe import check\n"
        "with check('values') as c: c.equal(1, 1)\n", checks, smoke=smoke,
        formal_argv=["python", str(entry), "--config", "frozen"])
    assert (process.returncode == 0) is assessment["passed"] is passed
    assert (report["checks"][0]["status"] == "PASS") is passed


def test_submission_smoke_check_is_required_and_receipt_bound():
    request = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    ctx = {**context(request), "entrypoint_smoke": {"args": ["--tiny"], "outputs": ["raw/value.json"]}}
    request = replace(request, input_artifacts=(EmbeddedInput.from_bytes(request.input_artifacts[0].ref,
        "application/json", json.dumps(ctx).encode()),))
    report = deepcopy(FakeAgent().invoke(request).typed_candidate)
    validate_review(request, report)
    report["probe"]["checks"] = [c for c in report["probe"]["checks"] if c["id"] != "formal_entrypoint"]
    with pytest.raises(ValueError, match="formal_entrypoint"):
        validate_review(request, report)


@pytest.mark.parametrize("body,status", [
    ("c.equal(2, 2)", "PASS"),
    ("c.same_config({'depth': 1, 'amp': False}, {'amp': False, 'depth': 1})", "PASS"),
    ("c.same_config({'depth': 1}, {'depth': 16})", "FAIL"),
    ("c.same_config({'depth': True}, {'depth': 1})", "FAIL"),
    ("c.same_config({}, {})", "ERROR"),
    ("c.same_config({'depth': 1}, {'width': 1})", "ERROR"),
    ("c.same_config({'lr': float('nan')}, {'lr': float('nan')})", "ERROR"),
    ("c.equal(1, 2); c.equal(2, 2)", "FAIL"),
    ("print('PASS')", "ERROR"),
    ("raise TypeError('bad probe')", "ERROR"),
    ("assert False, 'wrong result'", "FAIL"),
    ("c.true(None is not None, 'missing gradient')", "FAIL"),
])
def test_runner_records_actual_assertions_and_preserves_failure(tmp_path, body, status):
    process, document, assessed = run_probe(tmp_path, "from hypoloom_probe import check\nwith check('values') as c:\n " + body + "\n")
    assert document["checks"][0]["status"] == status
    assert assessed["passed"] is (status == "PASS")
    assert (process.returncode == 0) is assessed["passed"]


@pytest.mark.parametrize("source", ["print('PASS')", "raise SystemExit(0)",
    "from hypoloom_probe import check\nwith check('other') as c: c.true(True)",
    "from hypoloom_probe import check\nwith check('values') as c: c.true(True)\nwith check('values') as c: c.true(True)"])
def test_omitted_early_exit_and_duplicate_checks_do_not_pass(tmp_path, source):
    process, _, assessed = run_probe(tmp_path, source)
    assert process.returncode and not assessed["passed"]


def test_probe_distinguishes_correct_reduction_and_mutant(tmp_path):
    for denominator, expected in ((2, True), (3, False)):
        folder = tmp_path / str(denominator)
        process, _, assessed = run_probe(folder, f"from hypoloom_probe import check\n"
            f"def candidate(xs): return sum(xs)/{denominator}\n"
            "with check('values') as c: c.close(candidate([2,4]),3.0)\n")
        assert assessed["passed"] is expected
        assert (process.returncode == 0) is expected


def test_measurement_executes_warmups_and_repetitions_and_is_not_an_assertion(tmp_path):
    _, document, assessed = run_probe(tmp_path,
        "from hypoloom_probe import check,measure\ncount=[0]\n"
        "def work(): count[0]+=1\n"
        "measure('timing',work,workload='one integer increment',warmup=2,repeats=7)\n"
        "with check('values') as c: c.equal(count[0],9)\n",
        [declared(), declared("timing", "measurement")])
    assert assessed["passed"]
    assert document["checks"][1]["status"] == "MEASURED"
    assert document["checks"][1]["assertions"] == 0
    assert document["checks"][1]["measurement"]["repeats"] == 7


def test_results_cannot_claim_pass_for_empty_assertion_or_wrong_binding(tmp_path):
    _, document, _ = run_probe(tmp_path, "from hypoloom_probe import check\nwith check('values') as c: c.equal(1,1)\n")
    for field, value in (("attempt_id", "old-probe"), ("report_ref", "old-report")):
        altered = {**document, field: value}
        with pytest.raises(ValueError, match="different"):
            validate_result(altered, [declared()], attempt_id="probe-1", report_ref="inspection-1")
    document["checks"][0]["assertions"] = 0
    with pytest.raises(ValueError, match="executed assertions"):
        validate_result(document, [declared()], attempt_id="probe-1", report_ref="inspection-1")
    for data in (b'{"checks":[],"checks":[]}', b'{"a":NaN}', b'{' * 65537):
        with pytest.raises(ValueError): decode_result(data)


def test_coverage_and_structured_evidence_are_required_even_with_successful_process(tmp_path):
    _, document, _ = run_probe(tmp_path, "from hypoloom_probe import check\nwith check('values') as c: c.equal(1,1)\n")
    request = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    ctx = {**context(request), "phase": "review", "probe_report_ref": "inspection-1",
        "probe_plan": {"checks": [declared()]}, "probe_evidence": {"usable": True, "attempt_id": "probe-1", "observation": {"check_results": document}}}
    request = replace(request, input_artifacts=(EmbeddedInput.from_bytes(request.input_artifacts[0].ref, "application/json", json.dumps(ctx).encode()),))
    report = FakeAgent().invoke(request).typed_candidate
    validate_review(request, report)
    for change in ("coverage", "blocking", "failed_check"):
        altered = deepcopy(report)
        if change == "coverage": altered["coverage"]["covered"] = []
        elif change == "blocking": altered["coverage"]["uncovered"] = [{"condition": "target CUDA", "reason": "not executed", "blocking": True}]
        else:
            ctx["probe_evidence"]["observation"]["check_results"]["checks"][0].update(status="FAIL", failures=1)
            request = replace(request, input_artifacts=(EmbeddedInput.from_bytes(request.input_artifacts[0].ref, "application/json", json.dumps(ctx).encode()),))
        with pytest.raises(ValueError): validate_review(request, altered)


def test_native_correction_uses_real_profile_and_same_semantic_validator(tmp_path):
    from verifier_qualification import verifier_runtime
    from hypoloom.full_cc_runtime import structured_output_validation_cap
    from hypoloom.claude_agent_host import _native_candidate_check, _output_schema, _prompt
    from hypoloom.native_output import NativeOutputValidator, call_validator
    runtime, budget = verifier_runtime("mimo-v2.6-pro")
    request = default_request(AgentCommand.VERIFY_IMPLEMENTATION)
    config = EmbeddedInput.from_bytes("fixture--expert-config", "application/json", json.dumps({"node_runtime": runtime}).encode())
    request = replace(request, input_artifacts=(*request.input_artifacts, config),
        immutable_context_refs=(*request.immutable_context_refs, config.ref), required_model_identity=runtime["model"], budget=budget)
    assert structured_output_validation_cap(request) == 3
    prompt = json.loads(_prompt(request, tool_workspace=True))
    assert "supporting_refs and evidence_refs" in prompt["instruction"]
    response = FakeAgent().invoke(request).to_dict()
    schema = _output_schema(request, tool_workspace=True)
    response = {k: v for k, v in response.items() if k in schema["properties"]}
    response["declared_effects"] = [{"effect": item["effect"]} for item in response["declared_effects"]]
    response["typed_candidate"]["supporting_refs"] = ["R1"]
    candidate = deepcopy(response)
    candidate["typed_candidate"]["probe"]["argv"][0] = "python3"
    server = NativeOutputValidator(tmp_path / "output.sock", output_schema=_output_schema(request, tool_workspace=True),
        session_id="test-session", max_failed_validations=3, max_request_bytes=1024*1024,
        deadline_at=time.monotonic()+5, candidate_check=_native_candidate_check(request, None))
    def call(value):
        return call_validator(str(server.socket_path), session_id="test-session", last_assistant_message=json.dumps(value),
            max_request_bytes=1024*1024, timeout_seconds=2)
    try:
        assert call(candidate)["decision"] == "block"
        assert call(response) == {}
        assert server.snapshot()["accepted"] and server.snapshot()["rejected_count"] == 1
        assert call(candidate)["decision"] == "block"
        assert call(candidate) == {}
        assert not server.snapshot()["accepted"] and server.snapshot()["rejected_count"] == 3
    finally: server.close()


def test_legacy_verifier_contract_remains_readable():
    request = replace(default_request(AgentCommand.VERIFY_IMPLEMENTATION), schema_version=34)
    report = FakeAgent().invoke(request).typed_candidate
    assert "coverage" not in report and "checks" not in report["probe"]
    validate_review(request, report)
    assert "coverage" not in review_schema(request)["properties"]


def test_native_verifier_uses_compact_system_prompt_and_numbered_source(tmp_path):
    from hypoloom.claude_agent_host import _prompt, _output_schema
    from hypoloom.full_cc_runtime import full_cc_argv
    from hypoloom.verification_contract import SYSTEM_INSTRUCTIONS
    from test_full_cc_runtime import _workspace
    request = replace(default_request(AgentCommand.VERIFY_IMPLEMENTATION), schema_version=37)
    source = EmbeddedInput.from_bytes("fixture--implementation-source", "application/json", b'{"candidate.py":"def f():\\n    return 2\\n"}')
    request = replace(request, input_artifacts=(*request.input_artifacts, source), immutable_context_refs=(*request.immutable_context_refs, source.ref))
    before = source.content_bytes()
    prompt = json.loads(_prompt(request, tool_workspace=True))
    rendered = prompt["rendered_inputs"][-1]
    assert "1: def f():" in rendered["content_utf8"] and "2:     return 2" in rendered["content_utf8"]
    assert source.content_bytes() == before
    argv = full_cc_argv(bwrap=Path('/usr/bin/bwrap'), executable=tmp_path/'claude', request=request,
        model='mimo-v2.6-pro', workspace=_workspace(tmp_path), provider_socket=tmp_path/'provider.sock',
        host_socket=None, output_socket=tmp_path/'output.sock', output_schema=_output_schema(request, tool_workspace=True),
        output_schema_path=tmp_path/'schema.json', extra_paths=())
    assert argv[argv.index('--system-prompt')+1] == SYSTEM_INSTRUCTIONS
    assert argv[argv.index('--tools')+1] == 'Read,Glob,Grep'
    assert 'Stop' in json.loads(argv[argv.index('--settings')+1])['hooks']


def test_paired_comparison_executes_both_variants_in_alternating_order(tmp_path):
    checks = [declared(), declared("timing", "comparison")]
    process, document, assessed = run_probe(tmp_path,
        "from hypoloom_probe import check,compare\norder=[];syncs=[]\n"
        "compare('timing',lambda:order.append('r'),lambda:order.append('c'),"
        "workload='same list append, CPU',warmup=2,repeats=3,synchronize=lambda:syncs.append(1))\n"
        "with check('values') as c:\n"
        " c.equal(order,['r','c','c','r','r','c','c','r','r','c'])\n"
        " c.equal(len(syncs),20)\n", checks)
    assert process.returncode == 0 and assessed["passed"]
    measurement = document["checks"][1]["measurement"]
    assert measurement["repeats"] == 3 and measurement["device"] == "cpu"
    assert len(measurement["reference"]["samples_seconds"]) == 3
    assert measurement["speedup"] == measurement["reference"]["median_seconds"] / measurement["candidate"]["median_seconds"]
    for key, value in (("speedup", 999), ("device", "cuda")):
        forged = deepcopy(document)
        forged["checks"][1]["measurement"][key] = value
        if key == "device": forged["checks"][1]["measurement"]["synchronized"] = False
        with pytest.raises(ValueError): validate_result(forged, checks, attempt_id="probe-1", report_ref="inspection-1")
    forged = deepcopy(document)
    forged["checks"][1]["measurement"]["reference"]["median_seconds"] *= 2
    with pytest.raises(ValueError): validate_result(forged, checks, attempt_id="probe-1", report_ref="inspection-1")


@pytest.mark.parametrize("options", ["device='cuda'", "repeats=1", "warmup=-1", "workload=''"])
def test_invalid_comparison_cannot_generate_successful_evidence(tmp_path, options):
    workload = "" if "workload" in options else "workload='same work',"
    process, document, assessed = run_probe(tmp_path,
        "from hypoloom_probe import check,compare\nwith check('values') as c:c.equal(1,1)\n"
        f"compare('timing',lambda:1,lambda:1,{workload}{options})\n",
        [declared(), declared("timing", "comparison")])
    assert process.returncode != 0 and not assessed["passed"]
    assert document["checks"][1]["status"] == "ERROR"


def test_killed_probe_keeps_completed_and_unfinished_checks_without_passing(tmp_path):
    checks = [declared(), declared("stuck")]
    probe = {"checks": checks, "argv": ["python", "verification/probe.py"]}
    files = execution_files(probe, attempt_id="probe-1", report_ref="inspection-1")
    files["verification/probe.py"] = ("import time\nfrom hypoloom_probe import check\n"
        "with check('values') as c:c.equal(2,2)\nwith check('stuck') as c:time.sleep(60)\n").encode()
    for name, data in files.items():
        path = tmp_path / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
    process = subprocess.Popen([sys.executable, str(tmp_path / RUNNER_PATH)], cwd=tmp_path,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 5
        document = None
        while time.monotonic() < deadline:
            if (tmp_path / RESULT_PATH).exists():
                document = decode_result((tmp_path / RESULT_PATH).read_bytes())
                if document["checks"][0]["status"] == "PASS" and document["checks"][1]["status"] == "ERROR": break
            time.sleep(0.01)
        assert document and document["checks"][0]["status"] == "PASS"
        assert document["checks"][1]["status"] == "ERROR"
        assert not validate_result(document, checks, attempt_id="probe-1", report_ref="inspection-1")["passed"]
    finally:
        process.kill(); process.communicate(timeout=5)


@pytest.mark.parametrize("version,allowed", [(35, False), (36, False), (37, True)])
def test_comparison_is_versioned_without_changing_legacy_plans(version, allowed):
    request = replace(default_request(AgentCommand.VERIFY_IMPLEMENTATION), schema_version=version)
    report = deepcopy(FakeAgent().invoke(request).typed_candidate)
    report["probe"]["checks"].append(declared("timing", "comparison"))
    if allowed: validate_review(request, report)
    else:
        with pytest.raises(ValueError, match="unsupported check kind"): validate_review(request, report)
