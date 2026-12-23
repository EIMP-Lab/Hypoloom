"""Bounded engineering observations. The read-only Process entrypoint doubles as hypoloom_probe."""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import ExitStack, contextmanager
import copy
from functools import wraps
import inspect
import json
import math
import os
from pathlib import Path, PurePosixPath
import runpy
import stat
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from types import SimpleNamespace

MAX_CHECKS = 32
MAX_RESULT_BYTES = 64 * 1024
RUNNER_PATH = "verification/_hypoloom_runner.py"
PLAN_PATH = "verification/_hypoloom_plan.json"
RESULT_PATH = "verification-results.json"
ENTRYPOINT_CHECK = "formal_entrypoint"
RESERVED_PATHS = frozenset({RUNNER_PATH, PLAN_PATH})
_active = None


def validate_checks(checks, *, comparisons=True):
    if not isinstance(checks, list) or not 1 <= len(checks) <= MAX_CHECKS:
        raise ValueError("probe.checks must contain 1..32 dynamic checks")
    seen = set()
    for item in checks:
        if not isinstance(item, dict) or set(item) != {"id", "purpose", "basis", "kind", "required"}:
            raise ValueError("each check requires id, purpose, basis, kind and required")
        key = item["id"]
        if (not isinstance(key, str) or not key or len(key) > 64 or key in seen
                or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in key)):
            raise ValueError("check ids must be unique short ASCII identifiers")
        seen.add(key)
        if any(not isinstance(item[k], str) or not item[k].strip() or len(item[k]) > 2048 for k in ("purpose", "basis")):
            raise ValueError("each check needs a bounded purpose and expected-value basis")
        kinds = {"assertion", "measurement", "comparison"} if comparisons else {"assertion", "measurement"}
        if item["kind"] not in kinds or type(item["required"]) is not bool:
            raise ValueError("unsupported check kind or nonboolean required flag")
    if not any(c["kind"] == "assertion" and c["required"] for c in checks):
        raise ValueError("probe requires at least one required implementation assertion")
    return checks


def _unique(pairs, message="duplicate probe result member"):
    result = dict(pairs)
    if len(result) != len(pairs): raise ValueError(message)
    return result


def decode_result(data):
    if len(data) > MAX_RESULT_BYTES: raise ValueError("probe result exceeds 64 KiB")
    def nonfinite(_): raise ValueError("non-finite probe result")
    try: return json.loads(data, object_pairs_hook=_unique, parse_constant=nonfinite)
    except RecursionError as exc: raise ValueError("probe result nesting exceeds decoder limits") from exc


def validate_result(result, checks, *, attempt_id, report_ref):
    """Validate actual observations against the admitted plan; never infer meaning."""
    validate_checks(checks)
    if not isinstance(result, dict) or set(result) != {"attempt_id", "report_ref", "checks", "errors"}:
        raise ValueError("probe result requires its exact observation fields")
    if result["attempt_id"] != attempt_id or result["report_ref"] != report_ref:
        raise ValueError("probe result belongs to a different Attempt or report")
    errors = result["errors"]
    if not isinstance(errors, list) or len(errors) > 8 or any(not isinstance(e, str) or len(e) > 2048 for e in errors):
        raise ValueError("invalid probe errors")
    rows = result["checks"]
    if not isinstance(rows, list) or len(rows) != len(checks):
        raise ValueError("probe result omits declared checks")
    expected = {c["id"]: c for c in checks}
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "kind", "status", "assertions", "failures", "details", "seconds", "measurement"}:
            raise ValueError("invalid individual probe result")
        key = row["id"]
        if not isinstance(key, str) or key not in expected or key in seen or row["kind"] != expected[key]["kind"]:
            raise ValueError("probe result has duplicate, unknown or mismatched check ids")
        seen.add(key)
        if row["status"] not in {"PASS", "FAIL", "ERROR", "NOT_RUN", "MEASURED"}:
            raise ValueError("invalid check status")
        for field in ("assertions", "failures"):
            if type(row[field]) is not int or row[field] < 0: raise ValueError("invalid assertion count")
        if row["failures"] > row["assertions"]: raise ValueError("failures exceed assertions")
        if type(row["seconds"]) not in {int, float} or not math.isfinite(row["seconds"]) or row["seconds"] < 0:
            raise ValueError("invalid check duration")
        if not isinstance(row["details"], list) or len(row["details"]) > 8 or any(not isinstance(v, str) or len(v) > 512 for v in row["details"]):
            raise ValueError("invalid check details")
        if row["status"] == "PASS" and (row["kind"] != "assertion" or not row["assertions"] or row["failures"]):
            raise ValueError("PASS requires executed assertions without failures")
        if row["failures"] and row["status"] not in {"FAIL", "ERROR"}:
            raise ValueError("failed assertion cannot be overwritten by success")
        measurement = row["measurement"]
        if row["status"] == "MEASURED" and row["kind"] == "comparison":
            _validate_comparison(measurement)
        elif row["status"] == "MEASURED":
            if row["kind"] != "measurement" or not isinstance(measurement, dict) or set(measurement) != {"warmup", "repeats", "median_seconds", "min_seconds", "max_seconds", "workload", "synchronized"}:
                raise ValueError("MEASURED requires actual timing observations")
            if (type(measurement["warmup"]) is not int or not 0 <= measurement["warmup"] <= 10000
                    or type(measurement["repeats"]) is not int or not 1 <= measurement["repeats"] <= 10000
                    or type(measurement["synchronized"]) is not bool
                    or not isinstance(measurement["workload"], str) or len(measurement["workload"]) > 1024):
                raise ValueError("invalid measurement conditions")
            times = [measurement[k] for k in ("min_seconds", "median_seconds", "max_seconds")]
            if any(type(t) not in {int, float} or not math.isfinite(t) or t < 0 for t in times) or times != sorted(times):
                raise ValueError("invalid timing results")
        elif measurement is not None:
            raise ValueError("only MEASURED supplies timing results")
    passed = not errors and all(r["status"] in {"PASS", "MEASURED"}
        or r["status"] == "NOT_RUN" and not expected[r["id"]]["required"] for r in rows)
    return {"complete": True, "passed": passed, "checks": rows, "errors": errors}


