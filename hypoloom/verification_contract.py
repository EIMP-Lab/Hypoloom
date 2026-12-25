"""Implementation review contracts; no scientific acceptance or static check list."""
from __future__ import annotations

import json
import math
from pathlib import PurePosixPath

MAX_PROBE_SECONDS = 120
MAX_GPU_PROBE_SECONDS = 300
MAX_PROBE_BYTES = 256 * 1024
MAX_PROBE_REPAIRS = 2
_PROBE_SETUP = "<probe setup>"  # Cannot collide with an admitted check ID.
MAX_REVIEW_NARRATIVE_BYTES = 16 * 1024
PROBE_REPAIR_BLOCKER = "Proven candidate blockers require changes_required. For a missing probe assertion use coverage.uncovered and omit the blocker"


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


def sample_timing(store, run_id, experiment_id):
    """Expose only a measured sample bottleneck in the last independent probe."""
    rows = store.inspect("""
        SELECT terminal_reason, json_extract(observation_json, '$.process_request.timeout_seconds') AS seconds,
               json_extract(observation_json, '$.check_results.checks') AS checks
        FROM execution_attempts WHERE run_id=? AND experiment_id=? AND kind='PROCESS' AND state='CLOSED'
          AND json_extract(observation_json, '$.implementation_probe')=1
          AND json_extract(observation_json, '$.check_results_error') IS NULL
        ORDER BY rowid DESC LIMIT 1""", (run_id, experiment_id))
    if not rows or rows[0]["terminal_reason"] != "TIMED_OUT" or not rows[0]["checks"]:
        return {}
    limit = rows[0]["seconds"]
    checks = json.loads(rows[0]["checks"])
    if not isinstance(checks, list) or not all(isinstance(c, dict) for c in checks):
        return {}
    elapsed = next((c.get("seconds") for c in checks
                    if c.get("id") == "formal_entrypoint" and c.get("status") == "PASS"), 0)
    if (not limit or type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed <= limit / 2):
        return {}
    return {"sample_timing": {"probe_timeout_seconds": limit, "sample_seconds": round(elapsed, 2),
        "not_run": sum(c.get("status") == "NOT_RUN" for c in checks),
        "suggested_sample_seconds": round(limit / 3, 2),
        "guidance": "The sample passed but left too little time for independent checks. Time a smaller sample "
                    "on the same path. Reduce examples and steps only. Preserve the model, controls, required "
                    "checks and full measurement. Timing alone cannot establish an implementation defect."}}


def paired_measurement(candidate):
    return (candidate.get("measurement") or {}).get("comparison") in {"DELTA_FROM_BASELINE", "RELATIVE_DELTA_FROM_BASELINE"}


def inspection_requirements(ctx, candidate):
    """Project the applicable assertions before the verifier freezes its first plan."""
    from .verification_probe import ENTRYPOINT_CHECK
    required = set(ctx.get("implementation_requirements", {}))
    if ctx.get("paired_measurement"):
        required.add("paired_control")
    result = {}
    if ctx.get("entrypoint_smoke"):
        required.add(ENTRYPOINT_CHECK)
        measurement = candidate.get("measurement") or {}
        if candidate.get("evaluation_scope") != "GOAL" and measurement.get("parser_files"):
            required.add("parser_behavior")
            result["parser_files"] = measurement["parser_files"]
    return {**result, "required_assertions": sorted(required)}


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
    def rows(items, prefix, fields, limit=2048):
        for index, row in enumerate(items):
            if isinstance(row, dict):
                for field in fields:
                    yield f"{prefix}/{index}/{field}", row.get(field), limit

    yield from rows(raw.get("findings", ()), "findings", ("message", "resolution_condition"))
    probe, coverage = raw.get("probe"), raw.get("coverage")
    if isinstance(probe, dict):
        yield from rows(probe.get("checks", ()), "probe/checks", ("purpose", "basis"), 1024)
    if isinstance(coverage, dict):
        for key in ("covered", "uncovered"):
            yield from rows(coverage.get(key, ()), f"coverage/{key}", ("condition", "reason"))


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


def dynamic_review(request):
    return review_edits_available(request) and "dynamic_workflow" in context(request)


def final_dynamic_review(request, ctx):
    return ctx["phase"] == "review" and "dynamic_workflow" in ctx and review_edits_available(request) and not can_repair_probe(request, ctx)


def coverage_feedback(report):
    """Keep the first few blocking conditions when compacting a review for its author."""
    if report.get("verdict") not in {"changes_required", "inconclusive"}:
        return {}
    gaps = [{"condition": row["condition"][:128], "reason": row["reason"][:240]}
            for row in report.get("coverage", {}).get("uncovered", ()) if row["blocking"]]
    return {"blocking_gaps": gaps[:4]} if gaps else {}


