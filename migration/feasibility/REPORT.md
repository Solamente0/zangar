<!-- migration/feasibility/REPORT.md — Stage 0 feasibility report for porting Django 6.1.4 to Rust (Zangar); ends at the sign-off gate -->
# Zangar — Stage 0 feasibility report

- Date: 2026-12-19 · Source: `reference/django` at tag 6.1.4, commit `839abf0081a9` · Target: Rust (rustc/cargo 1.97.0)
- Prompt: `migration-kit/prompts/00-feasibility.md`, plus the guide's Stage 0 addendum (prior-art adoption, go/no-go per milestone).
- Evidence files: [`api-census.tsv`](api-census.tsv), [`test-census.tsv`](test-census.tsv), [`prior-art.md`](prior-art.md). The scripts in [`scripts/`](scripts/) regenerate the two census files in under 20 s.

## The six steps (index)

1. **Create the map and the rules.** Dependency map, gap inventory and rulebook, so every translation question is decided once.
2. **Stress-test the rules.** Bakeoff and pilot on a few hard files. Only rule changes survive.
3. **Translate everything.** Implementer, two adversarial reviewers and a fixer per unit, over a queue on disk.
4. **Compile.** A survey build turns errors into a machine queue. Fixers work without compiler access.
5. **Run it.** Hello world, then smoke tests.
6. **Match behavior.** The judge runs against old and new code until the parity gate passes.

## Case for leaving

This is not a team leaving a codebase it owns. Django stays upstream, healthy and maintained. The case is about the product: a framework that behaves like Django and ships as one Rust binary. The pressure points in the code that a Rust port would remove or change are these:

- **Runtime dynamism is the public interface.** Settings are loaded with `importlib.import_module` (`django/conf/__init__.py:253`). Apps are loaded with `import_module` (`django/apps/config.py:111`). There are 91 `import_module`/`import_string` call sites across `django/`. All of this becomes compile-time registration in Rust.
- **The sync/async split.** Django keeps two APIs, such as `get`/`aget`, with `asgiref` bridging them. Rust can be async-first (guide §4).
- **Deploying the framework itself.** Python, venvs and WSGI/ASGI servers versus a single binary. This is an assumption about why users would want the product; nothing in the repo can measure it.

**Honest counterweight:** nothing in the source is broken. Every benefit above is a product bet, and the port must reproduce Django's behaviour, including its bugs (`BUG(port)`).

## Three calls

### 1. Structure-preserving or redesign? → **Hybrid.**

- **Most modules translate file for file:** `utils`, `template`, `forms`, `http`, `urls`, `middleware`, `core/signing`, `core/validators`. These are about 52k of the 166k lines (M1–M3 in `api-census.tsv`).
- **Redesign where Django relies on Python itself:**
  - the model metaclass: `ModelBase` at `django/db/models/base.py:95`, and `Options` (`_meta`) at `django/db/models/options.py:90`;
  - keyword-argument lookups: `QuerySet.filter(self, *args, **kwargs)` at `django/db/models/query.py:1695`. There are 1,274 `**kwargs` signatures across `django/`;
  - migrations stored as Python files (`MigrationWriter`, `django/db/migrations/writer.py:118`);
  - the settings module and the app registry.

That is 10 `metaclass=` sites in all, and they carry the whole model layer.

**Consequence:** the kit's bakeoff (Step 2) is valid only for the structure-preserving part. For `db/models`, `db/migrations`, `conf` and `apps`, use adversarial design-doc review instead, plus a throwaway prototype of `derive(Model)` checked against what the admin needs (guide §9, risk 2).

**Committed line:** hybrid. Redesign is forced by `django/db/models/base.py`, `django/db/models/options.py`, `django/db/models/query.py`, `django/db/migrations/writer.py`, `django/conf/__init__.py` and `django/apps/config.py`. Everything else is structure-preserving.

### 2. What does verification cost? → **Cheap on the Python side, unknown on the Rust side.**

