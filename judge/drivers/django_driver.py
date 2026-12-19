"""judge/drivers/django_driver.py — the reference driver: answers judge cases with real Django 6.1.4.

Protocol (judge/README.md "Driver protocol"): one JSON case per stdin line, one JSON
answer per stdout line, same order. The future Rust driver (zangar) speaks the same
protocol, so judge/run.py treats both the same way.

  in : {"id", "kind": "template"|"call"|"method", "input": {...}, "ambient": {...}}
  out: {"id", "result": {"output": str} | {"value": encoded} | {"error": {"type", "message"}}}

--mutant NAME applies one deliberate behavior change from judge/drivers/mutants.py, to
prove the judge catches broken implementations. Without it the driver is unmodified Django.

Usage: .venv/bin/python -B judge/drivers/django_driver.py [--mutant NAME] < cases.jsonl
"""
import importlib
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TESTS = os.path.join(ROOT, "reference", "django", "tests")
JUDGE = os.path.join(ROOT, "judge")
sys.path.insert(0, JUDGE)
sys.path.insert(0, os.path.join(JUDGE, "drivers"))
import codec  # noqa: E402


def unpaths(v):
    """Undo the extractor's path substitution ($TESTS, $TMP)."""
    if isinstance(v, str):
        import tempfile

        return v.replace("$TESTS", TESTS).replace("$TMP", tempfile.gettempdir())
    if isinstance(v, list):
        return [unpaths(x) for x in v]
    if isinstance(v, tuple):
        return tuple(unpaths(x) for x in v)
    if isinstance(v, dict):
        return {k: unpaths(x) for k, x in v.items()}
    return v


def configure():
    """Configure Django from judge/goldens/environment.json (the recording run's baseline)."""
    import warnings

    from django.conf import settings

    with open(os.path.join(JUDGE, "goldens", "environment.json"), encoding="utf-8") as f:
        env = json.load(f)["settings"]
    values = {}
    for k, v in env.items():
        if isinstance(v, dict) and "unencodable" in v:
            continue  # not needed by Layer A cases; listed in environment.json
        values[k] = unpaths(codec.decode(json.loads(v)))
    sys.path.insert(0, TESTS)  # fixture template libraries (template_tests.templatetags.*)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        settings.configure(**values)
        import django

        django.setup()


WARNED = None  # list while a case runs: every warnings.warn/warn_explicit call, filter-independent


def warn_hook():
    import warnings

    orig_warn, orig_explicit = warnings.warn, warnings.warn_explicit

    def note(message, category):
        if WARNED is not None:
            if isinstance(message, Warning):
                category, message = type(message), str(message)
            category = category or UserWarning
            WARNED.append(["%s.%s" % (category.__module__, category.__qualname__), str(message)])

    def warn(message, category=None, stacklevel=1, source=None, **kwargs):
        note(message, category)
        return orig_warn(message, category, stacklevel + 1, source, **kwargs)

    def warn_explicit(message, category, *args, **kwargs):
        note(message, category)
        return orig_explicit(message, category, *args, **kwargs)

    warnings.warn, warnings.warn_explicit = warn, warn_explicit
    warnings.simplefilter("ignore")  # warnings are reported in the answer, never raised


def reset_process_state(process_tz):
    """Each case starts from the same process state: caches empty, process TZ as recorded."""
    import time

    from django.core.cache import caches

    for cache in caches.all(initialized_only=True):
        cache.clear()
    if process_tz is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = process_tz
    time.tzset()


def outcome(fn):
    """Run fn and return its answer dict: result or exact error, plus warnings if any."""
    global WARNED
    WARNED = []
    try:
        result = fn()
    except codec.Unencodable as e:
        result = {"driver_error": "result not encodable: %s" % e}
    except Exception as e:
        result = {"error": codec.error_record(e)}
    if WARNED:
        result["warnings"] = WARNED
    WARNED = None
    return result


