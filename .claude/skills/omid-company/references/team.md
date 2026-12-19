<!-- omid-company/references/team.md — solo or team: when to staff agents, briefs, file ownership, returns, failure modes -->
# Solo or team

Multi-agent work costs roughly 15x the tokens of a solo session and loses on tightly coupled work. Default is **solo**. Go **team** only for work that is independent, parallel, or too large for one context.

| | Who | Caps (`config.json`) |
|---|---|---|
| **solo** | the lead alone | – |
| **team** | lead + workers, one brief each; `omid-qa` for the qa stage | `max_workers` agents, `max_parallel` at once |

There is no manager layer: the lead integrates. Roles: **lead** (main session: plans, integrates, reports, never approves its own work) · **worker** (`omid-worker`, `sonnet`: one brief, owned files, verified result; cannot spawn) · **qa** (`omid-qa`, `sonnet`: read-only) · **advisor** (the `advisor` tool: signs off plan and done; edits nothing).

Split by workstream boundary (service, package, layer, repo), not by activity. Work that shares most of its context belongs to one agent. A wide read/search task that would flood the lead's context is a good worker task.

## Dispatch

- Use the installed agent types: `subagent_type: omid-worker | omid-qa`. If one is missing, call the Agent tool with `model: "sonnet"` and paste the role rules from the brief; say QA is read-only and workers do not spawn.
- A project's own agent types or dispatch skill, if present, may replace this mechanism; caps, briefs and ownership still apply.
- Parallel tasks go out in one message. Many similar units (mass migration): batches of workers within the caps; the `Workflow` tool (load `workflow-authoring`) is optional.

## Briefs

Agents see nothing of the lead's conversation. Every brief follows `templates/brief.md`: objective, why, read-first paths, owned files, non-goals, rules, definition of done with a verify command, return format, tool-call budget. Paths, not pasted contents; at most 1-2 skills named. A brief that cannot name its owned files is not ready: plan more. For cross-repo work, the plan's contract is part of every brief.

## File ownership

- Each file has one owner at a time; `tasks.json` `files` is the registry. Two writers on one file: sequence the tasks, or give one the file and the other an `OPEN` request.
- Shared roots (lockfiles, route tables, barrel files, global styles, CI config, migrations, the contract) belong to the lead.
- Overlapping trees or experiments: `isolation: worktree` on the Agent call; the lead merges.

## Returns and tasks.json

Workers write detail to `<job>/results/<task-id>.md` and reply in the short `STATUS / CHANGED / VERIFIED / RESULT / OPEN` block. The lead reads the block, reruns `VERIFIED`, opens the file only when it must act on the detail. `tasks.json` is light: id, title, owner, files, verify, status, evidence; only team jobs have one. Tasks are not deleted after the plan is set; new work is a new id.

## Failure modes

| Smell | Guard |
|---|---|
| Over-spawning | solo by default; one agent per brief; no agent for work under ~10 minutes of the lead's time |
| Endless search | tool-call budget in every brief; `blocked` beats wandering |
| Duplicate work | disjoint ownership; the lead never redoes a delegated task in parallel |
| Trusting self-reports | the lead reruns verify; qa is a different agent from the maker |
| Fix ping-pong | `max_fix_iterations`, then escalate |
