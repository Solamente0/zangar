"""judge/extract/scan_tests.py — find what an upstream test checks that Layer A's seams cannot see.

The recorder sees render_to_string calls, calls to public functions of the recorded modules,
and calls of the recorded methods on Django objects (record.OBJECT_SEAMS). A test is "full"
coverage only if its source (and the helpers it calls: its own class and base classes, also
in other test modules, and module-level functions) uses nothing else that could carry an
assertion. The scanner is deliberately conservative: anything it does not recognise makes
the test "partial", with the reason.

Flagged (reason names in judge/reports/layer-a-tests.tsv, column not_captured):
  mock          mock / patch anywhere in the method, its class decorators, setUp or setUpClass
  logging       assertLogs / assertNoLogs
  db            assertNumQueries
  timing        time.time / perf_counter / monotonic (performance assertions)
  render        Template(...), .render(...), from_string, get_template, select_template
  call:NAME     a call to anything that is not recorded, not a known assertion, not a plain
                input constructor and not an ordinary str/list/dict method on a result
  operator      an operator, comparison, subscript or object-protocol builtin (str, repr, type,
                isinstance, bool, len, hash, iter) applied to a recorded result: the golden
                pins the value, not how the object behaves under that operation
  attribute     an attribute read on a Django object the test built (f.max_length ...):
                goldens pin method answers, not object attributes
  source        the test's source could not be found
Resolved later by build.py against the test's records:
  method:NAME   a recorded method called on an object; build.py drops the reason if the test
                made a record of that method, else reports call:NAME (or render)
"""
import ast
import importlib
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))

ASSERT_PREFIXES = ("assert", "fail")
SELF_OK = {"subTest", "skipTest", "addCleanup", "enterContext", "id"}
INPUT_CONSTRUCTORS = {
    "str", "int", "float", "bool", "bytes", "bytearray", "list", "dict", "tuple", "set", "frozenset",
    "range", "len", "sorted", "reversed", "zip", "enumerate", "iter", "next", "chr", "ord", "repr",
    "isinstance", "type", "min", "max", "sum", "abs", "round", "map", "filter", "any", "all",
    "date", "datetime", "time", "timedelta", "Decimal", "timezone", "ZoneInfo", "OrderedDict",
    "override_settings", "translation.override", "Engine", "freeze_time", "QueryDict",
    "MultiValueDict", "UUID", "uuid.UUID", "gettext_lazy", "_",
}
VALUE_METHODS = {
    "split", "rsplit", "strip", "lstrip", "rstrip", "join", "format", "replace", "encode", "decode",
    "items", "keys", "values", "append", "extend", "lower", "upper", "startswith", "endswith",
    "count", "splitlines", "index", "get", "copy", "update", "pop", "add", "fromisoformat",
    "isoformat", "fromtimestamp", "combine", "utcoffset", "astimezone",
}
RENDER = {"Template", "render", "from_string", "get_template", "select_template"}
TIMING = {"perf_counter", "monotonic", "process_time"}
PROTOCOL = {"str", "repr", "type", "isinstance", "bool", "len", "hash", "iter", "format"}


