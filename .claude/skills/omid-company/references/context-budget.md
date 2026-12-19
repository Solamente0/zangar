<!-- omid-company/references/context-budget.md — token rules, skill-loading discipline, session note before compaction, resume routine, limits -->
# Context budget

Context is finite and every token in it dilutes the rest. The budget (`config.json`: `budget_tokens`, default 450k; nudge from `warn_at_tokens`, default 380k) is a ceiling, not a target.

## Token rules

1. **References over dumps.** Keep paths, ids and one-line findings in the conversation; keep content in files.
2. **Just in time.** Read a file when the next action needs it, and only the part needed (search first, then read the range). Use the project's code map/graph/index tool before grep, grep before reading.
3. **Never read whole:** lockfiles, generated code, build output, vendored dirs, minified assets, logs, data dumps, large fixtures, binary files, the transcript, a whole `history/` folder. Search them or read a slice.
4. **Delegate floods.** Wide searches, log digging and multi-file surveys go to a worker that returns ≤ 10 lines plus a result path.
5. **Quiet commands.** Add quiet flags, pipe long output through `tail`/a filter, cap test output to failures.
6. **No re-reads.** After an edit succeeds, do not read the file back. After compaction, read the note, not the old files.
7. **Short output.** Follow `messaging.md`; do not restate plans, diffs or file contents in chat.

## Skill loading

- Load a skill only at the stage that needs it, and only the one that fits best. Never load skills "to be safe"; never two for the same capability.
- Order of preference: project skill → user skill → this skill's reference file.
- From this skill, read only the reference the current stage names. A trivial solo job needs none beyond SKILL.md.
- In briefs, name at most 1-2 skills; agents load nothing else.

| Stage | Capability to look for in the skill list (load if present) |
|---|---|
| plan | brainstorming / requirements, plan writing |
| develop | parallel-agent dispatch, TDD, debugging, the stack/framework skill, design system/UI rules, API contract |
| test | verification-before-completion, testing (unit/e2e/a11y) |
| qa | code review, security review |
| done | git workflow, branch finishing |
| any, when touched | deploy/CI platform, migrations, i18n |

## Session note before compaction

Hooks measure the context after every prompt and tool call and inject a `[omid-company]` line when it matters.

- **At the warn line:** finish the current step, stop loading new material, delegate remaining reads, and write the note: `new_session_doc.py --title "<title>" [--job <job>]`, then fill the sections. For a team job update `tasks.json` first; the note points to it.
- **At the budget:** stop. Write or refresh the note, then tell the user in one line: `Handoff written: <path>. Please type /compact.` Only the user can run `/compact`.
- **Backstop:** auto-compaction is set to `autocompact_pct` of the model's window. When any compaction starts, the PreCompact hook writes a mechanical snapshot (git state, last prompts, handoff paths) to `<history>/sessions/` and tells the summarizer which state to keep. That snapshot is the guaranteed document; the note is the good one. Write it early enough that both exist.

A good note lets a fresh session continue with no other context: the stage reached and which stages are off, half-finished work and where, decisions, exact next steps, what was not verified.

## Where history lives

Scripts resolve `<history>` in this order: `$OMID_COMPANY_HISTORY` → `--project <repo>` → nearest install above the cwd → `$CLAUDE_PROJECT_DIR` → the child repo of a workspace root with the most recent git activity (the script says which) → the user-level copy (prints a WARNING: it may be ephemeral in cloud sessions). In a multi-repo workspace always pass `--project`.

## Resume routine

After compaction or `--resume`, the SessionStart hook prints the paths. Then:

1. Read the latest note (and the snapshot if the note is older or missing).
2. Team job: read `<job>/tasks.json` and `plan.md`. Files win over memory and over the compaction summary. Run `mode.py stages` to see which stages are off.
3. Verify basics: branch and `git status` match the doc; rerun the last verification command.
4. Print one stage line with the recorded stage; continue from "Next steps".

## Limits (be honest about them)

- `budget_tokens` is an absolute number; auto-compaction is a percentage of the model's window. They agree only near a 1M window (50% ≈ 500k). On a smaller window, auto-compaction fires first: set `budget_tokens`/`warn_at_tokens` to about 45%/38% of the window.
- The 50% line is a heuristic for answer quality and cost, not a platform limit.
- `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` can only lower the threshold, and applies from the next session start.
- The count comes from the last main-thread usage record in the transcript; it lags by one turn and ignores subagents (they have their own windows).
