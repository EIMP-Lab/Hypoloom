"""Lossless, disposable reading pages for already captured Agent inputs."""
from __future__ import annotations

import json

from .agent_aci import EFFICIENT_AGENT_ACI_SCHEMA_VERSION, READABLE_ENGINEERING_INPUTS_ACI_SCHEMA_VERSION, VERIFIER_COMPLETION_ACI_SCHEMA_VERSION

PAGE_BYTES = 12000
INLINE_MEMORY_BYTES = 6 * 1024
_SUFFIXES = ("--verification-context", "--implementation-source", "--verified-engineering-memory")


def report_registration_preview(request, item):
    """Show the frozen run-wide count even when the full report input is offloaded."""
    if (not item.ref.endswith("--final-report-context") or item.ref not in request.immutable_context_refs
            or item.media_type != "application/json"):
        return None
    try:
        count = json.loads(item.content_bytes())["run_outcome"]["fact_counts"]["ExperimentPreregistered"]
    except (ValueError, KeyError, TypeError):
        return None
    return {"fact_counts": {"ExperimentPreregistered": count}} if type(count) is int and count >= 0 else None


def goal_check_preview(request, item):
    """Keep the first complete line of each active authoring check with its original file."""
    from .stage_progress import request_flow
    checks = request_flow(request).get("local_submission", {}).get("implementation_checks")
    if not checks or item.ref not in request.immutable_context_refs or item.media_type != "application/json":
        return None
    try:
        fact = json.loads(item.content_bytes())
        if fact["fact_type"] != "GoalDefined" or fact["fact_id"] != item.ref:
            return None
        goal = fact["payload"]["research_contract"]["methodology"]["controls"]["product"]["goal"]
        requirements = goal["implementation_requirements"]
        lines = {}
        for key in checks:
            raw = requirements[key]
            text = raw["description"] if isinstance(raw, dict) else raw
            if not isinstance(text, str) or not text.strip():
                return None
            lines[key] = text.strip().splitlines()[0]
    except (ValueError, KeyError, TypeError):
        return None
    return {"check_first_lines": lines, "instruction": "Read the full implementation_requirements at path."}


def prior_response_view(request, item):
    """Preview a large response without repeating embedded workspace files."""
    if not item.ref.endswith("--response") or item.media_type != "application/json":
        return None
    content = item.content_bytes()
    if len(content) <= INLINE_MEMORY_BYTES:
        return None
    try:
        value = json.loads(content)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict) or not isinstance(value.get("typed_candidate"), dict):
        return None
    artifacts = value.get("proposed_workspace_artifacts")
    if not isinstance(artifacts, list):
        return None
    candidate = value["typed_candidate"]
    preview = {"command": value.get("command"), "status": value.get("status"),
               "artifact_count": len(artifacts),
               "instruction": "Preview only. Read the original at path for artifacts, constraints and cited evidence."}
    if value.get("command") == "HYPOTHESIS_PROPOSAL":
        if (artifacts or set(candidate) != {"schema_version", "hypotheses"}
                or not isinstance(candidate["hypotheses"], list) or not candidate["hypotheses"]):
            return None
        from .agent_aci import _embedded_fact_payloads, canonical_json
        facts = _embedded_fact_payloads(request, "HypothesisProposed")
        # Chain names alone do not establish equivalence. Every candidate field
        # must exist unchanged in one unambiguous, already supplied Host fact.
        paths = {source.ref: f"/inputs/{i:04d}.txt" for i, source in enumerate(request.input_artifacts)}
        references = []
        for branch in candidate["hypotheses"]:
            if not isinstance(branch, dict) or set(branch) != {"chain_id", "candidate"}:
                return None
            fields = branch["candidate"]
            if not isinstance(fields, dict) or not fields:
                return None
            matches = [fact for fact in facts if fields.keys() <= fact.keys()
                       and canonical_json({k: fact[k] for k in fields}) == canonical_json(fields)]
            if len(matches) != 1:
                return None
            references.append({"chain_id": branch["chain_id"], "candidate_in_fact": paths[matches[0]["fact_id"]]})
        return {**preview, "hypotheses": references}
    if not artifacts:
        return None
    if len(json.dumps(candidate, ensure_ascii=False).encode()) <= INLINE_MEMORY_BYTES:
        preview["typed_candidate"] = candidate
    elif isinstance(candidate.get("summary"), str):
        preview["summary_excerpt"] = candidate["summary"][:512]
    return preview


