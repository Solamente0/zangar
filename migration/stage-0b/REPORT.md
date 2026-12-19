<!-- migration/stage-0b/REPORT.md — Stage 0b gate report: the Layer A judge, its validation and its review -->
# Stage 0b — judge setup: gate report (2026-12-19)

Kit prompt `migration-kit/prompts/00b-judge-setup.md`, guide §3 and §7.4. **Gate: nothing in
Step 1 starts until the owner signs off that the judge is real.** `judge/SEALED` is not created;
the owner commits it at sign-off.

## What was built

Layer A (golden corpus) for **`template_tests` and `utils_tests`**, under `judge/`
(design and protocol: `judge/README.md`):

- Goldens are **recorded from Django's own tests**, run unmodified, at two seams:
  `Engine.render_to_string` and public functions of 20 `django.utils` modules plus
  `django.template.defaultfilters`. Each case holds the full input, ambient state and the exact
  answer: output text, a type-exact value, or exception type plus exact message, plus warnings.
- 4107 cases (2999 template, 1108 call), 4.2 MB. Tiers: builtin 2964, environment 591,
  fixture-library 552 (an engine that registers a test-suite tag library is fixture-library
  even when no template loads it).
- The driver protocol (stdin/stdout JSON) is what the Zangar driver will implement. The
  reference driver is real Django.

**Not built:**
- Layer B (differential HTTP), Layer C (shared database), Layer D (PyO3).
- Layer A extractors for forms, URLs, signing, hashers and check messages.
- Clock injection: cases that read the clock are dropped, so the `now` tag and argument-less
  `timesince` are uncovered.

## Portable vs internal-bound (receipt: `judge/reports/layer-a-tests.tsv`, column 5)

Counted over the upstream tests that ran (2262; the AST census counts 2174 methods, and
inherited tests run once per subclass).

| coverage | template_tests | utils_tests | total |
|---|---|---|---|
| full-builtin (nothing outside the case) | 647 | 194 | **841** |
| full-fixture-library | 150 | 0 | 150 |
| full-environment | 128 | 1 | 129 |
| partial (some records dropped, or the source scan found unseen checks) | 72 | 65 | 137 |
| none (no recorded call: class/method behavior, other render paths) | 451 | 369 | 820 |
| none-unencodable (every record dropped) | 100 | 49 | 149 |
| not run (1 inherited failure as root, 35 skips) | 15 | 21 | 36 |

Recount: `awk -F'\t' 'NR>1{print $5}' judge/reports/layer-a-tests.tsv | sort | uniq -c`.

**The verdict-changing number** (Stage 0 report: "well under about 30% → shrink the plan")
is measured over **all 18,045 upstream test methods**, not over the two packages built here:

- Measured so far: **841 of 18,045 ≈ 5%** fully covered with nothing outside the case
  (1,120 ≈ 6% counting every tier). Within the two packages it is 841 of 2262 (37%).
- Projection if every Layer A package covers as well as these two: about 15–20% of all
  methods (Layer A holds 7,262 methods).
- **So the threshold is unanswered.** Layer A alone cannot reach it; it is decided by the SQL
  goldens and by Layers B and C, which are not built.
- "Full" is conservative: it needs every record kept **and** a clean source scan
  (`judge/extract/scan_tests.py`).

All 215 upstream test packages are **assigned** a layer in `judge/coverage/packages.tsv`; none
is unassigned (the script fails otherwise). Assigned is not covered: only part of two Layer A
packages is covered today.

| Layer (assigned, not covered) | Packages | Methods |

| Layer | Packages | Methods |
|---|---|---|
| A | 61 | 7262 |
| B | 18 | 1649 |
| C | 122 | 8316 |
| D | 7 | 152 |
| waived (`gis_tests`) | 1 | 666 |
| no test methods | 6 | 0 |

## Validation (`judge/reports/validation.md`, `judge/validate.py`)

