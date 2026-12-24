import json
from types import SimpleNamespace

import pytest
import yaml

from hypoloom import bootstrap
from test_bootstrap_gpu_defaults import codex_topic, devices, prepared  # noqa: F401

from scripts import dev_trial as trial


def week(**values):
    return {"group": "Codex", "minutes": 10080, "remaining": 30, "reset_at": 2000, **values}


def test_current_week_at_floor_does_not_require_a_five_hour_window():
    trial.check_quota([week(), week(group="Spark", remaining=0)], 1000)


def test_explicit_weekly_floor_is_scoped_to_this_trial():
    trial.check_quota([week(remaining=15)], 1000, minimum=15)
    with pytest.raises(ValueError, match="below the trial minimum"):
        trial.check_quota([week(remaining=14.99)], 1000, minimum=15)
    with pytest.raises(ValueError, match="below the trial minimum"):
        trial.check_quota([week(remaining=27)], 1000)
    with pytest.raises(ValueError, match="below the trial minimum"):
        trial.check_quota([week(remaining=39)], 1000, minimum=40)


@pytest.mark.parametrize("minimum", [-1, 101, 0.5, True, None, "15"])
def test_invalid_trial_floor_never_admits(minimum):
    with pytest.raises(ValueError, match="weekly minimum"):
        trial.check_quota([week(remaining=100)], 1000, minimum=minimum)


@pytest.mark.parametrize("rows", [
    [], [week(remaining=0)], [week(reset_at=999)], [week(reset_at=None)],
    [week(), week(minutes=300, remaining=0)], [week(), week(minutes=300, reset_at=999)],
    [week(), week()], [week(remaining=None)], [week(group="Spark")],
])
def test_trial_floor_does_not_override_empty_unknown_or_expired_windows(rows):
    with pytest.raises(ValueError):
        trial.check_quota(rows, 1000, minimum=0)


@pytest.mark.parametrize("rows", [
    [], [week(remaining=29.99)], [week(group="Spark")], [week(reset_at=None)],
    [week(reset_at=999)], [week(minutes=300)], [week(), week()],
    [week(), week(minutes=300, remaining=0)],
])
def test_no_assumed_or_stale_quota(rows):
    with pytest.raises(ValueError):
        trial.check_quota(rows, 1000)


@pytest.mark.parametrize("field,value", [
    ("wallclock_hours", None), ("wallclock_hours", 3), ("max_experiments", 4),
])
def test_budget_cannot_expand(field, value):
    with pytest.raises(ValueError, match="Trial limited"):
        trial.check_review({"budget": {"wallclock_hours": 2, "max_experiments": 3, field: value}}, "gpt")


def test_rounds_use_existing_records_and_host_ownership(tmp_path, monkeypatch):
    batch = "202612200101"
    def identity(n):
        return trial.next_run(tmp_path, "topic", batch, n)
    root = tmp_path / "state" / identity(1)
    with pytest.raises(ValueError, match="Prior round"):
        identity(2)
    with pytest.raises(ValueError, match="round"):
        identity(4)
    root.mkdir(parents=True)
    with pytest.raises(ValueError, match="already used"):
        identity(1)
    row = {"run_id": root.name, "state_root": str(root), "durable_state": "ACTIVE"}
    inventory = {"runs": [row], "warnings": [], "next_offset": None}
    monkeypatch.setattr(trial, "inspect_runs", lambda **kw: inventory)
    with pytest.raises(ValueError, match="Unsettled"):
        identity(2)
    row["durable_state"] = "CANCELLED"
    with pytest.raises(ValueError, match="Prior round"):
        identity(2)
    row["durable_state"] = "COMPLETED"
    report = SimpleNamespace(ok=True, open_attempt_count=0, pending_effect_count=0,
                             owned_process_residue=(), nonterminal_experiment_count=0)
    monkeypatch.setattr(trial.Oracle, "audit", lambda *_: report)
    assert identity(2) == "topic-202612200101-02"
    report.owned_process_residue = (42,)
    with pytest.raises(ValueError, match="Oracle"):
        identity(2)
    monkeypatch.setattr(trial, "_host_observation", lambda *_: {"availability": "unconfirmed"})
    with pytest.raises(ValueError, match="Unsettled"):
        identity(2)
    inventory["warnings"].append({"reason": "scan_incomplete"})
    with pytest.raises(ValueError, match="Incomplete"):
        identity(2)


