"""Implementation review contracts; no scientific acceptance or static check list."""
from __future__ import annotations

import json
import math
from pathlib import PurePosixPath

MAX_PROBE_SECONDS = 120
MAX_GPU_PROBE_SECONDS = 300
MAX_PROBE_BYTES = 256 * 1024
MAX_PROBE_REPAIRS = 2
MAX_REVIEW_NARRATIVE_BYTES = 16 * 1024


def probe_time_limit(version, execution):
    """Allow longer GPU smoke runs within the admitted experiment deadline."""
    from .agent_aci import BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION
    if version < BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION:
        return MAX_PROBE_SECONDS
    seconds = execution.get("timeout_seconds", MAX_PROBE_SECONDS)
    limit = MAX_PROBE_SECONDS
    if (execution.get("resource_intent") or {}).get("kind") == "GPU":
        limit = min(MAX_GPU_PROBE_SECONDS, max(limit, math.ceil(seconds / 100)))
    return min(seconds, limit)


def paired_measurement(candidate):
    comparison = (candidate.get("measurement") or {}).get("comparison")
    return comparison in {"DELTA_FROM_BASELINE", "RELATIVE_DELTA_FROM_BASELINE"}


def structured_submission(request):
    from .agent_aci import STRUCTURED_VERIFIER_OUTPUT_ACI_SCHEMA_VERSION
    return (request.schema_version >= STRUCTURED_VERIFIER_OUTPUT_ACI_SCHEMA_VERSION
            and request.command.value == "VERIFY_IMPLEMENTATION")


def compact_review(request):
    from .agent_aci import STAGE_EVIDENCE_ACI_SCHEMA_VERSION
    return request.command.value == "VERIFY_IMPLEMENTATION" and request.schema_version >= STAGE_EVIDENCE_ACI_SCHEMA_VERSION


def verdict_scoped_review(request):
    from .agent_aci import VERIFIER_COMPLETION_ACI_SCHEMA_VERSION
    return request.command.value == "VERIFY_IMPLEMENTATION" and request.schema_version >= VERIFIER_COMPLETION_ACI_SCHEMA_VERSION


def _narrative_fields(raw):
    """Explanatory text only; source, identifiers and evidence refs keep their limits."""
    yield "summary", raw.get("summary"), 2048
    for index, finding in enumerate(raw.get("findings", ())):
        if isinstance(finding, dict):
            for field in ("message", "resolution_condition"):
                yield f"findings/{index}/{field}", finding.get(field), 2048
    probe = raw.get("probe")
    if isinstance(probe, dict):
        for index, check in enumerate(probe.get("checks", ())):
            if isinstance(check, dict):
                for field in ("purpose", "basis"):
                    yield f"probe/checks/{index}/{field}", check.get(field), 1024
    coverage = raw.get("coverage")
    if isinstance(coverage, dict):
        for category in ("covered", "uncovered"):
            for index, row in enumerate(coverage.get(category, ())):
                if isinstance(row, dict):
                    for field in ("condition", "reason"):
                        yield f"coverage/{category}/{index}/{field}", row.get(field), 2048


def _validate_narrative(raw):
    size = 0
    for path, value, limit in _narrative_fields(raw):
        if not isinstance(value, str):
            continue  # The ordinary validator owns required fields and types.
        if len(value) > limit:
            raise ValueError(f"/{path}: explanatory text exceeds {limit} characters; summarize and cite code locations")
        size += len(value.encode("utf-8"))
    if size > MAX_REVIEW_NARRATIVE_BYTES:
        raise ValueError(f"review explanatory text exceeds {MAX_REVIEW_NARRATIVE_BYTES} bytes; remove repeated source and findings")


def structured_probe(request):
    from .agent_aci import PROBE_EVIDENCE_ACI_SCHEMA_VERSION
    return request.schema_version >= PROBE_EVIDENCE_ACI_SCHEMA_VERSION


def context(request):
    return json.loads(next(item for item in request.input_artifacts
                          if item.ref.endswith("--verification-context")).content_bytes())


def coverage_feedback(report):
    """Keep the first few blocking conditions when compacting a review for its author."""
    if report.get("verdict") not in {"changes_required", "inconclusive"}:
        return {}
    gaps = [{"condition": row["condition"][:128], "reason": row["reason"][:240]}
            for row in report.get("coverage", {}).get("uncovered", ()) if row["blocking"]]
    return {"blocking_gaps": gaps[:4]} if gaps else {}


def validate_smoke_ownership(source, path):
    """Catch a literal second registration before spending a Process allocation."""
    import ast
    from .verification_probe import ENTRYPOINT_CHECK
    tree = ast.parse(source, filename=path)
    helpers = {"check", "measure", "compare"}
    modules, names = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "hypoloom_probe")
        elif isinstance(node, ast.ImportFrom) and node.module == "hypoloom_probe" and not node.level:
            names.update(a.asname or a.name for a in node.names if a.name in helpers)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if not (isinstance(fn, ast.Name) and fn.id in names or
                isinstance(fn, ast.Attribute) and fn.attr in helpers
                and isinstance(fn.value, ast.Name) and fn.value.id in modules):
            continue
        key = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "key"), None)
        if isinstance(key, ast.Constant) and key.value == ENTRYPOINT_CHECK:
            raise ValueError(f"{path} line {node.lineno}: the Host already runs formal_entrypoint for "
                             "entrypoint_smoke. Keep its required declaration, remove the duplicate call "
                             "and verify the produced files under a separate check ID.")