def validate_probe_calls(source, path, *, smoke, dynamic, draft_calls=None, draft_errors=None, draft_rules=None,
                         draft_outputs=None):
    """Check helper calls and expose unambiguous literal registrations for draft feedback."""
    import ast
    import inspect
    from . import verification_probe as probe
    tree = ast.parse(source, filename=path)
    def reject(node, message):
        issue = f"line {node.lineno}: {message}"
        if draft_errors is None:
            raise ValueError(f"{path} {issue}")
        draft_errors.append(issue)

    helpers = {"check", "measure", "compare"} if smoke else set()
    if smoke and draft_outputs is not None and draft_calls is not None:
        helpers.add("sample_output")
    signatures = {"paired_inputs": probe.paired_inputs, "paired_field": probe.paired_field}
    if draft_calls is not None:
        signatures.update(observe_calls=probe.observe_calls, replay_sample=probe.replay_sample)
    if dynamic:
        helpers.update(("call_public", "check", *signatures))
    modules, names, public_calls = set(), {}, set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.asname or a.name for a in node.names if a.name == "hypoloom_probe")
        elif isinstance(node, ast.ImportFrom) and node.module == "hypoloom_probe" and not node.level:
            names.update((a.asname or a.name, a.name) for a in node.names if a.name in helpers)

    def helper_name(fn):
        if isinstance(fn, ast.Name) and fn.id in names:
            return names[fn.id]
        if fn in public_calls or (isinstance(fn, ast.Attribute) and fn.attr in helpers
                                 and isinstance(fn.value, ast.Name) and fn.value.id in modules):
            return fn.attr

    # Follow direct checks through known observation contexts, leaving branches to the runner.
    from .entrypoint_validation import (check_probe_symbols, constant_probe_assertion, direct_probe_statements,
                                        probe_assertions_only, public_input_issue)
    check_probe_symbols(tree, draft_rules, reject)
    if draft_calls is not None:
        from .entrypoint_validation import check_probe_bindings
        check_probe_bindings(tree, helper_name, reject)
    contexts, pending = {}, direct_probe_statements(tree.body) if draft_calls is not None else []
    while pending:
        match pending.pop():
            case ast.Assign(value=ast.Call() as call) if helper_name(call.func) == "sample_output":
                name = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "name"), None)
                if isinstance(name, ast.Constant) and isinstance(name.value, str) and name.value not in draft_outputs:
                    reject(call, "sample_output needs a filename from entrypoint_smoke.outputs. It returns a file Path. "
                                 "Inspect the writer before decoding fields. Observe real call arguments during replay.")
            case ast.With(items=items, body=body):
                contexts.update((item.context_expr, (item.optional_vars, body)) for item in items)
                if all(isinstance(fn := i.context_expr, ast.Call) and helper_name(fn.func) in
                       {"observe_calls", "replay_sample"} for i in items):
                    pending.extend(body)
            case ast.For(target=ast.Name(id=key), iter=ast.List(elts=ids) | ast.Tuple(elts=ids),
                         body=[ast.With(items=[item], body=body)]):
                call = item.context_expr
                if (isinstance(call, ast.Call) and helper_name(call.func) == "check" and len(call.args) == 1
                        and isinstance(call.args[0], ast.Name) and call.args[0].id == key
                        and constant_probe_assertion(item.optional_vars, body)):
                    draft_calls.extend((call.lineno, i.value, True, True) for i in ids
                                       if isinstance(i, ast.Constant) and isinstance(i.value, str))
    literal_ids, direct = set(), set()
    for node in ast.walk(tree):
        if draft_calls is not None and isinstance(node, ast.With):
            for item in node.items:
                call, alias = item.context_expr, item.optional_vars
                if isinstance(call, ast.Call) and helper_name(call.func) == "check" and isinstance(alias, ast.Name):
                    public_calls.update(f for f in ast.walk(node) if isinstance(f, ast.Attribute)
                                        and f.attr == "call_public" and isinstance(f.value, ast.Name)
                                        and f.value.id == alias.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in modules:
            direct.add(node.value)
        if not isinstance(node, ast.Call) or (helper := helper_name(node.func)) in (None, "sample_output"):
            continue
        if helper == "call_public":
            if not any(isinstance(a, ast.Starred) for a in node.args):
                try:
                    name = inspect.signature(probe.call_public).bind(*node.args).arguments["name"]
                except TypeError:
                    reject(node, "call_public(module, 'name', **inputs) requires named inputs after the function name")
                    continue
                if draft_calls is not None and isinstance(name, ast.Constant):
                    if not probe.is_public_name(name.value):
                        reject(node, "call_public needs a public function name")
                    elif name.value in ("observe_sample", "observe_configurations") and getattr(node.args[0], "id", None) in modules:
                        direct.add(node.args[0])
                        inputs = {k.arg: k.value for k in node.keywords}
                        if isinstance(inputs.get("cls"), ast.Constant):
                            reject(node, f"{name.value} needs a class or module. For a frozen Trainer use "
                                         "cls=Trainer, name='fit' and assert len(sample.calls) == 0")
                        run = inputs.get("run")
                        if isinstance(run, ast.Lambda) and isinstance(run.body, ast.Constant):
                            reject(node, f"{name.value} needs a real sample. A constant callback executes no candidate.")
            continue
        if helper in signatures:
            # Starred arguments and dynamic values are checked by the runner.
            if any(isinstance(a, ast.Starred) for a in node.args) or any(k.arg is None for k in node.keywords):
                continue
            try:
                bound = inspect.signature(signatures[helper]).bind(*node.args, **{k.arg: k.value for k in node.keywords})
            except TypeError as exc:
                if helper in {"observe_calls", "replay_sample"}:
                    raise ValueError(f"{path} line {node.lineno}: {helper}: {exc}. Use observe_calls(Trainer, 'fit') "
                                     "or observe_calls(entry, 'load'), c.call_public(module, 'name', **inputs), "
                                     "and replay_sample() without arguments.") from exc
                raise ValueError(f"{path} line {node.lineno}: {helper}: {exc}") from exc
            if helper in {"observe_calls", "replay_sample"}:
                name = bound.arguments.get("name")
                if isinstance(name, ast.Constant) and not probe.is_public_name(name.value):
                    reject(node, "observe_calls requires a public function or method. For constructors inspect factory results")
                continue
            for name, arg in bound.arguments.items():
                if name == "field":
                    if isinstance(arg, ast.Constant) and not isinstance(arg.value, str):
                        raise ValueError(f"{path} line {node.lineno}: paired_field needs a string key")
                    continue
                if name == "equal" and isinstance(arg, ast.Constant) and arg.value is None:
                    continue
                if isinstance(arg, (ast.Constant, ast.Tuple, ast.List, ast.Dict, ast.Set)):
                    raise ValueError(f"{path} line {node.lineno}: {helper} {name} must be callable. "
                                     "Use lambda: batch for sample and lambda b: b['field'] for selectors.")
            continue
        key = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "key"), None)
        if smoke and isinstance(key, ast.Constant) and key.value == probe.ENTRYPOINT_CHECK:
            reject(node, "the Host already runs formal_entrypoint. Keep its required declaration and remove its Python block")
        if helper == "check" and isinstance(key, ast.Constant) and isinstance(key.value, str):
            literal_ids.add(key.value)
            direct.add(node.func)
            if node in contexts:
                if issue := public_input_issue(key.value, (draft_rules or {}).get(key.value), *contexts[node]):
                    reject(node, f"{key.value}: {issue}")
                draft_calls.append((node.lineno, key.value, constant_probe_assertion(*contexts[node]), probe_assertions_only(*contexts[node])))
    # A loop, alias or other indirect use can supply additional IDs at runtime.
    if literal_ids:
        for node in ast.walk(tree):
            if node not in direct and (helper_name(node) == "check" or isinstance(node, ast.Name) and node.id in modules):
                return None
        return literal_ids


def probe_actions(rows, checks, *, author_smoke, previous, runner_errors=()):
    """Attribute only known failures of the submitted sample or the verifier's own fixture."""
    required = {check["id"] for check in checks if check["required"]}
    fixtures = {}
    if (len(runner_errors) == 1 and runner_errors[0].startswith("FixtureError: probe setup: ")
            and not any(row["status"] in {"FAIL", "ERROR"} for row in rows)):
        fixtures[_PROBE_SETUP] = runner_errors[0]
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
    if ctx.get("probe_repair_limit", 0) > MAX_PROBE_REPAIRS and remaining == 1:
        evidence = ctx.get("probe_evidence") or {}
        result = evidence.get("observation", {}).get("check_results") or {}
        failures = {row["id"] for row in result.get("checks", ()) if row["status"] in {"FAIL", "ERROR"}}
        fixtures = actions.get("verifier_fixtures", {})
        if result.get("errors"):
            if failures or not result.get("checks") or result["errors"] != [fixtures.get(_PROBE_SETUP)]:
                return False
            failures.add(_PROBE_SETUP)
        if ("dynamic_workflow" not in ctx or not actions.get("fixture_only")
                or evidence.get("terminal_reason") != "FAILED" or not failures or failures != set(fixtures)):
            return False
    return (not actions.get("author_entrypoint") and not actions.get("repeated_fixtures")
            and request.schema_version >= PROBE_RECOVERY_ACI_SCHEMA_VERSION
            and ctx["phase"] == "review" and type(remaining) is int and remaining > 0)


