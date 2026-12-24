"""Run one reviewed round of an explicitly authorized dev trial, in order.

There is no scheduler or standing authorization. The operator chooses the
round after reviewing the previous result. Existing state roots are the
record of attempted launches, including incomplete or failed ones.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from hypoloom import agent_routing, bootstrap, bootstrap_inspect, subscription_quota
from hypoloom.agent_runtime import RoutedRuntime
from hypoloom.monitor_launch import inspect_runs
from hypoloom.observer_summary import _host_observation, _TERMINAL
from hypoloom.oracle import Oracle
from hypoloom.pool_run_recovery import read_target, selections
from hypoloom.quota_control import group_for


ROUNDS = range(1, 4)
WEEKLY_MINIMUM = 30


def check_quota(rows, now, *, minimum=WEEKLY_MINIMUM):
    if type(minimum) is not int or not 0 <= minimum <= 100:
        raise ValueError("Trial weekly minimum must be an integer percentage from 0 to 100")
    windows = {w["minutes"]: w for w in subscription_quota.validated("codex", rows)
               if w["group"] == "Codex"}
    week = windows.get(10080)
    if not week or not week["reset_at"] or week["reset_at"] <= now:
        raise ValueError("No current weekly Codex quota")
    if week["remaining"] < minimum:
        raise ValueError("Weekly Codex quota below the trial minimum")
    if any(not w["remaining"] or (w["reset_at"] is not None and w["reset_at"] <= now)
           for w in windows.values()):
        raise ValueError("Exhausted or expired Codex quota window")


def read_quota(args, model):
    runtime = RoutedRuntime(args.agent_config, bwrap=args.claude_bwrap, **agent_routing.options(args))
    try:
        primary = runtime.route(model)
        verifier = runtime.route(runtime.plan.stage_models.get("verifier", model))
        for route in (primary, verifier):
            if route.auth != "subscription" or route.adapter != "codex" or group_for(route) != "Codex":
                raise ValueError("The requested model does not use the Codex subscription window")
        return subscription_quota.probe(args.claude_bwrap, primary)
    finally:
        runtime.close_diagnostics()


def check_review(review, model, *, max_submissions=None, verifier_model=None):
    budget = review["budget"]
    if not (0 < (budget.get("wallclock_hours") or 0) <= 2 and 0 < (budget.get("max_experiments") or 0) <= 3):
        raise ValueError("Trial limited to two research hours and three formal experiments")
    if max_submissions is not None:
        admitted = review.get("max_submissions")
        if type(admitted) is not int or not 0 < admitted <= max_submissions:
            raise ValueError("Profile requires a submission limit within the approved trial budget")
    gpu = review["gpu"]
    if (not gpu["pooled"] or gpu["pool"]["action"] != "reuse" or not gpu["pool"].get("start_ready")
            or gpu["pool"].get("membership_change")):
        raise ValueError("Trial requires an existing ready project GPU pool")
    if review["institutional_connection"]["enabled"] or review.get("quota_auto_resume"):
        raise ValueError("Institutional access and quota auto-resume are outside this trial")
    models = review["models"]
    routes = models["routes"]
    if models["host_default_model"] != model or not routes:
        raise ValueError("Every route requires the approved Codex subscription model")
    if verifier_model is not None and sum(r.get("route") == "verifier" for r in routes) != 1:
        raise ValueError("Expected exactly one independent verifier route")
    for row in routes:
        expected = verifier_model if verifier_model is not None and row["route"] == "verifier" else model
        if (row["adapter"], row["auth"], row["model"], row["selector"]) != (
                "codex", "subscription", expected, expected):
            raise ValueError("Every route must use its approved Codex subscription model")


def next_run(repository, profile, batch, number, *, after_retirement=None):
    if not bootstrap._SAFE_PROFILE_NAME.fullmatch(profile):
        raise ValueError("Invalid Profile name")
    if number not in ROUNDS or not re.fullmatch(r"[0-9]{12}", batch):
        raise ValueError("Expected an approved 12-digit batch ID and round 1, 2 or 3")
    reviewed = {}
    if after_retirement is not None:
        reviewed = selections([after_retirement])
        if number == 1 or set(reviewed) != {f"{profile}-{batch}-{number - 1:02d}"}:
            raise ValueError("Review only the immediately preceding round and its original cancellation revision")
    roster = inspect_runs(python=sys.executable, working_directory=str(repository), limit=100)
    if roster["warnings"] or roster["next_offset"] is not None:
        raise ValueError("Incomplete run inventory")
    runs = roster["runs"]
    for row in runs:
        if (row["durable_state"] not in _TERMINAL
                or _host_observation(row["state_root"], row["run_id"])["availability"] != "absent"):
            raise ValueError("Unsettled research or Host present: " + row["run_id"])
    for index in ROUNDS:
        identity = f"{profile}-{batch}-{index:02d}"
        root = repository / "state" / identity
        matches = [r for r in runs if r["run_id"] == identity]
        if index >= number:
            if matches or os.path.lexists(root):
                raise ValueError("Round already used or out of order: " + identity)
            continue
        if len(matches) != 1 or matches[0]["state_root"] != str(root):
            raise ValueError("Prior round missing or not completed: " + identity)
        if identity in reviewed:
            # The exact accepted offline request must already exist. This flag
            # never runs a cancellation or counts it as a successful trial.
            prior = read_target(root, identity, reviewed[identity], retire=True)
            if (not prior["cancel_accepted"] or prior["state"] != "CANCELLED"
                    or matches[0]["durable_state"] != "CANCELLED"):
                raise ValueError("No matching completed offline cancellation: " + identity)
        elif matches[0]["durable_state"] != "COMPLETED":
            raise ValueError("Prior round missing or not completed: " + identity)
        report = Oracle(root / "state.sqlite", root / "artifacts").audit(identity)
        if (not report.ok or report.open_attempt_count or report.pending_effect_count
                or report.owned_process_residue or report.nonterminal_experiment_count):
            raise ValueError("Review prior round cleanup and Oracle findings: " + identity)
    return f"{profile}-{batch}-{number:02d}"


def run(repository, options):
    identity = next_run(repository, options.profile, options.batch, options.round,
                        after_retirement=getattr(options, "after_retirement", None))
    verifier_model = getattr(options, "verifier_model", None)
    # Single-provider selection would silently replace a separate Profile verifier.
    provider = "mixed" if verifier_model is not None else "codex"
    args = bootstrap.build_parser().parse_args([
        "inspect", options.profile, "--run-id", identity, "--repository", str(repository),
        "--provider", provider, "--auth-mode", "subscription", "--allow-gpu", "--managed-pool",
        "--pool-action", "reuse", "--institutional-browser-mode", "off", "--offline",
    ])
    result = bootstrap_inspect.inspect(args, repository)
    if result["status"] != "ready_for_review" or result.get("init_session_argv"):
        raise ValueError("Review preflight: " + str(result["missing"] + [b["code"] for b in result["blockers"]]))
    argv = result["launch_argv"][4:]
    minimum = getattr(options, "min_weekly_remaining", WEEKLY_MINIMUM)

    def check(launch, review):
        if launch.run_id != identity or launch.profile != options.profile:
            raise ValueError("Trial identity changed")
        check_review(review, options.model, max_submissions=options.max_submissions, verifier_model=verifier_model)
        if launch.start or not options.start:
            rows = read_quota(launch, options.model)
            observed = time.time()
            print(json.dumps({"run_id": identity, "quota": rows, "observed_at": observed,
                              "min_weekly_remaining": minimum}),
                  file=sys.stderr, flush=True)
            check_quota(rows, observed, minimum=minimum)

    # Recheck the actual launch, then start_fresh revalidates the same payload
    # before both Host creation and CREATE_RUN. Never retry a failed start.
    status = bootstrap.main(argv, check_launch=check)
    if status or not options.start:
        return status
    return bootstrap.main([*argv, "--start"], check_launch=check)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("profile")
    parser.add_argument("--model", required=True)
    parser.add_argument("--verifier-model", help="require this Profile verifier and keep every other route on --model")
    parser.add_argument("--batch", required=True, help="fixed batch ID YYYYMMDDHHMM")
    parser.add_argument("--round", type=int, required=True, choices=ROUNDS)
    parser.add_argument("--max-submissions", type=int,
                        help="reject a missing or higher Profile submission limit without overriding it")
    parser.add_argument("--min-weekly-remaining", type=int, default=WEEKLY_MINIMUM, metavar="PERCENT",
                        help="approved minimum remaining Codex weekly percentage for this invocation "
                             "(default %(default)s%%). Empty or expired windows still block startup.")
    parser.add_argument("--after-retirement", metavar="RUN_ID:REVISION",
                        help="explicit approval to continue after this prior offline cancellation, at its reviewed revision")
    parser.add_argument("--start", action="store_true", help="start this authorized round once")
    options = parser.parse_args()
    repository = Path.cwd()
    if os.environ.get("HYPOLOOM_RUNTIME_FAMILY") not in (None, "", "hypoloom"):
        parser.error("conflicting runtime family")
    os.environ["HYPOLOOM_RUNTIME_FAMILY"] = "hypoloom"
    if (repository != Path(__file__).resolve().parents[1] or
            subprocess.check_output(["git", "branch", "--show-current"], text=True).strip() != "dev"):
        parser.error("run from the dev checkout root")
    # Serialize concurrent trial starts without creating a second run ledger.
    fd = os.open(repository, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return run(repository, options)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    finally:
        os.close(fd)


if __name__ == "__main__":
    raise SystemExit(main())
