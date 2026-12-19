<!-- omid-company/templates/plan.md — team job plan; copied to <job>/plan.md by new_job.py; goal, tasks, scenarios, contract, decisions -->
# Plan: {{title}}

- Date: {{date}} · Staffing: team · Status: draft | advisor-reviewed | user-approved
- Request (verbatim, short):
- Goal (one sentence, user-visible outcome):
- Non-goals / assumptions (each confirmed or marked as a guess):

## Conventions that apply

Project rules found (CLAUDE.md, STRUCTURE.md, skills, linters) that constrain this job, as paths. No copies.

## Tasks

Mirror of `tasks.json`. Each task: one owner, disjoint files, a verify command.

| id | task | owner | owned files | depends on |
|---|---|---|---|---|

## Test scenarios

Each: steps, expected result, the real command or flow that proves it (real stack where it exists).

1.

## Contract (cross-repo work only)

Endpoints, fields and types, error codes, owning repo; lands in every repo in the same change set.

## Risks and decisions

`notify` / `approve` actions expected; decisions one line each (what, why).
