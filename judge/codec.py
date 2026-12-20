"""judge/codec.py — typed JSON encoding for judge cases (inputs, outputs, errors).

Every value that crosses the judge protocol is encoded here, so the Python
extractor, the Django driver and the future Rust driver agree on one format.

Plain JSON str/int/bool/null/finite-float stand for themselves. Everything else
is a one-key object whose key starts with "$" (see ENCODING in judge/README.md).
A value that has no exact encoding raises Unencodable: the extractor then drops
the case and records the reason. There is no repr() fallback, on purpose: a
golden that a non-Python replayer cannot rebuild is not a golden.
"""
import base64
import datetime
import decimal
import json
import importlib
import ast
import functools
import math
import os
import re
import uuid
from collections import OrderedDict

# Django objects that are encoded as their constructor call ({"$obj": class, args, kwargs}).
# record.py stashes the constructor arguments on every instance of these classes; an object
# is encodable only if rebuilding it from those arguments gives the same state (fingerprint).
OBJECT_MODULES = ("django.forms.fields", "django.forms.widgets", "django.forms.renderers",
                  "django.core.signing", "django.core.validators")
INIT_ATTRS = ("_zangar_init", "_constructor_args")  # ours, and @deconstructible's


class Unencodable(Exception):
    """The value has no exact typed-JSON form; the message names the type."""


def _type_name(v):
    t = type(v)
    return "%s.%s" % (t.__module__, t.__qualname__)


def _path(v):
    return "%s.%s" % (v.__module__, v.__qualname__)


def _importable(path, v):
    """True if `path` (module.name) imports back to v (or to a wrapper of v)."""
    modname, _, name = path.rpartition(".")
    if modname == "builtins":
        import builtins

        return isinstance(v, type) and getattr(builtins, name, None) is v
    if not modname.startswith("django.") or "<" in path:
        return False
    try:
        got = getattr(importlib.import_module(modname), name)
    except (ImportError, AttributeError):
        return False
    return got is v or getattr(got, "__wrapped__", None) is v


def _resolve(path):
    modname, _, name = path.rpartition(".")
    if modname == "builtins":
        import builtins

        got = getattr(builtins, name)
        if not isinstance(got, type):
            raise ValueError("only builtin types can be decoded: %r" % path)
        return got
    if not modname.startswith("django."):
        raise ValueError("only django.* names can be decoded: %r" % path)
    return getattr(importlib.import_module(modname), name)


def _is_lazy_regex(v):
    func = v.__dict__.get("_setupfunc")
    return getattr(func, "__qualname__", "") == "_lazy_re_compile.<locals>._compile" or (
        v.__dict__.get("_wrapped") is not None and type(v.__dict__.get("_wrapped")) is re.Pattern)


def init_args(v):
    d = getattr(v, "__dict__", None) or {}
    for attr in INIT_ATTRS:
        if attr in d:
            return d[attr]
    return None


