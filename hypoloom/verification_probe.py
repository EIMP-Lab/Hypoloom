"""Bounded, stdlib-only probe execution and observations, not scientific verdicts.

The same file is mounted read-only as the Process entrypoint. Candidate probes
import ``check`` and ``measure`` from ``hypoloom_probe`` inside that Process.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path, PurePosixPath
import runpy
import stat
import statistics
import subprocess
import sys
import time
import traceback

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


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise ValueError("duplicate probe result member")
        result[key] = value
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


def execution_files(probe, *, attempt_id, report_ref, smoke=None, formal_argv=None):
    """Host-owned wrapper uses the existing workspace/Attempt identity."""
    plan = {"checks": probe["checks"], "argv": probe["argv"], "attempt_id": attempt_id, "report_ref": report_ref}
    if smoke is not None:
        validate_entrypoint_smoke(smoke)
        if not formal_argv or not any(c["id"] == ENTRYPOINT_CHECK and c["required"] and c["kind"] == "assertion" for c in probe["checks"]):
            raise ValueError("submitted minimum sample lacks its formal entrypoint assertion")
        plan["entrypoint_smoke"] = {"argv": [*formal_argv, *smoke["args"]], "outputs": smoke["outputs"]}
    return {RUNNER_PATH: Path(__file__).read_bytes(), PLAN_PATH: json.dumps(plan, allow_nan=False).encode()}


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
        # A killed/hung probe leaves an explicit unfinished check, never an old
        # successful file. Only the enclosing Process can establish completion.
        self.row.update(status="ERROR", details=["check did not finish"])
        self.owner.persist()
        self.row["details"] = []
        return self

    def _record(self, ok, message):
        ok = bool(ok)
        self.row["assertions"] += 1
        if not ok: self.row["failures"] += 1
        if len(self.row["details"]) < 8:
            self.row["details"].append((('PASS: ' if ok else 'FAIL: ') + str(message))[:512])
        return ok

    def true(self, actual, message="condition"):
        return self._record(actual, message)

    def equal(self, actual, expected, message="equality"):
        return self._record(actual == expected, f"{message}: actual={str(actual)[:120]}, expected={str(expected)[:120]}")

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
            if len(self.row["details"]) < 8: self.row["details"].append((typ.__name__ + ': ' + str(value))[:512])
            traceback.print_exception(typ, value, tb)
        elif self.kind == "assertion":
            self.row["status"] = "FAIL" if self.row["failures"] else "PASS" if self.row["assertions"] else "ERROR"
            if not self.row["assertions"]: self.row["details"].append("no assertions executed")
        self.owner.persist()
        return typ is not None and issubclass(typ, Exception)


class _Run:
    def __init__(self, plan):
        validate_checks(plan["checks"])
        self.plan, self.errors, self.started = plan, [], set()
        self.output_dir = Path.cwd()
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


def paired_inputs(sample, perturb, *, control, target, clone=copy.deepcopy, equal=None):
    """Draw once and perturb one copy in place. Selectors cover fixed and changed inputs."""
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


def measure(key, function, *, workload, warmup=1, repeats=5, synchronize=None):
    if _active is None: raise RuntimeError("measurements must run through the Host probe runner")
    with _Check(_active, key, "measurement") as item:
        if (type(warmup) is not int or not 0 <= warmup <= 10000 or type(repeats) is not int or not 1 <= repeats <= 10000
                or not isinstance(workload, str) or not workload.strip() or len(workload) > 1024):
            raise ValueError("measurement needs a workload and bounded warmup/repeats")
        for _ in range(warmup): function()
        samples = []
        for _ in range(repeats):
            if synchronize is not None: synchronize()
            start = time.monotonic()
            function()
            if synchronize is not None: synchronize()
            samples.append(time.monotonic() - start)
        item.row.update(status="MEASURED", measurement={"warmup": warmup, "repeats": repeats,
            "median_seconds": statistics.median(samples), "min_seconds": min(samples), "max_seconds": max(samples),
            "workload": workload, "synchronized": synchronize is not None})


def compare(key, reference, candidate, *, workload, device="cpu", warmup=2, repeats=5, synchronize=None):
    """Measure both implementations with warmup and alternating execution order.

    Callables must perform the same work and reset mutable state themselves.
    Correctness belongs to separately declared assertions, never this ratio.
    """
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
                if synchronize is not None: synchronize()
                start = time.monotonic()
                work[name]()
                if synchronize is not None: synchronize()
                elapsed = time.monotonic() - start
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
        completed = subprocess.run(argv, check=False)
        evidence.equal(completed.returncode, 0, "formal entrypoint exit code")
        for path in paths:
            evidence.true(_sample_present(path), f"formal entrypoint produced {path}")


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
        runpy.run_path(str(source), run_name="__main__")
    except BaseException as exc:
        _active.error(type(exc).__name__ + ": " + str(exc))
        traceback.print_exc()
    result = _active.result()
    assessment = validate_result(result, plan["checks"], attempt_id=plan["attempt_id"], report_ref=plan["report_ref"])
    _active.persist()
    print("Implementation checks: " + ", ".join(r["id"] + "=" + r["status"] for r in result["checks"]))
    return 0 if assessment["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
