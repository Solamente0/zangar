"""judge/drivers/mutants.py — deliberate behavior changes used to prove the judge catches breakage.

Kit prompt 00b step 3: run the judge against deliberately broken reference code and confirm it
FAILS on each mutation. Each mutant is applied by monkeypatching inside the reference driver
process (judge/drivers/django_driver.py --mutant NAME); reference/django/ is never edited.

Every mutant names the kind of breakage it stands for, so the gate report can show that
outputs, value types, error paths, error messages and engine options are all compared.
"""
import html as _html

MUTANTS = {}


def mutant(name, what):
    def register(fn):
        MUTANTS[name] = (what, fn)
        return fn

    return register


@mutant("escape-quote", "output format: html.escape stops escaping the single quote")
def _escape_quote():
    from django.utils import html
    from django.utils.safestring import SafeString

    html.escape = lambda text: SafeString(_html.escape(str(text)).replace("&#x27;", "'"))


@mutant("slugify-case", "output format: slugify keeps upper case")
def _slugify_case():
    import re
    import unicodedata

    from django.utils import text

    def slugify(value, allow_unicode=False):
        value = str(value)
        if allow_unicode:
            value = unicodedata.normalize("NFKC", value)
        else:
            value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
        value = re.sub(r"[^\w\s-]", "", value)  # .lower() dropped
        return re.sub(r"[-\s]+", "-", value).strip("-_")

    text.slugify = slugify


@mutant("if-gt", "flipped comparison: {% if a > b %} behaves like >=")
def _if_gt():
    from django.template import smartif

    smartif.OPERATORS[">"] = smartif.infix(10, lambda context, x, y: x.eval(context) >= y.eval(context))


@mutant("block-tag-message", "error message: 'Invalid block tag' text loses its hint")
def _block_tag_message():
    from django.template.base import Parser

    def invalid_block_tag(self, token, command, parse_until=None):
        raise self.error(token, "Invalid block tag on line %d: '%s'." % (token.lineno, command))

    Parser.invalid_block_tag = invalid_block_tag


@mutant("string-if-invalid-case", "engine option: string_if_invalid is lower-cased (only seen when it is set)")
def _string_if_invalid():
    from django.template.engine import Engine

    orig = Engine.__init__

    def __init__(self, *args, **kwargs):
        orig(self, *args, **kwargs)
        self.string_if_invalid = self.string_if_invalid.lower()

    Engine.__init__ = __init__


@mutant("default-filter", "wrong condition: |default only replaces None, not other falsy values")
def _default_filter():
    from django.template import defaultfilters

    def default(value, arg):
        return arg if value is None else value

    defaultfilters.register.filters["default"] = default


@mutant("parse-date-error", "dropped error path: parse_date returns None for an invalid date")
def _parse_date_error():
    from django.utils import dateparse

    orig = dateparse.parse_date

    def parse_date(value):
        try:
            return orig(value)
        except ValueError:
            return None

    dateparse.parse_date = parse_date


@mutant("interpreter-error-type", "error type: a Python-written error (parse_date's invalid month) changes type")
def _interpreter_error_type():
    from django.utils import dateparse

    orig = dateparse.parse_date

    def parse_date(value):
        try:
            return orig(value)
        except ValueError as e:
            raise TypeError(str(e)) from None

    dateparse.parse_date = parse_date


CONTROLS = {}


def control(name, what):
    def register(fn):
        CONTROLS[name] = (what, fn)
        return fn

    return register


@control("interpreter-message-reworded", "a Python-written error keeps its type but its text changes (must still pass)")
def _interpreter_message_reworded():
    from django.utils import dateparse

    orig = dateparse.parse_date

    def parse_date(value):
        try:
            return orig(value)
        except ValueError:
            raise ValueError("reworded by the control") from None

    dateparse.parse_date = parse_date


@mutant("dateformat-D", "output format: 'D' (weekday) is lower case")
def _dateformat_d():
    from django.utils.dateformat import DateFormat

    orig = DateFormat.D
    DateFormat.D = lambda self: orig(self).lower()


