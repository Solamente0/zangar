# Zangar — Cloning Django in Rust with Claude Code (Complete Playbook)

Prepared 19 December 2026. Source measured: Django **6.1.4** (tag `6.1.4`, commit `839abf0081a9`, released 2 Dec 2026), the current stable release.

---

## 0. Read this first: what "exactly the same" can and cannot mean

A Rust project cannot be *literally* identical to Django, because parts of Django's public interface are Python itself: `settings.py` is a Python module, models are Python classes built by a metaclass, migrations are Python files, `filter(name__icontains="x")` relies on keyword arguments, and third-party Django apps (DRF, Celery integrations, etc.) are Python packages that will never load into a Rust binary.

So the goal has to be written down precisely, or Claude Code will drift. This playbook uses this definition:

> **Behavioral parity.** For the same project definition and the same input, the Rust framework produces the same HTTP responses (status, headers, body), the same SQL, the same database schema and migration behavior, the same rendered templates, the same CLI commands and output, the same settings names and defaults, the same system-check IDs, and the same error messages as Django 6.1.4.

Everything in this document serves one idea: **"don't miss anything" is enforced by a machine-generated inventory and a referee, not by asking the AI to be careful.**

### Size of the job (measured on Django 6.1.4)

| Item | Count |
|---|---|
| Python source files in `django/` | 909 |
| Lines of framework code | 165,717 |
| Public top-level classes / methods on them / functions | 1,928 / 6,885 / 1,086 |
| Test files / lines of tests | 1,999 / 355,949 |
| Test methods (`def test_…`) | ~17,980 |
| Test packages under `tests/` | ~220 |
| Settings in `global_settings.py` | ~150 |
| System check IDs (`admin.E108`, `models.W042`, …) | 294 |
| Model field classes / migration operations | 35 / 33 |
| Locales | 108 |
| Bundled templates / static files (admin, forms, debug pages…) | 126 / 156 |
| Documentation source files | 682 |

Largest areas by lines: `db` 55k (ORM + migrations + 4 database backends), `contrib` 45k (of which GIS 16.5k, admin 10k, auth 6k), `core` 19k, `utils` 11k, `template` 7k, `forms` 6k.

### Honest cost and time expectations

This is a large port. For scale: Anthropic reports the Bun Zig→Rust port (about a million lines) used roughly 5.9 billion input tokens and 690 million output tokens, around **$165,000** at API prices, and says migrations of this type still cost tens to hundreds of thousands of dollars. Django is smaller in source lines but has a much harder judge problem (see §3) because its tests are written in the language being replaced. On a subscription plan instead of API billing it is possible but slow: workflows pause at usage limits and you would be running this for months.

**Recommendation:** do it in milestones (§6) so each one is a usable product on its own. Milestone 1–3 (HTTP + URLs + templates + forms) is realistic for one person. The ORM/migrations and admin are where most of the cost is.

### Legal points

- Django is BSD-3-Clause. A port is a derivative work: keep Django's `LICENSE` text and copyright notice in your repo.
- "Django" is a trademark of the Django Software Foundation. Do not name the project or crates "django-…". The project is named **Zangar** (زنگار, Persian for "rust"); crates are `zangar-*`. On 19 Dec 2026 a crates.io search for "zangar" returned no crates. `rango` was rejected: that crate name and a "Rango web framework" (`rango-core`) already exist. Still to check: GitHub organisation name and a domain. Reserve the `zangar` crate name early by publishing an empty 0.0.1.

---

## 1. Existing Rust projects — look before you build

| Project | What it is | Why it matters |
|---|---|---|
| **Cot** (`cot-rs/cot`) | Django-inspired framework on axum, with ORM, auto-migrations, admin panel | Closest in spirit; shows idiomatic-Rust answers to Django's dynamic features |
| **rustango** (`ujeenet/rustango`) | "Django-shaped" framework: tri-dialect ORM, auto-migrations, auto-admin, signals, template filter/context-processor registration via `inventory` | Most actively closing "Django-parity" gaps; study its registration macros and admin hooks |
| **Reinhardt** (`kent8192/reinhardt-web`) | Django + DRF-inspired, modular crates, `reinhardt-admin startapp` CLI, BSD-3 | Good reference for workspace/crate layout |
| **Loco** | Rails-inspired | Reference for CLI/generators |

