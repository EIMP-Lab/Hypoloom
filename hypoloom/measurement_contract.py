"""Typed C5 declarations; authority remains the existing preregistration/source.

This module has no persistence or eligibility decisions. Callers supply the
original hypothesis preregistration and its admitted source for comparisons.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Context, Decimal, DecimalException, Inexact, localcontext
from enum import Enum
import json
from pathlib import PurePosixPath
import re
from typing import Any, Mapping, Sequence

from .domain import MetricDirection, MetricSpec, normalize_metric_value


class MeasurementContractError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(f"{code}: {message}")


class MeasurementComparison(str, Enum):
    VALUE = "VALUE"
    DELTA_FROM_BASELINE = "DELTA_FROM_BASELINE"
    RELATIVE_DELTA_FROM_BASELINE = "RELATIVE_DELTA_FROM_BASELINE"


@dataclass(frozen=True, slots=True)
class StageEvidence:
    stage: str
    units: tuple[str, ...]
    reduction: str
    replicates: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.stage not in ("SCREENING", "CONFIRMATION") or self.reduction not in ("MEAN", "WORST"):
            raise MeasurementContractError("invalid_measurement", "unknown evidence stage or reduction")
        for name, labels in (("units", self.units), ("replicates", self.replicates)):
            if (not isinstance(labels, tuple) or (name == "units" and not labels)
                    or any(not isinstance(label, str) or not label or label != label.strip() for label in labels)
                    or len(set(labels)) != len(labels)):
                raise MeasurementContractError("invalid_measurement", f"evidence.{name} must contain distinct nonempty names")

    def to_dict(self) -> dict[str, Any]:
        return {"stage": self.stage, "units": list(self.units), "reduction": self.reduction,
                **({"replicates": list(self.replicates)} if self.replicates else {})}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> StageEvidence:
        if (not isinstance(raw, Mapping) or set(raw) - {"stage", "units", "reduction", "replicates"}
                or not {"stage", "units", "reduction"} <= set(raw)
                or not isinstance(raw["units"], (list, tuple))):
            raise MeasurementContractError("invalid_measurement", "evidence requires stage, units array and reduction")
        replicates = raw.get("replicates", ())
        if "replicates" in raw and (not isinstance(replicates, (list, tuple)) or not replicates):
            raise MeasurementContractError("invalid_measurement", "evidence.replicates must be a nonempty array")
        return cls(raw["stage"], tuple(raw["units"]), raw["reduction"], tuple(replicates))


def validate_parser_entrypoint(argv: Sequence[str], files: Sequence[str]) -> None:
    """Check a statically identified project entrypoint before freezing the declaration."""
    entry = argv[0]
    interpreter = PurePosixPath(entry).name
    if re.fullmatch(r"python(?:[23](?:\.[0-9]+)?)?", interpreter):
        args = iter(argv[1:])
        for arg in args:
            if arg == "-" or arg.startswith(("-c", "-m")):
                return  # stdin, inline code or an installed module
            if arg == "--":
                entry = next(args, "")
                break
            if arg in {"-X", "-W", "--check-hash-based-pycs"}:
                next(args, None)
            elif not arg.startswith("-"):
                entry = arg
                break
        else:
            return
    elif interpreter in {"sh", "bash", "Rscript", "node", "ruby", "perl"}:
        # A positional script is unambiguous. Options may select inline or module mode.
        if len(argv) < 2 or argv[1].startswith("-"):
            return
        entry = argv[1]
    elif "/" not in entry:
        return  # a command resolved through the sandbox PATH
    if entry.startswith("/") and not entry.startswith("/input/"):
        return
    path = entry.removeprefix("/input/").removeprefix("./")
    if path and path not in files:
        raise MeasurementContractError("parser_entrypoint_missing",
            f"parser_argv entry {path!r} must be listed in parser_files to mount it under /input. "
            "Correct the hypothesis measurement declaration before designing the experiment.")


def _paths(values: tuple[str, ...], label: str) -> None:
    if (not isinstance(values, tuple) or not values or any(not isinstance(value, str) for value in values)
            or len(set(values)) != len(values)):
        raise MeasurementContractError("invalid_measurement", f"{label} must contain unique paths")
    for value in values:
        if (not isinstance(value, str) or not value or "\\" in value or "\x00" in value
                or PurePosixPath(value).is_absolute() or PurePosixPath(value).as_posix() != value
                or any(part in {".", ".."} for part in value.split("/"))):
            raise MeasurementContractError("invalid_measurement", f"{label} contains an unsafe path")
    if any(PurePosixPath(left) in PurePosixPath(right).parents for left in values for right in values if left != right):
        raise MeasurementContractError("invalid_measurement", f"{label} contains a file/directory collision")


@dataclass(frozen=True, slots=True, kw_only=True)
class ScientificMeasurement:
    metric: MetricSpec
    comparison: MeasurementComparison
    parse_rule: str
    parser_argv: tuple[str, ...]
    parser_files: tuple[str, ...]
    raw_artifacts: tuple[str, ...]
    success_operator: str | None = None
    evidence: StageEvidence | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.metric, MetricSpec) or not isinstance(self.comparison, MeasurementComparison):
            raise MeasurementContractError("invalid_measurement", "typed metric and comparison are required")
        if self.evidence is not None and not isinstance(self.evidence, StageEvidence):
            raise MeasurementContractError("invalid_measurement", "evidence must be a typed stage declaration")
        operators = ("GT", "GE") if self.metric.direction is MetricDirection.MAXIMIZE else ("LT", "LE")
        if self.success_operator is not None and self.success_operator not in operators:
            raise MeasurementContractError("invalid_measurement", f"success_operator must be one of {operators} for {self.metric.direction.value}")
        if not isinstance(self.parse_rule, str) or not self.parse_rule.strip():
            raise MeasurementContractError("invalid_measurement", "parse_rule must explain scientific interpretation")
        if (not isinstance(self.parser_argv, tuple) or not self.parser_argv
                or any(not isinstance(arg, str) or not arg or "\x00" in arg for arg in self.parser_argv)):
            raise MeasurementContractError("invalid_measurement", "parser_argv must be an explicit argv")
        _paths(self.parser_files, "parser_files")
        _paths(self.raw_artifacts, "raw_artifacts")

    def to_dict(self) -> dict[str, Any]:
        return {"metric": {"name": self.metric.name, "direction": self.metric.direction.value,
                           "target": self.metric.target}, "comparison": self.comparison.value,
                "parse_rule": self.parse_rule, "parser_argv": list(self.parser_argv),
                "parser_files": list(self.parser_files), "raw_artifacts": list(self.raw_artifacts),
                **({"evidence": self.evidence.to_dict()} if self.evidence is not None else {}),
                **({"success_operator": self.success_operator} if self.success_operator is not None else {})}

    def accepts(self, value: Decimal | int | float | str) -> bool:
        """Compare the transformed measurement; omitted operators retain legacy equality."""
        actual, target = Decimal(normalize_metric_value(value)), Decimal(self.metric.target)
        if self.success_operator == "GT": return actual > target
        if self.success_operator == "LT": return actual < target
        return self.metric.accepts(actual)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> ScientificMeasurement:
        fields = {"metric", "comparison", "parse_rule", "parser_argv", "parser_files", "raw_artifacts"}
        try:
            if not isinstance(raw, Mapping) or not fields <= set(raw) or set(raw) - fields - {"success_operator", "evidence"}:
                raise ValueError("declaration must have exact measurement fields")
            if "success_operator" in raw and raw["success_operator"] is None:
                raise ValueError("success_operator cannot be null; omit only for legacy declarations")
            metric = raw["metric"]
            if not isinstance(metric, Mapping) or set(metric) != {"name", "direction", "target"}:
                raise ValueError("metric must have exact name/direction/target fields")
            for name in ("parser_argv", "parser_files", "raw_artifacts"):
                if not isinstance(raw[name], (list, tuple)):
                    raise ValueError(f"{name} must be an array")
            return cls(metric=MetricSpec(name=metric["name"], direction=MetricDirection(metric["direction"]),
                                        target=metric["target"]), comparison=MeasurementComparison(raw["comparison"]),
                       parse_rule=raw["parse_rule"], parser_argv=tuple(raw["parser_argv"]),
                       parser_files=tuple(raw["parser_files"]), raw_artifacts=tuple(raw["raw_artifacts"]),
                       success_operator=raw.get("success_operator"),
                       evidence=StageEvidence.from_dict(raw["evidence"]) if "evidence" in raw else None)
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, MeasurementContractError):
                raise
            raise MeasurementContractError("invalid_measurement", str(exc)) from exc


def measurement_parser_files(declaration: ScientificMeasurement, files: Mapping[str, bytes]) -> dict[str, bytes]:
    selected = {}
    for path in declaration.parser_files:
        value = files.get(path)
        if not isinstance(value, bytes) or not value:
            raise MeasurementContractError("invalid_measurement_source", f"parser source {path!r} is absent or empty")
        selected[path] = value
    return selected


def assert_measurement_constraints(declaration: ScientificMeasurement, result: Mapping[str, Any]) -> None:
    """Preserve operator name/direction constraints even when no target was given."""
    if (result.get("metric", declaration.metric.name) != declaration.metric.name
            or str(result.get("direction", declaration.metric.direction.value)).upper() != declaration.metric.direction.value
            or ("target" in result and normalize_metric_value(result["target"]) != declaration.metric.target)):
        raise MeasurementContractError("measurement_constraint", "expert declaration differs from the operator's metric constraints")


def assert_frozen_measurement(original: ScientificMeasurement, candidate: ScientificMeasurement,
                              original_files: Mapping[str, bytes], candidate_files: Mapping[str, bytes]) -> None:
    if original != candidate or measurement_parser_files(original, original_files) != measurement_parser_files(candidate, candidate_files):
        raise MeasurementContractError("measurement_frozen", "same-hypothesis repair must preserve declaration and parser bytes; propose a revised hypothesis/new cycle")


@dataclass(frozen=True, slots=True, kw_only=True)
class MeasurementEvaluation:
    value: str | None
    baseline: str | None
    metric_value: str
    criterion_met: bool


def _value_pair(raw: Mapping[str, Any]) -> tuple[str, str | None]:
    def numeric_field(name: str) -> str:
        try:
            return normalize_metric_value(raw[name])
        except (ValueError, TypeError, DecimalException) as exc:
            raise ValueError(f"parsed result.{name}: {exc}; expected a finite scalar number, not an object or array") from exc
    return numeric_field("value"), None if raw.get("baseline") is None else numeric_field("baseline")


def measurement_answer(declaration: ScientificMeasurement, raw: Mapping[str, Any]):
    """Return the validated absolute readings and canonical score of a local known-answer case."""
    result = evaluate_parsed_measurement(declaration, raw)
    rows = raw["observations"] if declaration.evidence is not None else {declaration.metric.name: raw}
    if declaration.evidence is not None and declaration.evidence.replicates:
        return {unit: {rep: _value_pair(row[rep]) for rep in declaration.evidence.replicates}
                for unit, row in rows.items()}, result.metric_value
    return {unit: _value_pair(row) for unit, row in rows.items()}, result.metric_value


def check_negative_unit(declaration, cases, name, unit):
    """Compare normalized case readings. Raw input identity remains a verifier check."""
    positive, score = cases["baseline"]
    if name not in cases or unit not in positive or not declaration.evidence or not declaration.accepts(score):
        raise ValueError(f"The baseline must pass and {name} must fail for the declared unit {unit!r}")
    negative, _ = cases[name]
    if any(negative[key] != row for key, row in positive.items() if key != unit):
        raise ValueError(f"In {name} change only {unit!r}. Keep every other unit identical to baseline.")
    def controls(row):
        return {k: pair[1] for k, pair in row.items()} if isinstance(row, dict) else row[1]
    if controls(positive[unit]) != controls(negative[unit]):
        raise ValueError(f"In {name} change {unit!r} candidate readings only. Keep every control fixed to baseline.")


def _compare(value: str, baseline: str | None, comparison: MeasurementComparison) -> Decimal:
    measured = Decimal(value)
    if comparison is not MeasurementComparison.VALUE:
        if baseline is None:
            raise ValueError("baseline comparison requires a finite baseline")
        measured -= Decimal(baseline)
        if comparison is MeasurementComparison.RELATIVE_DELTA_FROM_BASELINE:
            if Decimal(baseline) == 0:
                raise ValueError("relative comparison cannot divide by zero baseline")
            measured /= abs(Decimal(baseline))
    return measured


def _evaluate_evidence(declaration: ScientificMeasurement, evidence: StageEvidence,
                       raw: Mapping[str, Any]) -> MeasurementEvaluation:
    if (not isinstance(raw, Mapping) or set(raw) != {"metric", "observations"}
            or raw["metric"] != declaration.metric.name or not isinstance(raw["observations"], Mapping)):
        cell = {"value": "<finite number>"}
        if declaration.comparison is not MeasurementComparison.VALUE:
            cell["baseline"] = "<finite number>"
        row = {evidence.replicates[0]: cell} if evidence.replicates else cell
        shape = {"metric": declaration.metric.name, "observations": {evidence.units[0]: row}}
        raise ValueError("stage result requires the frozen metric and an observations object. "
            "Use this shape for the entire parser output and for each case's observation, "
            "expanding all declared units and replicates with real numbers. "
            f"First cell {json.dumps(shape, ensure_ascii=False)[:768]}")
    observations = raw["observations"]
    if set(observations) != set(evidence.units):
        raise ValueError("observations must cover exactly the declared evidence.units")
    with localcontext(Context(prec=50)) as context:
        values = []
        for unit in evidence.units:
            row = observations[unit]
            if evidence.replicates and (not isinstance(row, Mapping) or set(row) != set(evidence.replicates)):
                raise ValueError(f"observation {unit!r} must cover exactly the declared replicates")
            cells = [row[rep] for rep in evidence.replicates] if evidence.replicates else [row]
            scores = []
            for cell in cells:
                if not isinstance(cell, Mapping) or "value" not in cell or set(cell) - {"value", "baseline"}:
                    raise ValueError(f"observation {unit!r} requires value and optional baseline")
                scores.append(_compare(*_value_pair(cell), declaration.comparison))
            values.append(sum(scores) / len(scores) if evidence.replicates else scores[0])
        if evidence.reduction == "MEAN":
            aggregate = sum(values, Decimal(0)) / len(values)
        else:
            aggregate = min(values) if declaration.metric.direction is MetricDirection.MAXIMIZE else max(values)
        if context.flags[Inexact]:
            # Staged reductions publish inexact arithmetic at 28 significant digits.
            aggregate = Context(prec=28).plus(aggregate)
    # Compare the same decimal representation that CanonicalOutcomeAccepted records.
    metric_value = normalize_metric_value(aggregate)
    return MeasurementEvaluation(value=None, baseline=None, metric_value=metric_value,
                                 criterion_met=declaration.accepts(metric_value))


def evaluate_parsed_measurement(declaration: ScientificMeasurement, raw: Mapping[str, Any]) -> MeasurementEvaluation:
    """VALUE uses value directly; delta modes subtract baseline exactly once.

    Example: value=.72, baseline=.68 yields .04 in DELTA_FROM_BASELINE.
    A parser that already returns .04 must declare VALUE to avoid subtraction
    a second time. Scientific intent cannot be inferred from the sign/name.
    """
    try:
        if declaration.evidence is not None:
            return _evaluate_evidence(declaration, declaration.evidence, raw)
        if (not isinstance(raw, Mapping) or not {"metric", "value"} <= set(raw)
                or set(raw) - {"metric", "value", "baseline"} or raw["metric"] != declaration.metric.name):
            raise ValueError("parsed result must identify the frozen metric and only value/optional baseline")
        value, baseline = _value_pair(raw)
        with localcontext(Context(prec=50)) as context:
            metric_value = normalize_metric_value(_compare(value, baseline, declaration.comparison))
        return MeasurementEvaluation(value=value, baseline=baseline, metric_value=metric_value,
                                     criterion_met=declaration.accepts(metric_value))
    except (ValueError, TypeError, DecimalException) as exc:
        raise MeasurementContractError("invalid_parsed_measurement", str(exc)) from exc


__all__ = ["MeasurementComparison", "MeasurementContractError", "ScientificMeasurement", "StageEvidence",
           "MeasurementEvaluation", "measurement_parser_files", "assert_frozen_measurement", "assert_measurement_constraints",
           "evaluate_parsed_measurement"]
