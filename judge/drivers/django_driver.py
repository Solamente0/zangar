"""judge/drivers/django_driver.py — the reference driver: answers judge cases with real Django 6.1.4.

Protocol (judge/README.md "Driver protocol"): one JSON case per stdin line, one JSON
answer per stdout line, same order. The future Rust driver (zangar) speaks the same
protocol, so judge/run.py treats both the same way.

  in : {"id", "kind": "template"|"call", "input": {...}, "ambient": {...}}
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


def run_case(case):
    from django.test.utils import override_settings
    from django.utils import timezone, translation

    amb = case["ambient"]
    over = {k: unpaths(codec.decode(v)) for k, v in amb["settings"]["set"].items()}
    tz = codec._untz(amb["timezone"]) if amb["timezone"] else None
    with override_settings(**over):
        if amb["settings"]["deleted"]:
            raise NotImplementedError("deleted settings are not supported by this driver yet")
        with translation.override(amb["language"]):
            if tz is not None:
                timezone.activate(tz)
            try:
                return execute(case["kind"], case["input"])
            finally:
                timezone.deactivate()


def execute(kind, inp):
    if kind == "template":
        from django.template.engine import Engine

        e = inp["engine"]
        engine = Engine(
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
        out = engine.render_to_string(codec.decode(inp["template_name"]), codec.decode(inp["context"]))
        return {"output": str(out)}
    if kind == "call":
        modname, name = inp["func"].rsplit(".", 1)
        fn = getattr(importlib.import_module(modname), name)
        value = fn(*codec.decode(inp["args"]), **codec.decode(inp["kwargs"]))
        if isinstance(value, types.GeneratorType):
            return {"value": {"$iter": codec.encode(list(value))}}
        return {"value": codec.encode(value)}
    raise ValueError("unknown kind %r" % kind)


def main():
    args = sys.argv[1:]
    mutant = args[args.index("--mutant") + 1] if "--mutant" in args else None
    configure()
    if mutant:
        import mutants

        mutants.apply(mutant)
    for line in sys.stdin:
        case = json.loads(line)
        try:
            result = run_case(case)
        except codec.Unencodable as e:
            result = {"driver_error": "result not encodable: %s" % e}
        except Exception as e:
            t = type(e)
            result = {"error": {"type": "%s.%s" % (t.__module__, t.__qualname__), "message": str(e)}}
        # Paths in answers are reported relative to the tests root, as the goldens store them.
        text = json.dumps({"id": case["id"], "result": result}, ensure_ascii=False)
        sys.stdout.write(text.replace(json.dumps(TESTS)[1:-1], "$TESTS") + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