None of them is a behavioral clone — they are "inspired by". That is your differentiation, and also a warning: experienced Rust teams chose *not* to clone exactly, because of the gaps in §4. Have Claude Code read both repos during the feasibility step.

---

## 2. Tooling: skills, plugins and Claude Code features to use

### 2.1 The most important one: Anthropic's Code Migration Kit

`https://github.com/anthropics/code-migration-kit-with-claude-code` (Apache-2.0, reference code, not actively maintained).

It contains: 8 paste-ready prompts (`00-feasibility` … `06-post-parity`), a `RULEBOOK.md` template, `inventory.tsv`, a `settings.json` with safety denies, dependency-mapper scripts (including one for **Python**), a queue runner, a build daemon, and a **skill** that walks the six steps. This is the backbone of the whole playbook.

The six steps it implements (plus a prerequisite):

0. **Judge** — build a referee that tests the original and the port on equal terms, and prove it fails on deliberately broken code.
1. **Rulebook, dependency map, gap inventory** — translation rules; file ordering; list of things that need redesign, not translation.
2. **Stress-test the rules** — translate a few files twice, compare, fix the rules, throw the code away.
3. **Translate everything** — implementer → two adversarial reviewers → fixer, in parallel batches. Uncertain spots get `// TODO(port)`.
4. **Compile** — fixer agents work through the compiler error queue.
5. **Run** — smoke tests, crashes grouped by root cause.
6. **Match behavior** — run the judge against both until everything passes.

Core principle from that guide: **you don't fix the code, you fix the process that produced the code.** When a reviewer flags the same mistake twice, add a rule to the rulebook and regenerate the batch.

### 2.2 Claude Code built-in features you will use

| Feature | Use in this project |
|---|---|
| **CLAUDE.md** | Always-loaded project rules: pinned Django version, parity definition, "never edit the judge" |
| **Skills** (`.claude/skills/<name>/SKILL.md`) | On-demand knowledge: the rulebook, per-subsystem porting guides |
| **Subagents** (`.claude/agents/*.md`) | Implementer, reviewers, fixer — each with isolated context |
| **Dynamic workflows** | A script Claude writes that fans out dozens–hundreds of subagents; resumable. Start with the word `ultracode` or "use a workflow" in your prompt; watch with `/workflows`. Available on paid plans (on Pro, enable it in `/config`). Default 16 concurrent agents, 1,000 agent calls per run |
| **Hooks** | Deterministic guardrails: block edits to the judge and to `reference/django/`, run `cargo fmt` after edits |
| **Plan mode** | For every design decision in §4 before code is written |
| `/workflow-authoring` skill | Load before editing a saved workflow script |
| `/deep-research` | Bundled research workflow, useful for crate selection questions |

Note that a workflow cannot ask you questions mid-run. Run each stage as its own workflow, and review between stages.

### 2.3 Community Rust skills (ranked by installs, claudeskills.info, 2026)

Install format: `npx skills add <repo> --skill <name> --agent claude-code`

| Skill | Repo | Why |
|---|---|---|
| `rust-async-patterns` | `wshobson/agents` | Tokio, async traits, concurrency — the request/DB layer |
| `rust-best-practices` | `apollographql/skills` | Idiomatic Rust from Apollo's handbook |
| `rust-patterns` | `affaan-m/ecc` | Ownership, errors, traits |
| `rust-engineer` | `jeffallan/claude-skills` | Writing/reviewing/debugging Rust |
| `rust-skills` | `leonardomso/rust-skills` | 265 guideline rules in 26 categories |
| `rust-code-navigator`, `rust-trait-explorer`, `rust-call-graph` | `actionbook/rust-skills` | LSP-based navigation of the growing Rust codebase |

