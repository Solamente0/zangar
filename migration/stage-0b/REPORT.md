<!-- migration/stage-0b/REPORT.md — Stage 0b gate report: the Layer A judge, its validation and its review -->
# Stage 0b — judge setup: gate report (2026-12-19)

Kit prompt `migration-kit/prompts/00b-judge-setup.md`, guide §3 and §7.4. **Gate: nothing in
Step 1 starts until the owner signs off that the judge is real.** `judge/SEALED` is not created;
it is committed only on the owner's explicit word.

## Owner decisions so far

- 2026-12-19, after the first version of this report: the owner approved the method and asked
  to build the forms and signing extractors without stopping. Not yet decided: sealing,
  merging to `main`, starting Step 1.

## What was built

Layer A (golden corpus) for **`template_tests`, `utils_tests`, `signing`, `forms_tests` (form
fields and widgets) and `validators`**, under `judge/` (design and protocol: `judge/README.md`):

- Goldens are **recorded from Django's own tests**, run unmodified, at three seams:
  `Engine.render_to_string`; public functions of 20 `django.utils` modules,
  `django.core.signing`, `django.core.validators` and `django.template.defaultfilters`; and
  recorded **methods of Django objects** (form `Field`/`Widget` methods, form renderers,
  `Signer`/`TimestampSigner`, validators), with the object encoded as its constructor call.
- Each case holds the full input, ambient state and the exact answer: output text, a
  type-exact value, or exception type plus exact message (and, for `ValidationError`, every
  message and code), plus warnings and any in-place change to plain-data arguments.
- **6269 cases**, 5.5 MB: template_tests 3002, utils_tests 1114, forms_tests 1212, signing 470,
  validators 471. By kind: template 2517, call 2081, method 1671. Tiers: builtin 4995,
  environment 722, fixture-library 552.
- `django.test.utils.freeze_time` is recorded as an input, so timestamp signing is covered.
- The driver protocol (stdin/stdout JSON) is what the Zangar driver will implement. The
  reference driver is real Django.

**Not built:**
- Layer B (differential HTTP), Layer C (shared database), Layer D (PyO3).
- Layer A for whole forms (`Form` classes defined in tests: 407 forms tests are `none`), URLs,
  hashers and check messages.
- Cases that read the real clock are dropped, so the `now` tag and argument-less `timesince`
  are uncovered.

## Portable vs internal-bound (receipt: `judge/reports/layer-a-tests.tsv`, column 5)

Counted over the upstream tests that ran (3361; inherited tests run once per subclass).

| coverage | template | utils | forms | signing | validators | total |
|---|---|---|---|---|---|---|
| full-builtin (nothing outside the case) | 641 | 195 | 210 | 12 | 1 | **1059** |
| full-fixture-library | 144 | 0 | 0 | 0 | 0 | 144 |
| full-environment | 124 | 1 | 13 | 1 | 0 | 139 |
| partial (some records dropped, or the source scan found unseen checks) | 96 | 64 | 155 | 4 | 1 | 320 |
| none (no recorded call: whole forms, class behavior, other render paths) | 451 | 369 | 407 | 1 | 13 | 1241 |
| none-unencodable (every record dropped) | 92 | 49 | 50 | 2 | 0 | 193 |
| not run (1 inherited failure as root; skipped tests, reasons not counted) | 15 | 21 | 229 | 0 | 0 | 265 |

Recount: `awk -F'\t' 'NR>1{print $5}' judge/reports/layer-a-tests.tsv | sort | uniq -c`.

**The verdict-changing number** (Stage 0 report: "well under about 30% → shrink the plan")
is measured over **all 18,045 upstream test methods**:

- Measured so far: **1,059 of 18,045 ≈ 6%** fully covered with nothing outside the case
  (1,342 ≈ 7% counting every tier). Within the five packages it is 1,059 of 3,361 (32%).
- Projection if every Layer A package covers as well as these: about 13–16% of all methods
  (Layer A holds 7,262 methods).
- **So the threshold is unanswered.** Layer A alone cannot reach it; it is decided by the SQL
  goldens and by Layers B and C, which are not built.
- "Full" is conservative: it needs every record kept **and** a clean source scan
  (`judge/extract/scan_tests.py`).

All 215 upstream test packages are **assigned** a layer in `judge/coverage/packages.tsv`; none
is unassigned (the script fails otherwise). Assigned is not covered: only part of five Layer A
packages is covered today.

| Layer (assigned, not covered) | Packages | Methods |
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
| sorted by id | 6269/6269 |
| reverse order | 6269/6269 |
| shuffled | 6269/6269 |
| template_tests only | 3002/3002 |
| utils_tests only | 1114/1114 |
| forms_tests only | 1212/1212 |
| signing + validators only | 941/941 |

**Deliberate breakages.** All 18 were caught:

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
| `mark_safe` returns the wrong type | 48 |
| `force_grouping` ignored | 14 |
| deprecation warning missing | 4 |
| warm cached loader serves a stale template | 2327 |
| `Signer.sign` uses the wrong separator | 24 |
| a form field's "required" message reworded | 44 |
| `TextInput` renders `type="txt"` | 37 |
| `MaxLengthValidator` off by one | 3 |
| `TimestampSigner` max-age off by one (frozen clock) | 1 |
| `CheckboxInput.get_context` changes the caller's `attrs` | 1 |