def _reserved_overlap(paths):
    from .verification_probe import RESERVED_PATHS
    return any(p == w or p.startswith(w + "/") or w.startswith(p + "/")
               for p in RESERVED_PATHS for w in paths)


def recheck_reason(ctx):
    """Use the current submission and the existing bounded probe/review loop."""
    if ctx["phase"] == "inspect":
        if (ctx.get("entrypoint_smoke") and (ctx.get("source_delta") or ctx.get("open_blocker_refs"))
                and not _reserved_overlap(ctx["workspace_paths"])):
            return "The revised sample has not run. Exercise it and the prior blockers on this capture."
    elif (ctx.get("probe_actions") or {}).get("fixture_only"):
        return "The verifier fixture prevented observation. Repair its source on this capture."
    return None


def _required_probe(request, ctx):
    reason = ctx.get("dynamic_workflow", {}).get("recheck")
    if reason and (ctx["phase"] == "inspect" or can_repair_probe(request, ctx)):
        return (reason + " Return probe_required, or changes_required for an independently evidenced "
                "candidate defect. Missing execution evidence alone is not a candidate defect.")
    return None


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
        raise ValueError("/probe: edits require the current probe plan. Send only probe={\"edits\":[...]}, omit checks, argv and timeout_seconds. Keep report fields outside probe.")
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
            reason = "unchanged" if old == new else ("no match" if start < 0 else "multiple matches")
            raise ValueError(f"/probe/edits/{index}: {reason}. Copy a unique exact span from the current file, "
                             "including whitespace and newlines, or replace the complete source. Keep coverage IDs separate.")
        files[path] = files[path].replace(old, new, 1)
    if files == plan["files"] or sum(len(text.encode()) for text in files.values()) > MAX_PROBE_BYTES:
        raise ValueError("/probe/edits: the changed files must fit the probe size limit")
    return {**plan, "files": files}