- **Python baseline:** Python has no build step. Byte-compiling all 909 modules in memory took **0.63 s** on this 4-core container (command under "Ran" below). The source checks itself at runtime, so the real referee is the judge, not a compiler.
- **Rust target (assumption):**
  - The full workspace would be roughly 150–300k lines across about 30 crates.
  - The scaling assumption is that `cargo check` time grows with how deep the crates depend on each other, not with total lines, and that a clean `cargo check` of the workspace takes a few minutes on 4 cores.
  - A full test build is slower still, because proc-macros like `derive(Model)` and generics in the ORM push the time up.
  - That makes the compiler an expensive referee, so it stays out of the translation loop (kit Step 4). A per-crate `cargo check` may come back into the loop for leaf crates. The human decides that at the Step 3 gate.

**Committed line:** the compiler is expensive and stays out of the Step 3 loop, based on the crate plan in guide §6 (`zangar-db`, `zangar-macros`). It has not been measured yet, because no Rust code exists.

### 3. Do the tests survive? → **No. Build the judge first.**

Every one of the 18,045 test methods in 215 packages (`test-census.tsv`) imports Django, so none runs against Rust unchanged. Their behaviour can still be turned into cases for the judge. The heuristic classes, where the first match wins, are:

| class | methods | share | judge layer |
|---|---|---|---|
| pure input→output on the public API | 6,571 | 36.4% | A (golden corpus) or D (PyO3) |
| template `@setup` data | 966 | 5.4% | A, extracted mechanically |
| http (client / RequestFactory) | 1,497 | 8.3% | B (differential HTTP) |
| db (TestCase / TransactionTestCase) | 7,567 | 41.9% | A-sql and C, after the ORM exists |
| internal (mock/patch or private attributes) | 1,444 | 8.0% | not judge material: record what they guard |

**Caveats:**
- About 792 test methods sit in the 15 Selenium files. Those are browser-level, and the heuristic files them under pure/http.
- `db` mixes real SQL behaviour with tests that just happen to run on `TestCase`.

Prompt 00b does the authoritative classification.

**Portable examples:**
- `tests/signing/tests.py:133` `test_dumps_loads` (all 20 signing tests are pure);
- `tests/utils_tests/test_html.py:424` `test_urlize`;
- `tests/template_tests/filter_tests/test_add.py:16` `test_add01` (`@setup` data).

**Internal-bound examples:**
- `tests/check_framework/test_database.py:13` `test_database_checks_called` (patches `BaseDatabaseValidation.check`);
- `tests/cache/tests.py:1333` (patches `django.db.backends.utils.CursorWrapper`);
- `tests/model_meta/tests.py:229` (pops `_meta.__dict__` cache entries).

**Committed line:** too little survives as-is to judge the port. Building the judge (`prompts/00b-judge-setup.md`) is a required task before Step 1, as shown by `tests/check_framework/test_database.py`, `tests/cache/tests.py` and `tests/model_meta/tests.py`.

**Parity scenarios to seed 00b:**
- template render goldens from `tests/template_tests` (969 `@setup` sites);
- `utils.text`/`html`/`dateformat`/`numberformat` goldens;
- byte-identical `signing.dumps`/`loads` and password hashes;
- URL reverse and resolve tables from `tests/urlpatterns_reverse`;
- check ID and message tables from `tests/check_framework` (211 methods);
- form field `clean` and widget HTML from `tests/forms_tests` (838 methods, 798 pure);
- one hello-world project served by both Django and Zangar and diffed byte for byte.

## The six steps for this repo

All six run per milestone (guide §6). One unit means one Django module: 909 in total, 165,717 lines, an average of 182 lines.

| Step | Concretely here | Kit prompt | Units |
|---|---|---|---|
| 0b judge | Python extractors under `judge/extract/` run Django from `.venv` and emit JSON goldens. Then a Layer B harness, then Layer C. Proven red on mutated code. | `prompts/00b-judge-setup.md` | 215 test packages |
| 1 map+rules | `scripts/depmap_python.py` on `reference/django/django`. `make_manifest.py`, extended to emit the guide §7.4 row kinds (settings, check IDs, tags, filters, commands…). `migration/RULEBOOK.md` from guide §5. Gap inventory from guide §4 plus `prior-art.md`. | `prompts/01`, `prompts/02` | 909 modules, about 9.9k public symbols |
| 2 stress test | Bakeoff on `utils/text.py`, `utils/html.py`, `core/signing.py`, `urls/converters.py` (guide §7.4). Design-doc review for models, migrations, settings and apps. | `prompts/03` | 4 files + 1 design doc |
| 3 translate | One workflow per milestone, starting with a 10-unit slice | `prompts/04` | M1: 253 modules … M11: 128 |
| 4 compile | `scripts/build_daemon.sh` running `cargo check --workspace` | `prompts/05` | the error queue |
| 5 run | `zangar-admin startproject` plus `runserver` hello world, diffed against Django | — | 1 project |
| 6 match | The judge for that milestone, red to green. `prompts/06` after M12. | `prompts/06` | scenarios per milestone |

