"""judge/extract/record.py — run Django 6.1.4's own tests and record every public call they make.

Layer A of the judge (docs/zangar-guide.md §3). Instead of parsing test source, this
runs the real upstream tests (reference/django/tests/runtests.py) with recorders on
two seams and writes one raw JSON line per call:

- "template": Engine.render_to_string(name, context) called from a test file. The record
  holds the full engine config (templates dict, debug, string_if_invalid, libraries ...).
- "call": a public module-level function of a module in UTILS_MODULES (django.utils.* and
  django.template.defaultfilters),
  called from a test file. The record holds the dotted name, args and kwargs.

Each record also holds the ambient state the result depends on: active language, current
time zone, and the settings overridden at that moment (override_settings stack).
Inputs are encoded with judge/codec.py BEFORE the call (so mutation by the callee does not
leak in); values without an exact encoding make the record a "skip" with the reason.
Records are buffered per test and written with the test's outcome (pass/fail/skip/error);
judge/extract/build.py keeps only records from passing tests.

Usage (from the repo root; -B keeps __pycache__ out of the read-only reference checkout):
  .venv/bin/python -B judge/extract/record.py OUT.jsonl LABEL [LABEL ...]
"""
import functools
import importlib
import json
import os
import runpy
import sys
import threading
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TESTS = os.path.join(ROOT, "reference", "django", "tests")
sys.path.insert(0, os.path.join(ROOT, "judge"))
import codec  # noqa: E402

UTILS_MODULES = [
    "django.utils.text", "django.utils.html", "django.utils.http", "django.utils.dateformat",
    "django.utils.dateparse", "django.utils.numberformat", "django.utils.timesince",
    "django.utils.crypto", "django.utils.encoding", "django.utils.duration", "django.utils.ipv6",
    "django.utils.formats", "django.utils.safestring", "django.utils.termcolors",
    "django.utils.lorem_ipsum", "django.utils.timezone", "django.utils.regex_helper",
    "django.utils.hashable", "django.utils.feedgenerator", "django.utils.cache",
    "django.template.defaultfilters",  # filters called directly by filter_tests (e.g. urlize(...))
]

STATE = threading.local()
BUFFER = []
CURRENT = {"test": None}
BASELINE = {}
OUT = None


def from_tests(depth):
    """True when the frame `depth` levels above the caller of this function is in tests/."""
    f = sys._getframe(depth + 1)
    return f.f_code.co_filename.startswith(TESTS + os.sep)


def busy():
    return getattr(STATE, "busy", False)


def sub_paths(v):
    """Replace the absolute tests/ and per-run temp-dir prefixes so goldens are machine-independent."""
    if isinstance(v, str):
        import tempfile

        tmp = tempfile.gettempdir()  # runtests.py points this at a fresh django_* dir per run
        return v.replace(TESTS, "$TESTS").replace(tmp, "$TMP")
    if isinstance(v, list):
        return [sub_paths(x) for x in v]
    if isinstance(v, tuple):
        return tuple(sub_paths(x) for x in v)
    if isinstance(v, dict) and type(v) is dict:
        return {k: sub_paths(x) for k, x in v.items()}
    return v


def settings_overrides():
    """Settings active now that differ from the suite baseline: the override_settings stack."""
    from django.conf import UserSettingsHolder, settings

    w = settings._wrapped
    over, deleted = {}, set()
    while isinstance(w, UserSettingsHolder):
        for k, v in w.__dict__.items():
            if k.isupper() and k not in over and k not in deleted:
                over[k] = v
        deleted |= set(w._deleted) - set(over)
        w = w.default_settings
    out = {}
    for k in sorted(over):
        enc = codec.encode(sub_paths(over[k]))  # Unencodable propagates: case is skipped
        if BASELINE.get(k, ("missing",)) != ("ok", codec.canonical(enc)):
            out[k] = enc
    return {"set": out, "deleted": sorted(deleted)}


def ambient():
    from django.utils import timezone, translation

    tz = timezone.get_current_timezone()
    return {
        "language": translation.get_language(),
        "timezone": codec._tz(tz),
        "settings": settings_overrides(),
    }


def error_of(e):
    t = type(e)
    rec = {"type": "%s.%s" % (t.__module__, t.__qualname__), "message": sub_paths(str(e))}
    return rec


def record(kind, build_input, run):
    """Encode inputs, run the real call, encode the result; always re-raise the real error."""
    rec = {"kind": kind, "test": CURRENT["test"]}
    try:
        rec["input"] = build_input()
        rec["ambient"] = ambient()
    except codec.Unencodable as e:
        rec["skip"] = "input: " + str(e)
    STATE.busy = True
    try:
        result = run()
    except Exception as e:
        STATE.busy = False
        rec["result"] = {"error": error_of(e)}
        BUFFER.append(rec)
        raise
    STATE.busy = False
    if kind == "call" and isinstance(result, types.GeneratorType):
        # Materialize so the result can be recorded; the test gets an iterator over the same items.
        items = list(result)
        result = iter(items)
        encode_result = lambda: {"$iter": codec.encode(items)}
    else:
        encode_result = lambda: codec.encode(result)
    if "skip" not in rec:
        try:
            if kind == "call":  # tests-root paths inside the value, replaced at the JSON-text level
                text = json.dumps(encode_result(), ensure_ascii=False).replace(json.dumps(TESTS)[1:-1], "$TESTS")
                rec["result"] = {"value": json.loads(text)}
            else:
                rec["result"] = {"output": sub_paths(str(result))}
        except codec.Unencodable as e:
            rec["skip"] = "result: " + str(e)
    BUFFER.append(rec)
    return result