def validate_review(request, raw, *, draft=False):
    """Validate a review. Keep live draft feedback separate from persisted evidence."""
    from .agent_aci import (BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION, PROBE_OWNERSHIP_ACI_SCHEMA_VERSION,
                            SUBMISSION_VALIDATION_ACI_SCHEMA_VERSION)
    from .verification_probe import ENTRYPOINT_CHECK, RESERVED_PATHS, validate_checks
    expected = {"task_kind", "summary", "supporting_refs", "verdict", "findings", "probe", "resolved_refs"}
    if structured_probe(request): expected.add("coverage")
    if not isinstance(raw, dict) or set(raw) != expected or raw["task_kind"] != "VERIFY_IMPLEMENTATION":
        raise ValueError("implementation review requires its exact fields and task kind")
    ctx = context(request)
    refs = set(request.immutable_context_refs)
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
    blockers = any(item["severity"] == "blocker" for item in raw["findings"])
    if verdict == "passed" and blockers or verdict == "changes_required" and not blockers:
        raise ValueError("changes_required needs a sourced blocker; passed cannot retain blockers")
    if verdict == "changes_required" and ctx.get("probe_actions", {}).get("fixture_only"):
        for finding in raw["findings"]:
            if finding["severity"] == "blocker" and not any(ref.endswith("--implementation-source") for ref in finding["evidence_refs"]):
                raise ValueError("a verifier fixture error alone cannot justify an author repair; cite the independent source defect or report inconclusive")
    probe = raw["probe"]
    if ctx["phase"] == "inspect" and verdict == "passed":
        raise ValueError("initial inspection cannot pass without Host Process evidence")
    if verdict == "inconclusive" and (reason := _required_probe(request, ctx)):
        raise ValueError(reason)
    if ctx["phase"] == "review" and verdict == "probe_required":
        actions = ctx.get("probe_actions", {})
        if actions.get("author_entrypoint"):
            raise ValueError("the submitted entrypoint sample failed; address the author's command or record an inconclusive environment")
        if actions.get("repeated_fixtures"):
            raise ValueError("the revised verifier fixture repeated the same error; report inconclusive or a separately evidenced candidate blocker")
        if not can_repair_probe(request, ctx):
            raise ValueError("probe repair allowance exhausted or unsupported; decide from evidence or report inconclusive")
        if blockers: errors.append(PROBE_REPAIR_BLOCKER)
        prior = ctx.get("probe_plan") or {}
        evidence = ctx.get("probe_evidence")
        if not evidence:
            raise ValueError("probe repair requires current Host probe evidence")
        if evidence.get("usable") and request.schema_version < BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION:
            raise ValueError("probe repair requires unsuccessful current Host probe evidence")
        if not isinstance(probe, dict) or probe.get("checks") != prior.get("checks"):
            errors.append("probe repair must preserve every declared check, purpose, basis and required flag. "
                          'For dynamic repairs use probe={"source":"complete Python"} alone to inherit checks, argv and timeout_seconds')
        if errors:
            if draft and "dynamic_workflow" in ctx and structured_probe(request):
                try: _validate_coverage({**raw, "probe": prior}, ctx, draft=True)
                except ValueError as exc: errors.append(str(exc))
            raise ValueError(". ".join(errors) if draft else errors[0])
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
        registered, errors = None, []
        calls = [] if draft and "dynamic_workflow" in ctx and len(files) == 1 else None
        for path, source in files.items():
            if (not isinstance(path, str) or not path.startswith("verification/") or "\x00" in path
                    or ".." in PurePosixPath(path).parts or str(PurePosixPath(path)) != path):
                raise ValueError('probe.files keys must be canonical relative paths under verification/ such as "verification/probe.py"')
            if not isinstance(source, str) or not source.strip():
                raise ValueError('probe.files values must be nonempty source strings, e.g. {"verification/probe.py":"<complete Python source>"}')
            if path in ctx["workspace_paths"]:
                raise ValueError("probe cannot overwrite candidate files")
            if structured_probe(request):
                if any(path == p or path.startswith(p + "/") or p.startswith(path + "/") for p in RESERVED_PATHS):
                    raise ValueError("probe source overlaps the Host runner")
                if request.schema_version >= 36 and path.endswith(".py"):
                    try: compile(source, path, "exec")
                    except (SyntaxError, ValueError) as exc:
                        raise ValueError(f"probe source does not compile: {path}: {exc}") from exc
                    smoke = request.schema_version >= PROBE_OWNERSHIP_ACI_SCHEMA_VERSION and bool(ctx.get("entrypoint_smoke"))
                    if smoke or "dynamic_workflow" in ctx or ctx.get("implementation_requirements"):
                        registered = validate_probe_calls(source, path, smoke=smoke, dynamic="dynamic_workflow" in ctx,
                            draft_calls=calls, draft_errors=errors if calls is not None else None, draft_rules=ctx.get("implementation_requirements"),
                            draft_outputs=ctx["entrypoint_smoke"].get("outputs") if calls is not None and smoke else None)
        if sum(len(s.encode()) for s in files.values()) > MAX_PROBE_BYTES:
            raise ValueError("probe source exceeds bounded output size")
        argv = probe["argv"]
        if not isinstance(argv, list) or len(argv) < 2 or argv[0] != "python" or argv[1] not in files or any(not isinstance(a, str) or "\x00" in a for a in argv):
            raise ValueError('probe.argv must start with ["python","verification/probe.py"] or name another exact probe.files key')
        if type(probe["timeout_seconds"]) not in {int, float} or not math.isfinite(probe["timeout_seconds"]) or not 0 < probe["timeout_seconds"] <= ctx["max_probe_seconds"]:
            raise ValueError("probe timeout exceeds Host allowance")
        if structured_probe(request):
            from .agent_aci import ENGINEERING_MEMORY_ACI_SCHEMA_VERSION
            validate_checks(probe["checks"], comparisons=request.schema_version >= ENGINEERING_MEMORY_ACI_SCHEMA_VERSION)
            required = {row["id"] for row in probe["checks"] if row["required"] and row["kind"] == "assertion"}
            if missing := set(ctx.get("dynamic_workflow", {}).get("required_assertions", ())) - required:
                raise ValueError("Before freezing the probe include all missing required assertions: "
                                 + ", ".join(sorted(missing)) + ". Exercise their actual behavior in this plan.")
            if missing := set(ctx.get("implementation_requirements", {})) - required:
                raise ValueError("Profile implementation requirements need same-ID required assertions: " + ", ".join(sorted(missing)))
            if ctx.get("paired_measurement") and "paired_control" not in required:
                raise ValueError("paired_control must be a required assertion exercising the actual baseline and candidate")
            entry = next((c for c in probe["checks"] if c["id"] == ENTRYPOINT_CHECK), None)
            if (request.schema_version >= SUBMISSION_VALIDATION_ACI_SCHEMA_VERSION and (ctx.get("entrypoint_smoke") or entry)
                    and (entry is None or not entry["required"] or entry["kind"] != "assertion")):
                raise ValueError("declare formal_entrypoint as a required assertion for the minimum sample")
            if _reserved_overlap(ctx["workspace_paths"]):
                raise ValueError("candidate overlaps reserved Host probe paths; report inconclusive without a probe")
            if calls is not None and (calls or errors or registered):
                assertions = {row["id"] for row in probe["checks"] if row["kind"] == "assertion"}
                seen = {}
                for line, name, constant, assertions_only in sorted(calls, key=lambda call: call[0]):
                    if name not in assertions:
                        errors.append(f"line {line}: undeclared assertion {name!r}")
                    if name in seen:
                        errors.append(f"line {line}: duplicate check {name!r} from line {seen[name]}")
                    if constant and name in required:
                        errors.append(f"line {line}: {name!r} tests only a constant")
                    rule = ctx.get("implementation_requirements", {}).get(name)
                    if assertions_only and isinstance(rule, dict):
                        module, method = rule["public_call"].rsplit(".", 1)
                        errors.append(f"line {line}: {name!r} needs c.call_public({module}, {method!r}, **inputs) "
                                      "then an independent assertion on the returned behavior")
                    seen.setdefault(name, line)
                automatic = {ENTRYPOINT_CHECK} if ctx.get("entrypoint_smoke") else set()
                if registered and (missing := required - registered - automatic):
                    errors.append("Probe source is missing check() calls for required assertions: " + ", ".join(sorted(missing)))
                if errors:
                    try: _validate_coverage(raw, ctx, draft=True)
                    except ValueError as exc: errors.append(str(exc))
                    hint = ("formal_entrypoint belongs only in probe.checks, never in check(). "
                            "Keep all declarations and move output assertions into an existing declared block."
                            if automatic and any(ENTRYPOINT_CHECK in e for e in errors) else "Use one block per declared ID. Preserve all checks.")
                    raise ValueError(f"{path} " + ", ".join(errors[:8]) + ". " + hint + " Test observed behavior or report missing evidence.")
    if structured_probe(request):
        _validate_coverage(raw, ctx, draft=draft)
        if (verdict == "inconclusive" and ctx.get("dynamic_workflow", {}).get("strengthen_coverage")
                and can_repair_probe(request, ctx) and any(row["blocking"] for row in raw["coverage"]["uncovered"])):
            raise ValueError("Use probe_required to strengthen the first successful probe on this same capture. "
                             "Name the required assertion ID in coverage.uncovered and rerun the missing behavior. "
                             "Keep the complete checks array. A repair may still be inconclusive.")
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