def fingerprint(v, _seen=()):
    """Structural state of a value, for "is this object exactly as constructed?" checks.
    Constructor stashes and cached_property caches are not state."""
    from django.utils.functional import LazyObject, Promise, cached_property, empty

    if id(v) in _seen or len(_seen) > 12:
        return "<cycle>"
    seen = _seen + (id(v),)
    t = type(v)
    if v is None or t in (bool, int, float, str, bytes, decimal.Decimal, datetime.date,
                          datetime.datetime, datetime.time, datetime.timedelta, uuid.UUID):
        return (t.__name__, repr(v))
    if t in (list, tuple):
        return (t.__name__, tuple(fingerprint(x, seen) for x in v))
    if isinstance(v, dict) and t.__module__ in ("builtins", "collections"):
        return (t.__name__, tuple((fingerprint(k, seen), fingerprint(x, seen)) for k, x in v.items()))
    if t in (set, frozenset):
        return (t.__name__, tuple(sorted(repr(fingerprint(x, seen)) for x in v)))
    if isinstance(v, type):
        return ("class", _path(v))
    if isinstance(v, Promise):
        return ("lazy", str(v))
    if isinstance(v, LazyObject):
        if _is_lazy_regex(v):  # forcing it only compiles a pattern
            if v._wrapped is empty:
                v._setup()
            return fingerprint(v._wrapped, seen)  # a lazy wrapper behaves as what it wraps
        if v._wrapped is empty:  # never force other lazy objects (side effects)
            return ("lazyobject", getattr(v.__dict__.get("_setupfunc"), "__qualname__", "?"))
        return fingerprint(v._wrapped, seen)
    if isinstance(v, re.Pattern):
        return ("re", v.pattern, v.flags)
    if callable(v) and not hasattr(v, "__dict__") or t.__name__ in ("function", "method", "builtin_function_or_method"):
        return ("callable", getattr(v, "__module__", None), getattr(v, "__qualname__", repr(t)))
    d = getattr(v, "__dict__", None)
    if d is None:
        return (_path(t), repr(v))
    items = []
    if isinstance(v, dict):  # dict subclasses (MultiValueDict ...): contents, then attributes
        items.append(("<items>", tuple((fingerprint(k, seen), fingerprint(x, seen)) for k, x in dict.items(v))))
    elif isinstance(v, (list, tuple)):
        items.append(("<items>", tuple(fingerprint(x, seen) for x in v)))
    for k in sorted(d):
        if k in INIT_ATTRS or isinstance(getattr(t, k, None), (cached_property, __import__("functools").cached_property)):
            continue
        items.append((k, fingerprint(d[k], seen)))
    return (_path(t), tuple(items))


def _encode_object(v, d):
    args = init_args(v)
    if args is None:
        raise Unencodable(_type_name(v) + " (no constructor arguments recorded)")
    enc = {"$obj": _path(type(v)), "args": encode(list(args[0]), d), "kwargs": encode(dict(args[1]), d)}
    import warnings

    try:
        with warnings.catch_warnings():  # rebuilding must not warn into the test's own capture
            warnings.simplefilter("ignore")
            rebuilt = decode(enc)
    except Exception as e:
        raise Unencodable("%s (cannot be rebuilt: %s)" % (_type_name(v), type(e).__name__))
    if fingerprint(rebuilt) != fingerprint(v):
        raise Unencodable(_type_name(v) + " (state changed after construction)")
    return enc


def mutations(inp, args, kwargs, sub=lambda v: v):
    """Plain-data arguments a call changed in place: {"args": {index: after}, "kwargs": {name:
    after}} or None. Arguments holding objects ($obj) are not compared; `sub` maps paths as
    the input was stored."""
    out = {}
    pairs = [("args", str(i), a, inp["args"][i]) for i, a in enumerate(args)]
    before_kw = dict((k, x) for k, x in inp["kwargs"]["$dict"])
    pairs += [("kwargs", k, x, before_kw.get(k)) for k, x in kwargs.items()]
    for group, key, value, before in pairs:
        if '"$obj"' in canonical(before):
            continue
        try:
            after = json.loads(sub(json.dumps(encode(value), ensure_ascii=False)))
        except Unencodable:
            after = {"$unencodable": True}
        if canonical(after) != canonical(before):
            out.setdefault(group, {})[key] = after
    return out or None


TESTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reference", "django", "tests")


@functools.lru_cache(maxsize=None)
def _statement_lines(filename):
    """{line: is a raise/assert statement} for every line a statement of the file covers."""
    try:
        with open(filename, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except Exception:
        return None
    lines = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt):
            continue
        bodies = [b for f in ("body", "orelse", "finalbody", "handlers", "cases") for b in getattr(node, f, None) or []]
        if bodies:  # compound statement: only its header (if/while test, with items, decorators...)
            first = min(getattr(b, "lineno", node.lineno) for b in bodies)
            start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
            end = max(start, first - 1) if first > node.lineno else node.lineno
        else:
            start, end = node.lineno, node.end_lineno or node.lineno
        for n in range(start, end + 1):
            if n not in lines or not bodies:
                lines[n] = isinstance(node, (ast.Raise, ast.Assert))
    return lines