The `parse_date`, `D`, timestamp and checkbox breakages are each caught by a single case:
coverage there is thin.

**Other checks.**
- **Recorder transparency** (`judge/reports/recorder-outcomes.md`): 3361 tests, 0 outcome
  differences with and without recorders.
- **Determinism:** three recording runs with shifted clocks (+0, +33, +400 days); goldens built
  from runs 1+2 and 2+3 are byte-identical. Inputs built from today's date differ between runs
  and are dropped.
- **Date rollover:** replaying all goldens with the clock at `-3000`, `+3`, `+400` and
  `+11000` days passes 6269/6269 each time.
- **Dropped cases:** every dropped case is listed in `judge/goldens/not-emitted.tsv` with its
  reason (379 rows).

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

**Review of the extension (signing, forms, validators).** Two fresh read-only reviewers in
separate contexts, at the largest tier, each on 25 seeded-random "full" tests not reviewed
before: one on forms; one on signing/validators plus 11 template/utils tests and every earlier
fix that had not been reviewed.

- **50 of 50 sampled claims true**: all 25 forms tests (reviewer verdict **fail**, for two
  over-claims found outside the sample) and all 25 signing/template/utils tests (verdict
  **pass**). No clock leak: replays at -3000/+400/+11000 days pass, and a positive control
  showed the shifted clock does reach the driver.
- Confirmed and **fixed**:
  - `test_clearablefileinput` asserted `self.widget.checked` (a side effect on an object built
    in `setUp`): the scanner now flags `self.<obj>.<attr>` reads (`attribute`);
  - `test_checkboxinput` asserted that `get_context` does not change its `attrs` argument: answers
    now carry `mutated` (plain-data arguments changed in place), and a new mutant proves it;
  - a lazy translation as an *answer* pinned only its recipe: `$lazy` now carries its `text`;
  - tests where some subtests were skipped (Pillow missing) keep their records but are never
    `full` (`subtests-skipped`); this brought the 470-case validators test in as partial;
  - only lazily compiled regexes are ever forced during encoding, and any encoding error drops
    the record instead of reaching the test;
  - `FilePathField` cases are tier environment (they list a directory); environment reasons
    keep the fixture-library dependency; only recorded classes count as object constructors
    in the scanner (`Media` no longer does);
  - recording clocks now shift by +33 and +400 days, so inputs that depend on the month or
    year are dropped too.
- Known limit: Jinja2 is not installed, so widget "full" claims hold for the Django renderer
  only; the Jinja2 branch of `check_html` never ran.
- The new `self.<obj>.<attr>` rule also moved 22 template tests to partial (likely reads of
  `self.engine` settings the case already carries); not yet checked one by one.
- Confirmed, **accepted as latent** (listed in `judge/README.md`): method calls are matched by
  name, not receiver type; `codec.fingerprint` stops at depth 12 and ignores class attributes.
  Reference replay catches any wrong answer, so these can only over-claim coverage.
- These fixes were checked by rebuild (1+2 = 2+3), validation (18/18), recorder transparency
  (0 differences) and rollover; they have **not** been re-reviewed.

## Deviations from the kit (for the deviation log once `migration/RULEBOOK.md` exists)

- The prompt says "use a workflow". Reviewers ran as two bounded background agents instead,
  because the owner had not opted into multi-agent workflows.
- Reviewer model: passed explicitly as the session's own (largest-available) tier, not
  inherited.
- The first resample used one fresh reviewer, not two, on 25 tests: it checks the fixes, not
  every unit. The extension review used two.
- The last fixes (`mutated`, `$lazy` text, the `self.<obj>.<attr>` rule, `subtests-skipped`)
  have not been reviewed.
- Scope: five of the Layer A packages are extracted, forms only at field and widget level.
  URLs, hashers, check messages and whole forms are not.

## Decisions for the owner

1. **Seal scope.** As built, `judge/SEALED` locks all of `judge/`. That would also block the
   work still to come (Layers B and C, more Layer A packages), and only the owner could change
   anything. **Recommended:** `judge/SEALED` lists the sealed paths (today's goldens, codec,
   driver, runner); the guard blocks only those, and new layers are sealed at their own gate.
   The guard change is small and comes with its self-test.
2. **Interpreter error text (finding 12).** **Recommended: compare only the exception type**
   when the message was written by the Python interpreter itself (e.g. "object of type 'float'
   has no len()"), and keep exact text for every message Django writes. Parity is defined over
   Django's behavior and messages, not CPython's.
3. **Merge to `main`.** The work is on `claude/loving-carson-td946v`. **Recommended:** merge now,
   since it changes no behavior and `main` would then show the current state.
4. **Order on "yes":** implement finding 12 (its record-time marker is designed after the
   owner's answer) and the scoped guard, re-run every proof, have the last fixes reviewed, and
   only then commit `judge/SEALED`. A seal is effectively permanent: agents cannot remove it;
   the owner can, by deleting `judge/SEALED` in GitHub's web interface.
5. **Next step after sealing:** Step 1 (rulebook and dependency map, kit prompt 01) for the
   M1/M3 scope, with Layers B/C built alongside. This starts Step 1 with the 30% threshold
   still unanswered.