def run_case(case):
    from django.test.utils import override_settings
    from django.utils import timezone, translation

    amb = case["ambient"]
    if amb["settings"]["deleted"]:
        return {"driver_error": "deleted settings are not supported by this driver yet"}
    over = {k: unpaths(codec.decode(v)) for k, v in amb["settings"]["set"].items()}
    tz = codec._untz(amb["timezone"]) if amb["timezone"] else None
    with override_settings(**over):
        reset_process_state(amb.get("process_tz"))
        with translation.override(amb["language"]):
            if tz is not None:
                timezone.activate(tz)
            try:
                if amb.get("frozen_time") is not None:  # recorded under django.test.utils.freeze_time
                    from django.test.utils import freeze_time

                    with freeze_time(codec.decode(amb["frozen_time"])):
                        return execute(case["kind"], case["input"], case.get("repeat", 1))
                return execute(case["kind"], case["input"], case.get("repeat", 1))
            finally:
                timezone.deactivate()


def with_mutations(value, inp, args, kwargs):
    """{"value": ...}, plus "mutated": the arguments the callee changed in place, re-encoded."""
    if isinstance(value, types.GeneratorType):
        out = {"value": {"$iter": codec.encode(list(value))}}
    else:
        out = {"value": codec.encode(value)}
    changed = codec.mutations(inp, args, kwargs)  # inp holds real paths here, like the values
    if changed:
        out["mutated"] = changed
    return out


def execute(kind, inp, repeat):
    if kind == "template":
        from django.template.engine import Engine

        e = inp["engine"]

        def build_engine():
            return Engine(
                dirs=unpaths(codec.decode(e["dirs"])),
                app_dirs=e["app_dirs"],
                context_processors=codec.decode(e["context_processors"]),
                debug=e["debug"],
                loaders=unpaths(codec.decode(e["loaders"])),
                string_if_invalid=codec.decode(e["string_if_invalid"]),
                file_charset=e["file_charset"],
                libraries=codec.decode(e["libraries"]),
                builtins=[b for b in codec.decode(e["builtins"]) if b not in Engine.default_builtins],
                autoescape=e["autoescape"],
            )

        engine = outcome(lambda: {"engine": build_engine()})
        if "engine" not in engine:
            return engine
        engine = engine["engine"]

        def render():
            out = engine.render_to_string(codec.decode(inp["template_name"]), codec.decode(inp["context"]))
            return {"output": str(out)}

        first = outcome(render)
        if repeat > 1:  # same engine again: the cached loader's warm path, as @setup runs it
            first["warm"] = outcome(render)
        return first
    if kind == "call":
        modname, name = inp["func"].rsplit(".", 1)
        fn = getattr(importlib.import_module(modname), name)

        def call():
            args, kwargs = codec.decode(inp["args"]), codec.decode(inp["kwargs"])
            return with_mutations(fn(*args, **kwargs), inp, args, kwargs)

        return outcome(call)
    if kind == "method":  # construct the receiver from its recorded constructor call, call once
        def call():
            receiver = codec.decode(inp["self"])
            args, kwargs = codec.decode(inp["args"]), codec.decode(inp["kwargs"])
            return with_mutations(getattr(receiver, inp["method"])(*args, **kwargs), inp, args, kwargs)

        return outcome(call)
    raise ValueError("unknown kind %r" % kind)


def main():
    args = sys.argv[1:]
    mutant = args[args.index("--mutant") + 1] if "--mutant" in args else None
    configure()
    warn_hook()
    if mutant:
        import mutants

        mutants.apply(mutant)
    esc = json.dumps(TESTS)[1:-1]
    for line in sys.stdin:
        case = json.loads(line.replace("$TESTS", esc))  # inputs name paths relative to the tests root
        try:
            result = run_case(case)
        except Exception as e:  # setup of the case itself failed (settings, language, time zone)
            result = {"driver_error": "%s: %s" % (type(e).__name__, e)}
        # Paths in answers are reported relative to the tests root, as the goldens store them.
        text = json.dumps({"id": case["id"], "result": result}, ensure_ascii=False)
        sys.stdout.write(text.replace(esc, "$TESTS") + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