def _pages(data):
    """Prefer original line boundaries; split long UTF-8 lines without byte loss."""
    start = 0
    while start < len(data):
        end = min(len(data), start + PAGE_BYTES)
        if end < len(data):
            newline = data.rfind(b"\n", start, end)
            if newline >= start:
                end = newline + 1
            else:
                while end > start and data[end] & 0xC0 == 0x80:
                    end -= 1
        yield data[start:end]
        start = end


def _review_check_status(plan, observation):
    if not isinstance(plan, dict) or not isinstance(plan.get("checks"), list):
        return {}
    results = observation.get("check_results") if isinstance(observation, dict) else None
    rows = results.get("checks") if isinstance(results, dict) else None
    statuses = {}
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                statuses[row["id"]] = row.get("status")
    return {check["id"]: statuses.get(check["id"]) for check in plan["checks"]
            if isinstance(check, dict) and isinstance(check.get("id"), str)}


def verification_focus(ctx):
    focus = {key: ctx[key] for key in ("phase", "experiment_id", "implementation_requirements",
             "entrypoint_smoke", "goal_preflight", "open_blockers", "probe_actions", "paired_measurement", "max_probe_seconds",
             "probe_revision", "probe_repairs_remaining", "dynamic_workflow") if key in ctx}
    if ctx["phase"] == "inspect":
        focus.update({key: ctx[key] for key in ("source_delta", "workspace_paths", "argv",
            "implementation_description") if key in ctx})
        return focus
    evidence = ctx["probe_evidence"]
    observation = evidence["observation"]
    result = observation.get("check_results")
    result = result if isinstance(result, dict) else {}
    report_ref = ctx.get("probe_report_ref")
    bound = bool(report_ref and result.get("attempt_id") == evidence["attempt_id"] and result.get("report_ref") == report_ref)
    rows = result.get("checks") if bound else None
    observed = {r["id"]: r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)} if isinstance(rows, list) else {}
    focus.update(probe_attempt_id=evidence["attempt_id"], probe_report_ref=report_ref, result_matches_probe=bound,
                 usable=evidence["usable"], terminal_reason=evidence["terminal_reason"],
                 result_error=observation.get("check_results_error"), errors=result.get("errors") if bound else None,
                 checks=[{"id": check["id"], "basis": check["basis"], "required": check["required"],
                          "observed": observed.get(check["id"])} for check in (ctx.get("probe_plan") or {}).get("checks", [])])
    focus["failed_or_missing"] = [check["id"] for check in focus["checks"]
                                  if (check["observed"] or {}).get("status") not in ("PASS", "MEASURED")]
    focus["timeout_seconds"] = (ctx.get("probe_plan") or {}).get("timeout_seconds")
    return focus


