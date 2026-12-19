<!-- omid-company/templates/brief.md — delegation brief; one per worker/QA, saved to <job>/briefs/<task-id>.md -->
# Brief: <task-id> <title>

You have no access to the parent conversation. Everything you need is here or at the paths below.

- Role: worker | qa
- Objective (one sentence, outcome not activity):
- Why it matters (one line of context):

## Read first (paths only, in order)

- <path> — why

## Scope

- Owned files (you may create/modify only these):
- Read-only context:
- Non-goals / do not touch:

## Rules

- Project conventions outrank everything here: <paths of CLAUDE.md / STRUCTURE.md sections>.
- Every file created or modified starts with a header comment (path — purpose) in the project's style.
- No git push, merge, PR, deploy, dependency or schema change unless listed here as approved.
- Skills to load (only these, only if present):

## Definition of done

- [ ] <observable check>
- Verify with: `<command>` (run it; paste the last lines into the result)

## Return format

Write details to `<job>/results/<task-id>.md`, then reply in at most 8 lines:

```
STATUS: done | blocked | partial
CHANGED: <files>
VERIFIED: <command> -> <result>
RESULT: <job>/results/<task-id>.md
OPEN: <questions, risks, follow-ups, or none>
```

Budget: at most <N> tool calls; stop and report `blocked` instead of widening scope.
