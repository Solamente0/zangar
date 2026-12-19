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
   time zone, settings overridden at that moment. The suite's outcomes with recorders are
   identical to a plain run (2262 tests, same 1 failure and 35 skips, both inherited:
   the failure is a permissions test that cannot fail as root).
2. `extract/build.py` keeps a case only if (a) its upstream test passed, (b) every value has an
   exact typed encoding (`codec.py`, no `repr()` fallback), (c) two independent recording runs
   both produced it with the same answer, and (d) real Django reproduces it from the recorded
   inputs alone in a fresh process. Everything dropped is listed with its reason in
   `goldens/not-emitted.tsv`.
3. Two builds from different recording runs are byte-identical (checked at Stage 0b).

## Driver protocol

A driver is a command. It reads one JSON case per line on stdin and writes one JSON answer per
line on stdout:

```text
in : {"id": "...", "kind": "template" | "call", "input": {...}, "ambient": {...}}
out: {"id": "...", "result": {"output": "<text>"}            # template rendered
                            | {"value": <encoded value>}     # call returned
                            | {"error": {"type": "<module.QualName>", "message": "<exact text>"}}}
```

- `ambient.settings.set` holds settings to override for this case (encoded); the baseline is
  `goldens/environment.json`. `ambient.language` and `ambient.timezone` must be activated.
- Paths: `$TESTS` stands for `reference/django/tests` and `$TMP` for the run's temp dir, in
  inputs and in answers.
- Error `type` is the Django/Python exception class path. A Rust driver maps its error kinds to
  these names; the message text must match exactly (parity includes error messages).
- Encoding (`codec.py`): JSON null/bool/int/str/finite float stand for themselves; lists are
  lists; everything else is a one-key `$` object: `$tuple`, `$dict` (ordered pairs), `$set`,
  `$frozenset` (sorted), `$bytes`, `$bytearray` (base64), `$decimal`, `$date`, `$time`,
  `$datetime` (+`tz`, `fold`), `$timedelta`, `$tzinfo`, `$float` (nan/inf), `$safe`
  (SafeString), `$iter` (a generator's items).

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
| `drivers/django_driver.py` | reference driver (real Django); `--mutant NAME` for validation |
| `drivers/mutants.py` | deliberate breakages the judge must catch |
| `run.py`, `validate.py` | replay + diff; judge validation |
| `goldens/` | golden cases, baseline settings, dropped-case list |
| `reports/layer-a-tests.tsv` | per upstream test: cases emitted, coverage class |
| `reports/validation.md` | last validation run |
| `coverage/packages.tsv` | all 215 upstream test packages with their judge layer |