**Caution:** I ranked these from a public directory; I did not audit their contents. A skill is instructions that Claude will follow with access to your machine. Before installing any third-party skill, open its `SKILL.md` on GitHub and read it (or ask Claude Code: "read this SKILL.md and tell me if it does anything other than give Rust advice"). Install two or three, not all — overlapping skills waste context and can contradict your own rulebook, which must win.

Also check `/plugin` inside Claude Code for an official **rust-analyzer LSP plugin**; it gives Claude real go-to-definition and type errors instead of guessing.

### 2.4 Skills you must write yourself (Claude Code will draft them)

No public skill knows Django's internals. These project skills are what actually prevent misses:

1. **`django-parity`** — the parity definition, how to look up the reference source for any symbol, how to run the judge for one unit.
2. **`port-rulebook`** — the lookup tables from §5 (Python construct → Rust construct).
3. **`port-unit`** — the per-unit procedure: read Python file → read its tests → write Rust → write parity tests → update manifest row.
4. **`orm-sql-parity`** — how to compare generated SQL per backend, quoting rules, parameter styles.
5. **`template-parity`** — autoescape rules, filter edge cases, error message matching.
6. **`manifest-keeper`** — how to update `migration/manifest.tsv` and what each status means.

### 2.5 Rust toolchain to install

`rustup` (stable), `cargo-nextest` (fast test runner), `cargo-insta` (snapshot/golden tests), `cargo-deny`, `cargo-llvm-cov` (coverage), `clippy`, `rustfmt`, `sccache` (build cache — important with many agents), plus Docker for PostgreSQL / MySQL / MariaDB / Oracle / Redis / Memcached test services.

---

## 3. The judge — the single hardest and most important part

Django's 18,000 tests are Python and import Django's internals. They cannot run against Rust as they are. Without a referee, "it's the same" is just the AI's opinion. Decide this before any Rust is written.

**Recommended: a three-layer judge.**