def _stdlib_dirs():
    import sysconfig

    paths = sysconfig.get_paths()
    dirs = {os.path.realpath(paths[k]) + os.sep for k in ("stdlib", "platstdlib") if paths.get(k)}
    site = {os.path.realpath(paths[k]) + os.sep for k in ("purelib", "platlib") if paths.get(k)}
    return tuple(sorted(dirs)), tuple(sorted(site))  # site-packages may sit under the stdlib dir


_STDLIB_DIRS, _SITE_DIRS = _stdlib_dirs()


def _is_stdlib(filename):
    return filename.startswith(_STDLIB_DIRS) and not filename.startswith(_SITE_DIRS)


def message_origin(e):
    """'interpreter' when the exception's text was written by Python itself, not by Django or
    the test: the innermost traceback frame is outside Django and the tests (stdlib code, or a
    C builtin called from there), or it is Django/test code whose statement at that line is not
    a raise/assert (the error came out of a builtin it called: len(), int(), a dict lookup...).
    Messages Django builds from such text in its own raise statement stay Django-written."""
    import django

    tb = e.__traceback__
    if tb is None:
        return None
    while tb.tb_next is not None:
        tb = tb.tb_next
    raw = tb.tb_frame.f_code.co_filename
    if raw.startswith("<"):  # <frozen importlib._bootstrap> and the like: Python's own code
        return "interpreter"
    filename = os.path.realpath(raw)
    own = (os.path.dirname(os.path.realpath(django.__file__)) + os.sep, os.path.realpath(TESTS_DIR) + os.sep)
    if not filename.startswith(own):
        # stdlib text is Python's; other installed packages (asgiref, sqlparse...) keep exact text
        return "interpreter" if _is_stdlib(filename) else None
    lines = _statement_lines(filename)
    if lines is None or lines.get(tb.tb_lineno, True):
        return None
    return "interpreter"


def comparable(expected, got):
    """(expected, got) as the judge compares them: where the expected answer holds an error
    record marked origin "interpreter", drop its message from both sides (and the marker from
    the answer), so only the error type (and ValidationError details) must match."""
    if isinstance(expected, dict) and isinstance(got, dict):
        if expected.get("origin") == "interpreter" and "type" in expected:
            strip = lambda r: {k: v for k, v in r.items() if k not in ("message", "origin")}  # noqa: E731
            return strip(expected), strip(got)
        e2, g2 = dict(expected), dict(got)
        for k in expected:
            if k in got:
                e2[k], g2[k] = comparable(expected[k], got[k])
        return e2, g2
    if isinstance(expected, list) and isinstance(got, list) and len(expected) == len(got):
        pairs = [comparable(a, b) for a, b in zip(expected, got)]
        return [a for a, _ in pairs], [b for _, b in pairs]
    return expected, got


def error_record(e):
    """An exception as the judge compares it: exact type and message; for ValidationError
    also every message and code (forms tests assert on codes). When Python itself wrote the
    message (message_origin), the record says so and the judge compares only the type."""
    t = type(e)
    rec = {"type": "%s.%s" % (t.__module__, t.__qualname__), "message": str(e)}
    if message_origin(e) == "interpreter":
        rec["origin"] = "interpreter"
    if rec["type"] == "django.core.exceptions.ValidationError":
        if hasattr(e, "error_dict"):
            rec["validation"] = {"$dict": [[k, [[str(m), x.code] for x in errs for m in x.messages]]
                                           for k, errs in e.error_dict.items()]}
        else:
            rec["validation"] = [[str(m), x.code] for x in e.error_list for m in x.messages]
    return rec


def _offset(off):
    """utcoffset() in seconds (None when naive). Pinned so the port must resolve zone rules,
    gaps and folds the way Python's zoneinfo does, not just echo the wall time."""
    if off is None:
        return None
    secs = off.days * 86400 + off.seconds
    return secs + off.microseconds / 1e6 if off.microseconds else secs