def test_continuation_requires_exact_reviewed_retirement_and_clean_audit(tmp_path, monkeypatch):
    batch = "202612200101"
    name = f"topic-{batch}-01"
    root = tmp_path / "state" / name
    row = {"run_id": name, "state_root": str(root), "durable_state": "CANCELLED"}
    monkeypatch.setattr(trial, "inspect_runs", lambda **kw: {"runs": [row], "warnings": [], "next_offset": None})
    monkeypatch.setattr(trial, "_host_observation", lambda *_: {"availability": "absent"})
    report = SimpleNamespace(ok=True, open_attempt_count=0, pending_effect_count=0,
                             owned_process_residue=(), nonterminal_experiment_count=0)
    monkeypatch.setattr(trial.Oracle, "audit", lambda *_: report)
    def read(path, run, revision, *, retire):
        assert (path, run, retire) == (root, name, True)
        return {"cancel_accepted": revision == 20, "state": row["durable_state"]}
    monkeypatch.setattr(trial, "read_target", read)
    def next_round(selection):
        return trial.next_run(tmp_path, "topic", batch, 2, after_retirement=selection)
    for invalid in (None, "none", "other:20", f"topic-{batch}-02:20", name + ":21"):
        with pytest.raises(ValueError):
            next_round(invalid)
    assert next_round(name + ":20") == f"topic-{batch}-02"
    report.open_attempt_count = 1
    with pytest.raises(ValueError, match="Oracle"):
        next_round(name + ":20")
    row["durable_state"] = "FAILED"
    with pytest.raises(ValueError, match="offline cancellation"):
        next_round(name + ":20")


