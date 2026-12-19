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
import math
from collections import OrderedDict


class Unencodable(Exception):
    """The value has no exact typed-JSON form; the message names the type."""


def _type_name(v):
    t = type(v)
    return "%s.%s" % (t.__module__, t.__qualname__)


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
    name = _type_name(v)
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
    raise ValueError("unknown tag %r" % tag)


def canonical(obj):
    """Canonical JSON text: the byte form used for hashing and for golden files."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