def _validate_comparison(value):
    fields = {"warmup", "repeats", "workload", "device", "synchronized", "reference", "candidate", "speedup"}
    if not isinstance(value, dict) or set(value) != fields:
        raise ValueError("comparison requires paired timing observations and conditions")
    if (type(value["warmup"]) is not int or not 0 <= value["warmup"] <= 100
            or type(value["repeats"]) is not int or not 3 <= value["repeats"] <= 100
            or not isinstance(value["device"], str) or value["device"] not in {"cpu", "cuda"}
            or type(value["synchronized"]) is not bool
            or value["device"] == "cuda" and not value["synchronized"]
            or not isinstance(value["workload"], str) or not value["workload"].strip() or len(value["workload"]) > 1024):
        raise ValueError("comparison needs bounded repetitions, workload and synchronized CUDA")
    for name in ("reference", "candidate"):
        stats = value[name]
        if not isinstance(stats, dict) or set(stats) != {"samples_seconds", "min_seconds", "median_seconds", "max_seconds"}:
            raise ValueError("comparison requires actual samples and derived statistics")
        samples = stats["samples_seconds"]
        if (not isinstance(samples, list) or len(samples) != value["repeats"]
                or any(type(t) not in {int, float} or not math.isfinite(t) or t <= 0 for t in samples)):
            raise ValueError("comparison samples must be finite positive durations")
        for key, expected in (("min_seconds", min(samples)), ("median_seconds", statistics.median(samples)),
                              ("max_seconds", max(samples))):
            if type(stats[key]) not in {int, float} or stats[key] != expected:
                raise ValueError("comparison statistics do not match observed samples")
    expected = value["reference"]["median_seconds"] / value["candidate"]["median_seconds"]
    if type(value["speedup"]) not in {int, float} or not math.isfinite(expected) or value["speedup"] != expected:
        raise ValueError("comparison speedup does not match observed medians")


def validate_entrypoint_smoke(value):
    if not isinstance(value, dict) or set(value) != {"args", "outputs"}:
        raise ValueError("entrypoint_smoke requires args and outputs")
    args, outputs = value["args"], value["outputs"]
    if (not isinstance(args, list) or not 1 <= len(args) <= 32
            or any(not isinstance(arg, str) or not arg or len(arg) > 1024 or "\0" in arg for arg in args)):
        raise ValueError("entrypoint_smoke.args must contain 1..32 bounded application arguments")
    if not isinstance(outputs, list) or not 1 <= len(outputs) <= 8:
        raise ValueError("entrypoint_smoke.outputs must name 1..8 expected files")
    for name in outputs:
        if not isinstance(name, str) or not name.isprintable() or len(name) > 256:
            raise ValueError("invalid entrypoint_smoke output")
        path = PurePosixPath(name)
        if (not path.parts or path.is_absolute() or path.as_posix() != name or ".." in path.parts
                or "\\" in name or path.parts[0] in {RESULT_PATH, Path(RESULT_PATH).with_suffix(".tmp").name}):
            raise ValueError("entrypoint_smoke output must be a relative file in the Process output directory")
    if len(outputs) != len(set(outputs)):
        raise ValueError("entrypoint_smoke outputs must be distinct")


