<!-- migration/RULEBOOK.md — the translation rulebook for the Zangar port (Django 6.1.4 -> Rust); read-only inside every loop -->
# Translation Rulebook — Python (Django 6.1.4) → Rust (Zangar)

> **The meta-rule: if two agents could answer a question differently, the
> answer goes in this file.** This document is read by every implementer,
> reviewer, and fixer before they touch code. It is read-only inside any loop —
> amendments are queued in `migration/rulebook-amendments.md` and applied
> between batches, at a gate.

Version: **draft 0.1 (2026-12-20, Step 1)**, written from the kit template
(`migration-kit/templates/RULEBOOK.md`), guide §4–§6, the feasibility report and
the dependency map (`migration/step-1/DEPMAP-REPORT.md`). Concrete for the
structure-preserving scope (M1–M3: utils, conf, apps, dispatch, core
exceptions/signing/validators/checks, template, forms, i18n). The redesign
areas (models metaclass and `_meta`, QuerySet kwargs lookups, migration files,
settings module loading, app registry) are decided by design documents
D-1 … D-5 (§2.9), not by implementers.

Read this whole document before writing any code. Where this file and a skill
(`rust-best-practices`, `rust-async-patterns`) disagree, this file wins
(CLAUDE.md).

## 0. Scope and posture

- **Parity is behavior, not Python.** The judge (`judge/`, sealed) decides:
  same output text, same value and type, same error class and exact message
  (except interpreter-written messages: type only). Anything the judge or
  Django's documented API can observe is preserved; internal structure may
  differ only where a rule below says so.
- **Structure-preserving** for everything outside the redesign list: same
  file boundaries (one Python file → one Rust file, §4), same public names,
  same function and method boundaries, same control flow and evaluation
  order, same branch structure. You are translating, not improving.
- Drafts do not need to compile. **Do not run the compiler or the tests
  inside a translation loop** — Step 4 grades compilation, the judge grades
  behavior.
- First pass optimizes for **correct translation**, not performance. Mark
  known slow-but-faithful code `PERF(port): <what the fast version is>`.
- Every Rust item carries `// origin: <python path>::<qualified name>` on the
  line above it (CLAUDE.md). A Python docstring becomes a Rust doc comment
  with the same text.

## 1. Ecosystem adoption — what we use and what we ban