def install_template_recorder():
    from django.template.engine import Engine

    orig = Engine.render_to_string

    @functools.wraps(orig)
    def render_to_string(self, template_name, context=None):
        if busy() or not from_tests(1):
            return orig(self, template_name, context)

        def build():
            return {
                "engine": {
                    "dirs": codec.encode(sub_paths(list(self.dirs))),
                    "app_dirs": self.app_dirs,
                    "loaders": codec.encode(sub_paths(self.loaders)),
                    "context_processors": codec.encode(list(self.context_processors)),
                    "debug": self.debug,
                    "string_if_invalid": codec.encode(self.string_if_invalid),
                    "autoescape": self.autoescape,
                    "file_charset": self.file_charset,
                    "libraries": codec.encode(dict(self.libraries)),
                    "builtins": codec.encode(list(self.builtins)),
                },
                "template_name": codec.encode(template_name),
                "context": codec.encode(context),
            }

        return record("template", build, lambda: orig(self, template_name, context))

    Engine.render_to_string = render_to_string


def wrap_function(modname, name, fn):
    dotted = modname + "." + name

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if busy() or not from_tests(1):
            return fn(*args, **kwargs)

        def build():
            return {"func": dotted, "args": codec.encode(list(args)),
                    "kwargs": codec.encode(dict(kwargs))}

        return record("call", build, lambda: fn(*args, **kwargs))

    for attr in ("cache_clear", "cache_info", "cache_parameters"):  # functools.lru_cache API
        if hasattr(fn, attr):
            setattr(wrapper, attr, getattr(fn, attr))
    return wrapper


def install_utils_recorder():
    for modname in UTILS_MODULES:
        mod = importlib.import_module(modname)
        for name, obj in list(vars(mod).items()):
            if name.startswith("_") or isinstance(obj, type) or not callable(obj):
                continue
            if getattr(obj, "__module__", None) != modname:
                continue  # re-exported from elsewhere: recorded at its home module only
            if not isinstance(obj, (types.FunctionType, functools._lru_cache_wrapper)):
                continue
            setattr(mod, name, wrap_function(modname, name, obj))


def snapshot_baseline():
    import warnings

    from django.conf import settings

    for k in dir(settings):
        if not k.isupper():
            continue
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # reading deprecated settings must not fail the run
            value = getattr(settings, k)
        try:
            BASELINE[k] = ("ok", codec.canonical(codec.encode(sub_paths(value))))
        except codec.Unencodable as e:
            BASELINE[k] = ("unencodable", str(e))


def install_test_tracker():
    orig_run = unittest.TestCase.run

    def run(self, result=None):
        counts = lambda r: tuple(len(getattr(r, a, ())) for a in (
            "errors", "failures", "skipped", "expectedFailures", "unexpectedSuccesses"))
        CURRENT["test"] = self.id()
        BUFFER.clear()
        before = counts(result) if result is not None else None
        try:
            return orig_run(self, result)
        finally:
            after = counts(result) if result is not None else None
            if before is None:
                status = "unknown"
            elif after == before:
                status = "pass"
            elif after[2] > before[2]:
                status = "skip"
            elif after[3] > before[3]:
                status = "expected-failure"
            else:
                status = "fail"
            OUT.write(json.dumps({"kind": "test", "test": CURRENT["test"], "test_status": status}) + "\n")
            for rec in BUFFER:
                rec["test_status"] = status
                OUT.write(json.dumps(rec, sort_keys=True, ensure_ascii=False) + "\n")
            BUFFER.clear()
            CURRENT["test"] = None

    unittest.TestCase.run = run

    from django.test.runner import DiscoverRunner

    orig_suite = DiscoverRunner.run_suite

    def run_suite(self, suite, **kwargs):
        snapshot_baseline()
        env = {k: (v[1] if v[0] == "ok" else {"unencodable": v[1]}) for k, v in sorted(BASELINE.items())}
        OUT.write(json.dumps({"kind": "baseline", "settings": env}, sort_keys=True) + "\n")
        return orig_suite(self, suite, **kwargs)

    DiscoverRunner.run_suite = run_suite


def main():
    global OUT
    out_path, labels = sys.argv[1], sys.argv[2:]
    OUT = open(out_path, "w", encoding="utf-8")
    sys.path.insert(0, TESTS)
    os.chdir(TESTS)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "test_sqlite")  # what runtests.py uses
    import django  # noqa: F401  (the 6.1.4 install in .venv)

    install_utils_recorder()
    install_template_recorder()
    install_test_tracker()
    sys.argv = [os.path.join(TESTS, "runtests.py"), "--parallel=1", "-v", "0", *labels]
    try:
        runpy.run_path(sys.argv[0], run_name="__main__")
    except SystemExit:
        pass
    finally:
        OUT.close()


if __name__ == "__main__":
    main()