def validate_runtime_checks(checks):
    """Use a declared raw JSON output. No executable expression or extra read root."""
    if not isinstance(checks, dict) or set(checks) != {"artifact", "equals"}:
        raise ValueError("runtime_checks requires artifact and equals")
    path, expected = checks["artifact"], checks["equals"]
    validate_entrypoint_smoke({"args": ["--sample"], "outputs": [path]})
    if not path.endswith(".json") or not isinstance(expected, dict) or not 1 <= len(expected) <= 32:
        raise ValueError("expected one .json artifact and 1–32 field comparisons")
    for field, value in expected.items():
        if (not isinstance(field, str) or len(field) > 128 or len(field.split(".")) > 12
                or not all(part == "*" or part.isidentifier() for part in field.split("."))):
            raise ValueError("expected dotted field names with optional * for nonempty arrays")
        if (type(value) not in (bool, int, str, float) or len(str(value)) > 128
                or isinstance(value, float) and not math.isfinite(value)):
            raise ValueError("expected bounded scalar runtime values")


def check_runtime_output(path, checks):
    """Apply identical comparisons to a sample and each formal local measurement."""
    validate_runtime_checks(checks)
    path = Path(path).absolute()
    if path.resolve() != path or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("runtime output must be a regular file without symlink aliases")
    limit = 4 * 1024 * 1024
    with path.open("rb") as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError("runtime JSON exceeds 4 MiB")

    def compare(node, parts, field, expected):
        if not parts:
            if type(node) is not type(expected) or node != expected:
                raise ValueError(f"runtime field {field} differs from the Profile")
        elif parts[0] == "*":
            if not isinstance(node, list) or not node:
                raise ValueError(f"runtime field {field} requires a nonempty array")
            for item in node:
                compare(item, parts[1:], field, expected)
        elif not isinstance(node, dict) or parts[0] not in node:
            raise ValueError(f"missing runtime field {field}")
        else:
            compare(node[parts[0]], parts[1:], field, expected)

    obj = json.loads(data, object_pairs_hook=lambda pairs: _unique(pairs, "duplicate runtime field"))
    for field, value in checks["equals"].items():
        compare(obj, field.split("."), field, value)


def required_public_calls(requirements):
    """Read optional public exports from the admitted Profile. The Host never imports them."""
    return {k: v["public_call"] for k, v in (requirements or {}).items() if isinstance(v, Mapping)}


def execution_files(probe, *, attempt_id, report_ref, smoke=None, formal_argv=None, runtime_checks=None,
                    dynamic=False, requirements=None):
    """Host-owned wrapper uses the existing workspace/Attempt identity."""
    plan = {"checks": probe["checks"], "argv": probe["argv"], "attempt_id": attempt_id, "report_ref": report_ref}
    if calls := required_public_calls(requirements):
        if calls.keys() - {c["id"] for c in probe["checks"] if c["required"] and c["kind"] == "assertion"}:
            raise ValueError("a Profile public call needs its own required assertion")
        plan["public_calls"] = calls
    if dynamic:
        plan["probe_sources"] = sorted(probe["files"])
    if smoke is not None:
        validate_entrypoint_smoke(smoke)
        if not formal_argv or not any(c["id"] == ENTRYPOINT_CHECK and c["required"] and c["kind"] == "assertion" for c in probe["checks"]):
            raise ValueError("submitted minimum sample lacks its formal entrypoint assertion")
        plan["entrypoint_smoke"] = {"argv": [*formal_argv, *smoke["args"]], "outputs": smoke["outputs"]}
        if runtime_checks is not None:
            plan["entrypoint_smoke"]["runtime_checks"] = runtime_checks
    return {RUNNER_PATH: Path(__file__).read_bytes(), PLAN_PATH: json.dumps(plan, allow_nan=False).encode()}


def _verifier_fixture_error(plan, exc, tb):
    """Identify a probe's own missing name or failed unpack at the raising frame."""
    if not tb or not plan.get("probe_sources") or not isinstance(exc, (NameError, ValueError)):
        return False
    paths = {Path(__file__).parent.parent / name for name in plan["probe_sources"]}
    parent = None
    while tb.tb_next is not None:
        parent, tb = tb, tb.tb_next
    code = tb.tb_frame.f_code
    if isinstance(exc, ValueError):
        # Only the verifier's own destructuring instruction qualifies, even for matching messages.
        if (Path(code.co_filename) not in paths or type(exc) is not ValueError
                or not str(exc).startswith(("too many values to unpack", "not enough values to unpack"))):
            return False
        import dis
        return any(i.offset == tb.tb_lasti and i.opname in {"UNPACK_SEQUENCE", "UNPACK_EX"}
                   for i in dis.get_instructions(code))
    if Path(code.co_filename) in paths:
        return True
    # Only a top-level block executed directly by the verifier can lack extracted dependencies.
    return (parent is not None and Path(parent.tb_frame.f_code.co_filename) in paths
            and code.co_name == "<module>" and code.co_filename.startswith("<")
            and code.co_filename.endswith(">"))