def _validate_coverage(raw, ctx, *, draft=False):
    coverage = raw["coverage"]
    if not isinstance(coverage, dict) or set(coverage) != {"covered", "uncovered"}:
        raise ValueError("coverage requires covered and uncovered conditions")
    plan = raw["probe"] if raw["probe"] is not None else ctx.get("probe_plan")
    checks = {c["id"]: c for c in (plan or {}).get("checks", ())}
    covered, grouping = set(), ""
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
                if (draft and "dynamic_workflow" in ctx and len(row["check_ids"]) > 1
                        and set(row["check_ids"]).intersection(ctx.get("implementation_requirements") or {})):
                    grouping = "Use one Profile check per covered row. Cite each observation or list gaps in uncovered. "
                covered.update(row["check_ids"])
            elif type(row["blocking"]) is not bool or not isinstance(row["reason"], str) or not row["reason"].strip() or len(row["reason"]) > 2048:
                raise ValueError("uncovered conditions need a reason and boolean blocking")
    if ctx["phase"] == "inspect" and coverage["covered"]:
        raise ValueError("inspect coverage.covered must be []; proposed checks have not run")
    if raw["verdict"] == "probe_required" and (ctx.get("probe_evidence") or {}).get("usable"):
        required = {key for key, c in checks.items() if c["required"] and c["kind"] == "assertion"}
        gaps = {row["condition"] for row in coverage["uncovered"] if row["blocking"]}
        if overlap := covered & gaps:
            raise ValueError(f"Remove all blocking IDs {sorted(overlap)} from coverage.covered check_ids. "
                             "Keep them in coverage.uncovered. Use one check ID per covered row. Preserve probe.checks.")
        if not required & gaps:
            raise ValueError(grouping + "Set blocking=true in coverage.uncovered, explain the gap in reason and use one exact "
                             f"required assertion ID as condition from {sorted(required)}")
    if grouping: raise ValueError(grouping.rstrip())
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
        if _required_probe(request, ctx):
            verdicts.remove("inconclusive")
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
    results = observation.get("check_results")
    rows = results.get("checks") if isinstance(results, dict) else None
    if isinstance(rows, list):
        if any(isinstance(row, dict) and (row.get("failures") or row.get("status") == "FAIL") for row in rows):
            hints.append("Trace each failure to its probe file:line and assertion # within that check. "
                         "Identify both operands by case, field and seed. Check every failed comparison and its "
                         "inputs against the contract before editing. Keep independently justified expectations.")
        if any(isinstance(row, dict) and row.get("status") == "NOT_RUN" for row in rows):
            hints.append("Locate all required NOT_RUN checks. Include their actual behavior in any repair.")
    if "nameerror" in text or "unboundlocalerror" in text:
        hints.append("Locate the first unbound name. Bind it inside the failing check from the observed fixture. "
                     "A variable local to another helper or assigned in a later check is unavailable here.")
    if "importerror" in text and ("requires" in text or "required" in text):
        hints.append("Check package versions in the designated interpreter. Preserve its venv path and offline "
                     "settings when launching a child. Never install packages or use the author's interpreter.")
    if "no module named" in text or "modulenotfounderror" in text:
        hints.append("Inspect the submitted package layout and child sys.path against HYPOLOOM_TARGET_ROOT. Preserve the supplied PYTHONPATH.")
    if "filenotfounderror" in text or "no such file or directory" in text:
        hints.append("Resolve fixtures from admitted read roots and declared input bindings. Check the producer finished before reading its output.")
    if "cuda" in text and "cpu" in text and ("device" in text or "tensor" in text):
        hints.append("Check fixture, mask and model tensor devices at the failing call. Use the actual granted device.")
    if "values to unpack" in text:
        hints.append("Locate the raising frame. Check the public return statement and unpack every returned field in order.")
    if "undeclared entrypoint sample output" in text:
        hints.append("sample_output(name) returns a declared file Path. Check the writer. Read replay files via sample.output / name.")
    if "requires c.call_public(" in text:
        hints.append("A caught exception cannot prove a return. Check the signature, recover named inputs from call.arguments "
                     "and assert after success. Report gaps if inputs are missing.")
    if "is closed" in text or "closed file" in text:
        hints.append("Check input lifetimes. Capture a batch while the loader is open and use batches=[call.captured] after cleanup.")
    if "keyerror" in text:
        hints.append("For KeyError inspect nested return values. Distinguish bad lookups from missing outputs. Never fill defaults.")
    return ("Check the evidence before assigning fault. " + " ".join(hints) + "\n") if hints else ""


