"""Contention at the boundary between accepted work and optional new cycles."""
from types import SimpleNamespace as NS

import pytest

from hypoloom.stage_progress import prioritize_followups, schedule_new_cycles


def task(role, kind="HYPOTHESIS_PROPOSAL", cycle=2):
    key = NS(node_kind=NS(value=kind), cycle=cycle, expert_slot=role, component_id=role)
    return ("run", "run", NS(key=key, command_id=role + "-" + kind), role, role)


@pytest.fixture
def plan(monkeypatch):
    view = dict(max_experiments=6, max_submissions=15, submissions=7, formal=4, reserved=0, roles={})
    state = NS(stage="SCREENING", status="SUCCESS", charged="formal", selected={}, closed=False,
               paused=False, directed=set(), opened=[], terminal=True, view=view, reads={})

    def inspect(query, params):
        if "execution_attempts WHERE" in query:
            return [{"component": role, "role": role} for role in state.opened]
        return [{"hypothesis_id": "h", "stage": state.charged}]

    def history(*_):
        item = {"payload": {"measurement": {"evidence": {"stage": state.stage}}}}
        return NS(latest=NS(cycle=1, selection=None, members={"chain": "h"}), hypotheses={"h": item})

    def current(*_):
        tip = {"outcome": state.status} if state.status else None
        return {"terminal_tips": {"chain": tip}}, {}, ("chain",) if state.terminal else ()

    def progress(host, node):
        if stage := state.selected.get(node.key.expert_slot):
            return {"next_stage": stage}

    monkeypatch.setattr("hypoloom.stage_progress.stage_progress", progress)
    source = NS(owner_role="first", component_id="first", tier=NS(value="primary"))
    host = NS(store=NS(inspect=inspect, list_facts=lambda *_: list(history().hypotheses.values())),
        _research_contract=lambda _: NS(components=[source]), _workflow_budget=lambda _: view,
        _batch_history=history, _batch_context=current, _batch_control_closed=lambda *_: state.closed,
        _participant_paused=lambda run, role, *_: state.paused and role == "first", _effective_batch_forks=lambda *_: 1,
        interaction=NS(directed_round=lambda run, role, *args: role in state.directed),
        _literature_jobs=state.reads)

    def choose(*items, priority=()):
        queue = [task(item) if isinstance(item, str) else item for item in items]
        prioritize_followups(host, queue, priority)
        schedule_new_cycles(host, "run", queue, priority)
        return [item[3] for item in queue]
    return state, choose


def test_last_two_places_protect_one_continuation_and_release_otherwise(plan):
    state, choose = plan
    assert not choose("unrelated")
    state.selected.update(a="CONFIRMATION", b="CONFIRMATION")
    assert choose("unrelated", "a", "b") == ["a"]
    state.stage = "CONFIRMATION"
    state.view.update(formal=5)
    state.selected.update(goal="GOAL")
    assert choose("a", "unrelated", "goal") == ["goal"]
    state.status = "CLEAN_REFUTATION"
    assert choose("unrelated") == ["unrelated"]
    # A single remaining place is useful if no further GOAL is pending.
    state.stage, state.status = "SCREENING", "SUCCESS"
    assert choose("a", "b") == ["a"]


def test_no_double_count_of_active_reservations_and_no_early_release_on_restart(plan):
    state, choose = plan
    state.view.update(formal=2, reserved=1)
    state.terminal, state.status, state.charged = False, None, "reserved"
    assert choose("a", "b") == ["a"]
    state.opened = ["a"]
    assert not choose("b")
    state.opened.clear()
    state.charged = "unverified"
    state.view.update(reserved=0)
    assert choose("a", "b") == ["a"]
    state.view.update(submissions=12)
    assert not choose("a")


def test_priority_directed_and_admitted_work_can_still_progress(plan):
    state, choose = plan
    state.directed.add("directed")
    ready = choose("unrelated", task("analysis", "RESULT_ANALYSIS"), task("author", "EXPERIMENT_EXECUTION"),
                   task("first", cycle=1), "directed", "leader", priority=("leader",))
    assert ready == ["leader", "analysis", "author", "first", "directed"]
    state.paused = True
    assert choose("a") == ["a"]
    state.paused, state.closed = False, True
    assert choose("b") == ["b"]


def test_last_submission_prefers_ready_proposals_at_equal_evidence_stage(plan):
    state, choose = plan
    state.status = "CLEAN_REFUTATION"
    state.view.update(submissions=14)
    reading = task("a", "LITERATURE_REVIEW")
    synthesis = task("c")
    synthesis[2].key.subkind = NS(value="SYNTHESIS")
    assert choose(reading, "b") == ["b"]
    assert choose("b", reading, synthesis) == ["c"]
    state.selected["a"] = "CONFIRMATION"
    assert choose(synthesis, reading) == ["a"]
    state.paused = True
    assert choose("first", "b") == ["b"]


def test_retrieval_keeps_its_turn_when_another_plan_is_waiting_for_coverage(plan):
    state, choose = plan
    state.status = "EXECUTION_FAILURE"
    state.view.update(max_experiments=3, formal=0, max_submissions=9, submissions=7)
    main = task("first", "LITERATURE_REVIEW")
    assert choose(main) == ["first"]
    # MAIN already owns the run's single reader, but its Agent attempt is
    # only created on the dispatch that collects the read. Another expert's
    # open QUERY_PLAN cannot close until MAIN releases that reader.
    state.reads["retrieve", main[2].command_id] = NS(run_id="run")
    state.opened = ["second"]
    assert choose("third", main) == ["first"]
    assert not choose("third", task("another", "LITERATURE_REVIEW"))
    state.paused = True
    assert not choose(main)
    state.paused = False
    state.reads.clear()
    assert not choose(main)
    state.opened.clear()
    assert choose(main) == ["first"]


def test_pending_goal_repair_holds_last_place_only_while_eligible(plan, monkeypatch):
    state, choose = plan
    state.view.update(formal=5)
    state.status, state.charged = None, "unverified"
    monkeypatch.setattr("hypoloom.stage_progress._goal_repair", lambda *_: {"next_stage": "GOAL"})
    assert not choose("screen")
    state.selected.update(first="GOAL")
    assert choose("screen", "first") == ["first"]
    state.opened = ["first"]
    assert not choose("screen")
    state.opened = []
    state.paused = True
    assert choose("screen") == ["screen"]
    state.paused, state.closed = False, True
    assert choose("screen") == ["screen"]