## Cost & duration

**Drivers:** units × review topology × referee price.

- Review topology is 4 agent runs per unit: implementer, two reviewers, fixer.
- Per-run input is assumed at 0.15–0.6 M tokens, covering the module, its tests, the rulebook and tool loops. That puts translation at **3–13 M tokens per 1,000 Python lines**.
- Judge construction, compile fixing and Step 6 burn-down are assumed to add 2–3× on top.

Output tokens run at roughly 5–12% of input.

| Milestone | Python lines (`api-census.tsv`) | Input-token band |
|---|---|---|
| 0b judge (A + B skeleton) | 18,045 test methods | 0.2–1 B |
| M1 utils/conf/apps/dispatch/core | 18,549 | 0.2–0.7 B |
| M2 http/urls/middleware/server | 6,692 | 0.07–0.3 B |
| M3 template/forms/i18n | 15,494 | 0.15–0.6 B |
| M4 ORM + SQLite | 39,593 | 0.4–1.6 B |
| M5 migrations | 9,740 | 0.1–0.4 B |
| M6 PostgreSQL/MySQL/Oracle | 7,687 | 0.08–0.3 B |
| M7 auth/sessions/cache/mail/… | 20,807 | 0.2–0.8 B |
| M8 views/test/commands | 14,360 | 0.15–0.6 B |
| M9 admin + admindocs | 11,076 | 0.1–0.45 B |
| M10 small contribs + postgres | 5,342 | 0.05–0.2 B |
| M11 GIS | 16,377 | 0.15–0.65 B |
| **Total** | **165,717** | **about 2–8 B input tokens** |

This is order-of-magnitude only. In money it falls in the guide's own range of tens to low hundreds of thousands of dollars at API prices; the exact number is unknown. Two things push it up:

- the per-unit band in practice (measure it on the 10-unit slice);
- how many Step 6 rounds the ORM needs.

**Wall clock (assumption):**
- 0b: 1–3 weeks;
- M1–M3: 3–8 weeks together;
- M4–M6: 2–4 months;
- M7–M9: 2–3 months;
- M10–M11: 1–2 months.

On a subscription plan, every stretch gets longer when usage limits pause the workflows.

**Your active attention:** about 1–2 hours per gate. There are roughly 4 gates per milestone (rulebook, slice, translation, judge), so about 50 gates in all.

## Model plan (your decision at this gate)

| Phase | Recommended tier | Why |
|---|---|---|
| Rulebook, amendments, `derive(Model)` design, root-cause analysis | largest tier | done once; every error spreads into every unit |
| Judge extractors and their adversarial review | largest | a weak judge makes every later verdict worthless |
| Adversarial reviewers | largest for M4–M6 and M9; mid tier for M1–M3, M7, M8, M10 | gap complexity is highest in the ORM and admin |
| Translation implementers | mid tier | high volume; two reviewers and the judge stand behind them |
| Fixers (compile and parity queues) | mid | the compiler and the judge are the real referees |
| Wide searches, census and manifest checks | small tier or scripts | mechanical work |

## Prior art (from `prior-art.md`)

Surveyed: cot `86c54387da70`, reinhardt-web `e38e3ae46c44`, rustango `4261cf181b4d`.

**Adopt:**
- rustango's string lookup grammar (`"author__name__icontains"`), its `Q` operators, its `_meta`-like schema (rich enough for admin, forms and migrations) and its named data-migration callbacks (the `RunRust` model);
- reinhardt's management-command layout, which is the closest to Django's CLI.