def probe_actions(rows, checks, *, author_smoke, previous, runner_errors=()):
    """Attribute only known failures of the submitted sample or the verifier's own fixture."""
    required = {check["id"] for check in checks if check["required"]}
    fixtures = {}
    if author_smoke and "duplicate, undeclared or wrong-kind check: formal_entrypoint" in runner_errors:
        fixtures["formal_entrypoint"] = "The runner already executed formal_entrypoint. Remove the duplicate registration."
    entrypoint_details = None
    for row in rows:
        if row["id"] not in required:
            continue
        if author_smoke and row["id"] == "formal_entrypoint" and row["status"] == "FAIL":
            entrypoint_details = row["details"]
        if row["status"] == "ERROR" and not row.get("failures", 0):
            for detail in row["details"]:
                if detail.startswith(("FixtureError: ", "ValueError: paired fixture ")):
                    fixtures[row["id"]] = detail
                    break
    if not fixtures and entrypoint_details is None:
        return {}
    repeated = sorted(key for key, detail in fixtures.items() if previous.get("verifier_fixtures", {}).get(key) == detail)
    errors = {row["id"] for row in rows if row["id"] in required and row["status"] in {"FAIL", "ERROR"}}
    return {"author_entrypoint": entrypoint_details is not None,
            **({"entrypoint_details": entrypoint_details} if entrypoint_details is not None else {}),
            "verifier_fixtures": fixtures, "repeated_fixtures": repeated,
            "fixture_only": bool(fixtures) and entrypoint_details is None and errors <= fixtures.keys()}


def can_repair_probe(request, ctx):
    from .agent_aci import PROBE_RECOVERY_ACI_SCHEMA_VERSION
    remaining = ctx.get("probe_repairs_remaining", 0)
    actions = ctx.get("probe_actions", {})
    return (not actions.get("author_entrypoint") and not actions.get("repeated_fixtures")
            and request.schema_version >= PROBE_RECOVERY_ACI_SCHEMA_VERSION
            and ctx["phase"] == "review" and type(remaining) is int and remaining > 0)


def review_edits_available(request):
    from .agent_aci import EFFICIENT_AGENT_ACI_SCHEMA_VERSION
    return request.schema_version >= EFFICIENT_AGENT_ACI_SCHEMA_VERSION and verdict_scoped_review(request)


def probe_repair_plan(request):
    """Edit only the plan already bound to this review's immutable inputs."""
    from .agent_aci import BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION
    if not review_edits_available(request):
        return None
    ctx = context(request)
    evidence = ctx.get("probe_evidence") or {}
    if (can_repair_probe(request, ctx)
            and (evidence.get("usable") is False or request.schema_version >= BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION)
            and ctx.get("probe_report_ref") and ctx.get("probe_attempt_id")
            and evidence.get("attempt_id") == ctx["probe_attempt_id"]):
        return ctx.get("probe_plan")
    return None


def apply_probe_edits(plan, patch):
    """Expand exact replacements in memory. Normal review validation still applies."""
    if not plan or set(patch) != {"edits"}:
        raise ValueError("/probe: edits require the current probe plan and cannot override other fields")
    edits = patch["edits"]
    if not isinstance(edits, list) or not 1 <= len(edits) <= 64:
        raise ValueError("/probe/edits: supply 1 to 64 edits or submit complete files")
    files = dict(plan["files"])
    for index, edit in enumerate(edits):
        if (not isinstance(edit, dict) or set(edit) != {"path", "old", "new"}
                or not all(isinstance(value, str) for value in edit.values())
                or edit["path"] not in files or not edit["old"]):
            raise ValueError(f"/probe/edits/{index}: use an existing probe path, nonempty old and string new")
        path, old, new = edit["path"], edit["old"], edit["new"]
        start = files[path].find(old)
        if start < 0 or start != files[path].rfind(old) or old == new:
            raise ValueError(f"/probe/edits/{index}: old must match once and change the source")
        files[path] = files[path].replace(old, new, 1)
    if files == plan["files"] or sum(len(text.encode()) for text in files.values()) > MAX_PROBE_BYTES:
        raise ValueError("/probe/edits: the changed files must fit the probe size limit")
    return {**plan, "files": files}


