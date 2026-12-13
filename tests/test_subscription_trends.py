"""The observer separates process-bound subscription starts from API traffic."""
import csv
import io
import json
import sqlite3

import pytest

from hypoloom.domain import RunVersion
from hypoloom.observer_trends import TrendCaptureCache, build_run_trends, trends_csv
from hypoloom.state_store import HostWriterCapability, StateStore


def _seed(root, *, with_api=False):
    store = StateStore(root, HostWriterCapability.issue()).initialize()
    version = RunVersion(**{field: sqlite3.sqlite_version if field == "sqlite_runtime_version" else "fixture"
                            for field in RunVersion.__dataclass_fields__})
    try:
        store.create_run("trends", version)
        with store.transaction() as tx:
            def attempt(name, command, adapter, when, *, parent=None, bound=True, closed=True):
                tx.record_command(dict(command_id=name, run_id="trends", workflow_id="trends",
                    command_type="REQUEST_AUXILIARY",
                    request={"paper_reading": {"parent_attempt_id": parent}} if parent else {}))
                request = {"command": command, "role": "expert",
                           "required_adapter_version": f"{adapter}-subscription-bwrap/1" if adapter else "api"}
                tx.open_attempt(dict(attempt_id=name, run_id="trends", workflow_id="trends", command_id=name,
                    kind="AGENT", attempt_ordinal=1, host_generation="fixture", started_at=when,
                    observation={"request": request}))
                if bound:
                    tx.bind_attempt_process(name, process_group_id=12345)
                if closed:
                    tx.close_attempt(name, terminal_reason="FAILED", ended_at=when + 5,
                                     payload={"diagnostics": {"num_turns": 17}})
            attempt("a", "EXPERIMENT_EXECUTION", "antigravity", 1000)
            attempt("reader", "PAPER_READ", "codex", 1010, parent="a")
            attempt("not-launched", "GROUNDING", "claude", 1030, bound=False)
            attempt("review", "VERIFY_IMPLEMENTATION", "claude", 1060, closed=False)
            if with_api:
                attempt("api", "GROUNDING", None, 1010)
                attempt("missing", "GROUNDING", None, 1065)
    finally:
        store.close()


def _exchange(root, name, ordinal, when):
    directory = root / "diagnostics" / "agents" / "trends" / name / "provider" / f"{ordinal:06d}"
    directory.mkdir(parents=True)
    (directory / "exchange.json").write_text(json.dumps({"upstream_started_at": when, "ended_at": when + 1}))


def test_subscription_starts_use_existing_bindings_including_open_attempts_and_reader_owners(tmp_path):
    _seed(tmp_path)
    _exchange(tmp_path, "a", 1, 1001)  # Never combine sources for a native call.
    data = build_run_trends(tmp_path, "trends", now=1070, max_files=0, inspection_seconds=0)
    coverage = data["coverage"]
    assert coverage["subscription_starts"] == 3
    assert coverage["api_attempts"] == coverage["incomplete_attempts"] == coverage["request_count"] == 0
    assert not coverage["loading"] and not coverage["reasons"]
    assert [p["subscription_starts"] for p in data["points"]] == [2, 1]
    assert [p["subscription_starts_per_minute"] for p in data["points"]] == [2, 6]
    assert all(p["rpm"] is p["rpm_lower_bound"] is None for p in data["points"])
    assert data["experts"][0]["subscription_starts"] == [2, 0]
    assert data["verifier"]["subscription_starts_per_minute"] == [0, 6]
    assert data["grounding"]["subscription_starts"] == [0, 0]
    rows = list(csv.DictReader(io.StringIO(trends_csv(data).decode())))
    assert rows[0]["rpm"] == "" and rows[0]["subscription_starts"] == "2"
    assert float(next(r for r in rows if r["scope"] == "verifier" and float(r["at"]) == 1060)
                 ["subscription_starts_per_minute"]) == 6
    coarse = build_run_trends(tmp_path, "trends", now=1180, max_points=1)
    assert coarse["points"][0]["subscription_starts_per_minute"] == 1


@pytest.mark.parametrize("cached", [False, True])
def test_mixed_runs_keep_api_retries_and_unknown_windows_separate(tmp_path, cached):
    _seed(tmp_path, with_api=True)
    for i in range(3):
        _exchange(tmp_path, "api", i + 1, 1010 + i)
    cache = TrendCaptureCache() if cached else None
    for _ in range(2):
        data = build_run_trends(tmp_path, "trends", now=1120, capture_cache=cache)
        assert data["coverage"]["api_attempts"] == 2
        assert data["coverage"]["incomplete_attempts"] == 1
        assert data["coverage"]["request_count"] == data["coverage"]["subscription_starts"] == 3
        assert [p["rpm"] for p in data["points"]] == [3, None]
        assert [p["subscription_starts_per_minute"] for p in data["points"]] == [2, 1]
        assert data["grounding"]["rpm"] == [3, None]
        assert data["verifier"]["subscription_starts"] == [0, 1]