@pytest.mark.parametrize("explicit_floor", [False, True])
@pytest.mark.parametrize("separate_verifier", [False, True])
def test_dev_trial_rechecks_the_last_launch_before_any_effect(
        codex_topic, monkeypatch, capsys, explicit_floor, separate_verifier):
    from hypoloom import managed_gpu_pool

    repo, profile, _, registry, _ = codex_topic
    method = profile / "methodology.yaml"
    doc = yaml.safe_load(method.read_text())
    doc["budget"].update(wallclock_hours=2, max_experiments=3)
    if separate_verifier:
        doc["agent_runtime"].update(provider="mixed", stage_providers={
            "verifier": {"provider": "codex", "subscription_model": "gpt-check"}})
        config = json.loads(registry.read_text())
        config.update(default_model="gpt-topic", default_provider="codex")
        config["models"] = {n: config["models"]["gpt-topic"] for n in ("gpt-topic", "gpt-check")}
        config["providers"]["codex"].pop("api_model")
        registry.write_text(json.dumps(config))
    method.write_text(yaml.safe_dump(doc))
    base_review = managed_gpu_pool.review
    monkeypatch.setattr(managed_gpu_pool, "review", lambda plan: {
        **base_review(plan), "action": "reuse", "start_ready": True})
    opts = SimpleNamespace(profile="topic", batch="202612200101", round=1,
                           model="gpt-topic", start=False, max_submissions=9)
    if separate_verifier:
        opts.verifier_model = "gpt-check"
    samples, creations = [], []
    def quota(args, model):
        samples.append((args.start, model))
        return [{"group": "Codex", "minutes": 10080, "remaining": 45, "reset_at": 3100000000}]
    monkeypatch.setattr(trial, "read_quota", quota)
    for config in (None, {"max_submissions": 10}):
        if config is None:
            doc.pop("dynamic_workflow", None)
        else:
            doc["dynamic_workflow"] = config
        method.write_text(yaml.safe_dump(doc))
        assert trial.run(repo, opts) == 2
        assert "submission limit" in capsys.readouterr().err
        assert not samples and not creations
    doc["dynamic_workflow"] = {"max_submissions": 9}
    method.write_text(yaml.safe_dump(doc))
    assert trial.run(repo, opts) == 0
    effective = json.loads(capsys.readouterr().out)["effective_configuration"]
    assert effective["max_submissions"] == 9
    routes = effective["models"]["overrides"]
    assert [r["model"] for r in routes if r["route"] == "verifier"] == [
        "gpt-check" if separate_verifier else "gpt-topic"]
    assert {r["model"] for r in routes if r["route"] != "verifier"} == {"gpt-topic"}
    assert samples == [(False, "gpt-topic")]
    opts.start = True
    original = bootstrap.launch_arguments
    def expand_submissions(args, *rest, **kw):
        commands = original(args, *rest, **kw)
        if args.start:
            kw["review"]["max_submissions"] += 1
        return commands
    monkeypatch.setattr(bootstrap, "launch_arguments", expand_submissions)
    assert trial.run(repo, opts) == 2
    assert "submission limit" in capsys.readouterr().err
    assert len(samples) == 1 and not creations
    def drift(args, *rest, **kw):
        commands = original(args, *rest, **kw)
        if args.start:
            kw["review"]["models"]["routes"][-1]["auth"] = "api"
        return commands
    monkeypatch.setattr(bootstrap, "launch_arguments", drift)
    assert trial.run(repo, opts) == 2
    assert "Every route" in capsys.readouterr().err
    assert len(samples) == 1
    monkeypatch.setattr(bootstrap, "launch_arguments", original)
    monkeypatch.setattr(trial, "read_quota", lambda *a: [])
    assert trial.run(repo, opts) == 2
    assert "No current weekly" in capsys.readouterr().err
    monkeypatch.setattr(trial, "read_quota", quota)
    def start(commands, payload):
        creations.append(payload["run_id"])
        return {"status": "started"}
    monkeypatch.setattr(bootstrap, "start_fresh", start)
    if explicit_floor:
        opts.min_weekly_remaining = 15
        opts.start = False
        remaining = iter((27, 14, 15))

        def current_quota(args, model):
            samples.append((args.start, model))
            return [week(remaining=next(remaining), reset_at=3100000000)]

        monkeypatch.setattr(trial, "read_quota", current_quota)
        assert trial.run(repo, opts) == 0
        assert json.loads(capsys.readouterr().err)["min_weekly_remaining"] == 15
        opts.start = True
        assert trial.run(repo, opts) == 2
        assert "below the trial minimum" in capsys.readouterr().err
        assert not creations
    assert trial.run(repo, opts) == 0
    if explicit_floor:
        assert samples[-3:] == [(False, "gpt-topic"), (True, "gpt-topic"), (True, "gpt-topic")]
    assert samples[-1] == (True, "gpt-topic")
    assert creations == ["topic-202612200101-01"]
    assert not (repo / "state").exists()


@pytest.mark.parametrize("change", ["omit", "duplicate", "fallback", "swapped", "selector", "extra", "api"])
def test_trial_rejects_unreviewed_model_changes(change):
    def row(route, model):
        return dict(route=route, model=model, adapter="codex", auth="subscription", selector=model)
    routes = [row("inner_loop.code", "main"), row("verifier", "check")]
    review = dict(budget=dict(wallclock_hours=2, max_experiments=3),
                  gpu=dict(pooled=True, pool=dict(action="reuse", start_ready=True)),
                  institutional_connection=dict(enabled=False),
                  models=dict(host_default_model="main", routes=routes))
    trial.check_review(review, "main", verifier_model="check")
    with pytest.raises(ValueError):
        trial.check_review(review, "main")
    if change == "omit":
        routes.pop()
    elif change == "duplicate":
        routes.append(routes[-1])
    elif change == "fallback":
        routes[-1] = row("verifier", "main")
    elif change == "swapped":
        routes[0] = row("inner_loop.code", "check")
    elif change == "selector":
        routes[-1]["selector"] = "main"
    elif change == "extra":
        routes.append(row("leader", "third"))
    elif change == "api":
        routes[-1]["auth"] = "api"
    with pytest.raises(ValueError):
        trial.check_review(review, "main", verifier_model="check")