def instructions(request):
    from .verification_probe import required_public_calls
    from .agent_aci import (BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION, PROBE_OWNERSHIP_ACI_SCHEMA_VERSION,
                            RESEARCH_RECOVERY_ACI_SCHEMA_VERSION, ENGINEERING_MEMORY_ACI_SCHEMA_VERSION, SUBMISSION_VALIDATION_ACI_SCHEMA_VERSION)
    ctx = context(request)
    phase = ctx["phase"]
    required = _required_probe(request, ctx)
    final_review = final_dynamic_review(request, ctx)
    requirements = ctx.get("implementation_requirements") or {}
    calls = required_public_calls(requirements)
    helper = "observe_configurations" if "hypoloom_probe.observe_configurations" in calls.values() else "observe_sample"
    result = INSTRUCTIONS + "\n" + (
        ("INSPECT: read the captured code and propose checks, or report demonstrated blockers. You cannot pass yet.\n"
         if required else "INSPECT: missing runtime results are expected. Use probe_required to obtain them. "
         "Use changes_required for a demonstrated defect. If no bounded probe is feasible, state why in inconclusive. You cannot pass yet.\n")
        if phase == "inspect" else (
            "REVIEW: independently read the candidate, probe and observations. For probe-only defects use probe_required. "
            "Summarize defect and fix. Preserve all check declarations exactly for the Host rerun on this candidate. "
            f"Remaining probe repairs: {ctx['probe_repairs_remaining']}. "
            + ("" if required else "Otherwise decide passed/changes_required/inconclusive.\n")
            if can_repair_probe(request, ctx) else
            "REVIEW: independently read the candidate, probe source and actual observations. Decide passed/changes_required/inconclusive; do not request another probe.\n"))
    if request.schema_version >= RESEARCH_RECOVERY_ACI_SCHEMA_VERSION and phase == "review":
        result += _probe_recovery_hints(ctx.get("probe_evidence"))
    if "dynamic_workflow" in ctx:
        if (ctx.get("resource_intent") or {}).get("kind") == "GPU":
            result += "Check the Host GPU grant's logical device and Profile loader settings. Avoid CPU defaults and physical indices.\n"
        if case := ctx["dynamic_workflow"].get("required_negative_case"):
            result += (f"Run the captured parser on smoke/ (baseline) and work/cases/{case}/. Keep known answers fixed "
                       "and separate from live outputs. Loop over every case, unit and seed. Compare fixed controls across cases, including "
                       "the affected unit. Recompute raw changes, finite parsed readings and Host scores separately. Label "
                       "each comparison. Use c.close with justified tolerance or decimals. Keep threshold decisions exact.\n")
        if not final_review and ctx.get("probe_repair_limit", 0) > MAX_PROBE_REPAIRS:
            result += "The final repair is for a new verifier fixture error only. Never retry candidate failures or extend training.\n"
        if not final_review and _PROBE_SETUP in ctx.get("probe_actions", {}).get("verifier_fixtures", {}):
            result += "The verifier failed outside a check. Inspect imports, setup and the public API. Rerun all checks.\n"
        if required: result += "Required recheck. " + required + "\n"
        if not final_review and (prior := ctx["dynamic_workflow"].get("previous_probe")):
            from .verification_history import previous_probe_guidance
            result += previous_probe_guidance(ctx, prior)
        if "training_runtime" in requirements or "finite_losses" in requirements:
            result += ("Trace sample and formal code per arm. Verify each fit and training and validation losses. "
                       "For Profile-allowed frozen inference prove both paths use frozen weights, observe zero fits and "
                       "check reloaded predictions and public losses on nonempty labeled batches. No training history is expected. "
                       "Missing fit alone proves nothing. Report unknown paths as gaps.\n")
        if helper == "observe_configurations":
            result += ("Use build(call) to reach each arm's formal method and config(arguments) for scalar settings. "
                       "It stops before the method and compares sample.configurations. Omit both only for zero calls. Verify paths and fields.\n")
        elif ctx["dynamic_workflow"].get("required_assertions") or "training_runtime" in requirements:
            result += ("For training use c.same_config(sample, formal) on observed depth, width, optimizer and loss as scalar dicts. "
                       "Trace defaults. Reduce only examples and steps. Report missing evidence.\n")
            if not final_review and "training_runtime" in requirements:
                result += ("For each trained arm, use 'with hp.observe_calls(Trainer, \"fit\", stop_before=True) as calls:' "
                           "around its bounded formal construction function only. It exits the block before fit. "
                           "Inspect calls[0].arguments outside the block. No result is produced. Keep the real sample fit.\n")
        if not final_review or "finite_losses" in requirements:
            result += ("Trace scoring. Test top-k or masking only when active. Flag a missing required mechanism. "
                       "Check retrieval, all-class scores and actual losses. For masked classes test several labels "
                       "outside the selected set in validation and any training.\n")
        if ctx["dynamic_workflow"].get("runtime_checks"):
            result += ("Trace sample and formal runtime fields to executed code, including sample-only branches and "
                       "optimizer state carried into scored arms. Self-reported JSON alone cannot prove behavior.\n")
        parser_check = ctx["dynamic_workflow"].get("parser_files") or any(
            check.get("id") == "parser_behavior" for check in (ctx.get("probe_plan") or {}).get("checks", ()))
        if parser_check and ctx.get("entrypoint_smoke"):
            result += ("Test the parser on complete smoke/ and work/cases/ fixtures. Check the formal writer and "
                       "the required subset in a partial entrypoint sample. Never fill missing cells from fixtures.\n")
        if ctx.get("paired_measurement") and parser_check:
            result += ("Return only absolute value and baseline per paired parser cell. The Host computes each delta once, "
                       "dividing by abs(baseline) for relative deltas. Recompute from raw pairs before averaging replicates and reducing units.\n")
        if arithmetic := ctx["dynamic_workflow"].get("measurement_arithmetic"):
            reduction = {"MAXIMIZE": "min", "MINIMIZE": "max"}.get(arithmetic.get("direction"), "mean")
            result += f"Frozen measurement_arithmetic {json.dumps(arithmetic, sort_keys=True)}. "
            if arithmetic.get("comparison") == "VALUE":
                result += "Use VALUE as given. "
            result += ("Average replicates within each unit first. WORST takes the minimum for MAXIMIZE and maximum for MINIMIZE. "
                       f"Here check metric_value = {reduction}(unit_means) separately for each case. Never flatten units.\n")
        if phase == "inspect":
            result += ("Use probe_required for observable gaps. Plan a bounded observation per blocker, separate checks "
                       "for independent paths. Distinguish fixture and candidate defects.\n")
            if required_ids := ctx["dynamic_workflow"].get("required_assertions"):
                result += ("Include these required assertion IDs together in the initial checks array: "
                           + ", ".join(required_ids) + ". Implement each in a check() block except the Host-run entrypoint. "
                           "Repairs cannot add missing declarations. Trace real loaders, any public fit and independent reload "
                           "of the saved checkpoint. Constants and hand-built checkpoints cannot prove behavior.\n")
            if ctx["dynamic_workflow"].get("parser_files"):
                result += ("In parser_behavior run the parser on positive, negative and malformed inputs. "
                           "Keep work/measurement-cases.json as fixed known answers. Use reading_view.measurement_examples "
                           "when present. Recalculate from that example's raw readings, independent of historical scores. "
                           "Read /input/smoke/<raw_artifact> and /input/work/cases/<name>/<raw_artifact> with the entire "
                           "relative path. /input is read-only. In a fresh temporary directory change only raw readings. "
                           "Check actual numeric outputs, finite scores for valid declines and rejection of missing or nonfinite data.\n")
        elif can_repair_probe(request, ctx):
            result += ("Repair any observable gap on this capture, even after a zero exit code. Keep all declarations. "
                       "Match each gap in your summary to an actual edit. Replace author flags with independent "
                       "observations at the call site before extending the same check to more cases. "
                       "For remaining gaps identify the exact missing observable and which side can supply it.\n")
            if ctx["dynamic_workflow"].get("strengthen_coverage"):
                result += ("For blocking gaps on this first successful probe, use probe_required once before "
                           "an inconclusive verdict. Keep a proven candidate defect as changes_required.\n")
    repair = probe_repair_plan(request)
    if review_edits_available(request):
        result += ("Start with verification-context.reading_view.start_here for checks and unresolved findings. "
                   "Use the source delta and check results to locate candidate and probe code. Read evidence once. "
                   "Follow the page index and use read_verification_report only for missing historical details.\n")
        if repair:
            result += ('For a local probe fix prefer submit_review with probe={"edits":[{"path":"verification/probe.py",'
                       '"old":"unique original text","new":"replacement text"}]}. Change the defective code. '
                       'Keep unrelated sound assertions intact. Edits apply in order. Host retains checks, argv and timeout and reruns every check. '
                       + ('For a full replacement of verification/probe.py use probe={"source":"..."} only. '
                          'Omit checks, argv and timeout_seconds to inherit their original values.\n'
                          if "dynamic_workflow" in ctx else 'For larger changes supply a full probe.\n'))
    if not final_review and any("probe_example" in requirements[k] for k in calls):
        result += "Adapt probe_example to this capture. Derive independent expectations. Only fresh observations count.\n"
    for key, path in calls.items():
        if excluded := requirements[key].get("exclude_probe_symbols"):
            result += f"For {key} derive an independent reference. All probe files must avoid {', '.join(excluded)}.\n"
        module, name = path.rsplit(".", 1)
        result += (f"Inside check({key!r}) use c.call_public({module}, {name!r}, **inputs) after importing {module}. "
                   "Independently assert its behavior after return in that same block.\n")
    if requirements and "dynamic_workflow" in ctx:
        result += ("Map implementation_requirements in reading_view or --verification-context to public APIs. "
                   "Compare outputs independently on nonempty batches. For a comparator returning None check its return and "
                   "the compared values in the same block. Check both loaders for training. Cite omissions in changes_required.\n")
        result += ("Use coverage.covered=[] during inspection. Proposed checks have not run.\n" if phase == "inspect" else
                   'In coverage.covered use one row per Profile check, e.g. {"condition":"observed call and result","check_ids":["one_id"]}.\n')
    if requirements:
        result += "Use a required assertion per exact requirement ID. Trace the admitted command and check actual outputs. Report gaps.\n"
    if ctx.get("goal_preflight") and not ctx.get("paired_measurement") and "paired_control" in requirements:
        result += ("Keep paired_control required. Apply the Profile's GOAL conditions to the real frozen path. "
                   "Verify the admitted checkpoint, configuration, inputs, audit adapter and outputs on public data. "
                   "Reconstruct required comparisons independently. Do not invent a LOCAL ablation in a single-arm "
                   "GOAL evaluator or skip any control the Profile requires.\n")
    elif ctx.get("paired_measurement") or "paired_control" in requirements:
        result += ("Trace every reported control and auxiliary label to its actual scoring call, checkpoint and "
                   "active components. A base-only score cannot stand for the complete model. "
                   "Declare paired_control as a required assertion. Run both admitted scoring paths on matched examples and seeds. "
                   "Compare each arm to an independent reconstruction of that same arm. Test the intervention separately "
                   "on a discriminating input. It should affect only the candidate. A random untrained copy cannot represent the control.\n")
    if not final_review and request.schema_version >= BEHAVIORAL_VERIFICATION_ACI_SCHEMA_VERSION:
        if (ctx.get("probe_evidence") or {}).get("usable") and can_repair_probe(request, ctx):
            result += ("For a proxy check or missing verifier assertion, repair the probe on this capture. "
                       "Use probe_required and coverage.uncovered with condition equal to the exact required assertion ID, "
                       "blocking=true and the concrete gap. Omit that ID from covered. Preserve the check declarations.\n")
        result += ("Share one bounded sample across related checks. Budget GPU startup and reload up to max_probe_seconds. "
                   "The automatic sample and independent checks share the same timeout. Account for both before replay. "
                   "After TIMED_OUT a full probe may increase only timeout_seconds within this bound using a repair slot.\n")
    if ctx.get("probe_actions"):
        result += ("Follow probe_actions. Authors fix entrypoints, verifiers fix setup. After entrypoint failure or repeated "
                   "fixture error use changes_required for a proven candidate defect, otherwise inconclusive.\n")
    if final_review:
        return result + ADOPTION_INSTRUCTIONS + (
            "Recompute disputed counts from active code and check current_probe_logs or raw observations. Compare arms "
            "within each assertion. Successive equalities may refer to different datasets. A log alone cannot prove a match. "
            "Omit probe. Use submit_review with verdict, summary, supporting_refs, findings, resolved_refs and coverage. "
            "Use input aliases for supporting_refs and evidence_refs. Use prior report_ref#finding_id for resolved_refs and followup_of. "
            "Use [] and null respectively when there are none. In coverage.covered use one ID per row with "
            "observed evidence. List gaps separately in coverage.uncovered. An unproven requirement blocks "
            "passing. For changes_required cite a defect in the submitted code and the needed author change. "
            "If only the probe needs changes, use inconclusive and list the evidence gaps. "
            "After rejection use amend_rejection for changed fields or submit a complete report. "
            'After success finish with exactly {"review_submitted":true}.\n')
    if "dynamic_workflow" in ctx:
        if f"hypoloom_probe.{helper}" in calls.values():
            result += (f"Use {helper} once per required call with cls and name at the actual lookup site. Reuse sample.calls and "
                       "sample.output across checks. " + ("Omit run to replay the captured Python sample. "
                       if ctx.get("entrypoint_smoke") else "Supply run=bounded_development_callable. "))
        else:
            result += ("After a successful Host Python sample use 'with observe_calls(Trainer, \"fit\") as calls, "
                       "replay_sample() as output:' from hypoloom_probe. Read fresh files inside the block. ")
        result += ("Check signatures, return arity and counts including reloads. Budget both samples. "
            "observe_calls wraps public synchronous Python functions or instance methods. For constructors observe the factory or "
            "consumer and inspect the object in call.arguments or call.result. capture=fn saves fn(call) in call.captured before cleanup. "
            "Replace closed loaders with captured batches. For frozen inference observe forward and verify zero fits. "
            "Derive expectations independently of candidate JSON. Check reduced losses via c.finite_losses(train=train_loss, validation=val_loss). "
            "Compare same-batch predictions after public reload. Use hypoloom_probe.batch_to_device(batch, device) on the model device.\n")
        result += ("For a dict batch, use original, variant = paired_field(lambda: batch, 'changed', perturb_field) "
            "from hypoloom_probe. perturb_field receives just that field and mutates it in place. Every other "
            "field must stay fixed. For custom selections use paired_inputs(lambda: batch, perturb, control=lambda b: "
            "(b['fixed'], b['mask']), target=lambda b: b['changed']). Pass callables. perturb(b) mutates one "
            "clone in place. Omit equal for nested dict/list/tuple, tensor or ndarray selections. "
            "Assert the candidate's actual paired outputs inside check().\n")
    elif request.schema_version >= 43:
        result += ("For a perturbation check use hypoloom_probe.paired_inputs(sample, perturb, control=..., target=...). "
            "Draw the base once, mutate one clone in place, select all fixed inputs and the changed region. "
            "Supply clone/equal for arrays or tensors. Inside check(), assert the candidate's actual paired outputs.\n")
    if request.schema_version >= SUBMISSION_VALIDATION_ACI_SCHEMA_VERSION:
        if ctx.get("goal_preflight"):
            if ctx["goal_preflight"].get("python"):
                result += ("This probe, the GOAL sample and formal entrypoint share goal_preflight.python. "
                           "Preserve sys.executable without resolving symlinks in child processes.\n")
            result += ("The Host will exercise the pinned GOAL entrypoint on development data immediately before formal execution. "
                "Keep this probe focused on independent implementation requirements and candidate-specific checks. "
                "Record formal_entrypoint as uncovered with that pending Host check unless this probe observed it.\n")
        elif ctx.get("entrypoint_smoke"):
            result += ("Declare formal_entrypoint in probe.checks as a required assertion. The Host runner executes entrypoint_smoke "
                       "before your source and records status and outputs. Reference this check in review coverage.\n")
            if request.schema_version >= PROBE_OWNERSHIP_ACI_SCHEMA_VERSION:
                result += ("Never call check('formal_entrypoint') or launch that command yourself. Use the supplied replay helper for instrumentation. "
                           "hypoloom_probe.sample_output(name) returns a file Path for a name in entrypoint_smoke.outputs. "
                           f"{helper} returns the replay directory in sample.output. Inspect the writer for fields. "
                           "Capture live calls for model inputs and predictions.\n")
                if "dynamic_workflow" in ctx:
                    result += ("Check argv and entrypoint_smoke in reading_view or the verification context. Verify the author's implementation_description against source. "
                               "Trace scoring without sample flags too. If the Profile reserves held-out data for GOAL, reject a LOCAL test split even when the sample uses validation.\n")
        else:
            result += ("Exercise the admitted command with a bounded project sample in its real runtime and verify its outputs. "
                "Use a required assertion named formal_entrypoint when you do so. If its path cannot be exercised, "
                "include condition='formal_entrypoint' in coverage.uncovered with the specific reason and whether it blocks passing.\n")
    if request.schema_version >= PROBE_OWNERSHIP_ACI_SCHEMA_VERSION and ctx["phase"] == "inspect":
        result += ("When full training is too costly, exercise the real training, checkpoint reload and scoring functions "
                   "on a tiny permitted batch where applicable. Reuse those examples and results. Record untested "
                   "requirements as gaps and distinguish missing evidence from a demonstrated implementation defect.\n")
    patch = repair and "dynamic_workflow" in ctx
    result += (
        "Source JSON is inline or at its exact advertised /inputs/NNNN.txt path. "
        "These JSON containers are not Python modules. /input exists ONLY in the later Process sandbox; do not search for it here. "
        "Use supporting_refs AND findings[].evidence_refs aliases from this request. resolved_refs and followup_of instead use "
        "only supplied prior report_ref#finding_id values, never input R aliases or current finding ids. "
        + ("No prior findings exist: resolved_refs=[] and followup_of=null. " if not ctx.get("finding_refs") else "See verification-context.finding_refs for prior findings. ")
        + ("For probe_required include your repair now as probe.edits or complete probe.source. Other verdicts omit probe. "
           "Use reading_view.current_probe_files or probe_plan. Keep coverage, findings and resolved_refs. Source any blocker.\n" if patch else
           "changes_required requires a sourced blocker. In submit_review omit probe for passed, changes_required and inconclusive. "
           "For probe_required include checks, argv, timeout_seconds and either probe.source (complete Python for verification/probe.py) or probe.files.\n"
           if verdict_scoped_review(request) else
           "changes_required requires a sourced blocker and probe=null. Only probe_required supplies probe files and argv=['python','verification/probe.py',...].\n"))
    result += "Cite precise source locations. Keep findings short. Use explicit imports and public training APIs.\n"
    if structured_probe(request):
        result += (
            'Set probe.argv to ["python","verification/probe.py"] and include numeric probe.timeout_seconds '
            f'in (0, {ctx["max_probe_seconds"]}]. '
            'For multiple files or a full AgentResponse, probe.files maps verification/ paths to complete source strings. '
            'Use the exact entrypoint key as argv[1].\n') if not patch else ""
        result += PROBE_INSTRUCTIONS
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
Exercise this implementation in at least one required assertion using the Host's read-only runner.
    from hypoloom_probe import check, measure
    with check('your_declared_id') as c:
        c.equal(actual, expected)
        c.close(actual_numbers_or_lists, expected, rtol=1e-7, atol=1e-9)
        c.true(gradient is not None, 'gradient exists')
    measure('your_timing_id', callable_workload, workload='shape/dtype/device and timed operations', warmup=2, repeats=10, synchronize=None)