**Clean runs on real Django.** All must pass, because a case may not depend on what ran before it:

| run | result |
|---|---|
| sorted by id | 4107/4107 |
| reverse order | 4107/4107 |
| shuffled | 4107/4107 |
| template_tests only | 2999/2999 |
| utils_tests only | 1108/1108 |

**Deliberate breakages.** All 12 were caught:

| breakage | cases failed |
|---|---|
| escaping drops `'` | 22 |
| slugify keeps case | 2 |
| `{% if > %}` behaves as `>=` | 3 |
| "Invalid block tag" message changed | 9 |
| `string_if_invalid` changed (only visible when set) | 26 |
| `\|default` wrong condition | 11 |
| `parse_date` error path dropped | 1 |
| `D` date format lower-cased | 1 |
| `mark_safe` returns the wrong type | 36 |
| `force_grouping` ignored | 14 |
| deprecation warning missing | 3 |
| warm cached loader serves a stale template | 2264 |

The `parse_date` and `D` breakages are each caught by a single case: coverage there is thin.

**Other checks.**
- **Recorder transparency** (`judge/reports/recorder-outcomes.md`): 2262 tests, 0 outcome
  differences with and without recorders.
- **Determinism:** goldens built from recording runs 1+2 and 2+3 are byte-identical. This holds
  for rebuilds on the same day; recording on another day may drop or add date-dependent cases.
- **Date rollover:** replaying all goldens with the clock moved ahead (`faketime '+3 days'`,
  `'+13 days'`, `'+400 days'`) passes every case each time (re-checked after the resample
  fixes: 4107/4107 at `+400 days`).
- **Dropped cases:** every dropped case is listed in `judge/goldens/not-emitted.tsv` with its
  reason (282 rows).

## Adversarial review

Two reviewers ran in separate contexts on disjoint batches (templates; utils and filter calls),
read-only, reading the code and goldens rather than my conclusions.

- Before fixes: **12 of 37** and **14 of 35** sampled "full" tests were over-claimed.
- All findings below were confirmed against the upstream test source.

| # | Finding | Disposition |
|---|---|---|
| 1 | Replay depended on case order: the process `TZ` was left by earlier cases, and cache-tag cases relied on cache entries left by others | **Fixed.** Per-case reset of caches and process TZ; `process_tz` recorded; goldens kept only if they pass in two orders; validation runs five orders/subsets |
| 2 | Goldens recorded under `mock.patch`, or reading the clock, survived by coincidence (`parse_http_date` 2-digit years, `timesince` of today, urlize caching) | **Fixed.** A profiling probe drops calls that touch a mock, read the clock or use randomness (62 records) |
| 3 | Warnings not compared (`test_double_dot_lookup`, urlize HTTPS warning) | **Fixed.** Warnings are part of every answer; new mutant proves it |
| 4 | `@setup`'s warm (cached) render merged into the cold one | **Fixed.** `repeat: 2` cases are rendered twice with one engine; cold and warm answers are kept separately (2509 cases); new mutant proves it |
| 5 | Helper calls inside fixture tag libraries were credited to the test (`test_custom`: 10 tests) | **Fixed.** `templatetags/` frames are not test frames; those tests are now `none` |
| 6 | Shipped libraries passed via `libraries=` were tiered fixture-library | **Fixed.** Tiered environment |
| 7 | "Full" meant "nothing dropped", not "every assertion captured" | **Fixed.** Full also needs a clean source scan; the reviewers' over-claimed tests are now partial or none, except finding 9 |
| 8 | Generator raising mid-iteration lost the record; records outside a test vanished; OrderedDict and unnamed UTC offsets collapsed; call inputs kept absolute paths | **Fixed** |
| 9 | Python object protocol not visible, e.g. `str(mark_safe(x))` keeps its type (`test_mark_safe_str`) | **Fixed in the resample.** Such tests are now partial (`operator`); the behavior itself is still not a golden |
| 10 | Template output type (SafeString vs str), exception args/cause, execution time not compared | **Open (accepted).** Listed in `judge/README.md` as known limits |
| 11 | "Builtin" cases depend on `environment.json` settings and the `en` locale formats | **Accepted.** The Zangar driver must load `environment.json`; locale data is part of the port |
| 12 | Error text raised by the Python interpreter itself (e.g. `TypeError` wording) is CPython 3.13's | **Open, decide before sealing** (see the resample): keep exact match, or compare type only for interpreter-origin messages |