**Avoid:**
- template engines outside Django's language: askama in cot; tera in rustango and reinhardt;
- SQL builders outside Django's compiler: sea-query in cot;
- table/column-level migration operations, as in reinhardt;
- renamed settings or changed defaults: reinhardt defaults `debug` to true;
- opt-in signals, as in rustango.

None of the three has Django's system-check IDs. Zangar therefore writes its own template engine, SQL compiler and checks registry, as the guide already plans.

## Go / no-go per milestone

| # | Verdict | Condition |
|---|---|---|
| M1 | **go** | after 0b and Step 1–2 gates |
| M2 | **go** | — |
| M3 | **go** | own DTL engine (prior art confirms none exists) |
| M4 | **conditional** | `derive(Model)` prototype must feed an admin changelist and the autodetector; SQL goldens on SQLite first |
| M5 | **conditional** | on M4; pick the data-file migration format (guide §4 option b) |
| M6 | **go for PostgreSQL** after M4; **later** for MySQL/MariaDB; **decide** on Oracle (waive candidate) | Docker services for the judge |
| M7 | **go** after M4 | hashers, sessions and signed cookies byte-compatible (Layer A + C) |
| M8 | **go** after M4 | CLI `--help` diffs |
| M9 | **conditional** | on M4's `_meta` completeness; reuse Django admin templates/static unchanged |
| M10 | **later** | `contrib.postgres` after M6 |
| M11 | **don't for v1** | GIS: 16,377 lines of C-library bindings; waive openly unless you need it |

## Verdict

**Go, staged:** build the judge (0b) now, then M1–M3. M4 onward is conditional on the `derive(Model)` prototype, and M11 (GIS) is out of v1.

**The single fact that would change this:** how much of the 18,045 upstream test methods a mechanical extractor can turn into goldens. If it is well under about 30%, the judge costs more than the port and the plan should shrink to M1–M3 as a "Django-compatible template, forms and HTTP layer". The repo can't tell us this.

**How to check it in under a day:** write the Layer A extractor for `tests/template_tests` (969 `@setup` sites) and `tests/utils_tests`, run it against Django 6.1.4 from `.venv`, and count the cases emitted versus the methods present.

## What I read and ran

- **Read:**
  - `docs/zangar-guide.md`;
  - `migration-kit/README.md`, `CLAUDE.md`, `skill/SKILL.md`, `prompts/00-feasibility.md`, `prompts/00b-judge-setup.md`, `templates/settings.json`, `templates/settings.README.md`;
  - the Django files cited above.
- **Ran:**
  - `python3 migration/feasibility/scripts/census_api.py` (0.6 s);
  - `python3 migration/feasibility/scripts/census_tests.py` (17 s);
  - an in-memory `compile()` of all 909 modules (0.63 s);
  - the counts in `find`/`grep`/`wc` for the guide's size table.
- **Not run:** Django's test suite, any Rust build.
- **Delegated:** the prior-art survey to one subagent; the report is `prior-art.md`.

**Guide table check.** These match `reference/django` exactly:
- 909 modules and 165,717 lines;
- 1,928 classes, 1,086 functions and 150 settings;
- 1,999 test files and 355,949 test lines;
- 682 docs files.

These are close, and the gap comes from how they are counted:
- methods: 6,883 vs 6,885;
- test methods: 17,983 `def test_` vs 18,045 by AST;
- test packages: 215 vs about 220;
- locales: 107 directories plus `__init__.py` = 108;
- check IDs: 292–305 by grep vs 294;
- bundled templates: 121 vs 126 and static files: 138 vs 156 (by extension filter).

The exact lists come from the Step 1 manifest.

---
**Gate:** Stage 0 stops here. Nothing in 0b starts until you sign off the verdict, the model plan and the M11/Oracle scope decisions.

## Gate decisions (2026-12-19)

The owner delegated the gate ("do whatever you know is right"), so the report's own recommendations are adopted:

- Verdict and model plan: accepted. Stage 0b (judge) may start.
- M11 `contrib.gis`: **waived for v1** (manifest status `waived`, reason: scope).
- Oracle backend: **deferred**, decided again at the M6 gate; MySQL/MariaDB later; PostgreSQL first.
- Repository is public: Zangar is licensed BSD-3-Clause (`LICENSE`), Django's notice kept in `LICENSE-DJANGO`.