@mutant("mark-safe-type", "value type: mark_safe returns a plain str instead of SafeString")
def _mark_safe_type():
    from django.utils import safestring

    orig = safestring.mark_safe
    safestring.mark_safe = lambda s: str(s) if isinstance(s, str) and not hasattr(s, "__html__") else orig(s)


@mutant("numberformat-grouping", "option ignored: numberformat.format drops force_grouping")
def _numberformat_grouping():
    from django.utils import numberformat

    orig = numberformat.format

    def fmt(number, decimal_sep, decimal_pos=None, grouping=0, thousand_sep="", force_grouping=False, use_l10n=None):
        return orig(number, decimal_sep, decimal_pos, grouping, thousand_sep, False, use_l10n)

    numberformat.format = fmt


@mutant("no-deprecation-warning", "missing warning: Django's RemovedInDjango* deprecation warnings are not emitted")
def _no_deprecation_warning():
    import warnings

    orig = warnings.warn

    def warn(message, category=None, *args, **kwargs):
        cat = type(message) if isinstance(message, Warning) else category
        if cat is not None and cat.__name__.startswith("RemovedInDjango"):
            return None
        return orig(message, category, *args, **kwargs)

    warnings.warn = warn


@mutant("warm-cache-stale", "warm path only: the cached loader serves an empty template on a cache hit")
def _warm_cache_stale():
    from django.template.base import Template
    from django.template.loaders import cached

    orig = cached.Loader.get_template

    def get_template(self, template_name, skip=None):
        key = self.cache_key(template_name, skip)
        hit = self.get_template_cache.get(key)
        if hit is not None and not isinstance(hit, type) and not isinstance(hit, Exception):
            return Template("", self.engine)
        return orig(self, template_name, skip)

    cached.Loader.get_template = get_template


@mutant("signer-separator", "output format: Signer.sign joins value and signature with ';' instead of sep")
def _signer_separator():
    from django.core import signing

    orig = signing.Signer.sign

    def sign(self, value):
        signed = orig(self, value)
        head, _, sig = signed.rpartition(self.sep)
        return head + ";" + sig

    signing.Signer.sign = sign


@mutant("field-required-message", "error message: a required form field's message is reworded")
def _field_required_message():
    from django.forms import fields

    fields.Field.default_error_messages = dict(fields.Field.default_error_messages, required="This field is needed.")


@mutant("text-input-type", "widget attribute: TextInput renders type=\"txt\"")
def _text_input_type():
    from django.forms import widgets

    widgets.TextInput.input_type = "txt"


@mutant("max-length-boundary", "off by one: MaxLengthValidator rejects a value of exactly max length")
def _max_length_boundary():
    from django.core import validators

    validators.MaxLengthValidator.compare = lambda self, a, b: a >= b


@mutant("timestamp-max-age-boundary", "off by one (clock input): TimestampSigner rejects a signature exactly max_age old")
def _timestamp_max_age():
    import datetime
    import time

    from django.core import signing

    def unsign(self, value, max_age=None):
        result = signing.Signer.unsign(self, value)
        value, timestamp = result.rsplit(self.sep, 1)
        timestamp = signing.b62_decode(timestamp)
        if max_age is not None:
            if isinstance(max_age, datetime.timedelta):
                max_age = max_age.total_seconds()
            age = time.time() - timestamp
            if age >= max_age:
                raise signing.SignatureExpired("Signature age %s > %s seconds" % (age, max_age))
        return value

    signing.TimestampSigner.unsign = unsign


@mutant("checkbox-mutates-attrs", "side effect: CheckboxInput.get_context writes 'checked' into the caller's attrs")
def _checkbox_mutates_attrs():
    from django.forms import widgets

    orig = widgets.CheckboxInput.get_context

    def get_context(self, name, value, attrs):
        context = orig(self, name, value, attrs)
        if attrs is not None and self.check_test(value):
            attrs["checked"] = True
        return context

    widgets.CheckboxInput.get_context = get_context


def apply(name):
    table = {**MUTANTS, **CONTROLS}
    if name not in table:
        raise SystemExit("unknown mutant %r; known: %s" % (name, ", ".join(sorted(table))))
    table[name][1]()
