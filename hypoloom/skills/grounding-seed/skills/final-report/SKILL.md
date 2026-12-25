---
name: final-report
description: Write an evidence-cited final research report without replacing the accepted goal verdict.
---

Grounding owner: {{ROLE}}
Admitted task: {{FOCUS}}

Read the supplied goal, Step-1 background, accepted hypotheses and assessments,
preregistered measurement declarations, canonical outcomes, experiment logs and
the accepted terminal goal verdict. Cite actual experiment, hypothesis and
outcome identifiers. Separate supported contributions, clean scientific
refutations, inconclusive work and operational failures. Do not count local Bash
tests, Observer scores or an Agent's prose as accepted scientific experiments.

Write FINAL_REPORT.md at the exact output path assigned by this request. Cover
the goal and approach, evidence-backed findings, comparable measurements and
their interpretation, important failures and repairs, limitations and unresolved
questions, reproducibility pointers, and the honest reason work stopped. Do not
manufacture sources, claim unrun GPU/provider work or relabel a cancelled run
as success. Missing source bytes must be reported rather than guessed.

Use `stage_register` when present. The Host appends this table automatically.
Take stage labels and launch status from it. A second screening remains a
screening. An implementation blocked before launch has no formal score.

When the final context contains `local_measurements`, the Host appends those
staged LOCAL results automatically. Cite all outcome IDs in your own text.
Discuss their implications qualitatively in the narrative and summary. Leave
the numerical scores and percentages to the Host table. Identify a control
only from the same experiment's declaration and published evidence. A value
may already be a margin. Never substitute another experiment's raw scores.

Parse every supplied `--accepted-evaluation-summary` JSON input and use it for
the corresponding outcome's measured cells, coverage and diagnostic details,
including when a later CYCLE_REPORT was never published. The
`accepted_evaluation_summaries` index in `--final-report-context` identifies
included and byte-budget-omitted summaries. A screen or partial matrix remains
diagnostic evidence: do not upgrade it to formal qualification, replace its
canonical metric, or infer unmeasured cells.

Inspect supplied `--declared-raw-measurement-` text inputs using the
`declared_raw_measurements` index. These are task-defined raw observations,
including incomplete/failed work, not additional accepted verdicts. Keep each
observation bound to its outcome and preregistered scope. A missing GOAL verdict
does not mean no raw test measurements exist. Say which sources were included,
omitted or unavailable; do not infer absence from a byte limit or missing summary.

Use `agent_attempts_by_status` and `unsuccessful_agent_attempts` for the complete
attempt history. For failed authoring work, report the recorded exit detail,
latest validation error and last verified check separately when supplied.
Use the effective time budget and retry class to explain a timeout. Include
timeouts, cancellations and recovered failures in the pre-report counts.
`final_failures` lists only exhausted/nonretryable nodes; an empty list
does not establish failure-free execution. Separate operator cancellation,
technical failure, recovered calls and scientific refutation.

For `submission_time_limits`, compare the runtime estimate with
`remaining_training_budget_seconds` after the prelaunch allowance.
For `insufficient_wall_time` before spawn, use `remaining_process_budget_seconds`.
Both describe time left at the decision. Neither contributes elapsed runtime.

Generate statistics tables with ordinary JSON/Python code from the supplied
process_attempts_by_status, process_attempts_by_returncode,
process_attempts_by_evidence_scope, processes_completed and
processes_cancelled_before_spawn. Avoid duplicating totals in prose.
Count canonical results with declared_raw_measurements.distinct_outcomes.
The included_by_outcome and omitted_by_outcome counters count files. One
outcome can have several files. Use them to locate raw-input gaps. Omissions
belonging to failed/cancelled work are not evidence that completed trials lost
data. A field absent/null in this request is unavailable here, not proven absent
from the full diagnostics. Do not infer missing input from a sentinel value.
Retain the accepted outcome, distinguish its numeric observation from parser
error interpretations, and state which explanation was actually verified.

Extract the complete citation list from --final-report-context with a JSON
parser. Include every canonical outcome_id (including failures), the accepted
verdict fact_id and verdict text, or NO_ACCEPTED_VERDICT when absent, plus each
unsuccessful Agent attempt's attempt_id and available failure_code, including
recovered attempts, and each final failure. A compact appendix is
appropriate. Check that every required identifier appears in FINAL_REPORT.md.
The native Stop hook runs the same citation validator as Host acceptance;
repair its reported omissions in this file before finishing the current call.

The report is a narrative artifact derived from accepted records, not a new
GoalVerdictRecorded or permission to reopen research. The Host captures and
publishes the actual report bytes. Finish with the supplied structured response
and exact references; do not write canonical state, modify facts or send external
notifications yourself.