def _tz(tzinfo):
    if tzinfo is None:
        return None
    key = getattr(tzinfo, "key", None)  # zoneinfo.ZoneInfo
    if isinstance(key, str):
        return {"zone": key}
    if isinstance(tzinfo, datetime.timezone):
        init = tzinfo.__getinitargs__()  # (offset,) or (offset, name): keeps "named or not"
        off = init[0]
        name = init[1] if len(init) > 1 else None
        if tzinfo is datetime.timezone.utc:
            name = "$utc"
        secs = off.days * 86400 + off.seconds
        return {"offset": secs + off.microseconds / 1e6 if off.microseconds else secs, "name": name}
    raise Unencodable("tzinfo " + _type_name(tzinfo))


def encode(v, _depth=0):
    if _depth > 50:
        raise Unencodable("nesting deeper than 50")
    d = _depth + 1
    t = type(v)
    if v is None or t is bool or t is int or t is str:
        return v
    if t is float:
        if math.isnan(v):
            return {"$float": "nan"}
        if math.isinf(v):
            return {"$float": "inf" if v > 0 else "-inf"}
        return v
    if t is list:
        return [encode(x, d) for x in v]
    if t is tuple:
        return {"$tuple": [encode(x, d) for x in v]}
    if t is dict:
        return {"$dict": [[encode(k, d), encode(x, d)] for k, x in v.items()]}
    if t is OrderedDict:
        return {"$ordereddict": [[encode(k, d), encode(x, d)] for k, x in v.items()]}
    if t in (set, frozenset):
        items = [encode(x, d) for x in v]
        items.sort(key=lambda x: json.dumps(x, sort_keys=True))
        return {"$set" if t is set else "$frozenset": items}
    if t is bytes:
        return {"$bytes": base64.b64encode(v).decode("ascii")}
    if t is bytearray:
        return {"$bytearray": base64.b64encode(bytes(v)).decode("ascii")}
    if t is decimal.Decimal:
        return {"$decimal": str(v)}
    if t is datetime.datetime:
        return {"$datetime": v.replace(tzinfo=None).isoformat(), "tz": _tz(v.tzinfo), "fold": v.fold,
                "offset": _offset(v.utcoffset())}
    if t is datetime.date:
        return {"$date": v.isoformat()}
    if t is datetime.time:
        return {"$time": v.replace(tzinfo=None).isoformat(), "tz": _tz(v.tzinfo), "fold": v.fold,
                "offset": _offset(v.utcoffset())}
    if t is datetime.timedelta:
        return {"$timedelta": [v.days, v.seconds, v.microseconds]}
    if isinstance(v, datetime.tzinfo) and t.__module__ in ("zoneinfo", "datetime"):
        return {"$tzinfo": _tz(v)}
    # Django string types: checked by exact type, never by isinstance on str subclasses.
    if t is uuid.UUID:
        return {"$uuid": str(v)}
    if isinstance(v, re.Pattern) and t is re.Pattern:
        return {"$regex": encode(v.pattern, d), "flags": v.flags}
    if isinstance(v, type):
        if _importable(_path(v), v):
            return {"$class": _path(v)}
        raise Unencodable("class " + _path(v))
    if t.__name__ == "function":
        if _importable("%s.%s" % (v.__module__, v.__name__), v):
            return {"$func": "%s.%s" % (v.__module__, v.__name__)}
        raise Unencodable("function " + getattr(v, "__qualname__", "?"))
    name = _type_name(v)
    if name.startswith("django."):
        from django.utils.datastructures import MultiValueDict
        from django.utils.functional import LazyObject, Promise, empty

        if isinstance(v, Promise):
            func, args, kw, *results = v.__reduce__()[1]
            if results != [str]:
                raise Unencodable("lazy object of " + repr(results))
            recipe = {"$lazy": encode(func, d), "args": encode(list(args), d), "kwargs": encode(dict(kw), d)}
            try:  # only after the recipe encoded: a test-defined lazy function is never run here
                recipe["text"] = str(v)  # the answer a port must give, not only the recipe
            except Exception as e:
                raise Unencodable("lazy text raises %s" % type(e).__name__)
            return recipe
        if isinstance(v, LazyObject):  # only _lazy_re_compile's lazily compiled regex
            if not _is_lazy_regex(v):
                raise Unencodable(name)
            if v._wrapped is empty:
                v._setup()
            return encode(v._wrapped, d)
        if name == "django.http.request.QueryDict":
            return {"$querydict": [[encode(k, d), encode(list(vs), d)] for k, vs in v.lists()],
                    "mutable": v._mutable, "encoding": v.encoding}
        if type(v) is MultiValueDict:
            return {"$multivaluedict": [[encode(k, d), encode(list(vs), d)] for k, vs in v.lists()]}
        if type(v).__module__ in OBJECT_MODULES:
            return _encode_object(v, d)
    if name == "django.utils.safestring.SafeString":
        return {"$safe": str.__str__(v)}
    raise Unencodable(name)