def input_views(request):
    """Return flat safe filenames and input-index advertisements, without writes.

    Original EmbeddedInput bytes and references remain authoritative. Page names
    depend only on input ordinal and traversal order, never candidate filenames.
    """
    files, advertisements = {}, {}
    if request.schema_version < READABLE_ENGINEERING_INPUTS_ACI_SCHEMA_VERSION:
        return files, advertisements
    for index, item in enumerate(request.input_artifacts):
        if not item.ref.endswith(_SUFFIXES):
            continue
        try:
            value = json.loads(item.content_bytes())
        except (ValueError, UnicodeDecodeError):
            continue
        prefix, inventory = f"{index:04d}", []

        def text_pages(label, text):
            paths, line, continued = [], 1, False
            for part in _pages(text.encode("utf-8")):
                name = f"{prefix}.page-{len(inventory):04d}.txt"
                files[name] = part
                paths.append("/inputs/" + name)
                inventory.append({"field_or_source": label, "path": paths[-1],
                    "bytes": len(part), "first_line": line, "continues_line": continued})
                line += part.count(b"\n")
                continued = not part.endswith(b"\n")
            return {"reading_pages": paths, "bytes": len(text.encode("utf-8"))}

        def readable(obj, label):
            if isinstance(obj, str) and ("\n" in obj or len(obj.encode("utf-8")) > 1024):
                return text_pages(label, obj)
            if isinstance(obj, dict):
                return {k: readable(v, label + "/" + k.replace("~", "~0").replace("/", "~1"))
                        for k, v in obj.items()}
            if isinstance(obj, list):
                return [readable(v, label + "/" + str(i)) for i, v in enumerate(obj)]
            return obj

        def json_pages(label, obj):
            return text_pages(label, json.dumps(readable(obj, label), ensure_ascii=False,
                indent=0 if compact else 2) + "\n")

        compact = (request.schema_version >= EFFICIENT_AGENT_ACI_SCHEMA_VERSION
                   and item.ref.endswith("--verification-context") and isinstance(value, dict))
        focused = verification_focus(value) if compact else None
        focus = json_pages("current verification", focused) if compact else None
        overview = {}
        if isinstance(value, dict) and item.ref.endswith("--implementation-source"):
            for path, source in sorted(value.items()):
                overview[path] = text_pages(path, source) if isinstance(source, str) else json_pages(path, source)
        elif isinstance(value, dict):
            for key, child in value.items():
                if compact and key == "prior_reports":
                    overview[key] = json_pages("/prior_reports", child)
                elif key in {"prior_reports", "entries"} and isinstance(child, list):
                    overview[key] = [json_pages(f"/{key}/{n}", entry) for n, entry in enumerate(child)]
                elif key in {"probe_plan", "probe_evidence"} and child is not None:
                    overview[key] = json_pages("/" + key, child)
                    if (key == "probe_evidence" and isinstance(child, dict) and value.get("phase") == "review"
                            and request.schema_version >= VERIFIER_COMPLETION_ACI_SCHEMA_VERSION):
                        # The evidence pages retain the full observations, including
                        # errors. A missing result stays visible for every planned check.
                        overview[key]["usable"] = child.get("usable")
                        observation = child.get("observation") if not compact or focused["result_matches_probe"] else None
                        overview[key]["check_status"] = _review_check_status(value.get("probe_plan"), observation)
                else:
                    overview[key] = readable(child, "/" + key)
        else:
            overview = readable(value, "")
        overview_pages = text_pages("overview", json.dumps(overview, ensure_ascii=False, indent=2) + "\n")
        # The inventory is itself paged, so even a many-file submission has a
        # bounded first read. Its entries describe the pages preceding it only.
        inventory_pages = text_pages("page inventory", json.dumps(list(inventory), ensure_ascii=False, indent=2) + "\n")
        intro = {"original_input": f"/inputs/{prefix}.txt", "evidence_ref": item.ref,
            "instructions": "Display only. Start with overview, then named pages. Cite the original evidence ref or its alias. "
                "Pages for one field/source concatenate exactly; first_line is its original line offset. "
                "Full original JSON remains available for machine parsing.",
            "overview": overview_pages, "inventory": inventory_pages}
        name = f"{prefix}.view.txt"
        files[name] = (json.dumps(intro, ensure_ascii=False, indent=2) + "\n").encode()
        advertisements[index] = {"index_path": "/inputs/" + name, "page_bytes_limit": PAGE_BYTES,
            "instruction": "Read index_path first; use its overview and pages instead of searching escaped JSON."}
        if focus:
            advertisements[index].update(start_here=focus["reading_pages"],
                instruction="Read start_here for this phase and all open blockers. The index locates raw evidence and the report directory. Fetch historical report text with read_verification_report when needed.")
            if value.get("phase") == "review":
                # The raw check observations and the executable source stay available
                # without a detour through the full history or page inventory.
                for key in ("probe_plan", "probe_evidence"):
                    if isinstance(overview.get(key), dict) and overview[key].get("reading_pages"):
                        advertisements[index][key] = overview[key]["reading_pages"][0]
    return files, advertisements