def _failure_detail(plan, detail, frame, *, line=None, ordinal=None):
    """Point into captured probe source only. Reserve room even for a long message."""
    suffix = ""
    for name in plan.get("probe_sources", ()):
        if Path(frame.f_code.co_filename) == Path(__file__).parent.parent / name:
            position = f" #{ordinal}" if ordinal is not None else ""
            path = ascii(name)[1:-1][-128:]
            suffix = f" [{path}:{line or frame.f_lineno}{position}]"
            break
    return detail[:512 - len(suffix)] + suffix


class _Check:
    def __init__(self, owner, key, kind):
        self.owner, self.key, self.kind = owner, key, kind

    def __enter__(self):
        row = self.owner.rows.get(self.key)
        if row is None or row["kind"] != self.kind or self.key in self.owner.started:
            self.owner.error("duplicate, undeclared or wrong-kind check: " + str(self.key)[:128])
            raise ValueError("invalid check registration")
        self.owner.started.add(self.key)
        self.row, self.start = row, time.monotonic()
        self.required_call = self.owner.plan.get("public_calls", {}).get(self.key)
        self.assertions_at_return = None
        # Leave an explicit unfinished check if the enclosing Process exits early.
        self.row.update(status="ERROR", details=["check did not finish"])
        self.owner.persist()
        self.row["details"] = []
        return self

    def _record(self, ok, message):
        ok = bool(ok)
        self.row["assertions"] += 1
        details = self.row["details"]
        if not ok:
            self.row["failures"] += 1
            # Keep the first failing observations even after many controls pass.
            if len(details) == 8:
                for index in range(7, -1, -1):
                    if details[index].startswith(("PASS: ", "CALL: ")):
                        details.pop(index)
                        break
        if len(details) < 8:
            detail = ("PASS: " if ok else "FAIL: ") + str(message)
            if not ok and self.owner.plan.get("probe_sources"):
                # The public assertion helper is one frame above _record.
                detail = _failure_detail(self.owner.plan, detail, sys._getframe(2), ordinal=self.row["assertions"])
            details.append(detail[:512])
        return ok

    def true(self, actual, message="condition"):
        return self._record(actual, message)

    def call_public(self, module, name, /, **inputs):
        """Note a returned call without exposing its data or counting an assertion."""
        target = _bind_public(module, name, inputs)
        result = target(**inputs)
        if target is observe_configurations:
            for index, (sample, formal) in enumerate(result.configurations, 1):
                self.same_config(sample, formal, message=f"sample vs formal settings #{index}")
        details = self.row["details"]
        # The runner exports its helpers as hypoloom_probe while runpy changes __main__.
        export = module.__name__ if inspect.ismodule(module) else None
        if sys.modules.get("hypoloom_probe") is module and (target is observe_sample or target is observe_configurations):
            export = "hypoloom_probe"
        observed = (self.required_call and self.assertions_at_return is None and export
                    and sys.modules.get(export) is module and self.required_call == f"{export}.{name}")
        if observed:
            self.assertions_at_return = self.row["assertions"]
            if len(details) == 8 and not self.row["failures"]:
                details.pop()
        if len(details) < 2 or (observed and len(details) < 8):
            owner = getattr(target, "__module__", "")
            qualified = getattr(target, "__qualname__", name)
            label = self.required_call if observed else (f"{owner}.{qualified}" if owner else qualified)
            details.append(_failure_detail(self.owner.plan, f"CALL: {label} returned", sys._getframe(1)))
        return result

    def equal(self, actual, expected, message="equality"):
        return self._record(actual == expected, f"{message}: actual={str(actual)[:120]}, expected={str(expected)[:120]}")

    def finite_losses(self, *, train, validation):
        """Check both reduced losses even if the model's logits and predictions look valid."""
        results = []
        for phase, loss in (("train", train), ("validation", validation)):
            if type(loss) not in (int, float):
                raise ValueError(f"{phase} loss needs an observed numeric scalar. Use .item() for a scalar tensor.")
            results.append(self._record(math.isfinite(loss), f"{phase} loss={loss}"))
        return all(results)

    def same_config(self, sample, formal, *, message="sample vs formal settings"):
        def valid(fields):
            return (isinstance(fields, dict) and 1 <= len(fields) <= 32
                    and all(isinstance(k, str) and k.strip() and len(k) <= 128
                            and type(v) in (bool, int, float, str) and len(str(v)) <= 128
                            and (not isinstance(v, float) or math.isfinite(v))
                            for k, v in fields.items()))
        if not (valid(sample) and valid(formal) and sample.keys() == formal.keys()):
            raise FixtureError("same_config needs matching sets of 1–32 named scalar settings from both paths")
        changed = [f"{k} {sample[k]!r} vs {formal[k]!r}" for k in formal
                   if type(sample[k]) is not type(formal[k]) or sample[k] != formal[k]]
        return self._record(not changed, f"{message}: " + ", ".join(changed or formal))

    def close(self, actual, expected, *, rtol=1e-7, atol=0.0, message="approximate equality"):
        if any(type(t) not in {int, float} or not math.isfinite(t) or t < 0 for t in (rtol, atol)):
            raise ValueError("tolerances must be finite nonnegative numbers")
        def near(a, b):
            if isinstance(a, (list, tuple)) or isinstance(b, (list, tuple)):
                return isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b) and all(near(x, y) for x, y in zip(a, b))
            return math.isfinite(float(a)) and math.isfinite(float(b)) and abs(float(a) - float(b)) <= atol + rtol * abs(float(b))
        return self._record(near(actual, expected), f"{message}: actual={str(actual)[:100]}, expected={str(expected)[:100]}, rtol={rtol}, atol={atol}")

    def __exit__(self, typ, value, tb):
        self.row["seconds"] = time.monotonic() - self.start
        if typ is not None:
            self.row["status"] = "FAIL" if issubclass(typ, AssertionError) else "ERROR"
            detail = typ.__name__ + ': ' + str(value)
            if _verifier_fixture_error(self.owner.plan, value, tb):
                detail = "FixtureError: " + detail
            elif issubclass(typ, (AssertionError, KeyError)) and tb is not None:
                origin = tb
                while origin.tb_next is not None:
                    origin = origin.tb_next
                detail = _failure_detail(self.owner.plan, detail, origin.tb_frame, line=origin.tb_lineno)
            if self.owner.plan.get("probe_sources") and len(self.row["details"]) == 8 and not self.row["failures"]:
                self.row["details"].pop()
            if len(self.row["details"]) < 8: self.row["details"].append(detail[:512])
            traceback.print_exception(typ, value, tb)
        elif self.kind == "assertion":
            self.row["status"] = "FAIL" if self.row["failures"] else "PASS" if self.row["assertions"] else "ERROR"
            if self.required_call and not self.row["failures"] and (
                    self.assertions_at_return is None or self.row["assertions"] <= self.assertions_at_return):
                module, name = self.required_call.rsplit(".", 1)
                self.row["status"] = "ERROR"
                reason = (f"FixtureError: {self.required_call} requires c.call_public({module}, '{name}', **inputs) "
                          "and an independent assertion after it returns.")
                self.row["details"][7:] = [reason[:512]]
            elif not self.row["assertions"]:
                self.row["details"].append("no assertions executed")
        self.owner.persist()
        return typ is not None and issubclass(typ, Exception)