def _untz(spec):
    if spec is None:
        return None
    if "zone" in spec:
        import zoneinfo

        return zoneinfo.ZoneInfo(spec["zone"])
    if spec["name"] == "$utc":
        return datetime.timezone.utc
    off = datetime.timedelta(seconds=spec["offset"])
    return datetime.timezone(off) if spec["name"] is None else datetime.timezone(off, spec["name"])


def decode(v):
    if isinstance(v, list):
        return [decode(x) for x in v]
    if not isinstance(v, dict):
        return v
    if len(v) == 0:
        raise ValueError("bare JSON object is not a valid encoding")
    tag = next(k for k in v if k.startswith("$")) if any(k.startswith("$") for k in v) else None
    x = v.get(tag)
    if tag == "$float":
        return float(x)
    if tag == "$tuple":
        return tuple(decode(i) for i in x)
    if tag == "$dict":
        return {decode(k): decode(i) for k, i in x}
    if tag == "$ordereddict":
        return OrderedDict((decode(k), decode(i)) for k, i in x)
    if tag == "$set":
        return {decode(i) for i in x}
    if tag == "$frozenset":
        return frozenset(decode(i) for i in x)
    if tag == "$bytes":
        return base64.b64decode(x)
    if tag == "$bytearray":
        return bytearray(base64.b64decode(x))
    if tag == "$decimal":
        return decimal.Decimal(x)
    if tag == "$datetime":
        return datetime.datetime.fromisoformat(x).replace(tzinfo=_untz(v["tz"]), fold=v["fold"])
    if tag == "$date":
        return datetime.date.fromisoformat(x)
    if tag == "$time":
        return datetime.time.fromisoformat(x).replace(tzinfo=_untz(v["tz"]), fold=v["fold"])
    if tag == "$timedelta":
        return datetime.timedelta(days=x[0], seconds=x[1], microseconds=x[2])
    if tag == "$tzinfo":
        return _untz(x)
    if tag == "$iter":
        return iter(decode(x))
    if tag == "$safe":
        from django.utils.safestring import SafeString

        return SafeString(x)
    if tag == "$uuid":
        return uuid.UUID(x)
    if tag == "$regex":
        return re.compile(decode(x), v["flags"])
    if tag in ("$class", "$func"):
        return _resolve(x)
    if tag == "$lazy":
        from django.utils.functional import lazy

        return lazy(decode(x), str)(*decode(v["args"]), **decode(v["kwargs"]))
    if tag == "$querydict":
        from django.http import QueryDict

        q = QueryDict(mutable=True, encoding=v["encoding"])
        for k, vs in x:
            q.setlist(decode(k), decode(vs))
        q._mutable = v["mutable"]
        return q
    if tag == "$multivaluedict":
        from django.utils.datastructures import MultiValueDict

        return MultiValueDict({decode(k): decode(vs) for k, vs in x})
    if tag == "$obj":
        cls = _resolve(x)
        if not isinstance(cls, type) or cls.__module__ not in OBJECT_MODULES:
            raise ValueError("not a constructible class: %r" % x)
        return cls(*decode(v["args"]), **decode(v["kwargs"]))
    raise ValueError("unknown tag %r" % tag)


def canonical(obj):
    """Canonical JSON text: the byte form used for hashing and for golden files."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