Import captured modules from /input. Each assertion check must call an assertion helper on observed behavior.
Use c.close on numbers or lists (small tensors via .tolist()), c.equal for exact fields. Justify tolerances.
Synchronize GPU timings. Never infer correctness from timing, mask failures, call sys.exit or alter the runner or results.
Reserved files: verification/_hypoloom_runner.py and verification/_hypoloom_plan.json.
Every report needs top-level coverage={covered:[{condition,check_ids}],uncovered:[{condition,reason,blocking}]}.
Keep covered=[] in inspect. In review cite successful IDs, reference inputs, timed work and gaps.
Passing requires evidence for every required behavior and no blocking gaps. Repair verifier defects
within the allowance. Never extrapolate CPU evidence to untested CUDA or scale.
"""


INSTRUCTIONS = """You are the independent implementation verifier. Check engineering correctness and efficiency only.
Use the Profile, code and configuration to test dispatch, batch semantics, gradients, numerical edges, state, data flow and scaling.
Use independent references. An earlier algorithm can also have defects. Probes import read-only code from /input.
The Host mounts the patched target read-only and provides fresh writable /output and /tmp. Print bounded observations and timings.
Do not start full training. No network, subprocess daemons, installation or nested agents.
Before passing compare the probe source, observations and Host logs against every requirement. Successful exit alone is insufficient.
Separate probe and candidate errors. Block demonstrated defects or infeasible resource use. Treat preferences as advisories.
Cite inputs, code locations, prior findings and resolution conditions. Require changed implementation evidence to resolve findings.
"""


COMPARISON_INSTRUCTIONS = """
For an applicable implementation optimization, declare kind='comparison' and use:
    from hypoloom_probe import compare
    compare('timing_id', reference_work, candidate_work,
            workload='same shape/dtype/device, forward/backward and state reset conditions',
            device='cpu', warmup=2, repeats=5)