def validate_review(request, raw):
    """The same validator serves native correction and Host admission."""
    from .agent_aci import (BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION, PROBE_OWNERSHIP_ACI_SCHEMA_VERSION,
                            SUBMISSION_VALIDATION_ACI_SCHEMA_VERSION)
    from .verification_probe import ENTRYPOINT_CHECK
    expected = {"task_kind", "summary", "supporting_refs", "verdict", "findings", "probe", "resolved_refs"}
    if structured_probe(request): expected.add("coverage")
    if not isinstance(raw, dict) or set(raw) != expected or raw["task_kind"] != "VERIFY_IMPLEMENTATION":
        raise ValueError("implementation review requires its exact fields and task kind")
    ctx = context(request)
    refs = set(request.immutable_context_refs)
    # Return related, independently actionable mistakes together. All checks
    # below still run through this one validator at correction and admission.
    previous = set(ctx.get("finding_refs", ()))
    errors = []
    resolved = raw["resolved_refs"]
    if not _references(resolved, previous):
        errors.append("resolved_refs must name supplied prior findings (report_ref#id), never input R aliases; "
            + ("no prior findings exist, use []" if not previous else "use verification-context.finding_refs"))
    if isinstance(raw["findings"], list):
        for i, item in enumerate(raw["findings"]):
            if isinstance(item, dict) and item.get("followup_of") is not None and (not isinstance(item.get("followup_of"), str) or item["followup_of"] not in previous):
                errors.append(f"findings[{i}].followup_of must name a supplied prior finding; use null for a new issue")
    if (raw["probe"] is not None) != (raw["verdict"] == "probe_required"):
        errors.append("only probe_required supplies a probe; all other verdicts require probe=null")
    if errors: raise ValueError("; ".join(errors[:8]))
    if not isinstance(raw["summary"], str) or not raw["summary"].strip():
        raise ValueError("review summary is required")
    if not raw["supporting_refs"] or not _references(raw["supporting_refs"], refs):
        raise ValueError("review must cite supplied implementation/evidence inputs")
    verdict = raw["verdict"]
    if not isinstance(verdict, str) or verdict not in {"probe_required", "passed", "changes_required", "inconclusive"}:
        raise ValueError("invalid implementation verdict")
    if not isinstance(raw["findings"], list) or len(raw["findings"]) > 32:
        raise ValueError("findings must be an array of at most 32 items")
    seen = set()
    previous = set(ctx.get("finding_refs", ()))
    for item in raw["findings"]:
        if not isinstance(item, dict) or set(item) != {"id", "severity", "message", "evidence_refs", "resolution_condition", "followup_of"}:
            raise ValueError("finding requires id, severity, message, evidence_refs, resolution_condition and followup_of")
        key = item["id"]
        if not isinstance(key, str) or not key or len(key) > 64 or key in seen or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for c in key):
            raise ValueError("finding id must be unique short ASCII identifier")
        seen.add(key)
        if item["severity"] not in {"blocker", "advisory"}:
            raise ValueError("finding severity must be blocker or advisory")
        if any(not isinstance(item[k], str) or not item[k].strip() for k in ("message", "resolution_condition")):
            raise ValueError("finding must explain the defect and observable resolution condition")
        if not item["evidence_refs"] or not _references(item["evidence_refs"], refs):
            raise ValueError("finding evidence must cite supplied inputs")
        if item["followup_of"] is not None and item["followup_of"] not in previous:
            raise ValueError("followup_of must name a supplied report finding")
    if not isinstance(raw["resolved_refs"], list) or not set(raw["resolved_refs"]) <= previous:
        raise ValueError("resolved_refs must name supplied prior findings")
    blockers = any(item["severity"] == "blocker" for item in raw["findings"])
    if verdict == "passed" and blockers or verdict == "changes_required" and not blockers:
        raise ValueError("changes_required needs a sourced blocker; passed cannot retain blockers")
    if verdict == "changes_required" and ctx.get("probe_actions", {}).get("fixture_only"):
        for finding in raw["findings"]:
            if finding["severity"] == "blocker" and not any(ref.endswith("--implementation-source") for ref in finding["evidence_refs"]):
                raise ValueError("a verifier fixture error alone cannot justify an author repair; cite the independent source defect or report inconclusive")
    probe = raw["probe"]
    if (probe is not None) != (verdict == "probe_required"):
        raise ValueError("only probe_required supplies a probe")
    if ctx["phase"] == "inspect" and verdict == "passed":
        raise ValueError("initial inspection cannot pass without Host Process evidence")
    if ctx["phase"] == "review" and verdict == "probe_required":
        actions = ctx.get("probe_actions", {})
        if actions.get("author_entrypoint"):
            raise ValueError("the submitted entrypoint sample failed; address the author's command or record an inconclusive environment")
        if actions.get("repeated_fixtures"):
            raise ValueError("the revised verifier fixture repeated the same error; report inconclusive or a separately evidenced candidate blocker")
        if not can_repair_probe(request, ctx):
            raise ValueError("probe repair allowance exhausted or unsupported; decide from evidence or report inconclusive")
        if blockers:
            raise ValueError("candidate blockers require changes_required, not a probe repair")
        prior = ctx.get("probe_plan") or {}
        evidence = ctx.get("probe_evidence")
        if not evidence:
            raise ValueError("probe repair requires current Host probe evidence")
        if evidence.get("usable") and request.schema_version < BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION:
            raise ValueError("probe repair requires unsuccessful current Host probe evidence")
        if not isinstance(probe, dict) or probe.get("checks") != prior.get("checks"):
            raise ValueError("probe repair must preserve every declared check, purpose, basis and required flag")
        extend_timeout = (request.schema_version >= BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION
                          and evidence.get("terminal_reason") == "TIMED_OUT"
                          and probe.get("argv") == prior.get("argv")
                          and type(probe.get("timeout_seconds")) in (int, float)
                          and probe["timeout_seconds"] > prior["timeout_seconds"])
        if probe.get("files") == prior.get("files") and not extend_timeout:
            raise ValueError("probe repair must change the defective probe source")
    if verdict == "passed" and not (ctx.get("probe_evidence") or {}).get("usable"):
        raise ValueError("a pass requires successful current Host Process evidence")
    if verdict == "passed" and not set(ctx.get("open_blocker_refs", ())) <= set(raw["resolved_refs"]):
        raise ValueError("a pass must explicitly resolve supplied prior blockers using current evidence")
    if probe is not None:
        fields = {"files", "argv", "timeout_seconds"} | ({"checks"} if structured_probe(request) else set())
        if not isinstance(probe, dict) or set(probe) != fields:
            raise ValueError("probe requires exactly " + ", ".join(sorted(fields)))
        files = probe["files"]
        if not isinstance(files, dict) or not 1 <= len(files) <= 8:
            raise ValueError("probe requires 1..8 independent source files")
        for path, source in files.items():
            if (not isinstance(path, str) or not path.startswith("verification/") or "\x00" in path
                    or ".." in PurePosixPath(path).parts or str(PurePosixPath(path)) != path):
                raise ValueError('probe.files keys must be canonical relative paths under verification/ such as "verification/probe.py"')
            if not isinstance(source, str) or not source.strip():
                raise ValueError('probe.files values must be nonempty source strings, e.g. {"verification/probe.py":"<complete Python source>"}')
            if path in ctx["workspace_paths"]:
                raise ValueError("probe cannot overwrite candidate files")
            if structured_probe(request):
                from .verification_probe import RESERVED_PATHS
                if any(path == p or path.startswith(p + "/") or p.startswith(path + "/") for p in RESERVED_PATHS):
                    raise ValueError("probe source overlaps the Host runner")
                if request.schema_version >= 36 and path.endswith(".py"):
                    try: compile(source, path, "exec")
                    except (SyntaxError, ValueError) as exc:
                        raise ValueError(f"probe source does not compile: {path}: {exc}") from exc
                    if request.schema_version >= PROBE_OWNERSHIP_ACI_SCHEMA_VERSION and ctx.get("entrypoint_smoke"):
                        validate_smoke_ownership(source, path)
        if sum(len(s.encode()) for s in files.values()) > MAX_PROBE_BYTES:
            raise ValueError("probe source exceeds bounded output size")
        argv = probe["argv"]
        if not isinstance(argv, list) or len(argv) < 2 or argv[0] != "python" or argv[1] not in files or any(not isinstance(a, str) or "\x00" in a for a in argv):
            raise ValueError('probe.argv must start with ["python","verification/probe.py"] or name another exact probe.files key')
        if type(probe["timeout_seconds"]) not in {int, float} or not math.isfinite(probe["timeout_seconds"]) or not 0 < probe["timeout_seconds"] <= ctx["max_probe_seconds"]:
            raise ValueError("probe timeout exceeds Host allowance")
        if structured_probe(request):
            from .verification_probe import RESERVED_PATHS, validate_checks
            from .agent_aci import ENGINEERING_MEMORY_ACI_SCHEMA_VERSION
            validate_checks(probe["checks"], comparisons=request.schema_version >= ENGINEERING_MEMORY_ACI_SCHEMA_VERSION)
            required = {row["id"] for row in probe["checks"] if row["required"] and row["kind"] == "assertion"}
            if missing := set(ctx.get("implementation_requirements", {})) - required:
                raise ValueError("Profile implementation requirements need same-ID required assertions: " + ", ".join(sorted(missing)))
            if ctx.get("paired_measurement") and "paired_control" not in required:
                raise ValueError("paired_control must be a required assertion exercising the actual baseline and candidate")
            entry = next((c for c in probe["checks"] if c["id"] == ENTRYPOINT_CHECK), None)
            if (request.schema_version >= SUBMISSION_VALIDATION_ACI_SCHEMA_VERSION and (ctx.get("entrypoint_smoke") or entry)
                    and (entry is None or not entry["required"] or entry["kind"] != "assertion")):
                raise ValueError("declare formal_entrypoint as a required assertion for the minimum sample")
            if any(p == w or p.startswith(w + "/") or w.startswith(p + "/") for p in RESERVED_PATHS for w in ctx["workspace_paths"]):
                raise ValueError("candidate overlaps reserved Host probe paths; report inconclusive without a probe")
    if structured_probe(request): _validate_coverage(raw, ctx)
    if verdict == "passed" and ctx.get("implementation_requirements"):
        covered = {key for row in raw["coverage"]["covered"] for key in row["check_ids"]}
        if missing := ctx["implementation_requirements"].keys() - covered:
            raise ValueError("missing observed Profile implementation requirements: " + ", ".join(sorted(missing)))
    if request.schema_version >= SUBMISSION_VALIDATION_ACI_SCHEMA_VERSION and verdict == "passed":
        coverage = raw["coverage"]
        checked = any(ENTRYPOINT_CHECK in row["check_ids"] for row in coverage["covered"])
        gap = any(row["condition"] == ENTRYPOINT_CHECK for row in coverage["uncovered"])
        if not checked and (ctx.get("entrypoint_smoke") or not gap):
            raise ValueError("formal_entrypoint requires observed coverage or an explicit uncovered condition with a reason")
    if structured_submission(request): _validate_narrative(raw)
    return raw