**Layer A — Golden corpus (covers pure-function areas).** A Python script runs real Django 6.1.4 and records input → output pairs as JSON files; Rust tests replay them. Ideal for:
- template rendering (Django's `tests/template_tests` has thousands of template/context/expected triples — extract them mechanically),
- every filter and tag, `utils.*` (text, html, dateformat, numberformat, timesince, http, crypto, signing),
- form field cleaning and widget HTML, validators,
- URL resolving and reversing,
- password hashers and signed cookies (must be **byte-compatible** so an existing Django database and session cookies keep working),
- SQL text for a large set of QuerySet expressions on each backend,
- migration autodetector output for model-state pairs,
- every system check ID and message, every management command's `--help` text.

**Layer B — Differential HTTP harness (covers end-to-end behavior).** A set of sample projects defined twice — once in Django, once in your framework — started side by side. A driver sends the same requests to both and diffs status, headers, body, cookies, and the resulting database rows. Include the admin here.

**Layer C — Schema/data compatibility.** Point both frameworks at the same database. Migrate with one, read with the other, and the reverse. `django_migrations`, `django_content_type`, `auth_permission`, `django_session` tables must be interchangeable.

**Optional Layer D — Python bindings (PyO3).** Expose Rust subsystems to Python and run Django's *own* unmodified tests against them. Very strong referee for self-contained pieces (template engine, `utils`, signing, hashers, URL resolver). Not practical for the model layer.

**Rules for the judge:**
- Prove it works: break the Rust code on purpose and confirm the judge goes red.
- The judge directory and `reference/django/` are read-only to all agents (enforced by a hook, §7.3). The most common failure in AI ports is the agent weakening a test to make it pass.
- Exact error messages are part of parity. Agents tend to give up on "expected failure" tests; the rulebook must say error text is not optional.

---

## 4. Gap inventory — things that need design, not translation

Decide each of these in plan mode, write the decision into the rulebook, then never revisit it mid-port.

| Django (Python) | Problem in Rust | Recommended direction |
|---|---|---|
| `settings.py` Python module | No runtime module import | Typed `Settings` struct with the same ~150 names and defaults, loaded from a Rust `settings.rs` and/or TOML; keep `DJANGO_SETTINGS_MODULE`-style selection |
| `INSTALLED_APPS` dotted strings, `AppConfig`, autodiscovery | No dynamic import | Compile-time app registry (`inventory`/`linkme` crate) keyed by the same app labels |
| Models via metaclass, `_meta` Options API | No metaclasses or runtime reflection | `#[derive(Model)]` proc-macro that generates the full `_meta` equivalent; the admin and migrations depend on this metadata being complete |
| `filter(a__b__icontains=x)`, `Q`, `F` | No kwargs | A `filter!(a__b__icontains = x)` macro that keeps Django's lookup grammar, plus a typed builder underneath |
| Lazy QuerySets, chaining, `prefetch_related`, descriptors for relations | Ownership and async | QuerySet as a cloneable query description; evaluation is explicit `.await` |
| Migration files are Python | Cannot execute | Choose: (a) Rust migration files generated by `makemigrations`, or (b) a data format (RON/JSON) interpreted at runtime. (b) makes `sqlmigrate`/`squashmigrations`/`optimizemigration` far easier |
| `RunPython`, custom operations | Arbitrary code | `RunRust` function pointer registered at compile time |
| Class-based views with mixins and MRO | No inheritance | Traits with default methods + a documented resolution order per generic view |
| Middleware, decorators, signals with weak references | Different idioms | Tower-style layers that preserve Django's ordering and short-circuit semantics; signals with explicit receiver handles |
| Custom template tags/filters written in Python | Cannot load | Rust `Library` registration API with the same `simple_tag` / `inclusion_tag` / `filter` shapes. The template *language* must stay 100% compatible so existing `.html` files work unchanged |
| Jinja2 template backend | Python library | `minijinja` behind the same backend interface |
| Sync + async dual API (`get` / `aget`), `asgiref` | Rust is async-first | Async core; provide both names so ported code reads the same |
| WSGI and ASGI servers | Python protocols | Native hyper server; `runserver` keeps the same flags and output. Document that WSGI/ASGI are not applicable |
| Pickle in cache backends and `queryset_pickle` | Python-only format | Own serialization; document as not interoperable |
| `manage.py shell`, `dbshell` | No REPL | `dbshell` ports directly; `shell` becomes a documented gap or a scripting hook |
| Autoreload | Compiled language | Rebuild-and-restart watcher |
| `gettext`, `.po/.mo`, lazy translation, 108 locales, format files | Python stdlib | Own `.mo` reader; reuse Django's locale files directly; `makemessages`/`compilemessages` must scan Rust sources and templates |
| Python `re` in URL patterns and validators | Rust `regex` has no lookaround/backreferences | `fancy-regex`; add tests for the syntax differences |
| Database backends: SQLite, PostgreSQL, MySQL/MariaDB, Oracle | Django generates all SQL itself | Port the SQL compiler; use Rust crates only as drivers (`rusqlite`, `tokio-postgres`, `mysql_async`, `oracle`). Do not put another ORM underneath — you would lose SQL parity |
| `contrib.gis` (16.5k lines; GEOS, GDAL, PROJ, SpatiaLite, PostGIS) | C library bindings | `geos`, `gdal`, `proj` crates; schedule last |
| `contrib.postgres` (ArrayField, ranges, HStore, full-text search, special indexes) | — | Port after the core ORM is at parity on PostgreSQL |
| Admin (templates, JS, CSS, 10k lines of logic) | Relies on model reflection | Reuse Django's admin templates/static files **unchanged** (BSD allows it); this doubles as a strong test of the template engine |
| Test framework (`TestCase`, `Client`, `override_settings`, fixtures, test runner flags) | It is part of Django's public API too | Port it — users need it, and Layer B needs the test client |
| Third-party Python packages | Not portable | Out of scope; state it clearly in the README |
| Documentation (682 files) | Part of "the same" | Port after code: same structure, Rust examples |

---

## 5. Rulebook starter (translation lookup table)

Claude Code will expand this to a few hundred rules in step 1; these set the direction.

| Python / Django | Rust |
|---|---|
| Module `django/x/y.py` | `crates/zangar-x/src/y.rs` — **same file and symbol names**, so every Rust item can be traced to its origin |
| Exception classes | One `thiserror` enum per module, variants named after the Python exception; message text identical |
| `None` / optional args / kwargs with defaults | `Option<T>`; builder struct with `Default` holding the same default values |
| Duck-typed parameter | Trait, or enum when the set is closed |
| `dict` with meaningful insertion order | `IndexMap` (never `HashMap` where order is visible in output) |
| `str` vs `bytes`, `force_str` | `String` / `Vec<u8>`; lossy decoding rules written out |
| `SafeString`, `mark_safe` | `SafeString` newtype; autoescape decisions by type |
| `datetime`, `timezone`, `zoneinfo` | `jiff` or `chrono` + `chrono-tz`; one choice, everywhere |
| `Decimal` | `rust_decimal` or `bigdecimal` — check precision rules of `DecimalField` |
| `@cached_property`, `lazy()` | `OnceCell` / `LazyLock`; explicit wrapper for lazy strings |
| Class attribute overridden in subclass | Associated const or trait method with default |
| `**kwargs` passthrough to `super()` | Explicit struct composition; no "catch-all" maps |
| `warnings.warn(RemovedInDjango70Warning)` | Port deprecated APIs present in 6.1.4 too, marked `#[deprecated]` |
| Every Python docstring | Rust doc comment, plus `// origin: django/x/y.py::Name` |
| Anything unclear | `// TODO(port): <question>` — never a silent guess |
| Known Django bug | Reproduce it, mark `// BUG(port)`; parity first, fixes later |

Non-negotiables: no `unsafe` without a written reason; no `unwrap()` outside tests; `clippy -D warnings`; every unit has parity tests before its manifest row can become `done`.

---

## 6. Workspace layout and build order

### Crates (mirror Django's packages)

```
zangar/
├─ reference/django/          # Django 6.1.4 checkout, READ-ONLY
├─ judge/                     # golden extractors (Python) + differential harness, READ-ONLY to agents
├─ migration/                 # manifest.tsv, RULEBOOK.md, inventory.tsv, depmap, build outputs
├─ crates/
│  ├─ zangar-utils             # django.utils
│  ├─ zangar-conf              # settings, global defaults, locale formats
│  ├─ zangar-apps              # app registry
│  ├─ zangar-dispatch          # signals
│  ├─ zangar-core              # exceptions, checks, validators, signing, paginator, files, cache, mail, serializers, management
│  ├─ zangar-http              # request/response, cookies, multipart parser
│  ├─ zangar-urls              # resolver, converters, reverse
│  ├─ zangar-middleware
│  ├─ zangar-template          # engine, loaders, built-in tags/filters, templatetags (i18n, l10n, tz, static, cache)
│  ├─ zangar-forms
│  ├─ zangar-db                # models, query, sql compiler, backends, transactions, migrations
│  ├─ zangar-macros            # derive(Model), filter!, etc.
│  ├─ zangar-views             # generic views, decorators, debug pages, static, i18n
│  ├─ zangar-tasks             # tasks framework
│  ├─ zangar-test              # TestCase, Client, runner
│  ├─ zangar-server            # runserver, handlers
│  ├─ zangar-contrib-{auth,contenttypes,sessions,messages,staticfiles,admin,admindocs,
│  │                  sites,flatpages,redirects,sitemaps,syndication,humanize,postgres,gis}
│  └─ zangar                   # umbrella crate re-exporting everything
└─ zangar-cli/                 # `zangar-admin` / manage equivalent
```

### Milestones (each ends with the judge green for that scope)

| # | Scope | Gate |
|---|---|---|
| M0 | Feasibility report, judge skeleton, manifest, rulebook, shakedown | Judge proven to fail on broken code |
| M1 | `utils`, `conf`, `apps`, `dispatch`, core exceptions/signing/validators/checks framework | Layer A goldens 100% for these modules |
| M2 | `http`, `urls`, `middleware` (incl. CSRF, security, CSP, gzip, locale, cache), handlers, server, `runserver` | Layer B: hello-world projects identical |
| M3 | Template engine + all built-in tags/filters, `forms`, i18n/l10n | All extracted `template_tests` and `forms_tests` goldens pass |
| M4 | ORM on SQLite: fields, lookups, expressions, aggregates, functions, relations, transactions, constraints, indexes | SQL goldens + shared-database tests |
| M5 | Migrations: state, autodetector, operations, executor, writer, optimizer; all commands | Layer C both directions |
| M6 | PostgreSQL, MySQL/MariaDB, Oracle backends; introspection, `inspectdb` | SQL goldens per backend |
| M7 | `contenttypes`, `auth`, `sessions`, `messages`, `staticfiles`, cache backends, mail backends, serializers/fixtures, file storage/uploads, tasks | Existing Django DB + cookies work unchanged |
| M8 | Generic views, test framework, remaining management commands (all 25 core + contrib ones), `startproject`/`startapp` templates | CLI help and output diff clean |
| M9 | Admin + admindocs | Layer B on admin, page by page |
| M10 | sites, flatpages, redirects, sitemaps, syndication, humanize, `contrib.postgres` | — |
| M11 | `contrib.gis` | — |
| M12 | Post-parity: burn down `TODO(port)` / `BUG(port)` / `PERF(port)`, docs, benchmarks | Manifest 100% `done` or `waived-with-reason` |

Management commands to account for (6.1.4): check, compilemessages, createcachetable, dbshell, diffsettings, dumpdata, flush, inspectdb, loaddata, makemessages, makemigrations, migrate, optimizemigration, runserver, sendtestemail, shell, showmigrations, sqlflush, sqlmigrate, sqlsequencereset, squashmigrations, startapp, startproject, test, testserver — plus changepassword, createsuperuser, remove_stale_contenttypes, clearsessions, collectstatic, findstatic, ogrinspect.

---

## 7. Step-by-step with Claude Code (copy-paste)

Run on Linux, macOS, or WSL on Windows. Each block has an undo line.

### 7.1 One-time setup

```bash
# Rust toolchain
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
source "$HOME/.cargo/env"
rustup component add clippy rustfmt
cargo install cargo-nextest cargo-insta cargo-deny cargo-llvm-cov sccache --locked
# undo: rustup self uninstall
```

```bash
# Project folder with pinned Django reference and the migration kit
mkdir -p ~/zangar && cd ~/zangar && git init
git clone --depth 1 --branch 6.1.4 https://github.com/django/django.git reference/django
git clone https://github.com/anthropics/code-migration-kit-with-claude-code.git migration-kit
cp migration-kit/CLAUDE.md ./CLAUDE.md
mkdir -p ~/.claude/skills && cp -r migration-kit/skill ~/.claude/skills/code-migration
python3 -m venv .venv && .venv/bin/pip install "Django==6.1.4"
# undo: cd ~ && rm -rf ~/zangar ~/.claude/skills/code-migration
```

After copying the skill, open `~/.claude/skills/code-migration/SKILL.md` and replace `[kit path]` with `~/zangar/migration-kit` (or ask Claude Code to do it).

```bash
# Optional community skills (read each SKILL.md on GitHub first)
cd ~/zangar
npx skills add apollographql/skills --skill rust-best-practices --agent claude-code
npx skills add wshobson/agents --skill rust-async-patterns --agent claude-code
# undo: delete the matching folders under ~/zangar/.claude/skills/
```

### 7.2 Append this to `CLAUDE.md`

```markdown
## Project: behavioral port of Django 6.1.4 to Rust (project name: Zangar)

- Reference source: `reference/django/` at tag 6.1.4. It is the specification. READ-ONLY.
- Parity definition: same HTTP responses, SQL, schema/migration behavior, template output,
  CLI output, setting names/defaults, check IDs and error messages as Django 6.1.4.
- `judge/` is READ-ONLY for implementers and fixers. Never edit, skip, or weaken a judge test.
  If a judge test looks wrong, write the reason in `migration/judge-disputes.md` and stop.
- `migration/RULEBOOK.md` wins over any skill or habit. If a rule is missing, propose it; do not improvise.
- File and symbol names mirror Django. Every Rust item carries `// origin: <python path>::<name>`.
- Unknowns become `// TODO(port): ...`. Reproduced Django bugs become `// BUG(port): ...`.
- A unit is `done` in `migration/manifest.tsv` only when its parity tests pass in the judge.
- No new dependencies without adding them to `migration/DEPENDENCIES.md` with a reason.
- Do not use the name "Django" for crates, binaries or branding.
```

### 7.3 Guardrail hook (blocks edits to the reference and the judge)

Ask Claude Code — it will write the correct current syntax for your version:

```text
Create a PreToolUse hook in .claude/settings.json that blocks any Edit or Write to paths under
reference/ or judge/, and a PostToolUse hook that runs `cargo fmt` on edited .rs files.
Then show me how to temporarily lift the judge block for sessions where I am building the judge.
Merge these with migration-kit/templates/settings.json rather than replacing it.
```

### 7.4 Prompts, in order (one session/stage each; review between stages)

**Stage 0 — Feasibility.** Paste `migration-kit/prompts/00-feasibility.md` with placeholders filled (source: `reference/django/django`, target language: Rust), then add:

```text
Also read the public repos cot-rs/cot, kent8192/reinhardt-web and ujeenet/rustango and report which of their design
answers we should adopt for the gap list in section 4 of django-rust-clone-guide.md.
Give a go/no-go per milestone M1–M12 with token-cost estimates.
```

**Stage 0b — Judge.** Paste `prompts/00b-judge-setup.md`, then add:

```text
Build the three-layer judge described in section 3 of django-rust-clone-guide.md.
Start with Layer A: write Python extractors under judge/extract/ that run Django 6.1.4 from .venv and
emit golden JSON for template_tests, utils_tests, forms_tests, urlpatterns, signing, auth hashers and
check messages. Report how many of the ~17,980 upstream test methods each layer can cover, and list
every test package under reference/django/tests/ with the layer assigned to it. No package may be unassigned.
Then demonstrate the judge failing on a deliberately wrong implementation.
```

**Stage 1 — Inventory, map, rulebook.** Paste `prompts/01` and `02`, then add:

```text
Generate migration/manifest.tsv mechanically with a script (Python ast), not by reading files yourself.
One row per: module, public class, public method, public function, setting, management command and each
of its options, template tag, template filter, model field, form field, widget, lookup, DB function,
migration operation, middleware, system check ID, signal, bundled template, static file, locale.
Columns: kind, origin_path, name, milestone, target_crate, target_path, status, judge_layer, notes.
Print totals per kind and compare with: 909 modules, 1,928 classes, 6,885 methods, 1,086 functions,
294 check IDs. Explain any difference.
```

**Stage 2 — Shakedown.** Paste `prompts/03`. Use `django/utils/text.py`, `django/utils/html.py`, `django/core/signing.py`, `django/urls/converters.py` as the pilot files. Output is rulebook amendments only; the pilot code is deleted.

**Stage 3–6 — per milestone.** For each milestone M1…M11, paste `prompts/04` then `05`, scoped like this:

```text
ultracode: run translation for milestone M3 only (rows in migration/manifest.tsv where milestone = M3),
in dependency order from the depmap. Per unit: one implementer on Sonnet, two adversarial reviewers and
the fixer on the strongest model. Reviewers must cite the rulebook rule for every finding and must open
the Python origin and its upstream tests. Run a small slice of 10 units first and show me the cost
before continuing.
```

Then:

```text
ultracode: run the judge for milestone M3 against Django and zangar. Group failures by root cause.
For any root cause that hits more than 3 units, propose a rulebook amendment and regenerate those
units instead of patching them one by one. Stop when the judge is green or two rounds make no progress,
and write the remaining failures to migration/M3-open.md.
```

**Stage 7 — Post-parity.** Paste `prompts/06-post-parity.md`.

### 7.5 Cost control

- Smaller model for implementers, strongest model for the rulebook, reviewers and root-cause analysis (this is what Anthropic's own migrations did).
- Always run a 10-unit slice first; stop a run from `/workflows` with `x`, resume with `p`.
- Set the workflow size guideline in `/config` and raise it deliberately, not by default.
- `sccache` plus a single build daemon (from the kit) so 16 agents do not each run a full `cargo build`.
- Commit after every green gate; one git branch per milestone.

---

## 8. "Nothing missed" — the completeness checks

Run these as gates, not as hopes. Each one is a script Claude Code writes once and CI runs forever.

1. **Manifest coverage**: zero rows with status other than `done` or `waived` (waived requires a reason and your sign-off, e.g. WSGI, pickle).
2. **Origin coverage**: every public Python symbol in `reference/django/django` is referenced by an `// origin:` comment in Rust. A script diffs the two lists.
3. **Upstream test coverage**: every test package under `reference/django/tests/` is mapped to a judge layer, and the count of covered test methods is reported per package.
4. **Settings**: every name in `global_settings.py` exists with the identical default.
5. **Checks**: all 294 check IDs are emitted under the same conditions with the same message text.
6. **CLI**: `--help` output of every command and its options matches.
7. **Templates/static**: the 126 bundled templates and 156 static files are present byte-for-byte and render identically.
8. **Locales**: all 108 load; format files give the same date/number output.
9. **Data compatibility**: Layer C passes on all four databases; password hashes and session/signed cookies created by Django validate in zangar and the reverse.
10. **Marker count**: number of `TODO(port)` and `BUG(port)` is tracked per milestone and reaches zero or is waived.
11. **Release notes diff**: read `docs/releases/6.0.txt` and `6.1.txt` and confirm each listed feature has a manifest row (catches new things such as the tasks framework, CSP middleware, composite primary keys, template partials).
12. **Fresh-eyes audit**: a workflow with agents that have never seen the port picks random Django docs pages and tries to follow them in zangar, reporting anything that does not exist.

### Keeping up with Django

Django 6.2 LTS is scheduled for April 2027, and security releases arrive roughly monthly (6.1.4 itself fixed seven). Plan a recurring task: diff the new tag against the pinned one, regenerate the manifest, and port only the changed rows. Security fixes in upstream usually apply to a faithful port as well — treat them as urgent.

---

## 9. Biggest risks, in order

1. **No trustworthy judge** → the project produces plausible code that is not equivalent. Do not start translation before Stage 0b is proven.
2. **Model/metadata design wrong** → admin, forms, migrations and serializers all need rework. Prototype `derive(Model)` against the admin's needs before mass translation.
3. **Agents editing tests or the reference** → hooks, not instructions.
4. **Drift from "exact" to "idiomatic"** → reviewers must compare against Python origin, not against taste.
5. **Cost run-away** → slices first, milestones, per-stage model choice.
6. **Scope** → GIS and Oracle are large and rarely needed. Decide early whether they are in v1; if not, mark them `waived` openly rather than leaving them silently missing.

---

## Sources

- Django 6.1.4 source tree, tag `6.1.4`: https://github.com/django/django (all counts in this document were measured from it)
- Django 6.1.4 release notes: https://docs.djangoproject.com/en/stable/releases/6.1.4
- Django annual release cycle / 6.2 LTS schedule: https://www.djangoproject.com/weblog/2026/aug/10/annual-release-cycle/
- How Anthropic runs large-scale code migrations with Claude Code: https://claude.com/blog/ai-code-migration
- Code migration kit: https://github.com/anthropics/code-migration-kit-with-claude-code
- Dynamic workflows docs: https://code.claude.com/docs/en/workflows.md
- Claude Code skills docs: https://code.claude.com/docs/en/skills
- Claude Code features overview: https://code.claude.com/docs/en/features-overview
- Rust skills ranking: https://claudeskills.info/best/rust-skills/
- Cot: https://github.com/cot-rs/cot
- Reinhardt: https://docs.rs/reinhardt-web
- rustango: https://docs.rs/rustango
