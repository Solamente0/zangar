<!-- omid-company/references/structure.md — precedence ladder, convention discovery, STRUCTURE.md map, pattern/design-system consistency, file headers -->
# Structure and consistency

Contents: [Precedence](#precedence) · [Discover](#discover-conventions) · [STRUCTURE.md](#structuremd) · [One way](#one-way-to-do-each-thing) · [Design system](#design-system) · [File headers](#file-headers)

## Precedence

Highest first. A lower level fills gaps; it never overrides a higher one.

1. The user's instructions in this conversation.
2. Project instructions and rules: `CLAUDE.md`/`AGENTS.md` (nearest to the file wins), `STRUCTURE.md`, contributing/architecture docs, enforced linter/formatter/CI rules.
3. Project skills, then user skills.
4. What the surrounding code already does (neighbour files, the dominant pattern).
5. This skill's defaults.

When two higher levels conflict (docs say A, the code does B), do not pick silently: follow the enforced one (linter/CI), record the conflict in the plan (team) or the note, and tell the user in the final report.

## Discover conventions

Before the first edit in an area, in this order, stopping when the answer is clear:

1. Project instructions and `STRUCTURE.md`.
2. `python3 <skill>/scripts/structure_scan.py` (≤ 60 lines: stacks, layout, naming, tests, lint, CI) when there is no `STRUCTURE.md` or it looks stale.
3. Lint/format/type configs: they are the enforced rules.
4. Two or three neighbour files of the same kind as the one being written: copy their layout, naming, imports, error handling, test style and header style.

New code must look like it was written by the people who wrote its neighbours.

## STRUCTURE.md

The project's single map of "where things go and how they are built". Location: where the project keeps such docs (existing file wins; else `docs/STRUCTURE.md`; else the repo root). Creating it in a project that has none is a `notify` action: propose it in the plan.

Keep it under ~120 lines, facts only, paths not prose:

```
# Structure
## Stacks and entry points        (from structure_scan, corrected by hand)
## Directory map                  (dir — what lives there — what must not)
## Layering and dependencies      (who may import whom)
## Patterns in use                (per concern: the one pattern + a reference file)
## Naming                         (files, symbols, tests, branches)
## Design system                  (tokens, component library, where shared UI lives)
## Tests                          (kinds, locations, commands)
## Commands                       (setup, run, test, lint, build)
## File header style              (per language, one example each)
```

Refresh it at done when a job adds a directory, a pattern, a dependency or a command. Never let it contradict project instructions; link to them instead of repeating.

## One way to do each thing

- Before adding a pattern (state management, data access, error handling, DI, validation, config, logging, API client, test fixture), search for the existing one and use it. A second way needs the user's agreement.
- Put code where the directory map says. No new top-level directory, layer or shared "utils" dump without a plan entry.
- Reuse before writing: search for an existing helper/component/type first.
- Match the neighbours' granularity (file size, function size, module boundaries); do not refactor them in passing.
- Keep public contracts stable (API shapes, events, schemas, CLI flags) unless the plan changes them explicitly.
- Refactors and behaviour changes travel in separate tasks and commits.
- In a multi-repo or monorepo job, each package keeps its own conventions; shared contracts get one owner.

## Design system

For any UI work, find the system before writing markup: tokens (colours, spacing, type, radii), the component library, layout primitives, icon set, text direction and locale rules. Then:

- Use tokens and existing components; no raw colour/spacing literals where tokens exist, no near-duplicate components.
- Extend the system (new token, variant or component) in the system's own location, as its own task.
- Keep states complete: loading, empty, error, disabled, focus. Keep accessibility and direction/locale behaviour equal to neighbouring screens.
- A design-system or UI-rules skill in the session, if present, is the authority; load it at develop for UI tasks.

## File headers

**Rule:** every file created or modified starts with a header comment: the repo-relative path (or module name, as the project does it) and a one-line purpose; optionally one or two lines on non-obvious constraints. Check: `check_headers.py` (run at develop; always on).

- The project's existing header style wins (look at neighbours). The examples below are the default.
- The header goes first **after** anything that must stay first: shebang, encoding line, front matter, `<?php`, `<!DOCTYPE>`, `@charset`, directives such as `'use client'` / `'use strict'`, license banners the project requires.
- Modifying a file that has no header: add one. Keep the purpose line true when the file's role changes. No authors, dates or changelogs in headers (git has them).
- **Skip:** JSON, lockfiles, generated or vendored code, minified or binary files, snapshots, empty files, migrations a tool generated, and formats with no comment syntax.

| Language | Header |
|---|---|
| Python | `"""app/billing/invoice.py — invoice totals and tax rounding."""` (module docstring) |
| JS / TS / JSX / TSX | `// src/lib/http.ts — fetch wrapper: auth header, retry, error mapping` (after `'use client'`) |
| Go | `// Package billing computes invoice totals. (internal/billing/invoice.go)` above `package` |
| Rust | `//! src/billing/mod.rs — invoice totals and tax rounding` |
| Java / Kotlin / C# / Swift / Dart / Scala | `// src/…/InvoiceService.kt — invoice totals and tax rounding` or the project's doc-comment form above the type |
| C / C++ | `/* src/net/socket.c — non-blocking socket wrapper */` |
| PHP | `<?php` then `// app/Services/Invoice.php — invoice totals` |
| Ruby / Shell / Makefile / Dockerfile / YAML / TOML / Terraform | `# deploy/entrypoint.sh — wait for the DB, then start the server` (after the shebang) |
| CSS | `/* styles/tokens.css — design tokens: colour, spacing, type */` |
| SCSS / Less | `// styles/_mixins.scss — breakpoint and focus-ring mixins` |
| SQL | `-- db/reports/monthly.sql — monthly revenue per plan` |
| HTML / XML / Vue / Svelte | `<!-- templates/base.html — page shell: head, nav, footer -->` (after the doctype) |
| Markdown | `<!-- docs/setup.md — local setup steps -->` (after front matter) |