def _load_record():
    spec = importlib.util.spec_from_file_location("zangar_record", os.path.join(HERE, "record.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def recorded_names(record):
    """Public function names the recorder wraps (same rule as record.install_utils_recorder)."""
    import functools
    import types

    names = {"render_to_string"}
    for modname in record.UTILS_MODULES:
        mod = importlib.import_module(modname)
        for name, obj in vars(mod).items():
            if name.startswith("_") or isinstance(obj, type) or not callable(obj):
                continue
            if getattr(obj, "__module__", None) == modname and isinstance(
                    obj, (types.FunctionType, functools._lru_cache_wrapper)):
                names.add(name)
    return names


def object_names(record):
    """(class names whose instances the object seam records, recorded method names,
    module-level validator instances such as validate_email)."""
    codec = record.codec
    bases = []
    for path in record.OBJECT_SEAMS:
        modname, _, clsname = path.rpartition(".")
        bases.append(getattr(importlib.import_module(modname), clsname))
    validators = importlib.import_module("django.core.validators")

    def recorded_class(obj):
        if obj.__module__ == validators.__name__:
            return any("__call__" in vars(c) for c in obj.__mro__ if c.__module__ == validators.__name__)
        return issubclass(obj, tuple(bases))

    classes, instances = set(), set()
    for modname in codec.OBJECT_MODULES:
        mod = importlib.import_module(modname)
        for name, obj in vars(mod).items():
            if isinstance(obj, type) and obj.__module__ == modname and recorded_class(obj):
                classes.add(name)  # Media, BoundField helpers ... are not recorded: not here
            elif not name.startswith("_") and type(obj).__module__ == modname and callable(obj) \
                    and recorded_class(type(obj)):
                instances.add(name)
    methods = {m for names in record.OBJECT_SEAMS.values() for m in names}
    return classes, methods, instances


def known_asserts():
    import unittest

    from django import test

    names = set()
    for cls in (unittest.TestCase, test.SimpleTestCase, test.TransactionTestCase, test.TestCase):
        names |= {n for n in dir(cls) if n.startswith(ASSERT_PREFIXES)}
    return names


def call_name(node):
    """'a.b.c' for a call target, best effort."""
    f = node.func
    parts = []
    while isinstance(f, ast.Attribute):
        parts.append(f.attr)
        f = f.value
    if isinstance(f, ast.Name):
        parts.append(f.id)
    elif isinstance(f, ast.Call):
        parts.append("<call>")
    else:
        parts.append("<expr>")
    return ".".join(reversed(parts))


def root_name(node):
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


# Engine options that every template case records in its input (record.py engine_spec):
# a test branching on self.engine.<option> branches on a recorded input, so it stays covered.
ENGINE_INPUT_OPTIONS = {"app_dirs", "autoescape", "builtins", "context_processors", "debug", "dirs",
                        "file_charset", "libraries", "loaders", "string_if_invalid"}


class Scanner:
    def __init__(self, tests_root):
        self.root = tests_root
        record = _load_record()
        self.recorded = recorded_names(record)
        self.classes, self.methods, self.instances = object_names(record)
        self.asserts = known_asserts()
        self.modules = {}

    def module_ast(self, dotted):
        if dotted not in self.modules:
            base = os.path.join(self.root, *dotted.split("."))
            path = base + ".py" if os.path.exists(base + ".py") else os.path.join(base, "__init__.py")
            try:
                with open(path, encoding="utf-8") as f:
                    self.modules[dotted] = (ast.parse(f.read()), path.endswith("__init__.py"))
            except (OSError, SyntaxError):
                self.modules[dotted] = None
        return self.modules[dotted]

    def imported(self, modname, tree, is_pkg):
        """local name -> (module, name) for `from X import Y` in a test module."""
        out = {}
        for n in tree.body:
            if isinstance(n, ast.ImportFrom):
                if n.level:
                    pkg = modname if is_pkg else modname.rpartition(".")[0]
                    for _ in range(n.level - 1):
                        pkg = pkg.rpartition(".")[0]
                    src = pkg + ("." + n.module if n.module else "")
                else:
                    src = n.module or ""
                for a in n.names:
                    out[a.asname or a.name] = (src, a.name)
        return out

    def find_class(self, modname, clsname, depth=0):
        """[(ClassDef, module funcs)] for the class and its bases found in test modules."""
        got = self.module_ast(modname)
        if got is None or depth > 6:
            return []
        tree, is_pkg = got
        classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        if clsname not in classes:
            src = self.imported(modname, tree, is_pkg).get(clsname)
            if src and self.module_ast(src[0]) is not None:
                return self.find_class(src[0], src[1], depth + 1)
            return []
        c = classes[clsname]
        chain = [(c, funcs)]
        for b in c.bases:
            if isinstance(b, ast.Name):
                chain += [x for x in self.find_class(modname, b.id, depth + 1) if x not in chain]
        return chain

    def unrecorded(self, test_id):
        parts = test_id.split(".")
        if len(parts) < 3:
            return ["source"]
        modname, clsname, meth = ".".join(parts[:-2]), parts[-2], parts[-1]
        chain = self.find_class(modname, clsname)
        if not chain:
            return ["source"]
        methods = {}
        for c, funcs in reversed(chain):  # bases first: the subclass's definition wins
            for n in c.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods[n.name] = (n, funcs)
        if meth not in methods:
            return ["source"]
        reasons = set()
        for c, _ in chain:
            for d in c.decorator_list:
                if "patch" in ast.dump(d) or "mock" in ast.dump(d).lower():
                    reasons.add("mock")
        for hook in ("setUp", "setUpClass", "setUpTestData"):
            if hook in methods and ("patch" in ast.dump(methods[hook][0]) or "mock" in ast.dump(methods[hook][0]).lower()):
                reasons.add("mock")
        self._scan(methods[meth][0], methods[meth][1], methods, reasons, set())
        return sorted(reasons)

    # -- one function body -------------------------------------------------------------------

    def _is_value_call(self, node):
        """A call whose result is a recorded answer: a recorded function, or a recorded method."""
        if not isinstance(node, ast.Call):
            return False
        name = call_name(node)
        last, head = name.rsplit(".", 1)[-1], name.split(".", 1)[0]
        if head in ("<expr>", "<call>") and last not in self.methods:
            return False
        return last in self.recorded or last in self.methods or name.endswith("render_to_string")

    def _is_object_call(self, node):
        """A call that builds a Django object the object seam records (CharField(...) ...)."""
        return isinstance(node, ast.Call) and call_name(node).rsplit(".", 1)[-1] in self.classes

    def _taint(self, body):
        """(objects, values): local names bound from an object constructor, and from a recorded
        answer. Flow-insensitive and conservative: any binding anywhere counts."""
        objs, vals = set(), set()

        def holds(expr, which):
            for n in ast.walk(expr):
                if which == "obj" and (self._is_object_call(n) or (isinstance(n, ast.Name) and n.id in objs)):
                    return True
                if which == "val" and (self._is_value_call(n) or (isinstance(n, ast.Name) and n.id in vals)):
                    return True
            return False

        changed = True
        while changed:
            changed = False
            for n in ast.walk(body):
                pairs = []
                if isinstance(n, ast.Assign):
                    pairs = [(t, n.value) for t in n.targets]
                elif isinstance(n, (ast.AnnAssign, ast.AugAssign)) and n.value is not None:
                    pairs = [(n.target, n.value)]
                elif isinstance(n, (ast.For, ast.comprehension)):
                    pairs = [(n.target, n.iter)]
                elif isinstance(n, ast.withitem) and n.optional_vars is not None:
                    pairs = [(n.optional_vars, n.context_expr)]
                elif isinstance(n, ast.NamedExpr):
                    pairs = [(n.target, n.value)]
                for target, value in pairs:
                    for which, bag in (("obj", objs), ("val", vals)):
                        # a constructor call is an object; a method call on one is a value
                        if which == "obj" and isinstance(value, ast.Call) and not self._is_object_call(value) \
                                and not isinstance(value, ast.Name):
                            if not any(self._is_object_call(x) for x in ast.walk(value) if x is not value):
                                continue
                        if holds(value, which):
                            for t in ast.walk(target):
                                if isinstance(t, ast.Name) and t.id not in bag:
                                    bag.add(t.id)
                                    changed = True
        return objs, vals, holds

    def _operations(self, body, reasons):
        objs, vals, holds = self._taint(body)

        def touches(expr):
            return holds(expr, "val") or holds(expr, "obj")

        callees = {id(n.func) for n in ast.walk(body) if isinstance(n, ast.Call)}
        receivers = set()  # attribute nodes that are the receiver chain of a recorded method call
        for n in ast.walk(body):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in self.methods:
                receivers.add(id(n.func))
                v = n.func.value
                while isinstance(v, ast.Attribute):
                    receivers.add(id(v))
                    v = v.value
        for n in ast.walk(body):
            if isinstance(n, ast.BinOp) and (touches(n.left) or touches(n.right)):
                reasons.add("operator")
            elif isinstance(n, ast.UnaryOp) and touches(n.operand):
                reasons.add("operator")
            elif isinstance(n, ast.Compare) and any(touches(x) for x in [n.left, *n.comparators]):
                reasons.add("operator")
            elif isinstance(n, (ast.If, ast.While, ast.IfExp, ast.Assert)) and touches(n.test):
                reasons.add("operator")
            elif isinstance(n, ast.Subscript) and touches(n.value):
                reasons.add("operator")
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in PROTOCOL \
                    and any(touches(a) for a in n.args):
                reasons.add("operator")
            elif isinstance(n, ast.JoinedStr) and touches(n):
                reasons.add("operator")
            elif isinstance(n, ast.Attribute) and id(n) not in receivers and isinstance(n.ctx, ast.Load) \
                    and (root_name(n) in objs or self._is_object_call(n.value)):
                reasons.add("attribute")
            elif isinstance(n, ast.Attribute) and isinstance(n.ctx, (ast.Store, ast.Del)) and root_name(n) in objs:
                reasons.add("attribute")
            elif isinstance(n, ast.Attribute) and id(n) not in receivers and id(n) not in callees \
                    and isinstance(n.ctx, ast.Load) and isinstance(n.value, ast.Attribute) \
                    and isinstance(n.value.value, ast.Name) and n.value.value.id == "self" \
                    and not (n.value.attr == "engine" and n.attr in ENGINE_INPUT_OPTIONS):
                # self.<obj>.<attr>: objects built in setUp or on the class escape local taint
                reasons.add("attribute")
        return objs

    def _scan(self, fn, funcs, methods, reasons, seen):
        if id(fn) in seen:
            return
        seen.add(id(fn))
        for d in fn.decorator_list:
            if "patch" in ast.dump(d) or "mock" in ast.dump(d).lower():
                reasons.add("mock")
        body = ast.Module(body=fn.body, type_ignores=[])  # decorators were handled above
        objs = self._operations(body, reasons)
        # local aliases of assertions: assertEqual = self.assertEqual if strict else self.assertHTMLEqual
        aliases = set()
        for n in ast.walk(body):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                attrs = [a for a in ast.walk(n.value) if isinstance(a, ast.Attribute)]
                if attrs and not any(isinstance(a, ast.Call) for a in ast.walk(n.value)) and all(
                        isinstance(a.value, ast.Name) and a.value.id == "self" and a.attr in self.asserts for a in attrs):
                    aliases.add(n.targets[0].id)
        for node in ast.walk(body):
            if isinstance(node, (ast.Name, ast.Attribute)):
                ident = node.id if isinstance(node, ast.Name) else node.attr
                if ident in ("mock", "patch", "Mock", "MagicMock"):
                    reasons.add("mock")
            if not isinstance(node, ast.Call):
                continue
            name = call_name(node)
            last = name.rsplit(".", 1)[-1]
            head = name.split(".", 1)[0]
            if head == "self":
                rest = name[5:]
                if rest in methods:  # a helper of the test class or a base (custom assert* too)
                    self._scan(methods[rest][0], methods[rest][1], methods, reasons, seen)
                    continue
                if rest in self.asserts or rest in SELF_OK:
                    if rest in ("assertLogs", "assertNoLogs"):
                        reasons.add("logging")
                    elif rest == "assertNumQueries":
                        reasons.add("db")
                    continue
                if rest == "engine.render_to_string":
                    continue
                if "." in rest and last in self.methods:  # self.widget.render(...)
                    reasons.add("method:" + last)
                    continue
                reasons.add("call:" + name)
                continue
            if name in aliases:
                continue
            if name in funcs:  # module-level helper in the test file
                self._scan(funcs[name], funcs, methods, reasons, seen)
                continue
            if "." in name and last in self.methods:
                reasons.add("method:" + last)
            elif "." not in name and (name in objs or name in self.instances):
                reasons.add("method:__call__")  # a validator instance called directly
            elif last in self.classes:
                continue  # building a recorded object: an input, its methods are recorded
            elif last in RENDER:
                reasons.add("render")
            elif last in TIMING or name in ("time.time", "time.time_ns"):
                reasons.add("timing")
            elif (last in self.recorded and head not in ("<expr>", "<call>")) or name in INPUT_CONSTRUCTORS or last in INPUT_CONSTRUCTORS:
                continue
            elif "." in name and last in VALUE_METHODS:
                continue
            else:
                reasons.add("call:" + name)
