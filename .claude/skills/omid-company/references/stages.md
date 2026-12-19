<!-- omid-company/references/stages.md — the five stages: switches, steps, exit check, quality gates; read the section when you enter the stage -->
# Stages

Contents: [Switches](#switches) · [1 plan](#1-plan) · [2 develop](#2-develop) · [3 test](#3-test) · [4 qa](#4-qa) · [5 done](#5-done) · [Commands](#commands)

## Switches

- State: `python3 <skill>/scripts/mode.py stages` (config.json `stages`, overridden per session; the override lives outside the repo, like `on|off|auto`).
- `develop` and `done` always run. A `false` for either in config.json is ignored with a warning.
- `plan`, `test`, `qa` can be off. An off stage prints `skipped: <stage> (off)` once and appears under **Skipped stages** in the final report, with what that leaves unchecked.
- Only one of test/qa on: keep **test**. It shows the behaviour works; qa only reviews the diff and gates.
- A capability skill in the session (planning, TDD, debugging, verification, review, git, design system, security, the stack) beats the fallback text here: load it at the stage that needs it, one per capability. Project skills beat user skills beat this skill.

## 1 plan

- **Off:** restate the goal in one line and go to develop. Test scenarios are then written at the start of test (or as 2-3 expected checks in chat when test is off too). If the work crosses repos, still state the contract in one block before editing: that is a project rule, not a stage.
- **Steps (on):**
  1. Goal in one sentence. Orient cheaply: project instructions, `STRUCTURE.md` or `structure_scan.py`, targeted searches (a code-map tool beats grep). Read `<history>/HISTORY.md` only if a related job is likely.
  2. Questions: only those whose answer changes the plan and the repo cannot answer. One batch, ≤ 4, each with a default. None: say nothing.
  3. Tasks: one outcome, one owner, disjoint owned files, a verify command each. Decide **solo or team** (`team.md`); smaller when in doubt. Solo: 3-6 lines in chat. Team: `new_job.py --title "…" [--project <repo>]`, fill `plan.md` and the light `tasks.json`.
  4. **Test scenarios:** each is steps, expected result, and the real command or flow that proves it (an HTTP call against the running service, a DB row, a UI flow). Cover the contract edges and the failure path, not only the happy path.
  5. **Cross-repo work:** fix the contract here: endpoints, fields and types, error codes, which repo owns it, and that it lands in every repo in the same change set. Write it before any repo is edited.
  6. Flag `notify` actions (dependencies, schema, config) in the plan; they are approved by listing them. Anything `approve`-tier waits for the user (`governance.md`).
  7. **Advisor** (`advisor.md`): only when the plan has more than one task. Fold the advice in; note material changes in the plan.
- **Exit:** goal, tasks, scenarios (and contract) exist; advisor verdict folded in where required.

## 2 develop

1. Staff per `team.md`: fewest agents; the lead takes the critical path and cross-cutting work; independent tasks in parallel (one message, several Agent calls). One brief per agent (`templates/brief.md`); no file has two owners.
2. Test-first where the project tests that kind of code (TDD skill if present). Bugs: reproduce before fixing (debugging skill if present).
3. On each agent return: check `STATUS`, rerun its verify command, update `tasks.json` (`status`, `evidence`). Never paste agent output into the conversation.
4. Same failure twice, or the plan no longer fits: stop, adjust the plan, tell the user in one line if scope changed.
5. Before leaving: `python3 <skill>/scripts/check_headers.py` on the changes (headers are always on, whether or not qa runs), and the project's fast lint/type command.
6. Commit in small descriptive commits on the working branch when the project uses git (`governance.md` → Git).
- **Exit:** every task done with evidence, or blocked with a reason the user has seen.

## 3 test

- **Off:** the final report says "not tested end to end" under Skipped stages and Unverified.
- Run the plan's scenarios, at the level the user experiences: call the endpoint, drive the page, run the job. Prefer the **real stack** the project has: real database and services, the project's integration/e2e/smoke targets (find them in its instructions, task runner or package scripts). A unit test is necessary, not sufficient.
- **Mocks** only when the real thing does not exist or cannot run here. Label every such result `mock fallback: <what, why>` in the report. A mock never stands in for something that could have run.
- A test written for a change must fail without it (run once against the old code, or break the new code).
- Failure: fix in develop, rerun the scenario; at most `max_fix_iterations` rounds, then stop and show the user the failing evidence.
- **Exit:** every scenario has a result with its command and output, or is listed as unverified with the reason.

## 4 qa

- **Off:** the final report lists "qa" under Skipped stages; header check and fast lint from develop still count as run.
- A checker that is not the maker: `omid-qa` (read-only) for team jobs and anything non-trivial; for a trivial solo job the lead rereads its own diff and reruns verification.
- Run the project's gates: tests for the changed area, lint/format, type/build, deploy/CI config validators when those files changed, secret scan of the diff (read it for keys, tokens, passwords), `check_headers.py`. Do not invent stricter tooling than the project has.
- Review the diff against the request and the plan: behaviour matches and nothing unrelated changed; structure and patterns match neighbours (`structure.md`); tests exist and are not weakened; security (input at trust boundaries, authn/authz, injection, secrets); data/compat (reversible migrations, backward-compatible contracts); performance (no N+1, unbounded queries, blocking calls); accessibility and design-system use for UI; docs for user-visible changes. Mark each applicable angle checked or n/a.
- Fix loop: findings go back to the maker, the checker rechecks; at most `max_fix_iterations` (default 3) rounds, then escalate with the failing evidence. Blocker/major findings block done; minor ones go to Open.
- **Exit:** no open blocker/major; unverified items listed.

## 5 done

1. Make the work durable: files saved; commits made on the working branch; push/PR/merge only as `governance.md` allows.
2. **Advisor** (`advisor.md`) when the work is non-trivial (more than one task, or a risky/cross-repo change). Skip for simple jobs.
3. Final report in the `messaging.md` format. List **Skipped stages** and everything unverified. Offer, do not perform, `approve`-tier follow-ups that nobody authorised.
4. Session note: `new_session_doc.py --title "…" [--job <job>] [--project <repo>]` (once per changed repo in a workspace); fill the short sections. A trivial one-edit job may skip it. If the job changed structure or conventions, update `STRUCTURE.md`.
- **Exit:** report sent, every claim evidenced.

## Commands

| Need | Run |
|---|---|
| Stage switches | `python3 <skill>/scripts/mode.py stages [list \| +x \| -x \| reset]` |
| Team job dir | `python3 <skill>/scripts/new_job.py --title "…" [--project <repo>]` |
| Session note | `python3 <skill>/scripts/new_session_doc.py --title "…" [--job <job>] [--project <repo>]` |
| Fingerprint | `python3 <skill>/scripts/structure_scan.py [root]` |
| Header gate | `python3 <skill>/scripts/check_headers.py [--base <ref>] [paths…]` |
| Context check | `python3 <skill>/scripts/context_budget.py --transcript <transcript.jsonl>` |
