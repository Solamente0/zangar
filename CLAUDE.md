<!-- CLAUDE.md — always-loaded project rules for Zangar: migration-kit standing rules + Django-parity rules (docs/zangar-guide.md §7.2) -->

# Operating manual for Claude Code sessions in this repository

_Sections up to "Model guidance" are copied verbatim from `migration-kit/CLAUDE.md` (Apache-2.0, commit cf91c9d). Zangar-specific rules follow after them._

You are working inside the Claude Code Migration Kit, or inside a repository
that has adopted it. Read this before acting on any migration request.

## What this kit is

A six-step process for migrating a codebase from one language to another:
(1) create the map and the rules, (2) stress-test the rules, (3) translate
everything, (4) compile, (5) run it, (6) match behavior. The README defines
each step. The prompts in `prompts/` run them. Do not improvise a different
process when a prompt exists for the step.

## Standing rules — these override convenience

1. **The rulebook is read-only inside any loop.** Implementers, reviewers, and
   fixers cite it; they never edit it. Rulebook amendments are queued for the
   human and applied between batches. The graded party does not relax its own
   grader.
2. **Queues live on disk.** A unit of work is done when its output file exists
   at the path the naming rules dictate — never when an orchestrator remembers
   it. If you find yourself tracking state in conversation, stop and write a
   manifest instead (`scripts/queue_runner.mjs`).
3. **Sign-off gates end the workflow.** When a prompt says "stop and show me"
   or "no fan-out until I sign off," the phase is over: return the evidence and
   exit. Do not proceed on inferred approval. The human re-invokes the next
   phase; resumability is free because of rule 2.
4. **Reviewers are adversarial, separate, and read-only.** Two reviewers per
   unit, separate contexts, assume the work is wrong, touch nothing. Every
   finding cites a rule or a source line. A third rules on disagreements,
   defaulting to not-confirmed. Fixers apply confirmed findings only.
5. **Banned operations are banned by configuration.** `templates/settings.json`
   denies the expensive commands inside loops (mutating version control, the
   compiler, long-running test commands). If a denied command blocks you, that
   is the design working: flag it, don't route around it. Exception: a cheap
   typecheck (tsc, go vet) may be promoted into the loop per README Step 4 —
   that swap is made by editing settings.json at a gate, never by routing
   around a live deny. If the platform's own safeguards block you from
   editing settings.json (self-modification protection), that is not an
   error to work around: the human makes the edit manually, or serves as
   build daemon per prompts/05. Routing around a live deny is forbidden no
   matter which layer enforces it — Run 3's agent was blocked at exactly
   this point and correctly escalated.
6. **Recurring failures move upstream.** Fix one instance, fine. See the same
   failure twice more, stop fixing instances: write up which rule produced it,
   queue the rulebook amendment, and propose regenerating the slice that rule
   touched.
7. **The old code is the spec.** It stays runnable until behavior matching is
   done. When a test fails on the new code, run it on the old code before
   classifying: old-fails-too = inherited, not yours. Never skip, delete, or
   weaken a test to make a queue shrink; slow-but-passing goes in a ledger,
   not a commit.
8. **Unknown is an answer.** When neither the rulebook nor the inventory
   decides a question, translate to the most conservative representation the
   target offers, leave a greppable TODO marker, and keep moving. A searchable
   artifact beats a stalled batch.

## Where things live

| Artifact | Path | Created by |
|---|---|---|
| Rulebook | `migration/RULEBOOK.md` (copy from `templates/`) | Step 1 |
| Dependency map | `migration/depmap/` (edges.tsv, order.txt, cycles.txt) | `scripts/depmap_*` |
| Gap inventory | `migration/inventory.tsv` | Step 1, prompt 02 |
| Work manifest | `migration/manifest.tsv` | Step 1, prompt 01's closing action (`scripts/make_manifest.py`) → Step 3 input |
| Stress-test report | `migration/stress-test/` | Step 2 |
| Translated output | path per the rulebook's naming rules | Step 3 |
| Cost log | `migration/cost-log.tsv` | every prompt, one line per gate |
| Deviation log | `migration/RULEBOOK.md`, Deviation log section | written at gates |