class _Run:
    def __init__(self, plan):
        validate_checks(plan["checks"])
        self.plan, self.errors, self.started = plan, [], set()
        self.resources, self.output_dir = ExitStack(), Path.cwd()
        self.rows = {c["id"]: {"id": c["id"], "kind": c["kind"], "status": "NOT_RUN", "assertions": 0,
            "failures": 0, "details": [], "seconds": 0.0, "measurement": None} for c in plan["checks"]}

    def error(self, message):
        if len(self.errors) < 8: self.errors.append(str(message)[:2048])

    def result(self):
        return {"attempt_id": self.plan["attempt_id"], "report_ref": self.plan["report_ref"],
                "checks": list(self.rows.values()), "errors": self.errors}

    def persist(self):
        data = json.dumps(self.result(), allow_nan=False, ensure_ascii=True).encode()
        if len(data) > MAX_RESULT_BYTES: raise ValueError("probe result exceeds bounded output")
        target = Path(RESULT_PATH)
        pending = target.with_suffix(".tmp")
        pending.write_bytes(data)
        pending.replace(target)


def check(key):
    if _active is None: raise RuntimeError("checks must run through the Host probe runner")
    return _Check(_active, key, "assertion")


class FixtureError(ValueError):
    """The verifier could not construct the inputs its check requires."""


def is_public_name(name):
    return isinstance(name, str) and name.isidentifier() and not name.startswith("_")


