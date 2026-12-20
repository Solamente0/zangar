<!-- judge/README.md — what the parity judge is, its driver protocol, and how to run and rebuild it -->
# Zangar parity judge

The judge is the referee for the port (guide §3, kit prompt `00b-judge-setup.md`). It asks
Django 6.1.4 and Zangar the same questions through the same external interface and diffs the
answers byte for byte. **Implementers and fixers never edit anything here** (CLAUDE.md).

**Sealed (2026-12-20, Stage 0b sign-off).** `judge/SEALED` lists the files that decide pass or
fail: `run.py` (which holds its own copy of the comparison, so it imports nothing open) and the
Layer A goldens (`environment.json` and the five packages' `.jsonl` / `.large.jsonl.gz`). The
guard hook (`.claude/hooks/guard_paths.py`) blocks every agent write to a listed path and to
`SEALED` itself, and `extract/build.py` refuses to change a listed golden (identical content is
allowed), since the hook cannot see what a script writes. Everything else here stays open
while Layers B-D are built (codec, extractors, drivers, validation, reports, coverage) and is
listed at its own gate. One path or glob per line; an entry that names nothing, and an empty
`SEALED`, seal all of `judge/`. Only the owner changes `SEALED` (on GitHub); deleting it undoes
the seal.

Status: **Layer A is built for `template_tests`, `utils_tests`, `signing`, `forms_tests` (form
fields and widgets; whole-form behavior is not covered) and `validators`.** Layers B
(differential HTTP), C (shared database), D (PyO3), and Layer A extractors for URLs, hashers
and check messages are **not built yet** (see `coverage/packages.tsv` for the plan per package).

## How Layer A is made

Golden cases are recorded, not hand-written and not parsed from test source:

1. `extract/record.py` runs Django's own tests (`reference/django/tests/runtests.py`, unmodified)
   with recorders on two seams, and writes every call a test makes:
   - `template`: `Engine.render_to_string(name, context)` with the full engine config
     (templates dict, `debug`, `string_if_invalid`, libraries, loaders, autoescape ...);
   - `call`: a public module-level function in `django.utils.*`, `django.core.signing`,
     `django.core.validators` (list in `UTILS_MODULES`) or `django.template.defaultfilters`,
     with args and kwargs;
   - `method`: a recorded method (`OBJECT_SEAMS`: form `Field` and `Widget` methods, form
     renderers, `Signer`/`TimestampSigner`, validator `__call__`) called on a Django object.
     The receiver is encoded as its constructor call (`$obj`); the recorder stashes every
     instance's constructor arguments and accepts the object only if rebuilding it from them
     gives the same state (`codec.fingerprint`). Receivers of test-defined subclasses, or
     objects changed after construction, give a dropped record.
   Each record carries the ambient state the answer depends on: active language, current
   time zone, process `TZ`, settings overridden at that moment, and `frozen_time` when the
   call ran inside `django.test.utils.freeze_time` (which swaps `time.time` for a lambda). Warnings raised during the
   call are part of the answer. A profiling probe marks calls that read the clock, use
   randomness or touch a mock, and a counter drops calls made while a `patch(new=...)` or
   `patch.dict` is in force (those run no mock code during the call); the test framework's
   own database-connection patch is exempt. Encoding never changes what the test sees: any
   error while encoding drops the record, and only lazily compiled regexes are ever forced.
   Such calls are dropped (their answer is not a
   function of the recorded inputs). Calls made from inside fixture tag libraries are not test calls.
   `extract/check_outcomes.py` proves every test has the same outcome with and without the
   recorders (`reports/recorder-outcomes.md`: 3361 tests, 0 differences; the 1 failure is
   inherited: a permissions test that cannot fail as root).
2. `extract/build.py` keeps a case only if (a) its upstream test passed (a test whose only
   skips are some of its subtests counts, but is never `full`), (b) every value has an
   exact typed encoding (`codec.py`, no `repr()` fallback), (c) two independent recording runs
   with different clocks (`faketime`: +0, +33, +400 days) both produced it with the same
   answer, so inputs built from today's date are dropped, and (d) real Django reproduces it from the recorded
   inputs alone, in a fresh process, replayed in two different orders. Everything dropped is
   listed with its reason in `goldens/not-emitted.tsv`.
3. Template cases that `@setup` renders twice with one engine (cached loader cold, then warm)
   carry `"repeat": 2`: the driver renders twice with the same engine and answers both.
4. Two builds from different recording runs (1+2 and 2+3) are byte-identical.
5. Tier of a case: `builtin`; `fixture-library` if its engine registers a test-suite tag
   library (Engine() imports every registered library, loaded or not) or uses fixture
   builtins; `environment` for template files, context processors, shipped libraries,
   environment tags (`url`, `now`, `csrf_token`, `static`), a non-English locale, a frozen
   clock, a renderer that reads the `TEMPLATES` setting or Jinja2, or `FilePathField`
   (reads a directory). Widget rendering through `DjangoTemplates` uses Django's own form
   templates, which are part of the port: builtin.

**Coverage of an upstream test** (`reports/layer-a-tests.tsv`): `full-<tier>` only if every
record it made became a golden *and* `extract/scan_tests.py` finds nothing in its source that
the seams cannot see (mocks, logging, other render paths, any unrecorded call, and
`operator`: an operator, comparison, subscript or `str`/`type`/`isinstance`/`len`-style
builtin applied to a recorded result, since a golden pins a value, not how the object behaves
under that operation; `attribute`: an attribute read on a Django object the test built, or on
`self.<obj>`, since goldens pin method answers, not object state; reads of
`self.engine.<option>` for an engine option that every template case records in its input are
allowed; `interpreter-message`: a test with a case whose error text Python itself wrote,
since the test may assert that exact text while the judge compares only its type). Helpers are followed into
base classes in other test modules; only real unittest/Django assertion methods count as
assertions. A recorded method call (`w.render(...)`) counts only if the test made a record of
a method of that name. Otherwise `partial`, with the scanner's reasons. The scanner is meant to
under-claim. Known holes: value methods (`.split()`, `.astimezone()` ...) are allowed on any
receiver; the `operator` check does not follow a result passed into a helper method; method
calls are matched by name, not receiver type; `codec.fingerprint` stops at depth 12 and does
not see class attributes (reference replay still catches any wrong answer, so these can only
over-claim coverage, never make a wrong golden).

## Driver protocol

A driver is a command. It reads one JSON case per line on stdin and writes one JSON answer per
line on stdout:

```text
in : {"id": "...", "kind": "template" | "call" | "method", "input": {...}, "ambient": {...}, "repeat": 2?}
     method input: {"self": {"$obj": ...}, "method": "<name>", "args": [...], "kwargs": {"$dict": ...}}
out: {"id": "...", "result": {"output": "<text>"}            # template rendered
                            | {"value": <encoded value>}     # call / method returned
                            | {"error": {"type": "<module.QualName>", "message": "<exact text>",
                                         "validation": ...}}  # ValidationError: [[message, code], ...]
                                                              # (or {"$dict": [[field, [...]]]})
                            + "mutated": {"args": {"<index>": v}, "kwargs": {"<name>": v}}
                                         # plain-data arguments the callee changed in place
                            + "warnings": [["<category path>", "<message>"], ...]   # if any
                            + "warm": {<second render's result>}                  # if repeat 2
```

- Every case must be answered from its own contents: the driver resets caches and the
  process time zone (`ambient.process_tz`) per case. `judge/validate.py` replays in id order,
  reverse, shuffled and per package, and all must pass.

- `ambient.settings.set` holds settings to override for this case (encoded); the baseline is
  `goldens/environment.json`. `ambient.language` and `ambient.timezone` must be activated;
  `ambient.frozen_time` (seconds since the epoch), when present, is what `time.time()` returns
  during the case.
- Paths: `$TESTS` stands for `reference/django/tests` and `$TMP` for the run's temp dir, in
  inputs and in answers.
- Error `type` is the Django/Python exception class path. A Rust driver maps its error kinds to
  these names; the message text must match exactly (parity includes error messages) -- except
  where the golden's error record carries `"origin": "interpreter"`: Python itself wrote that
  text (a builtin such as `len()`/`int()`, the `datetime` constructor, or stdlib code), so only
  the type (and ValidationError details) is compared; a driver may omit `origin`. The marker is
  set at record time by `codec.message_origin`: the innermost traceback frame is outside Django
  and the tests, or it is Django/test code whose statement at that line is not a `raise`/`assert`.
  A message Django builds from interpreter text in its own `raise` stays exact (known limit).
  Only the standard library and `<frozen ...>` code count as Python itself; a third-party package
  does not. `validate.py` checks both sides: mutant `interpreter-error-type` (type changes, must
  fail) and control `interpreter-message-reworded` (text changes, must pass).
- Encoding (`codec.py`): JSON null/bool/int/str/finite float stand for themselves; lists are
  lists; everything else is a one-key `$` object: `$tuple`, `$dict` (ordered pairs), `$set`,
  `$frozenset` (sorted), `$ordereddict`, `$bytes`, `$bytearray` (base64), `$decimal`, `$date`, `$time`,
  `$datetime` (+`tz`, `fold`, `offset` = `utcoffset()` in seconds; same for `$time`), `$timedelta`, `$tzinfo`, `$float` (nan/inf), `$safe`
  (SafeString), `$iter` (a generator's items), `$uuid`, `$regex` (pattern + Python `re` flags;
  also for lazily compiled regexes), `$querydict` (lists per key, `mutable`, `encoding`),
  `$multivaluedict`, `$lazy` (a lazy translation: function, args, kwargs and its `text`),
  `$class` / `$func` (import path; `django.*` and builtin types only), and `$obj` (a Django
  object as its constructor call: class path, `args`, `kwargs`).
- Not compared yet (known limits): the Python type of a template's output (always text), an
  exception's args/cause beyond its message, execution time, behavior that needs the clock or
  randomness (those cases are dropped, so `now`/`timesince` without an argument are uncovered).
- Goldens were recorded on CPython 3.13. Interpreter-written messages are compared by type only
  (above); where Django wraps such text in its own message, the expected text is CPython 3.13's.

## Commands (from the repo root)

```bash
.venv/bin/python -B judge/run.py                       # replay all goldens on real Django
.venv/bin/python -B judge/run.py -- path/to/zangar-judge-driver   # judge another driver
.venv/bin/python -B judge/validate.py                  # clean runs pass, every mutant fails, controls pass
.venv/bin/python -B judge/coverage/assign_layers.py    # package -> layer table, fails if any unassigned
# Rebuild goldens: three runs with shifted clocks; build 1+2 and 2+3 and check they match.
# build.py replays every case on Django (in two orders) before writing.
L="template_tests utils_tests signing forms_tests validators"
.venv/bin/python -B judge/extract/record.py /tmp/r1.jsonl $L
faketime '+33 days' .venv/bin/python -B judge/extract/record.py /tmp/r2.jsonl $L
faketime '+400 days' .venv/bin/python -B judge/extract/record.py /tmp/r3.jsonl $L
.venv/bin/python -B judge/extract/build.py /tmp/r2.jsonl /tmp/r3.jsonl   # then copy goldens aside
.venv/bin/python -B judge/extract/build.py /tmp/r1.jsonl /tmp/r2.jsonl   # must be byte-identical
.venv/bin/python -B judge/extract/check_outcomes.py /tmp/r1.jsonl $L     # recorders change nothing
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
| `SEALED` | the sealed paths (owner only) |
| `run.py` | replay + diff (sealed) |
| `validate.py` | judge validation: clean runs, mutants, controls |
| `goldens/` | golden cases, baseline settings, dropped-case list |
| `reports/layer-a-tests.tsv` | per upstream test: cases emitted, coverage class |
| `reports/validation.md` | last validation run |
| `reports/recorder-outcomes.md` | outcome check, plain vs recorded |
| `coverage/packages.tsv` | all 215 upstream test packages with their judge layer |