If these paths don't exist yet, the migration hasn't started: run
`prompts/00-feasibility.md` first and stop at its verdict.

## Model guidance

Token spend concentrates in loops; blast radius decides the tier, not task
prestige. Rulebook authorship and amendments: largest available model —
one-time work, and every error replicates into every translated file.
Skeptic reviewers: largest or mid tier, depending on gap complexity.
High-volume translation implementers: mid or small tier — two reviewers and
a compiler stand behind them. Fixers: mid tier — the compiler is the real
referee. The model plan is the human's decision, made at the feasibility
gate (prompt 00's Model plan section), and it binds every post-feasibility
prompt — 01 through 06 take the chosen tiers as explicit `[model]`
placeholders. Running subagents on an untriggered default is a process
violation — log it in the deviation log (RULEBOOK.md, Deviation log
section).

## Project: behavioral port of Django 6.1.4 to Rust (project name: Zangar)

- The plan of record is `docs/zangar-guide.md` ("the guide"). Where the guide and the kit disagree on process, the kit's gates win; where they disagree on Django facts, `reference/django/` wins.
- Reference source: `reference/django/` at tag 6.1.4 (commit 839abf0081a9). It is the specification. READ-ONLY.
- Parity definition: same HTTP responses, SQL, schema/migration behavior, template output,
  CLI output, setting names/defaults, check IDs and error messages as Django 6.1.4.
- `judge/` is READ-ONLY for implementers and fixers. Never edit, skip, or weaken a judge test.
  If a judge test looks wrong, write the reason in `migration/judge-disputes.md` and stop.
- `migration/RULEBOOK.md` wins over any skill or habit. If a rule is missing, propose it; do not improvise.
- File and symbol names mirror Django. Every Rust item carries `// origin: <python path>::<name>`.
- Unknowns become `// TODO(port): ...`. Reproduced Django bugs become `// BUG(port): ...`.
  (This overrides the `TODO(#issue)` style in the rust-best-practices skill.)
- A unit is `done` in `migration/manifest.tsv` only when its parity tests pass in the judge.
- No new dependencies without adding them to `migration/DEPENDENCIES.md` with a reason.
- Do not use the name "Django" for crates, binaries or branding. Crates are `zangar-*`.

## Setup in a fresh checkout or cloud session

```bash
git submodule update --init --depth 1      # reference/django (6.1.4) + migration-kit
python3 -m venv .venv && .venv/bin/pip install "Django==6.1.4"
```

`.venv/` is git-ignored. The Rust toolchain extras from guide §2.5 (nextest, insta, deny, llvm-cov, sccache) are installed when Stage 0b needs them.

## Guardrails (enforced by hooks, not by instructions)

- `.claude/hooks/guard_paths.py` (PreToolUse) blocks writes to `reference/` always, and to every path listed in `judge/SEALED` (plus `judge/SEALED` itself): finished judge files are listed there at sign-off, and from then on only the human changes them. Unlisted parts of `judge/` (layers still being built) stay writable; an empty `SEALED` seals all of `judge/`. Self-test: `bash .claude/hooks/test_guard_paths.sh`.
- `.claude/hooks/rustfmt_edited.py` (PostToolUse) runs rustfmt on edited `.rs` files.
- The kit's in-loop deny list (`migration-kit/templates/settings.json`) is NOT installed yet: the human merges it into `.claude/settings.json` before prompt 03, as the kit requires.

## Skills in this repo

- `code-migration` — the kit's six-step router (paths point at `migration-kit/`).
- `omid-company` (`/co`) — stage runner with context-budget hooks; mode `auto`.
- `writing-plans`, `systematic-debugging`, `verification-before-completion` — process skills.
- `rust-best-practices` (apollographql, MIT), `rust-async-patterns` (wshobson, MIT) — Rust advice; the rulebook wins over them.
