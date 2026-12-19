<!-- judge/README.md — what the parity judge is, its driver protocol, and how to run and rebuild it -->
# Zangar parity judge

The judge is the referee for the port (guide §3, kit prompt `00b-judge-setup.md`). It asks
Django 6.1.4 and Zangar the same questions through the same external interface and diffs the
answers byte for byte. **Implementers and fixers never edit anything here** (CLAUDE.md). Once
the owner signs off Stage 0b, `judge/SEALED` is committed and the guard hook blocks every agent
write to `judge/`.

Status: **Layer A is built for `template_tests` and `utils_tests`.** Layers B (differential
HTTP), C (shared database), D (PyO3), and Layer A extractors for forms, URLs, signing,
hashers and check messages are **not built yet** (see `coverage/packages.tsv` for the plan per package).

## How Layer A is made

Golden cases are recorded, not hand-written and not parsed from test source:

1. `extract/record.py` runs Django's own tests (`reference/django/tests/runtests.py`, unmodified)
   with recorders on two seams, and writes every call a test makes:
   - `template`: `Engine.render_to_string(name, context)` with the full engine config
     (templates dict, `debug`, `string_if_invalid`, libraries, loaders, autoescape ...);
   - `call`: a public module-level function in `django.utils.*` (list in `UTILS_MODULES`)
     or `django.template.defaultfilters`, with args and kwargs.
   Each record carries the ambient state the answer depends on: active language, current
   time zone, process `TZ`, settings overridden at that moment. Warnings raised during the
   call are part of the answer. A profiling probe marks calls that read the clock, use
   randomness or touch a mock, and a counter drops calls made while a `patch(new=...)` or
   `patch.dict` is in force (those run no mock code during the call); the test framework's
   own database-connection patch is exempt. Such calls are dropped (their answer is not a
   function of the recorded inputs). Calls made from inside fixture tag libraries are not test calls.
   `extract/check_outcomes.py` proves every test has the same outcome with and without the
   recorders (`reports/recorder-outcomes.md`: 2262 tests, 0 differences; the 1 failure is
   inherited: a permissions test that cannot fail as root).
2. `extract/build.py` keeps a case only if (a) its upstream test passed, (b) every value has an
   exact typed encoding (`codec.py`, no `repr()` fallback), (c) two independent recording runs
   both produced it with the same answer, and (d) real Django reproduces it from the recorded
   inputs alone, in a fresh process, replayed in two different orders. Everything dropped is
   listed with its reason in `goldens/not-emitted.tsv`.
3. Template cases that `@setup` renders twice with one engine (cached loader cold, then warm)
   carry `"repeat": 2`: the driver renders twice with the same engine and answers both.
4. Two builds from different recording runs are byte-identical (checked at Stage 0b, for
   rebuilds on the same day).
5. Tier of a case: `builtin`; `fixture-library` if its engine registers a test-suite tag
   library (Engine() imports every registered library, loaded or not) or uses fixture
   builtins; `environment` for template files, context processors, shipped libraries,
   environment tags (`url`, `now`, `csrf_token`, `static`) or a non-English locale.

**Coverage of an upstream test** (`reports/layer-a-tests.tsv`): `full-<tier>` only if every
record it made became a golden *and* `extract/scan_tests.py` finds nothing in its source that
the seams cannot see (mocks, logging, other render paths, any unrecorded call, and
`operator`: an operator, comparison or `str`/`type`/`isinstance`/`len`-style builtin applied
to a recorded result, since a golden pins a value, not how the object behaves under that
operation); otherwise `partial`, with the scanner's reasons. The scanner is meant to
under-claim; known holes: value methods (`.split()`, `.astimezone()` ...) are allowed on any
receiver, and the `operator` check does not follow a result passed into a helper method.

## Driver protocol

A driver is a command. It reads one JSON case per line on stdin and writes one JSON answer per
line on stdout:

```text
in : {"id": "...", "kind": "template" | "call", "input": {...}, "ambient": {...}, "repeat": 2?}
out: {"id": "...", "result": {"output": "<text>"}            # template rendered
                            | {"value": <encoded value>}     # call returned
                            | {"error": {"type": "<module.QualName>", "message": "<exact text>"}}
                            + "warnings": [["<category path>", "<message>"], ...]   # if any
                            + "warm": {<second render's result>}                  # if repeat 2
```

- Every case must be answered from its own contents: the driver resets caches and the
  process time zone (`ambient.process_tz`) per case. `judge/validate.py` replays in id order,
  reverse, shuffled and per package, and all must pass.

- `ambient.settings.set` holds settings to override for this case (encoded); the baseline is
  `goldens/environment.json`. `ambient.language` and `ambient.timezone` must be activated.
- Paths: `$TESTS` stands for `reference/django/tests` and `$TMP` for the run's temp dir, in
  inputs and in answers.
- Error `type` is the Django/Python exception class path. A Rust driver maps its error kinds to
  these names; the message text must match exactly (parity includes error messages).
- Encoding (`codec.py`): JSON null/bool/int/str/finite float stand for themselves; lists are
  lists; everything else is a one-key `$` object: `$tuple`, `$dict` (ordered pairs), `$set`,
  `$frozenset` (sorted), `$ordereddict`, `$bytes`, `$bytearray` (base64), `$decimal`, `$date`, `$time`,
  `$datetime` (+`tz`, `fold`, `offset` = `utcoffset()` in seconds; same for `$time`), `$timedelta`, `$tzinfo`, `$float` (nan/inf), `$safe`
  (SafeString), `$iter` (a generator's items).
- Not compared yet (known limits): the Python type of a template's output (always text), an
  exception's args/cause beyond its message, execution time, behavior that needs the clock or
  randomness (those cases are dropped, so `now`/`timesince` without an argument are uncovered).
- Goldens were recorded on CPython 3.13: where Django passes through an error message that the
  interpreter itself wrote (a `TypeError`, say), the expected text is CPython 3.13's wording.

## Commands (from the repo root)

```bash
.venv/bin/python -B judge/run.py                       # replay all goldens on real Django
.venv/bin/python -B judge/run.py -- path/to/zangar-judge-driver   # judge another driver
.venv/bin/python -B judge/validate.py                  # clean run + every mutant must fail
.venv/bin/python -B judge/coverage/assign_layers.py    # package -> layer table, fails if any unassigned
# Rebuild goldens (two runs are required; build.py replays on Django before writing):
.venv/bin/python -B judge/extract/record.py /tmp/r1.jsonl template_tests utils_tests
.venv/bin/python -B judge/extract/record.py /tmp/r2.jsonl template_tests utils_tests
.venv/bin/python -B judge/extract/build.py /tmp/r1.jsonl /tmp/r2.jsonl
```

`-B` keeps `__pycache__` out of the read-only reference checkout.

## Files

| Path | What |
|---|---|
| `codec.py` | typed JSON encoding shared by extractor and drivers |
| `extract/record.py`, `extract/build.py` | Layer A extractor |
| `extract/scan_tests.py` | source scan: what a test checks that the seams cannot see |
| `extract/check_outcomes.py` | proof the recorders change no test outcome |
| `drivers/django_driver.py` | reference driver (real Django); `--mutant NAME` for validation |
| `drivers/mutants.py` | deliberate breakages the judge must catch |
| `run.py`, `validate.py` | replay + diff; judge validation |
| `goldens/` | golden cases, baseline settings, dropped-case list |
| `reports/layer-a-tests.tsv` | per upstream test: cases emitted, coverage class |
| `reports/validation.md` | last validation run |
| `reports/recorder-outcomes.md` | outcome check, plain vs recorded |
| `coverage/packages.tsv` | all 215 upstream test packages with their judge layer |