@contextmanager
def observe_calls(cls, name, *, capture=None, stop_before=False):
    """Record bound arguments and results at the lookup site. capture(call)
    sees live resources on return. stop_before exits on the first bound
    call without executing the method or creating a result.
    """
    if type(stop_before) is not bool or (stop_before and capture is not None):
        raise FixtureError("stop_before must be a bool and cannot capture a return value when enabled")
    if not (inspect.isclass(cls) or inspect.ismodule(cls)) or not is_public_name(name):
        raise FixtureError("observe_calls needs a class or module and a public name")
    method = inspect.getattr_static(cls, name, None)
    if (not inspect.isfunction(method) or inspect.iscoroutinefunction(method)
            or inspect.isgeneratorfunction(method) or inspect.isasyncgenfunction(method)):
        raise FixtureError(f"observe_calls needs a synchronous Python function or instance method: {name}")
    signature = inspect.signature(method)
    inherited = name not in vars(cls)
    calls = []

    class _Reached(BaseException):
        """Local to this block, outside ordinary training error handlers."""

    @wraps(method)
    def observed(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        call = SimpleNamespace(arguments=bound.arguments)
        calls.append(call)
        if stop_before:
            raise _Reached
        result = call.result = method(*args, **kwargs)
        if capture is not None:
            try:
                call.captured = capture(call)
            except Exception as exc:
                raise FixtureError(f"capture for {name}: {type(exc).__name__}: {exc}") from exc
        return result

    setattr(cls, name, observed)
    try:
        yield calls
        if stop_before:
            raise FixtureError(f"Expected to stop before {name}. Check the construction path and lookup site.")
    except _Reached:
        pass
    finally:
        if inherited:
            delattr(cls, name)
        else:
            setattr(cls, name, method)


@contextmanager
def replay_sample():
    """Run the same Python sample under probe instrumentation, within its existing timeout."""
    smoke = _active.plan.get("entrypoint_smoke") if _active else None
    if not smoke or _active.rows[ENTRYPOINT_CHECK]["status"] != "PASS":
        raise FixtureError("replay_sample requires a successful Host entrypoint sample")
    argv = smoke["argv"]
    if len(argv) < 2 or argv[0] != "python" or not argv[1].endswith(".py"):
        raise FixtureError("replay_sample needs an absolute captured Python script")
    script = Path(argv[1])
    root = Path(__file__).resolve().parents[1]
    if not script.is_absolute() or not script.resolve().is_relative_to(root) or not script.is_file():
        raise FixtureError("replay_sample needs a script inside the captured inputs")
    cwd, args, paths = Path.cwd(), sys.argv, sys.path
    with tempfile.TemporaryDirectory(dir=cwd) as work:
        try:
            os.chdir(work)
            sys.argv = argv[1:]
            sys.path = [str(script.parent), *paths]
            runpy.run_path(str(script), run_name="__main__")
        except SystemExit as exc:
            if exc.code not in (None, 0):
                raise RuntimeError(f"sample replay exited with {exc.code}") from exc
        finally:
            sys.argv, sys.path = args, paths
            os.chdir(cwd)
        yield Path(work)


def observe_sample(cls, name, *, capture=None, run=None):
    """Observe a sample, using the captured command whenever one was submitted."""
    if _active is None:
        raise FixtureError("observe_sample requires the Host probe runner")
    smoke = "entrypoint_smoke" in _active.plan
    if (smoke and run is not None) or (not smoke and not callable(run)):
        raise FixtureError("Supply a bounded run callable only when there is no entrypoint_smoke")
    with observe_calls(cls, name, capture=capture) as calls:
        output = _active.resources.enter_context(replay_sample()) if smoke else run()
    return SimpleNamespace(calls=calls, output=output)


def observe_configurations(cls, name, *, build=None, config=None, capture=None, run=None):
    """Pair each sample call with a stopped construction. The calling check compares the fields."""
    sample = observe_sample(cls, name, capture=capture, run=run)
    sample.configurations = []
    if not sample.calls and build is None and config is None:
        return sample
    if not sample.calls or not callable(build) or not callable(config):
        raise FixtureError("Training needs observed calls, build(call) and config(arguments). Omit both for zero calls.")
    for call in sample.calls:
        fields = copy.copy(config(call.arguments))
        with observe_calls(cls, name, stop_before=True) as formal:
            build(call)
        sample.configurations.append((fields, copy.copy(config(formal[0].arguments))))
    return sample


def call_public(module, name, /, **inputs):
    """Bind named inputs to the installed interface before invoking candidate code."""
    return _bind_public(module, name, inputs)(**inputs)


def _bind_public(module, name, inputs):
    if not is_public_name(name):
        raise FixtureError("call_public needs the public function name")
    target = getattr(module, name, None)
    if not callable(target):
        raise FixtureError(f"No callable {name} on the supplied object. Inspect its public exports.")
    try:
        signature = inspect.signature(target)
    except (TypeError, ValueError) as exc:
        raise FixtureError(f"Cannot inspect {name}. Check the implementation and call it directly.") from exc
    try:
        signature.bind(**inputs)
    except TypeError as exc:
        raise FixtureError(f"{name}{signature}: {exc}. Supply the actual named arguments.") from exc
    # Allow errors inside the candidate body to propagate without relabeling them as fixture errors.
    return target


def _sample_present(path):
    if any(p.is_symlink() for p in path.parents) or not path.exists():
        return False
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and info.st_size > 0 and info.st_nlink == 1


def sample_output(name):
    """Return a declared file from this probe's successful Host sample."""
    if _active is None or name not in _active.plan.get("entrypoint_smoke", {}).get("outputs", ()):
        raise FixtureError(f"undeclared entrypoint sample output: {name}")
    path = _active.output_dir / name
    if _active.rows[ENTRYPOINT_CHECK]["status"] != "PASS" or not _sample_present(path):
        raise FixtureError(f"no successful entrypoint sample output: {name}")
    return path


def batch_to_device(batch, device):
    """Move tensor leaves of ordinary nested batches without casting labels or moving metadata."""
    torch = sys.modules.get("torch")
    if torch is not None and isinstance(batch, getattr(torch, "Tensor", ())):
        return batch.to(device=device)
    if type(batch) is dict:
        return {key: batch_to_device(value, device) for key, value in batch.items()}
    if type(batch) in (tuple, list):
        return type(batch)(batch_to_device(value, device) for value in batch)
    if isinstance(batch, tuple) and hasattr(batch, "_fields"):
        return type(batch)(*(batch_to_device(value, device) for value in batch))
    return batch


def _paired_equal(left, right):
    """Compare nested selections exactly, without importing array libraries into the runner."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_paired_equal(v, right[k]) for k, v in left.items())
    if isinstance(left, (tuple, list)):
        return len(left) == len(right) and all(_paired_equal(a, b) for a, b in zip(left, right))
    torch = sys.modules.get("torch")
    if torch is not None and isinstance(left, getattr(torch, "Tensor", ())):
        return left.dtype == right.dtype and left.device == right.device and torch.equal(left, right)
    numpy = sys.modules.get("numpy")
    if numpy is not None and isinstance(left, getattr(numpy, "ndarray", ())):
        return left.dtype == right.dtype and numpy.array_equal(left, right)
    return bool(left == right)


def paired_inputs(sample, perturb, *, control, target, clone=copy.deepcopy, equal=None):
    """Draw once and perturb one copy in place. Selectors cover fixed and changed inputs."""
    if _active is not None and _active.plan.get("probe_sources"):
        for name, fn in (("sample", sample), ("perturb", perturb), ("control", control),
                         ("target", target), ("clone", clone)):
            if not callable(fn):
                raise FixtureError(f"paired_inputs {name} must be callable, got {type(fn).__name__}. "
                                   "Use sample=lambda: batch, control=lambda b: b['fixed'], target=lambda b: b['changed'].")
        if equal is None or equal is getattr(sys.modules.get("torch"), "equal", None):
            equal = _paired_equal
        elif not callable(equal):
            raise FixtureError("paired_inputs equal must be callable or omitted for nested exact comparison.")
    if equal is None:
        from operator import eq as equal
    try:
        reference = sample()
        original, variant = clone(reference), clone(reference)
        fixed, before = control(reference), target(reference)
        if any(not equal(control(item), fixed) or not equal(target(item), before) for item in (original, variant)):
            raise FixtureError("paired fixture clones differ before the perturbation")
        # Snapshot selected values independently of the caller's batch copier.
        fixed, before = copy.deepcopy((fixed, before))
        perturb(variant)
        if not equal(control(original), fixed) or not equal(target(original), before):
            raise FixtureError("paired fixture changed its reference while perturbing the variant")
        if not equal(control(variant), fixed):
            raise FixtureError("paired fixture changed the control")
        if equal(target(variant), before):
            raise FixtureError("paired fixture did not change the target")
    except AssertionError as exc:
        raise FixtureError("paired fixture preparation failed: " + str(exc)) from exc
    return original, variant


def paired_field(sample, field, perturb_field, *, clone=copy.deepcopy):
    """Give the mutation only the selected field. Verify all remaining fields exactly."""
    if not callable(sample) or not callable(perturb_field):
        raise FixtureError("paired_field needs a sample factory and an in-place field mutation")
    batch = sample()
    if not isinstance(batch, dict) or not isinstance(field, str) or field not in batch:
        raise FixtureError("paired_field needs a dictionary and an existing string key")
    if len(batch) < 2:
        raise FixtureError("paired_field needs at least one fixed field")
    return paired_inputs(lambda: batch, lambda b: perturb_field(b[field]),
        control=lambda b: {k: v for k, v in b.items() if k != field},
        target=lambda b: b[field], clone=clone, equal=_paired_equal)


def _timed(function, synchronize):
    if synchronize is not None: synchronize()
    start = time.monotonic()
    function()
    if synchronize is not None: synchronize()
    return time.monotonic() - start


def measure(key, function, *, workload, warmup=1, repeats=5, synchronize=None):
    if _active is None: raise RuntimeError("measurements must run through the Host probe runner")
    with _Check(_active, key, "measurement") as item:
        if (type(warmup) is not int or not 0 <= warmup <= 10000 or type(repeats) is not int or not 1 <= repeats <= 10000
                or not isinstance(workload, str) or not workload.strip() or len(workload) > 1024):
            raise ValueError("measurement needs a workload and bounded warmup/repeats")
        for _ in range(warmup): function()
        samples = [_timed(function, synchronize) for _ in range(repeats)]
        item.row.update(status="MEASURED", measurement={"warmup": warmup, "repeats": repeats,
            "median_seconds": statistics.median(samples), "min_seconds": min(samples), "max_seconds": max(samples),
            "workload": workload, "synchronized": synchronize is not None})


def compare(key, reference, candidate, *, workload, device="cpu", warmup=2, repeats=5, synchronize=None):
    """Alternate equivalent workloads. Callers reset state and verify correctness separately."""
    if _active is None: raise RuntimeError("comparisons must run through the Host probe runner")
    with _Check(_active, key, "comparison") as item:
        if (not callable(reference) or not callable(candidate)
                or type(warmup) is not int or not 0 <= warmup <= 100
                or type(repeats) is not int or not 3 <= repeats <= 100
                or device not in {"cpu", "cuda"} or device == "cuda" and not callable(synchronize)
                or synchronize is not None and not callable(synchronize)
                or not isinstance(workload, str) or not workload.strip() or len(workload) > 1024):
            raise ValueError("comparison needs callables, bounded warmups/repeats, workload and CUDA synchronization")
        work = {"reference": reference, "candidate": candidate}
        samples = {name: [] for name in work}
        for i in range(warmup + repeats):
            for name in (("reference", "candidate") if i % 2 == 0 else ("candidate", "reference")):
                elapsed = _timed(work[name], synchronize)
                if i >= warmup: samples[name].append(elapsed)
        stats = {name: {"samples_seconds": values, "min_seconds": min(values),
            "median_seconds": statistics.median(values), "max_seconds": max(values)} for name, values in samples.items()}
        measurement = {"warmup": warmup, "repeats": repeats, "workload": workload,
            "device": device, "synchronized": synchronize is not None, **stats,
            "speedup": stats["reference"]["median_seconds"] / stats["candidate"]["median_seconds"]}
        _validate_comparison(measurement)
        item.row.update(status="MEASURED", measurement=measurement)


def _run_entrypoint(smoke):
    paths = [Path(name) for name in smoke["outputs"]]
    with check(ENTRYPOINT_CHECK) as evidence:
        for path in paths:
            if path.exists() or path.is_symlink() or any(p.is_symlink() for p in path.parents):
                raise ValueError(f"sample output already exists or is linked: {path}")
        argv = list(smoke["argv"])
        if argv[0] == "python": argv[0] = sys.executable
        evidence.equal(subprocess.run(argv, check=False).returncode, 0, "formal entrypoint exit code")
        for path in paths:
            evidence.true(_sample_present(path), f"formal entrypoint produced {path}")
        if checks := smoke.get("runtime_checks"):
            try:
                check_runtime_output(checks["artifact"], checks)
            except (ValueError, OSError, RecursionError, OverflowError) as exc:
                evidence.true(False, f"sample runtime checks failed: {exc}")
            else:
                evidence.true(True, "sample runtime fields match the Profile")


def main():
    global _active
    plan = json.loads((Path(__file__).parent / Path(PLAN_PATH).name).read_text())
    _active = _Run(plan)
    _active.persist()
    sys.modules["hypoloom_probe"] = sys.modules[__name__]
    if "entrypoint_smoke" in plan:
        _run_entrypoint(plan["entrypoint_smoke"])
    source = Path(__file__).parent.parent / plan["argv"][1]
    sys.argv = [str(source), *plan["argv"][2:]]
    try:
        with _active.resources:
            runpy.run_path(str(source), run_name="__main__")
    except BaseException as exc:
        detail = type(exc).__name__ + ": " + str(exc)
        if _verifier_fixture_error(plan, exc, exc.__traceback__):
            detail = "FixtureError: probe setup: " + detail
        _active.error(detail)
        traceback.print_exc()
    result = _active.result()
    assessment = validate_result(result, plan["checks"], attempt_id=plan["attempt_id"], report_ref=plan["report_ref"])
    _active.persist()
    print("Implementation checks: " + ", ".join(r["id"] + "=" + r["status"] for r in result["checks"]))
    return 0 if assessment["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
