"""Render only measurements bound to the accepted outcome's own publication."""
from __future__ import annotations

from decimal import Decimal
from html import escape
import json
import re

from .measurement_contract import ScientificMeasurement, measurement_answer
from .outcome_adapter import read_measurement_result


def _cell(value):
    if value is None:
        return "—"
    return escape(" ".join(str(value).split())).replace("|", "&#124;").replace("`", "&#96;")


def staged_readings(spec, outcome, root):
    """Review replicated readings without changing the preregistered decision."""
    if any(spec[key] != outcome[key] for key in (
            "run_id", "experiment_id", "execution_id", "component_id", "method_family_id")):
        raise ValueError("local report measurement belongs to another experiment")
    declaration = ScientificMeasurement.from_dict(spec["measurement"])
    plan = declaration.evidence
    rows, aggregate = measurement_answer(declaration, read_measurement_result(root))
    if aggregate != outcome["metric_value"]:
        raise ValueError("local report measurement differs from its accepted value")
    review = None
    if plan and len(plan.replicates) > 1:
        flat = []
        for unit in plan.units:
            values = [rows[unit][rep] for rep in plan.replicates]
            if len({Decimal(value) for value, _ in values}) == 1:
                flat.append({"unit": unit, "baseline_also_constant": (
                    all(b is not None for _, b in values) and len({Decimal(b) for _, b in values}) == 1)})
        if flat:
            review = {"outcome_id": outcome["outcome_id"], "replicates": len(plan.replicates),
                      "constant_candidate_units": flat[:8], "omitted_units": max(0, len(flat) - 8)}
    return declaration, rows, aggregate, review


def local_measurements(facts, publication, output_limit, *, reviews=None):
    """Use the preregistered units in order. Never infer a control from an adjacent raw file."""
    specs = {row["experiment_id"]: row for row in facts if row["fact_type"] == "ExperimentPreregistered"}
    outcomes = sorted((row for row in facts if row["fact_type"] == "CanonicalOutcomeAccepted"
                       and row["outcome"] in {"SUCCESS", "CLEAN_REFUTATION"}), key=lambda r: r["outcome_id"])
    header = "\n\n## LOCAL · Accepted measurements\n"
    omitted = "\nDetailed rows omitted to fit the report. See the corresponding published result.json.\n"
    remaining = min(64 * 1024, output_limit // 4) - len((header + omitted).encode())
    blocks = []
    truncated = False
    for outcome in outcomes:
        spec = specs.get(outcome["experiment_id"])
        if not spec or (spec.get("goal_evaluation") or {}).get("scope") != "LOCAL":
            continue
        if not (spec.get("measurement") or {}).get("evidence"):
            continue
        declaration, rows, aggregate, review = staged_readings(spec, outcome, publication(outcome))
        if review and reviews is not None and len(reviews) < 8:
            reviews.append(review)
        plan = declaration.evidence
        title = (f"\n### {plan.stage} · {_cell(spec['method_family_id'])} · {outcome['outcome']}\n\n"
                 f"`{_cell(spec['component_id'])}` · `{_cell(spec['experiment_id'])}` · `{_cell(outcome['outcome_id'])}`\n\n"
                 f"`{_cell(declaration.metric.name)}` · {declaration.comparison.value} · {plan.reduction} = {aggregate}\n")
        if len(title.encode()) > remaining:
            truncated = True
            continue
        remaining -= len(title.encode())
        blocks.append(title)
        table = ["\n| Unit | Replicate | Value | Baseline |\n| --- | --- | ---: | ---: |\n"]
        size = len(table[0].encode())
        for unit in plan.units:
            for rep in plan.replicates or (None,):
                pair = rows[unit] if rep is None else rows[unit][rep]
                line = "| " + " | ".join(map(_cell, (unit, rep, *pair))) + " |\n"
                size += len(line.encode())
                if size > remaining:
                    break
                table.append(line)
            if size > remaining:
                break
        if size <= remaining:
            remaining -= size
            blocks.extend(table)
        else:
            truncated = True
    if not blocks and not truncated:
        return ""
    return header + "".join(blocks) + (omitted if truncated else "")


def assemble_report(request, narrative):
    for item in request.input_artifacts:
        if item.ref.endswith("--final-report-context"):
            return narrative + json.loads(item.content_bytes()).get("local_measurements", "").encode()
    return narrative


def check_narrative(report, appendix, summary=None):
    """Validate the author's citations separately from the Host-supplied rows."""
    if not appendix:
        return report
    if not report.endswith(appendix):
        raise ValueError("final report lacks the exact Host measurement appendix")
    narrative = report[:-len(appendix)]
    for line in (narrative + "\n" + (summary or "")).splitlines():
        if not re.search(r"(?<![a-zA-Z0-9_.])(?:\d*\.\d{3,}|\d+(?:\.\d+)?\s*[%％])(?!\d|\.\d)", line):
            continue
        local = re.search(r"SCREENING|CONFIRMATION|\bLOCAL\b|初筛|验证集|局部测量", line, re.I)
        if not local and re.search(r"\bGOAL\b|共享验收|共享评估", line, re.I):
            continue
        if local or re.search(r"baseline|score|metric|F[-_ ]?1\b|对照|基线|得分|评分|配对|指标", line, re.I):
            raise ValueError("leave measured scores to the Host appendix and cite the outcome qualitatively")
    return narrative
