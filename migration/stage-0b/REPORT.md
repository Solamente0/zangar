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
- 4108 cases (2999 template, 1109 call), 4.2 MB. Tiers: builtin 3355, environment 591,
  fixture-library 162.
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
| full-builtin (nothing outside the case) | 744 | 207 | **951** |
| full-fixture-library | 54 | 0 | 54 |
| full-environment | 128 | 1 | 129 |
| partial (some records dropped, or the source scan found unseen checks) | 71 | 53 | 124 |
| none (no recorded call: class/method behavior, other render paths) | 451 | 369 | 820 |
| none-unencodable (every record dropped) | 100 | 48 | 148 |
| not run (1 inherited failure as root, 35 skips) | 15 | 21 | 36 |

Recount: `awk -F'\t' 'NR>1{print $5}' judge/reports/layer-a-tests.tsv | sort | uniq -c`.

**The verdict-changing number** (Stage 0 report: "well under about 30% → shrink the plan")
is measured over **all 18,045 upstream test methods**, not over the two packages built here:

- Measured so far: **951 of 18,045 ≈ 5%** fully covered with nothing outside the case
  (1,134 ≈ 6% counting every tier). Within the two packages it is 951 of 2262 (42%).
- Projection if every Layer A package covers as well as these two: about 12–19% of all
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
| sorted by id | 4108/4108 |
| reverse order | 4108/4108 |
| shuffled | 4108/4108 |
| template_tests only | 2999/2999 |
| utils_tests only | 1109/1109 |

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
  `'+13 days'`, `'+400 days'`) passes 4108/4108 each time.
- **Dropped cases:** every dropped case is listed in `judge/goldens/not-emitted.tsv` with its
  reason (281 rows).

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
| 9 | Python object protocol not visible, e.g. `str(mark_safe(x))` keeps its type (`test_mark_safe_str`) | **Open (accepted).** Python dunder semantics; the Rust type design decides it |
| 10 | Template output type (SafeString vs str), exception args/cause, execution time not compared | **Open (accepted).** Listed in `judge/README.md` as known limits |
| 11 | "Builtin" cases depend on `environment.json` settings and the `en` locale formats | **Accepted.** The Zangar driver must load `environment.json`; locale data is part of the port |
| 12 | Error text raised by the Python interpreter itself (e.g. `TypeError` wording) is CPython 3.13's | **Accepted.** Zangar must reproduce that wording where Django passes it through; goldens are tied to CPython 3.13 |

The fixes were not re-reviewed by a fresh pair of reviewers. A resample is recommended when
Layer A is extended to the next package.

## Deviations from the kit (for the deviation log once `migration/RULEBOOK.md` exists)

- The prompt says "use a workflow". Reviewers ran as two bounded background agents instead,
  because the owner had not opted into multi-agent workflows.
- Reviewer model: passed explicitly as the session's own (largest-available) tier, not
  inherited.
- Scope: only two of the seven Layer A areas the guide lists are extracted. Building the rest
  before sign-off would multiply cost without first proving the method.

## Decisions for the owner

1. **Is the judge real?** Sign-off means committing an empty `judge/SEALED`. After that,
   agents can no longer edit `judge/`.
2. **Next:** either extend Layer A (forms, URLs, signing, hashers, checks) before Step 1, or
   start Step 1 for M1/M3 scope with this judge and extend in parallel.
   **Recommended: extend Layer A to forms and signing first.** Both are cheap with the same
   recorder, and M1 needs signing.