For CUDA set device='cuda' and supply synchronize=torch.cuda.synchronize. The Host records alternating paired samples,
medians and their ratio. Reset state and RNG for equivalent work. Separately test outputs, gradients, ordering and state.
Use applicable references only. Avoid universal speed thresholds. Only a successful Process and accepted review contribute
bounded, source-bound engineering memory. Reject unsupported speed claims, CPU-to-CUDA extrapolation and author self-reports.
For spawn use importable files and a main guard. Bound join and queue waits, inspect exits and stop children on failure.
End after the declared checks. Timeouts retain diagnostics. Incomplete or failed Processes cannot pass.
"""


REVIEW_COMPLETION = """\
Repair reported fields within the correction budget. After success finish with exactly {"review_submitted":true}.
The Stop hook revalidates the report. Complete AgentResponse JSON is supported. Use the tool to serialize embedded source.
Give a short summary, one finding per defect and a small probe (usually below 12 KiB). Cite source and supplied evidence refs.
Explanatory text limit is 16 KiB. Summary/finding/coverage fields allow 2048 characters each, check purpose/basis 1024.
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
Trace argv and configuration to the actual dataset, loader, model, loss, training and evaluation calls.
Verify the active path with a bounded workload. A helper or disconnected reimplementation cannot establish adoption.
Check data order, mutation, RNG, gradients and optimizer state. Compare equivalent work. Report adopted changes and remaining unmeasured paths.
Separate loader, training-step and epoch results. Low GPU use alone cannot locate a bottleneck. Optional improvements are advisories, not blockers.
Check allocation and dispatch claims at runtime. For instance sys.getsizeof can include an owned buffer but exclude a view's backing store.
Report uncertainty where evidence is missing. Avoid invented defects, guaranteed speedups and universal worker or cache recommendations.
"""