def _references(value, allowed):
    return isinstance(value, list) and all(isinstance(v, str) and v in allowed for v in value) and len(value) == len(set(value))


def _validate_coverage(raw, ctx):
    coverage = raw["coverage"]
    if not isinstance(coverage, dict) or set(coverage) != {"covered", "uncovered"}:
        raise ValueError("coverage requires covered and uncovered conditions")
    plan = raw["probe"] if raw["probe"] is not None else ctx.get("probe_plan")
    checks = {c["id"]: c for c in (plan or {}).get("checks", ())}
    covered = set()
    for field in ("covered", "uncovered"):
        rows = coverage[field]
        if not isinstance(rows, list) or len(rows) > 32: raise ValueError("coverage arrays are bounded to 32 conditions")
        for row in rows:
            keys = {"condition", "check_ids"} if field == "covered" else {"condition", "reason", "blocking"}
            if not isinstance(row, dict) or set(row) != keys or not isinstance(row["condition"], str) or not row["condition"].strip() or len(row["condition"]) > 2048:
                raise ValueError("coverage conditions require their exact bounded fields")
            if field == "covered":
                if not row["check_ids"] or not _references(row["check_ids"], checks):
                    raise ValueError("coverage.check_ids must name checks in the current probe plan")
                covered.update(row["check_ids"])
            elif type(row["blocking"]) is not bool or not isinstance(row["reason"], str) or not row["reason"].strip() or len(row["reason"]) > 2048:
                raise ValueError("uncovered conditions need a reason and boolean blocking")
    if ctx["phase"] == "inspect" and coverage["covered"]:
        raise ValueError("inspect coverage.covered must be []; proposed checks have not run")
    if raw["verdict"] == "probe_required" and (ctx.get("probe_evidence") or {}).get("usable"):
        required = {key for key, c in checks.items() if c["required"] and c["kind"] == "assertion"}
        gaps = {row["condition"] for row in coverage["uncovered"] if row["blocking"]}
        if not required.intersection(gaps) or covered.intersection(gaps):
            raise ValueError("to strengthen a successful probe, identify the untested required assertion ID "
                             "as a blocking coverage.uncovered condition and explain the missing behavior")
    if raw["verdict"] == "passed":
        from .verification_probe import validate_result
        if ctx.get("paired_measurement"):
            control = checks.get("paired_control", {})
            if control.get("kind") != "assertion" or control.get("required") is not True:
                raise ValueError("passed requires a paired_control assertion in the observed probe")
        evidence = ctx.get("probe_evidence") or {}
        try:
            assessment = validate_result(evidence["observation"]["check_results"], list(checks.values()),
                attempt_id=evidence["attempt_id"], report_ref=ctx["probe_report_ref"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("passed requires complete current structured probe evidence") from exc
        if not assessment["passed"]: raise ValueError("passed cannot ignore failed, erroneous or unexecuted required checks")
        if not {key for key, c in checks.items() if c["required"]} <= covered:
            raise ValueError("passed coverage must account for every required check")
        successful = {r["id"] for r in assessment["checks"] if r["status"] in {"PASS", "MEASURED"}}
        if not covered <= successful: raise ValueError("covered checks must actually have succeeded")
        if any(c["blocking"] for c in coverage["uncovered"]): raise ValueError("passed cannot retain a blocking coverage gap")


def review_schema(request):
    from copy import deepcopy
    text = {"type": "string"}
    refs = {"type": "array", "items": {"type": "string", "enum": list(request.immutable_context_refs)}}
    finding = {"type": "object", "additionalProperties": False, "properties": {
        "id": text, "severity": {"enum": ["blocker", "advisory"]}, "message": text,
        "evidence_refs": deepcopy(refs), "resolution_condition": text, "followup_of": {"type": ["string", "null"]}}}
    finding["required"] = list(finding["properties"])
    probe = {"type": "object", "additionalProperties": False, "properties": {
        "files": {"type": "object", "additionalProperties": text},
        "argv": {"type": "array", "items": text}, "timeout_seconds": {"type": "number", "exclusiveMinimum": 0, "maximum": MAX_PROBE_SECONDS}},
        "required": ["files", "argv", "timeout_seconds"]}
    result = {"type": "object", "additionalProperties": False, "properties": {
        "task_kind": {"const": "VERIFY_IMPLEMENTATION"}, "summary": text, "supporting_refs": refs,
        "verdict": {"enum": ["probe_required", "passed", "changes_required", "inconclusive"]},
        "findings": {"type": "array", "items": finding},
        "probe": {"anyOf": [probe, {"type": "null"}]}, "resolved_refs": {"type": "array", "items": text}}}
    result["required"] = list(result["properties"])
    if structured_probe(request):
        ctx = context(request)
        prior = list(ctx.get("finding_refs", ()))
        if request.schema_version < 48:
            finding["properties"]["followup_of"] = {"enum": [None, *prior]}
            # An empty enum is invalid JSON Schema; false items admits only [].
            result["properties"]["resolved_refs"]["items"] = {"type": "string", "enum": prior} if prior else False
        verdicts = ["probe_required", "changes_required", "inconclusive"] if ctx["phase"] == "inspect" else ["passed", "changes_required", "inconclusive"]
        if can_repair_probe(request, ctx): verdicts.append("probe_required")
        result["properties"]["verdict"] = {"enum": verdicts}
        probe["properties"]["timeout_seconds"]["maximum"] = ctx["max_probe_seconds"]
        def obj(properties):
            return {"type": "object", "additionalProperties": False, "properties": properties, "required": list(properties)}
        from .agent_aci import ENGINEERING_MEMORY_ACI_SCHEMA_VERSION
        kinds = ["assertion", "measurement"]
        if request.schema_version >= ENGINEERING_MEMORY_ACI_SCHEMA_VERSION: kinds.append("comparison")
        probe["properties"]["checks"] = {"type": "array", "items": obj({"id": text, "purpose": text, "basis": text,
            "kind": {"enum": kinds}, "required": {"type": "boolean"}})}
        probe["required"].append("checks")
        result["properties"]["coverage"] = obj({
            "covered": {"type": "array", "items": obj({"condition": text, "check_ids": {"type": "array", "items": text}})},
            "uncovered": {"type": "array", "items": obj({"condition": text, "reason": text, "blocking": {"type": "boolean"}})}})
        result["required"].append("coverage")
    if structured_submission(request):
        result["properties"]["summary"] = {"type": "string", "minLength": 1, "maxLength": 2048}
        for field in ("message", "resolution_condition"):
            finding["properties"][field] = {"type": "string", "minLength": 1, "maxLength": 2048}
        for field in ("purpose", "basis"):
            probe["properties"]["checks"]["items"]["properties"][field] = {"type": "string", "minLength": 1, "maxLength": 1024}
        for category in ("covered", "uncovered"):
            rows = result["properties"]["coverage"]["properties"][category]
            for field in ("condition", "reason"):
                if field in rows["items"]["properties"]:
                    rows["items"]["properties"][field] = {"type": "string", "minLength": 1, "maxLength": 2048}
    return result


def _probe_recovery_hints(evidence):
    """Render fixed guidance only. Never splice untrusted probe output into instructions."""
    observation = (evidence or {}).get("observation") or {}
    text = json.dumps([observation.get(k) for k in ("check_results", "stderr", "check_results_error")]).lower()
    hints = []
    if "no module named" in text or "modulenotfounderror" in text:
        hints.append("Inspect the submitted package layout and child sys.path against HYPOLOOM_TARGET_ROOT. Preserve the supplied PYTHONPATH.")
    if "filenotfounderror" in text or "no such file or directory" in text:
        hints.append("Resolve fixtures from admitted read roots and declared input bindings. Check the producer finished before reading its output.")
    if "cuda" in text and "cpu" in text and ("device" in text or "tensor" in text):
        hints.append("Check fixture, mask and model tensor devices at the failing call. Use the actual granted device.")
    return ("Check the evidence before assigning fault. " + " ".join(hints) + "\n") if hints else ""


def instructions(request):
    from .agent_aci import (BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION, PROBE_OWNERSHIP_ACI_SCHEMA_VERSION,
                            SUBMISSION_VALIDATION_ACI_SCHEMA_VERSION)
    ctx = context(request)
    phase = ctx["phase"]
    result = INSTRUCTIONS + "\n" + (
        "INSPECT: read the captured code and propose checks, or report demonstrated blockers/inconclusive. You cannot pass yet.\n"
        if phase == "inspect" else (
            "REVIEW: independently read the candidate, probe source and actual observations. "
            "If the probe itself is defective and no candidate blocker is demonstrated, return probe_required with corrected probe files. "
            "Explain the observed probe error and its correction in summary. Preserve the complete checks array exactly: "
            "do not drop, rename or weaken required checks. The Host reruns the corrected probe on the same captured candidate "
            "and commissions another independent review. Remaining probe repairs: " + str(ctx["probe_repairs_remaining"]) + ". "
            "Otherwise decide passed/changes_required/inconclusive.\n"
            if can_repair_probe(request, ctx) else
            "REVIEW: independently read the candidate, probe source and actual observations. Decide passed/changes_required/inconclusive; do not request another probe.\n"))
    from .agent_aci import RESEARCH_RECOVERY_ACI_SCHEMA_VERSION
    if request.schema_version >= RESEARCH_RECOVERY_ACI_SCHEMA_VERSION and phase == "review":
        result += _probe_recovery_hints(ctx.get("probe_evidence"))
    if review_edits_available(request):
        result += ("Start with verification-context.reading_view.start_here for the current checks and unresolved findings. "
                   "Use its source delta or check results to locate the relevant candidate paths and probe code. "
                   "Read the evidence needed for independent judgment once. Follow the page index for gaps "
                   "and use read_verification_report only for missing historical details.\n")
        if probe_repair_plan(request):
            result += ('For a local probe fix prefer submit_review with probe={"edits":[{"path":"verification/probe.py",'
                       '"old":"unique original text","new":"replacement text"}]}. Edits apply in order to the '
                       'current probe only. Host retains checks, argv and timeout and reruns every check. '
                       'For larger changes supply a full probe.\n')
    if ctx.get("implementation_requirements"):
        result += ("For each implementation_requirements entry exercise its actual implementation using a required assertion "
                   "with the exact same ID. Trace the admitted command and load its real outputs when required. "
                   "If evidence cannot establish the condition, report the gap; a mock path or a file name cannot establish it.\n")
    if ctx.get("paired_measurement"):
        result += ("Declare paired_control as a required assertion. Run both admitted scoring paths on matched examples "
                   "and seeds. Independently reconstruct the expected control, compare its output, and check the intended "
                   "intervention is absent there and active in the candidate. A random untrained candidate is not a "
                   "disabled control. Include a discriminating example and exercise the invoked path, not an unused helper.\n")
    if request.schema_version >= BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION:
        if (ctx.get("probe_evidence") or {}).get("usable") and can_repair_probe(request, ctx):
            result += ("If a successful probe only checked a proxy for required behavior, strengthen its source now. "
                       "Use probe_required and coverage.uncovered with condition equal to the exact required assertion ID, "
                       "blocking=true and the concrete gap. Omit that ID from covered. Preserve the check declarations.\n")
        result += ("Bound the sample and reuse one real execution across related checks. For a slow GPU startup or "
                   "checkpoint round trip choose the available timeout up to max_probe_seconds. After TIMED_OUT, "
                   "a full probe may increase only timeout_seconds within this bound using a repair slot.\n")
    if ctx.get("probe_actions"):
        result += ("The Host attributed observed failures in probe_actions. Give the author the submitted entrypoint error, "
                   "and the verifier the sample setup errors. A verifier fixture error alone cannot establish a candidate defect. "
                   "When the submitted entrypoint failed or a fixture error recurred after revision, give a sourced "
                   "changes_required finding or return inconclusive if no candidate defect is established.\n")
    if request.schema_version >= 43:
        result += ("For a perturbation check use hypoloom_probe.paired_inputs(sample, perturb, control=..., target=...). "
            "Draw the base once, mutate one clone in place, select all fixed inputs and the changed region. "
            "Supply clone/equal for arrays or tensors. Inside check(), assert the candidate's actual paired outputs.\n")
    if request.schema_version >= SUBMISSION_VALIDATION_ACI_SCHEMA_VERSION:
        if ctx.get("goal_preflight"):
            result += ("The Host will exercise the pinned GOAL entrypoint on development data immediately before formal execution. "
                "Keep this probe focused on independent implementation requirements and candidate-specific checks. "
                "Record formal_entrypoint as uncovered with that pending Host check unless this probe observed it.\n")
        elif ctx.get("entrypoint_smoke"):
            result += ("The author supplied entrypoint_smoke. Declare formal_entrypoint as a required assertion. "
                "The Host runner executes it before your probe source and records exit status and declared output evidence. "
                "Reference the check in review coverage. Use independent checks for output contents and parser behavior.\n")
            if request.schema_version >= PROBE_OWNERSHIP_ACI_SCHEMA_VERSION:
                result += ("Never call check('formal_entrypoint') or rerun that sample in your source. "
                           "Import sample_output from hypoloom_probe and use sample_output(name) to get the Path "
                           "of a declared output under a separate content check.\n")
        else:
            result += ("Exercise the admitted command with a bounded project sample in its real runtime and verify its outputs. "
                "Use a required assertion named formal_entrypoint when you do so. If its path cannot be exercised, "
                "include condition='formal_entrypoint' in coverage.uncovered with the specific reason and whether it blocks passing.\n")
    if request.schema_version >= PROBE_OWNERSHIP_ACI_SCHEMA_VERSION and ctx["phase"] == "inspect":
        result += ("When full training is too costly, exercise the real training, checkpoint reload and scoring functions "
                   "on a tiny permitted batch where applicable. Reuse those examples and results. Record untested "
                   "requirements as gaps and distinguish missing evidence from a demonstrated implementation defect.\n")
    result += (
        "Your current filesystem is the review session. Source JSON is inline or at its exact advertised /inputs/NNNN.txt path. "
        "These JSON containers are not Python modules. /input exists ONLY in the later Process sandbox; do not search for it here. "
        "Use supporting_refs AND findings[].evidence_refs aliases from this request. resolved_refs and followup_of instead use "
        "only supplied prior report_ref#finding_id values, never input R aliases or current finding ids. "
        + ("No prior findings exist: resolved_refs=[] and followup_of=null. " if not ctx.get("finding_refs") else "See verification-context.finding_refs for prior findings. ")
        + ("changes_required requires a sourced blocker. In submit_review omit probe for passed, changes_required and inconclusive. "
           "For probe_required put the probe object directly under probe. A complete probe needs checks, argv, timeout_seconds and exactly one of source or files. "
           "For a single script in submit_review use probe.source containing the complete Python code as a string. "
           "The Host places it at verification/probe.py. Omit files when using source.\n"
           if verdict_scoped_review(request) else
           "changes_required requires a sourced blocker and probe=null. Only probe_required supplies probe files and argv=['python','verification/probe.py',...].\n"))
    result += ("Keep summaries and findings concise. Cite source locations without repeating source code or prior reports. "
        "Use short, self-contained probes with explicit imports and public training initialization APIs. "
        "Do not spend the invocation "
        "searching for files whose contents are already supplied in the captured source.\n")
    if structured_probe(request):
        result += (
            'Set probe.argv to ["python","verification/probe.py"] and include numeric probe.timeout_seconds '
            f'in (0, {ctx["max_probe_seconds"]}]. '
            'For multiple files or a full AgentResponse, probe.files maps relative paths to complete source strings, '
            'e.g. {"verification/probe.py":"<complete Python source>"}. '
            'Use the exact entrypoint key as argv[1]. All file keys must start with verification/.\n')
        result += PROBE_INSTRUCTIONS
    from .agent_aci import ENGINEERING_MEMORY_ACI_SCHEMA_VERSION
    if request.schema_version >= ENGINEERING_MEMORY_ACI_SCHEMA_VERSION:
        result += COMPARISON_INSTRUCTIONS
    if structured_submission(request):
        result += ADOPTION_INSTRUCTIONS + (COMPACT_REVIEW_INSTRUCTIONS if compact_review(request) else STRUCTURED_OUTPUT_INSTRUCTIONS)
    else:
        result += "Before returning JSON, check quoting/escaping of embedded Python source.\n"
    return result


def system_instructions(request):
    if structured_submission(request):
        return SYSTEM_INSTRUCTIONS.replace(
            "Return the complete requested AgentResponse JSON; the native Stop hook\nmay ask you to correct it within this invocation.",
            ("Submit the report fields via submit_review" if compact_review(request) else
             "Submit the complete requested AgentResponse via submit_review") +
            ", then finish\nwith {\"review_submitted\":true}. The native Stop hook revalidates it and may ask\nfor corrections within this invocation.")
    return SYSTEM_INSTRUCTIONS


SYSTEM_INSTRUCTIONS = """You are Hypoloom's independent code implementation verifier.
Follow the supplied phase, captured inputs and output contract. Inspect implementation
correctness and efficiency only. Use Read/Glob/Grep only when an advertised input needs
reading. Candidate code is read-only. Probes run later under the Host, not in this
session. Return the complete requested AgentResponse JSON; the native Stop hook
may ask you to correct it within this invocation. Do not invent scientific judgments.
"""

PROBE_INSTRUCTIONS = """
probe.checks declares 1..32 checks: {id,purpose,basis,kind:'assertion'|'measurement',required:boolean}.
At least one required assertion must exercise the implementation. Dynamically choose
inputs, references, tolerances and workload from this code, not a fixed method checklist.
The Host injects a read-only runner. In probe files use:
    from hypoloom_probe import check, measure
    with check('your_declared_id') as c:
        c.equal(actual, expected)
        c.close(actual_numbers_or_lists, expected, rtol=1e-7, atol=1e-9)
        c.true(gradient is not None, 'gradient exists')
    measure('your_timing_id', callable_workload, workload='shape/dtype/device and timed operations', warmup=2, repeats=10, synchronize=None)
Use explicit /input imports for captured candidate modules. Convert tensors to numbers
or lists for c.close, and use a GPU synchronization callback when needed. Only assert
properties justified by the implementation contract. Each assertion check must call
an assertion helper; print-only checks are not evidence. The runner records PASS/FAIL/
ERROR/NOT_RUN or MEASURED, timings and exceptions. Do not catch and conceal failures,
call sys.exit, overwrite runner/results or claim that a measurement proves correctness.
Reserved files: verification/_hypoloom_runner.py and verification/_hypoloom_plan.json.
Always supply coverage at the report's top level, even for probe_required.
It must be an object with both arrays: coverage={covered:[{condition,check_ids}],uncovered:[{condition,reason,blocking}]}.
During inspect, covered=[] because nothing has executed. During review, cite actual
successful check ids, account for every required check before passed, and list material
untested conditions. Failed/missing required checks or blocking gaps prevent passed.
Probe defects are not automatic author defects. Use the current phase's bounded repair
allowance when offered; otherwise report inconclusive for inadequate evidence.
Check the probe itself: correct references, meaningful assertions and actual timed work.
Do not generalize small CPU evidence to untested CUDA, scale or combinations of cases.
"""


INSTRUCTIONS = """You are the independent implementation verifier, not a research expert.
Inspect only correctness, engineering reasonableness and computational efficiency of
the captured implementation. Do not judge hypotheses, novelty or scientific success.
Do not assume a previous algorithm is the correctness reference for a new algorithm.
Read actual code, interfaces and configuration; check dispatch, tensor/batch behavior,
state, gradients, numerical edge cases, data flow and scaling where applicable.
Select checks from this implementation, never from a fixed research-method checklist.
You cannot edit candidate code. Return a small independent Python probe in probe.files;
the Host executes it with the captured candidate read-only under /input, patched target
read-only at the supplied mount, and fresh writable /output and /tmp. Import captured
files from /input explicitly. Print bounded, concrete results and timings to stdout.
Do not start full training. No network, subprocess daemons, installation or nested agents.
Probe failures are engineering evidence, not scientific refutation. Review actual Host
logs before passing; successful exit alone is not proof. Cite inputs and exact code
locations in findings. Block only demonstrated correctness defects or infeasible resource
use; preferences and justified slower tradeoffs are advisories. If evidence is inadequate,
return inconclusive. Report observable resolution conditions and explicit prior finding
references. A prior report delivered to its author is not proof that it was understood
or fixed. Never resolve a finding without evidence from the changed implementation.
"""


COMPARISON_INSTRUCTIONS = """
For an applicable implementation optimization, declare kind='comparison' and use:
    from hypoloom_probe import compare
    compare('timing_id', reference_work, candidate_work,
            workload='same shape/dtype/device, forward/backward and state reset conditions',
            device='cpu', warmup=2, repeats=5)
For CUDA set device='cuda' and supply synchronize=torch.cuda.synchronize. The Host
records paired samples, alternating order, medians and their ratio. Both callables
must perform equivalent work and reset mutable state/RNG as required; separately
assert the relevant output, gradient, data-order or state equivalence. Do not invent
a reference for a genuinely different method or impose universal speed thresholds.
Only a successful Process plus accepted review contributes bounded, source-bound
engineering memory to later author sessions. Unsupported speed claims, CPU-to-CUDA
extrapolations and author self-reports never become verified performance evidence.
Keep probes bounded: use importable files and a main guard for spawn; bound child
join/queue waits, inspect exit codes and stop children on failure. Avoid repeated
benchmark loops once the declared checks have completed. The Host checkpoints each
check so a timeout retains diagnostics, but incomplete/failed Processes cannot pass.
"""


REVIEW_COMPLETION = """\
Repair the specific reported fields and resubmit within the existing correction
budget. After success finish with exactly {"review_submitted":true}; do not repeat
the report. The Host Stop hook still revalidates it. Ordinary complete AgentResponse
JSON is also supported, but hand-writing long embedded source risks serialization
errors. Aim for a short paragraph summary, one finding per distinct defect, and
a small probe (usually below 12 KiB). Explanatory text totals at most 16 KiB;
summary/finding/coverage fields at most 2048 characters, check purpose/basis 1024.
Use source locations and supplied evidence refs instead of copying code/logs.
"""

COMPACT_REVIEW_INSTRUCTIONS = """
Call mcp__verifier-output__submit_review with the report fields at the top level.
The Host supplies task_kind and declared_effects. Pass probe source as string values.
""" + REVIEW_COMPLETION

STRUCTURED_OUTPUT_INSTRUCTIONS = """
Use mcp__verifier-output__submit_review with the complete AgentResponse envelope,
including typed_candidate and declared_effects. Its input schema is the output
schema; pass probe source as string values, letting the tool serialize JSON.
""" + REVIEW_COMPLETION


ADOPTION_INSTRUCTIONS = """
For relevant efficiency claims, trace the submitted argv/configuration to the
actual dataset, loader, model/loss and training/evaluation calls in captured code.
A supplied optimization helper or a read reference is not evidence that the active
entrypoint uses it. Probe the reachable path with a bounded representative workload,
not a disconnected reimplementation. Cover applicable data-order/mutation/RNG,
gradient and optimizer invariants; compare equivalent work when justified. State
adopted changes and remaining unmeasured paths in existing summary/coverage fields.
Distinguish loader-only, training-step and epoch results; low GPU utilization alone
does not identify a bottleneck. Missing optional optimizations are advisories, not
correctness blockers. For allocation/dispatch claims verify runtime behavior:
for example sys.getsizeof may include an owned array's buffer but not a view's.
If a small probe cannot establish a claim, record uncertainty rather than an
invented defect, guaranteed speedup or universal worker/cache recommendation.
"""
