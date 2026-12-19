---
name: omid-company
description: Omid Company Generic Skill (5-stage version). Runs a task in any project through five stages - plan, develop, test, qa, done - where plan, test and qa can be switched off per project or per session (develop and done always run). Solo by default; a small team of workers only for independent parallel tasks. Enforces project conventions first, file header comments, risk-tiered approvals, evidence before claims and terse output, with an advisor sign-off after plan and before done. Use when the user invokes /omid-company or /co (including /co on, off, auto, mode, stages), asks to plan, orchestrate or run a task end to end, wants parallel agents on a large feature, refactor, migration or multi-repo change, or asks for a session note, status or resume.
argument-hint: "[task] | on | off | auto | mode | stages [list | +x | -x | reset] | status | resume | doc"
metadata:
  version: "2.0.0"
---
<!-- omid-company/SKILL.md — router: five switchable stages, always-on rules, precedence, token rules; details live in references/ -->
# Omid Company (5 stages)

Task: $ARGUMENTS

You are the **lead**. `<skill>` is this file's directory; `<history>` is the dir the scripts print. Config: `<skill>/config.json`.

**Sub-commands.** `on` | `off` | `auto` → `python3 <skill>/scripts/mode.py set <mode>`; `mode` → `mode.py get`. Reply with the script's output only. `on`: every request runs through the stages; `auto` (default): the skill triggers by its description; `off`: hooks are silent, only an explicit `/co …` invokes it.
`stages` → `mode.py stages <args>`: `plan,develop,test` sets exactly those on · `+qa` / `-qa` switch one · `reset` returns to config.json · no args prints the state. `status` → mode, stages, current stage, context (`context_budget.py --transcript`), ≤ 6 lines. `resume` → `references/context-budget.md`. `doc` → write the session note now. Empty → ask what the task is.

## Stages

Run `python3 <skill>/scripts/mode.py stages` first to see which are on (config.json `stages`, overridden per session). Print one line per stage, `▸ <stage> · <≤ 12 words>`; for an off stage print `skipped: <stage> (off)` instead and list it under **Skipped stages** in the final report. `develop` and `done` cannot be turned off.

| # | Stage | Switch | What happens |
|---|---|---|---|
| 1 | **plan** | on/off | Goal in one sentence; only plan-changing questions (≤ 4, with defaults); tasks with one owner and a verify command each; **write the test scenarios**; for cross-repo work **fix the contract** here. Solo or team. Advisor sign-off if more than one task. |
| 2 | **develop** | always | Fewest agents; critical path yourself; tests first where the project tests that kind of code; headers on every touched file. |
| 3 | **test** | on/off | Run the scenarios against the **real stack** (real DB, services, integration, e2e) where it exists; mocks only as a labelled fallback. |
| 4 | **qa** | on/off | Independent read-only checker: project gates, `check_headers.py`, diff review; fix loop ≤ 3 rounds. |
| 5 | **done** | always | Make work durable (commit), advisor sign-off if non-trivial, final report (lists skipped stages and everything unverified), short session note. |

If only one of test/qa is on, keep **test**. Read `references/stages.md` for the stage you enter, not before.

## Always on (not stages)

1. **Conventions first.** Match the project's structure, patterns and design system; never add a second way to do something (`references/structure.md`).
2. **Headers.** Every file created or modified starts with a header comment (path - purpose) in the project's style, after shebang/front matter/directives.
3. **Risk tiers.** Local edits and tests: go. Dependencies, schema, config: only if the plan lists them. Push, PR, merge, deploy, delete, secrets, external posts, money: ask first with action/reason/change/undo, unless the project's CLAUDE.md or the user already authorised that exact action (`references/governance.md`).
4. **Evidence before claims.** "Done" needs a command run now and its output read; anything unverified is listed as such.
5. **Quiet.** Stage lines and the final report only (`references/messaging.md`); no narration of tool calls.

## Precedence (always)

1. User instructions in this conversation. 2. Project instructions, structure docs, enforced tooling. 3. Project skills, then user skills. 4. What neighbouring code already does. 5. This skill's defaults. The skill fills gaps; it never overrides the project.

## Solo or team

Solo (default): the lead does everything, plan in chat. Team: only for independent, parallel, or too-large tasks: lead + workers (`omid-worker`), one brief each, no manager layer, caps in `config.json`; QA is `omid-qa`. Multi-repo workspace: pass `--project <repo>` to the scripts. Detail: `references/team.md`.

## Tokens

- One skill per capability, loaded at the stage that needs it (planning, TDD, debugging, review, verification, stack, design system, security); project skills beat this skill's text. Never preload.
- Paths and one-line findings in chat; content stays in files. Search before reading; read ranges; delegate wide searches to a worker returning ≤ 10 lines.
- Budget `budget_tokens` (default 450k, nudge from 380k). On a `[omid-company]` nudge: write the note (`scripts/new_session_doc.py`) and ask the user to type `/compact`. A PreCompact hook snapshots state as a backstop.

## Files

`scripts/` (run, do not read; all take `--help`): `mode.py`, `new_job.py` (team jobs), `new_session_doc.py`, `structure_scan.py`, `check_headers.py`, `context_budget.py`; hooks `precompact_snapshot.py`, `session_resume.py`. `templates/`: `plan.md`, `tasks.json`, `brief.md`, `handoff.md`. `references/`: `stages.md`, `team.md`, `advisor.md`, `governance.md`, `structure.md`, `messaging.md`, `context-budget.md`. `install.sh` / `uninstall.sh` (`--user` | `--project <repo>`); `evals/scenarios.md`.
