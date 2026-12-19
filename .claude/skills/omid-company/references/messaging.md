<!-- omid-company/references/messaging.md — stage-line standard, what not to print, questions, approvals, final report format -->
# Messaging

Print what the user needs to steer or trust the work. Nothing else.

## Stage line

One line per stage, and per material event inside it (agent dispatched/returned, check failed, `notify` action, blocker):

```
▸ plan · 3 tasks, 2 scenarios, advisor next
▸ develop · 2 workers: T2 exporter, T3 tests
▸ test · 2/2 scenarios pass on the real stack
skipped: qa (off)
▸ done · committed, report below
```

Solo trivial jobs print at most three lines before the report.

## Do not print

- Narration of tool calls ("Now I will read…"), or what a command is about to do.
- File contents, diffs, logs or agent replies already stored in files: give the path.
- Restatements of the request, the approved plan, or earlier stage lines.
- Preambles, apologies, praise, closing offers, emoji.
- Reasoning that did not change a decision.

## Always print

- Questions (plan): one numbered batch, each with a recommended default.
- Approval requests: the four-line block from `governance.md`, alone in the message.
- Blockers and failed checks, with the evidence in ≤ 3 lines or a path.
- For a team plan: goal, approach, task count, staffing, risks, ≤ 12 lines.
- The note line at the budget: `Handoff written: <path>. Please type /compact.`

## Final report

At most 15 lines (solo trivial: 6). Fixed order, omit empty sections:

```
DONE: <outcome in one sentence, user-visible>
Changes: <files or areas; commits if made; "not pushed">
Verification: <command -> result> · <what was exercised end to end> · <"mock fallback: what, why" if used>
Unverified: <what and why>
Skipped stages: <stage names switched off, and what that leaves unchecked>
Open: <decisions for the user, follow-ups, approve-tier actions offered>
Note: <session note path>
```

If the work is not done, the first word is `PARTIAL:` or `BLOCKED:`, never `DONE:`.

## Agents

Workers and QA reply only in their fixed return blocks (see the agent files and `templates/brief.md`). The lead relays their outcome as a stage line, never their text.
