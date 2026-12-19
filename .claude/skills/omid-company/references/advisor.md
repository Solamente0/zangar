<!-- omid-company/references/advisor.md — the advisor sign-off: the two points where it is called, how to use the advice, fallback -->
# Advisor

The advisor is the `advisor` tool: a stronger model that sees the whole conversation and takes no parameters. The user picks its model with `/advisor`. It advises; the lead decides and stays accountable.

## When (only these two)

| Point | Condition | Before calling |
|---|---|---|
| **After plan** | plan is on and the job has more than one task | goal, tasks, scenarios (and contract) are written |
| **Before done** | the work is non-trivial: more than one task, or a risky or cross-repo change | the deliverable is durable: files saved, commits made if in scope |

Simple jobs (one task, a few files, clear fix) skip the advisor entirely. Plan off: no first call. No other gates.

## Using the advice

- Weigh it heavily. A passing self-test does not refute it; it may only show the test misses what the advice is about.
- Adapt when a step fails empirically or a primary source (the file, the spec, the command output) contradicts a specific claim.
- **Reconcile, never switch silently.** If evidence points one way and the advisor another, make one more call stating the conflict: "I found X (source), you suggest Y; which constraint breaks the tie?"
- The call is slow. Never hold unsaved work across it. Record the verdict in the session note in one line.

## Fallback: no advisor tool

A reviewer agent: Agent tool, `model: "opus"` (`config.json` → `fallback_reviewer`), read-only (no Edit/Write), brief = plan or diff paths and "what is wrong, missing or risky here; what would you change before proceeding?". It never reviews work it produced. Tell the user once that the sign-off ran on the fallback.