**Resample after the fixes.** One fresh read-only reviewer checked 25 "full-builtin" tests
not reviewed before (15 template, 10 utils, seeded random draw), and four suspected gaps.

- Reviewer verdict: **fail**. **1 of 25 over-claimed** (`test_make_aware_zoneinfo_non_existent`:
  it asserts UTC offsets, which the encoding did not keep); before the fixes, 26 of 72 were
  over-claimed. The sample was drawn from the old set of 951; the new set of 841 and this
  round's fixes have not been reviewed.
- Confirmed and **fixed**:
  - aware `$datetime`/`$time` now carry `offset` (`utcoffset()`), so zone gaps and folds must
    resolve as Python's zoneinfo does;
  - the scanner flags `operator`: an operator, comparison or `str`/`type`/`isinstance`/`len`-style
    builtin applied to a recorded result (14 tests moved to partial, among them
    `test_mark_safe_str` and both `make_aware` zone tests, which closes finding 9's over-claim);
  - `patch(new=...)` and `patch.dict` are now counted while in force, so a call recorded under
    them is dropped as `mocked` (1 golden, `test_repercent_broken_unicode_small_fragments`);
    the test framework's own database-connection patch is exempt;
  - engines that register a test-suite tag library are tier fixture-library (96 tests moved);
  - `"...".format()`/`"".join()` no longer count as recorded calls.
- Reviewer-rated **major, open, to be decided before sealing**: goldens pin error text written
  by the CPython interpreter (e.g. `base36_to_int(3.141)` → "object of type 'float' has no
  len()"), which the Django test itself does not check. Options: keep exact match (the port
  copies CPython's wording), or compare only the exception type for interpreter-origin
  messages.
- Confirmed, **accepted as latent**: value methods are allowed on any receiver (no harmful
  case found); the `operator` check does not follow a result passed into a helper method.
- Confirmed, **accepted as latent**: the clock probe does not see `time.localtime`/`gmtime`/
  `strftime`/`monotonic`/`perf_counter`. No recorded module calls them without arguments, and
  the date-rollover replay passes.
- Recorder transparency, determinism (builds 1+2 and 2+3 byte-identical) and validation were
  re-run after these fixes: all hold.

## Deviations from the kit (for the deviation log once `migration/RULEBOOK.md` exists)

- The prompt says "use a workflow". Reviewers ran as two bounded background agents instead,
  because the owner had not opted into multi-agent workflows.
- Reviewer model: passed explicitly as the session's own (largest-available) tier, not
  inherited.
- The resample used one fresh reviewer, not two, on 25 tests: it checks the fixes, not every
  unit.
- Scope: only two of the seven Layer A areas the guide lists are extracted. Building the rest
  before sign-off would multiply cost without first proving the method.

## Decisions for the owner

1. **Is the judge's method real?** Proposed: approve the method now, and seal (commit an
   empty `judge/SEALED`, after which agents can no longer edit `judge/`) only after the forms
   and signing extractors exist. Before sealing: decide finding 12 (interpreter error text).
2. **Next:** either extend Layer A (forms, URLs, signing, hashers, checks) before Step 1, or
   start Step 1 for M1/M3 scope with this judge and extend in parallel.
   **Recommended: extend Layer A to forms and signing first.** Both are cheap with the same
   recorder, and M1 needs signing.