| Area | Decision | Why |
|---|---|---|
| Edition / toolchain | Rust 2024 edition, stable toolchain, one Cargo workspace at the repo root; crates per §4 | one style, one lockfile |
| Async model | **Sync stays sync.** A Python `def` becomes a plain `fn`; a Python `async def` (and Django's `a`-prefixed twins: `aget`, `asave` …) becomes `async fn` with the same name. Runtime: `tokio`, used only by modules whose Python origin is async or does I/O through asgiref. No `block_on` inside library code; `async_to_sync` / `sync_to_async` map to the helpers in `port::asgi` (§4 home modules) | Django's M1–M3 code is synchronous; keeping the colour of each function keeps structure and names |
| Text | Python `str` → `String` / `&str`. **Never index or slice text by byte.** Every Python operation on code points (`len`, `s[i]`, `s[a:b]`, `str.find` positions, `ljust`, `zfill`, `split(maxsplit)`, `strip(chars)`, `isdigit`/`isalnum`/`isspace`/`isidentifier`, `title`, `capitalize`, `casefold`, `expandtabs`, `splitlines`) goes through `port::pystr`, which implements CPython's definitions | Rust's byte indices and `char` predicates differ from Python's code-point indices and `str.is*` tables |
| Bytes | Python `bytes` → `Vec<u8>` / `&[u8]`; `bytearray` → `Vec<u8>`. Encode/decode only through `port::codecs` (`utf-8`, `latin-1`, `ascii`, with Python's `errors=` modes `strict`/`replace`/`ignore`/`backslashreplace`/`surrogateescape` as used) | lossy decoding rules must match Python's exactly |
| Integers | Python `int` → `i64` by default. Where the value can exceed `i64` (user input parsed with `int()`, `intcomma`, base conversions, `Decimal` exponents, factorial-like growth) use `port::int::PyInt` (big integer). The inventory names every such site | Python ints never overflow; a silent wrap is a parity bug |
| Floats | `f64`. Text of a float only through `port::fmt` (`repr`, `str`, `%`-formatting, `format()` specs) | Rust's `Display` for `f64` is not Python's `repr` (`1e+16` vs `10000000000000000`) |
| Decimal | `port::decimal::Decimal`, a Python-`decimal`-compatible type (context precision 28, `ROUND_HALF_EVEN` default, all rounding modes Django uses, `quantize`, `normalize`, signed zero, `NaN`/`Infinity`, exponent and `as_tuple()`), built on `bigdecimal`. No other decimal crate | `floatformat`, `DecimalField`, `DecimalValidator` and number formatting depend on these semantics |
| Date and time | `port::datetime` mirrors Python's `date`, `time`, `datetime`, `timedelta`, `tzinfo` (naive vs aware, `fold`, `utcoffset()`, `datetime.timezone` fixed offsets, `ZoneInfo`), built on `jiff` (tz database). No `chrono`, no `time` crate. `time.time()` and `datetime.now()` only through `port::clock` (the judge freezes it) | one choice everywhere (guide §5); judge cases pin `tz`, `fold`, `offset` |
| Regular expressions | Every `re.compile` / `re.match` / `re.sub` / `_lazy_re_compile` goes through `port::re` with **Django's pattern text unchanged** and Python flags mapped. Backed by `fancy-regex`. Direct use of `regex` or `fancy-regex` outside `port::re` is banned. `port::re` owns the known differences (Python `$` also matches before a final `\n`; `re.match` anchors at the start only; `fullmatch`; `\Z`; group naming `(?P<n>)`; `re.ASCII`/`re.IGNORECASE`/`re.MULTILINE`/`re.DOTALL`/`re.VERBOSE`) | URL patterns and validators need lookaround; Python semantics must be preserved byte for byte |
| Ordered maps and sets | Python `dict` → `IndexMap` (insertion order); `OrderedDict` → `IndexMap`; `set` → `IndexSet` **only** where iteration order cannot reach output; where a Python `set`'s iteration order reaches output or an error message, `TODO(port): set order` plus an inventory row. `HashMap`/`HashSet` are banned in translated code (allowed inside `port::` internals for lookups never iterated) | output order is observable |
| Serialization | `serde` + `serde_json` for JSON; JSON text must match Python's `json.dumps` defaults (`", "` / `": "` separators, `ensure_ascii=True`, key order) through `port::json` | `json_script`, `JSONField`, signing payloads |
| Hashing / crypto | `hmac`, `sha1`, `sha2`, `md-5`, `pbkdf2`, `base64` (RustCrypto family) behind `port::hashlib` / `port::hmac` / `port::base64` with Python's function names | signing, hashers |
| Errors | §2.1 | |
| Third-party deps | **None** without a row in `migration/DEPENDENCIES.md` (crate, version, why, which module). The ones named in this table are pre-approved and must be listed there before first use | CLAUDE.md |
| Lints | `#![deny(clippy::all)]`, `clippy -D warnings` at Step 4; **no `unwrap()`/`expect()` outside tests** except on a documented invariant (`expect("<invariant>")` with `// INVARIANT:` comment); no `unsafe` without §3 | guide non-negotiables |

## 2. Constructs with no equivalent — one canonical mapping each

An implementer who invents a second mapping for a listed construct is
violating a rule; a reviewer who sees an unlisted construct flags it for this
table (queue an amendment) and applies the UNKNOWN rule meanwhile.

### 2.1 Exceptions

| Source construct | Canonical target translation | Notes |
|---|---|---|
| Any function that can raise | returns `PyResult<T>` = `Result<T, Exc>` (`port::exc`) | one error type crate-wide, not one enum per module (deviation from guide §5, DEV-002) |
| Exception class (`class ValidationError(Exception)`, builtins `ValueError`, `TypeError`, `KeyError` …) | a `static` `ExcClass { module, qualname, parent }` declared in the **origin module** of the class (`django.core.exceptions` → `core/exceptions.rs`; builtins → `port::exc::builtins`) | the judge compares `module.qualname`; hierarchy is data |
| `raise X(msg)` | `return Err(Exc::new(&X, msg))`; payload-carrying exceptions (`ValidationError` with `code`/`params`/`error_dict`/`error_list`, `KeyError(key)`) use their typed payload constructor in the origin module | message text identical, including `%` interpolation |
| `except X:` / `except (X, Y) as e:` | `match r { Err(e) if e.is_instance(&X) \|\| e.is_instance(&Y) => …, other => other? }` — subclass semantics via `is_instance` | never match on the message |
| `raise … from e` / implicit context | `Exc::with_cause(e)` / `with_context(e)` | kept for `__cause__` checks |
| `try: … finally:` | a scope guard (`port::defer`) or explicit code on every path; never drop the error | |
| `assert` in library code | `debug_assert!` **only** if Django's behavior under `python -O` is irrelevant; otherwise translate as the raise of `AssertionError` | judge runs without `-O` |
| `warnings.warn(msg, Category, stacklevel)` | `port::warnings::warn(&Category, msg)` | deprecation warnings are observed by tests (mutant `no-deprecation-warning` is caught) |

**The error-recovery rule:** Python code here rarely uses sentinels for
errors, but where a function returns `None`/`-1`/`False` for "not found"
**and** raises for "invalid", keep both: `Option`/`bool` for the first,
`Err` for the second. Every guard row in the inventory records which kind it
is — `allocation-guard` or `precondition-guard`.

### 2.2 Values, `None`, arguments

| Source construct | Canonical target translation | Notes |
|---|---|---|
| `None` as "absent" | `Option<T>` | |
| `None` that is a meaningful value distinct from "not passed" (sentinel `empty`, `NOT_PROVIDED`, `_sentinel = object()`) | a dedicated enum in the origin module (`enum Arg<T> { NotProvided, Given(Option<T>) }`) or the origin's own sentinel type | `None` and missing differ in Django in many places |
| Positional args with defaults, keyword args | required params stay positional; optional ones become a `<FnName>Args` (or `<Class>Options`) struct with `Default` holding **the same default values**, plus a builder-free struct literal at call sites | one struct per signature; names = Python parameter names |
| `*args` | `&[T]` / `Vec<T>` | |
| `**kwargs` passed through to `super()` or another callee | explicit struct composition: the callee's `…Args` struct is a field of the caller's | no catch-all maps (guide §5) |
| `**kwargs` that is genuinely open (`format_html(**kwargs)`, `QuerySet.filter(**kwargs)`, template tag kwargs, `Signal.send(**named)`) | `IndexMap<String, Value>` (or the typed lookup API of D-2 for the ORM) | the inventory lists each such site |
| Duck-typed parameter with a closed set of types | enum | |
| Duck-typed parameter with an open set (anything with `__str__`, any iterable, file-like objects) | trait (`port::proto`: `PyStr`, `PyIter`, `FileLike` …) or `&dyn` of it | |
| A dynamically typed value (template context values, filter arguments, `Signal` payloads, `JSONField` data, `cache` values, ValidationError `params`) | `port::value::Value` (enum: `None`, `Bool`, `Int`, `Float`, `Str`, `SafeStr`, `Bytes`, `List`, `Tuple`, `Dict`, `Decimal`, `Date`, `Time`, `DateTime`, `TimeDelta`, `Lazy`, `Object(Rc<dyn PyObject>)`) | the template engine's variable resolution (`.attr`, `[key]`, call) runs on `PyObject` (D-6) |

### 2.3 Classes and objects

| Source construct | Canonical target translation | Notes |
|---|---|---|
| Class with instance attributes | `struct` with the same field names | `self._x` stays `_x` |
| Single inheritance, overridden methods | base `struct` + `trait <Base>Methods` with default methods; the subclass holds the base as field `base` (composition) and implements the trait, overriding what Python overrides | `super().m()` → `self.base.m()` or `<Base as Trait>::m(self)` — explicit, never implicit |
| Multiple inheritance / mixins | one trait per mixin with default methods; **document the MRO** in the class's doc comment (`/// MRO: A, B, C, object` copied from `X.__mro__`) and resolve every `super()` call to the next class in that MRO | generic views, forms widgets, template nodes |
| Class attribute overridden in subclasses | associated `const` or a trait method returning the value, with the base's value as the default | e.g. `input_type`, `template_name`, `default_error_messages` |
| Class attribute mutated at run time | `static` with interior mutability in `port::local` / `OnceLock` + lock | rare; inventory row |
| `__init__` | `fn new(args…) -> Self` (or `-> PyResult<Self>` if it can raise) | |
| `__str__` / `__repr__` | `impl Display` (exactly `str()`) / `impl PyRepr` (`port::proto`, exactly `repr()`) | `repr` texts appear in error messages |
| `__eq__` / `__hash__` / `__lt__` | `PartialEq` / `Hash` / `PartialOrd` implementing the same comparisons; `NotImplemented` → fall back exactly as Python's reflected-operation rules | |
| `__bool__` / `__len__` truthiness | `impl Truthy` (`port::proto`); `if x:` on a value → `x.truthy()` | `if` in templates and Python code |
| `__iter__`, generators | `impl Iterator` (lazy) when Python's laziness is observable (consumed partially, infinite, side effects); otherwise `Vec` | |
| `__getattr__`, `__getitem__`, descriptors, `property` | methods; `@property` → `fn name(&self)`; `@cached_property` → `OnceCell` field + accessor with the same name | guide §5 |
| `@classmethod` / `@staticmethod` | associated functions | |
| Metaclasses (`ModelBase`, `DeclarativeFieldsMetaclass`, `MediaDefiningClass`, `RenameMethodsBase` …) | **redesign, by design document** (D-1 models; forms' declarative fields and media follow D-1's derive pattern) | 10 sites in Django |
| Monkey-patching, `setattr` on classes or modules | forbidden; inventory row + design question | |

### 2.4 Functions and closures

| Source construct | Canonical target translation | Notes |
|---|---|---|
| Module-level function | `pub fn` (or `pub(crate) fn` when the name starts with `_`) with the same name | |
| Closure capturing variables | Rust closure; captured mutable state → `Cell`/`RefCell` only if Python mutates it | |
| Decorator returning a wrapper (`@wraps`) | a function that takes and returns `impl Fn` / a struct implementing the callable trait of the domain (view, filter, tag) | |
| `functools.lru_cache` / `cache` | `port::cache::LruCache` keyed by the same arguments, with the same `maxsize`; `cache_clear()` kept where Django calls it (settings-change receivers) | cache invalidation on `setting_changed` is observable |
| `lazy(func, *types)` / `gettext_lazy` | `port::lazy::Lazy<T>` / `LazyStr` with the recipe kept (the judge encodes `$lazy` with function and args) | |

### 2.5 Global state, threads, contexts

| Source construct | Canonical target translation | Notes |
|---|---|---|
| `settings.X` | `settings().X` returning the value; `Settings` struct fields named **exactly** like Django's settings (`DEBUG`, `USE_TZ` …, `#[allow(non_snake_case)]`), user-defined extras in `extra: IndexMap<String, Value>` | D-4 decides loading (`DJANGO_SETTINGS_MODULE` equivalent) |
| Module-level mutable globals, `threading.local`, `asgiref.local.Local` | `port::local` (`ThreadLocal` / task-local with the same lifetime rules as asgiref's `Local`) | translation activation, timezone activation, urlconf |
| Signals (`Signal`, `receiver`, weak references) | `dispatch::Signal` (port of `django/dispatch/dispatcher.py`) with explicit receiver handles; weak receivers become handles that disconnect on drop | guide §5 |
| `setting_changed` receivers clearing caches | kept, same order | test `override_settings` relies on them |

### 2.6 Text, formatting, encoding

| Source construct | Canonical target translation | Notes |
|---|---|---|
| `"%s" % x`, `"%(name)s" % d`, `%d`, `%.2f`, `%r` | `port::fmt::percent(fmt, args)` implementing CPython's `%`-formatting | message texts depend on it |
| `str.format`, f-strings with format specs | `port::fmt::format_spec` for specs (`:>10`, `:.2f`, `:,`, `!r`); plain `{}` of a `str` may use `format!` | |
| `str(x)` / `repr(x)` | `x.to_string()` via `Display` (= `str`) / `x.py_repr()` | |
| `SafeString`, `mark_safe`, `SafeData` | the port of `django/utils/safestring.py` (newtype `SafeString`), never a bool flag | autoescape decisions by type |
| `force_str`, `force_bytes`, `smart_str` | port of `django/utils/encoding.py` on `Value`/traits | |
| Unicode normalization (`unicodedata.normalize`) | `unicode-normalization` crate behind `port::unicodedata`; Unicode version must equal CPython 3.13's (15.1) | `slugify` |

### 2.7 Templates (M3)

| Source construct | Canonical target translation | Notes |
|---|---|---|
| `Library.filter` / `simple_tag` / `inclusion_tag` / `tag` registration | the ported `template/library.rs` registration API with the same names; built-in libraries register at startup in `defaulttags.rs` / `defaultfilters.rs` order | guide §5 |
| `Engine(**options)` | `Engine::new(EngineOptions { … })` with Django's option names and defaults | the judge passes `app_dirs`, `autoescape`, `builtins`, `context_processors`, `debug`, `dirs`, `file_charset`, `libraries`, `loaders`, `string_if_invalid` |
| Template node classes | structs implementing `trait Node { fn render(&self, ctx: &mut Context) -> PyResult<SafeOrStr> }` | |
| Variable resolution (`.` lookup order: dict key, attribute, list index; calling callables; `alters_data`, `do_not_call_in_templates`) | `PyObject` protocol (D-6), same order, same exceptions swallowed | `string_if_invalid` behavior |

### 2.8 I/O and the OS

| Source construct | Canonical target translation | Notes |
|---|---|---|
| `os.path`, `pathlib` | `std::path` through `port::os_path` where Python's string semantics matter (`os.path.join` absolute-component reset, `normpath`) | |
| `open()` text/binary | `std::fs` with explicit encoding through `port::codecs` | |
| `subprocess`, `os.environ` | `std::process` / `std::env` | |

### 2.9 Redesign areas — decided by design documents, not implementers

| ID | Area | Origin sites | Status |
|---|---|---|---|
| D-1 | Models: `ModelBase` metaclass, `Options` (`_meta`) → `#[derive(Model)]` generating full `_meta`; also forms' declarative metaclasses | `db/models/base.py:95`, `db/models/options.py:90`, `forms/forms.py`, `forms/widgets.py` (`MediaDefiningClass`) | **open**, needed before M3 forms' metaclass parts and before M4 |
| D-2 | Lookups and `**kwargs` queries: `filter!(a__b__icontains = x)` + string lookup grammar (rustango's), `Q`/`F` | `db/models/query.py:1695` | open (M4) |
| D-3 | Migration files: format (Rust code vs data file), `RunPython` → `RunRust` | `db/migrations/writer.py:118` | open (M5) |
| D-4 | Settings loading and `DJANGO_SETTINGS_MODULE` selection; typed `Settings` | `conf/__init__.py`, `conf/global_settings.py` | **open, needed for M1** |
| D-5 | App registry: compile-time registration (`inventory`/`linkme`) keyed by app labels; `AppConfig.ready()`; autodiscovery and every runtime `import_module` site (DEPMAP-REPORT "not statically discoverable") | `apps/config.py`, `apps/registry.py`, `utils/module_loading.py:58`, `core/management/__init__.py:48`, `db/utils.py:116`, `utils/formats.py:84` | **open, needed for M1** |
| D-6 | `port::value::Value` and the `PyObject` protocol (attribute/item lookup, call, truthiness, `str`/`repr`) shared by templates, forms and signals | `template/base.py` (`Variable._resolve_lookup`) | **open, needed for M3** |

Until a design document is signed off, a site that needs it is translated
with the UNKNOWN rule.

**The BUG rule:** when Django's behavior is itself defective, reproduce it
bug-for-bug and mark the site `BUG(port): <what is wrong> (repro: <judge case
id or test>)`. Fixes ship only in a flagged post-parity change.

**The UNKNOWN rule:** when neither this table nor the inventory decides a
case, translate to the most conservative representation Rust offers (owned
values, `Value`, `PyResult`, no lifetimes in public signatures), mark it
`TODO(port): <the open question>`, and keep moving.

## 3. The sanctioned escape hatch

- `unsafe` is not expected anywhere in M1–M3. Where a C library is bound
  (M6 drivers, M11 GIS) it is allowed inside the binding module only.
- Every use carries `// SAFETY: <why this is sound>`.
- Markers (load-bearing format, never vary): `TODO(port):`, `PERF(port):`,
  `BUG(port):`, `SAFETY:`, `INVARIANT:`.

## 4. Naming and output paths

Generated mechanically by `migration/scripts/depmap_django.py` (`target_of`);
`migration/manifest.tsv` is the authority for every unit's path.

- Crates (17): `zangar` (everything under `django/` except `contrib/` and
  `test/`), `zangar-test` (`django/test/` plus `contrib/admin/tests.py`,
  `contrib/staticfiles/testing.py`, `core/management/commands/test.py`),
  `zangar-contrib-<app>` (one per contrib app; `auth/admin.py`,
  `contenttypes/admin.py` and `sites/admin.py` live in
  `zangar-contrib-admin`). DEV-001.
- `django/<path>.py` → `crates/<crate>/src/<path below the crate root>.rs`;
  a moved file keeps its path below `django/`. `__init__.py` → `mod.rs`
  (`lib.rs` at a crate root). Stem starting with a digit → `m` prefix
  (`m0001_initial.rs`). Stem that is a Rust keyword keeps its file name and is
  declared `mod r#static;`.
- One source file, one target file. A package's `__init__.py` re-exports
  (`from .x import *`, explicit re-exports, `__all__`) become `pub use` lines
  in `mod.rs`, in the same order.
- Names: Python names are kept (functions, methods, classes, constants,
  parameters). Rust keywords as identifiers use raw identifiers (`r#type`,
  `r#match`). Leading underscores are kept and mean `pub(crate)` (or private).
  Dunders map per §2.3.
- Imports: inside a crate `use crate::<django path>::…`; across crates
  `use zangar::<django path>::…` (e.g. `use zangar::utils::html::escape`).
  Never glob-import in translated code except to mirror a Python `*` import.
- **Home modules** for shared runtime types (not Django mirrors; written by
  hand in Step 2 before fan-out; origin marker `// origin: zangar-port
  (CPython <feature>)`): `crates/zangar/src/port/` — `exc.rs`, `value.rs`,
  `proto.rs`, `pystr.rs`, `fmt.rs`, `codecs.rs`, `int.rs`, `decimal.rs`,
  `datetime.rs`, `clock.rs`, `re.rs`, `json.rs`, `hashlib.rs`, `hmac.rs`,
  `base64.rs`, `unicodedata.rs`, `os_path.rs`, `local.rs`, `lazy.rs`,
  `cache.rs`, `warnings.rs`, `asgi.rs`, `defer.rs`. An unassigned shared
  helper is an amendment, never a local copy.
- Tests: Rust unit tests are optional and live in the same file
  (`#[cfg(test)] mod tests`). A unit's parity evidence is the judge.

## 5. The gap inventory

Decisions about **ownership, mutability and dynamic typing** (who owns a
value, whether it is shared or mutated, whether it is a `Value` or a
concrete type, whether an integer can exceed `i64`, whether laziness or set
order is observable) are **not made by implementers**. They are looked up:
`migration/inventory.tsv`, one row per site. If your site isn't in the
inventory, that's an inventory bug — flag it, apply the UNKNOWN rule, keep
moving.

## 6. Per-file obligations

Every translated file starts with the Rust header comment
`//! origin: django/<path>.py — <one line on what the module does>` and ends
with a status trailer:

```
// PORT STATUS: confidence=[high|medium|low] todos=[N]
```

Reviewers check the trailer against the file's actual `TODO(port)` count —
a trailer that undercounts is a finding.

## 7. Deviation log

| ID | Date | Deviation | Sanctioned by |
|---|---|---|---|
| DEV-001 | 2026-12-20 | Crate layout differs from guide §6: one `zangar` core crate instead of a crate per Django package (the per-package layout is a 21-crate cycle in Django's import graph); test-support and admin-registration modules moved; one edge inverted (`templatetags/static.py` → staticfiles hook). Evidence: `migration/step-1/DEPMAP-REPORT.md` | owner (standing delegation, 2026-12-19) |
| DEV-002 | 2026-12-20 | Exceptions: one crate-wide `Exc` with a class hierarchy (`port::exc`) instead of guide §5's "one `thiserror` enum per module": Python `except` matches subclasses and the judge compares `module.qualname` | owner (standing delegation, 2026-12-19) |
