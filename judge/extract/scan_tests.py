"""judge/extract/scan_tests.py — find what an upstream test checks that Layer A's seams cannot see.

The recorder only sees render_to_string calls and calls to public functions of the recorded
modules. A test is "full" coverage only if its source (and the helpers it calls in its own
module) uses nothing else that could carry an assertion. This scanner is deliberately
conservative: anything it does not recognise makes the test "partial", with the reason.

Flagged (reason names in judge/reports/layer-a-tests.tsv, column not_captured):
  mock          mock / patch anywhere in the method, its class decorators, setUp or setUpClass
  logging       assertLogs / assertNoLogs
  db            assertNumQueries
  timing        time.time / perf_counter / monotonic (performance assertions)
  render        Template(...), .render(...), from_string, get_template, select_template
  call:NAME     a call to anything that is not recorded, not an assertion, not a plain input
                constructor and not an ordinary str/list/dict method on a result
  operator      an operator, comparison or object-protocol builtin (str, repr, type,
                isinstance, bool, len, hash, iter) applied to a recorded result: the
                golden pins the value, not how the object behaves under that operation
  source        the test's source could not be found
"""
import ast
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
    "override_settings", "translation.override", "Engine",
}
VALUE_METHODS = {
    "split", "rsplit", "strip", "lstrip", "rstrip", "join", "format", "replace", "encode", "decode",
    "items", "keys", "values", "append", "extend", "lower", "upper", "startswith", "endswith",
    "count", "splitlines", "index", "get", "copy", "update", "pop", "add", "fromisoformat",
    "replace", "isoformat", "fromtimestamp", "combine", "utcoffset", "astimezone",
}
RENDER = {"Template", "render", "from_string", "get_template", "select_template"}
TIMING = {"perf_counter", "monotonic", "process_time"}
PROTOCOL = {"str", "repr", "type", "isinstance", "bool", "len", "hash", "iter", "format"}


def _load_record():
    spec = importlib.util.spec_from_file_location("zangar_record", os.path.join(HERE, "record.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def recorded_names():
    """Public function names the recorder wraps (same rule as record.install_utils_recorder)."""
    import functools
    import types

    record = _load_record()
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


class Scanner:
    def __init__(self, tests_root):
        self.root = tests_root
        self.recorded = recorded_names()
        self.modules = {}

    def module_ast(self, dotted):
        if dotted not in self.modules:
            base = os.path.join(self.root, *dotted.split("."))
            path = base + ".py" if os.path.exists(base + ".py") else os.path.join(base, "__init__.py")
            try:
                with open(path, encoding="utf-8") as f:
                    self.modules[dotted] = ast.parse(f.read())
            except (OSError, SyntaxError):
                self.modules[dotted] = None
        return self.modules[dotted]

    def unrecorded(self, test_id):
        parts = test_id.split(".")
        if len(parts) < 3:
            return ["source"]
        modname, clsname, meth = ".".join(parts[:-2]), parts[-2], parts[-1]
        tree = self.module_ast(modname)
        if tree is None:
            return ["source"]
        classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        # The class and its bases defined in the same module (inherited tests and helpers).
        chain, todo = [], [clsname]
        while todo:
            c = classes.get(todo.pop(0))
            if c is not None and c not in chain:
                chain.append(c)
                todo += [b.id for b in c.bases if isinstance(b, ast.Name)]
        methods = {}
        for c in reversed(chain):
            for n in c.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods[n.name] = n
        if meth not in methods:
            return ["source"]
        reasons = set()
        for c in chain:
            for d in c.decorator_list:
                if "patch" in ast.dump(d) or "mock" in ast.dump(d).lower():
                    reasons.add("mock")
        for hook in ("setUp", "setUpClass", "setUpTestData"):
            if hook in methods and ("patch" in ast.dump(methods[hook]) or "mock" in ast.dump(methods[hook]).lower()):
                reasons.add("mock")
        seen = set()
        self._scan(methods[meth], methods, funcs, reasons, seen)
        return sorted(reasons)

    def _is_recorded_call(self, node):
        if not isinstance(node, ast.Call):
            return False
        name = call_name(node)
        return (name.rsplit(".", 1)[-1] in self.recorded and name.split(".", 1)[0] not in ("<expr>", "<call>")) \
            or name.endswith("render_to_string")

    def _operates_on_results(self, body):
        """True if an operator, comparison or protocol builtin touches a recorded result,
        directly or through a local name bound from one (a conservative, flow-insensitive
        taint: any name ever assigned from an expression holding a recorded call)."""
        tainted = set()

        def holds_result(expr):
            for n in ast.walk(expr):
                if self._is_recorded_call(n) or (isinstance(n, ast.Name) and n.id in tainted):
                    return True
            return False

        changed = True
        while changed:  # fixpoint over assignments, with-targets and loop targets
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
                    if holds_result(value):
                        for t in ast.walk(target):
                            if isinstance(t, ast.Name) and t.id not in tainted:
                                tainted.add(t.id)
                                changed = True
        for n in ast.walk(body):
            if isinstance(n, ast.BinOp) and (holds_result(n.left) or holds_result(n.right)):
                return True
            if isinstance(n, ast.UnaryOp) and holds_result(n.operand):
                return True
            if isinstance(n, ast.Compare) and any(holds_result(x) for x in [n.left, *n.comparators]):
                return True
            if isinstance(n, (ast.If, ast.While, ast.IfExp, ast.Assert)) and holds_result(n.test):
                return True
            if isinstance(n, ast.Subscript) and holds_result(n.value):
                return True
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in PROTOCOL \
                    and any(holds_result(a) for a in n.args):
                return True
            if isinstance(n, ast.JoinedStr) and holds_result(n):
                return True
        return False

    def _scan(self, fn, methods, funcs, reasons, seen):
        if fn.name in seen:
            return
        seen.add(fn.name)
        for d in fn.decorator_list:
            if "patch" in ast.dump(d) or "mock" in ast.dump(d).lower():
                reasons.add("mock")
        body = ast.Module(body=fn.body, type_ignores=[])  # decorators were handled above
        if self._operates_on_results(body):
            reasons.add("operator")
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
                if rest in methods:  # a helper of the test class (custom assert* too): scan it
                    self._scan(methods[rest], methods, funcs, reasons, seen)
                    continue
                if rest.startswith(ASSERT_PREFIXES) or rest in SELF_OK:
                    if rest in ("assertLogs", "assertNoLogs"):
                        reasons.add("logging")
                    elif rest == "assertNumQueries":
                        reasons.add("db")
                    continue
                if rest == "engine.render_to_string":
                    continue
                reasons.add("call:" + name)
                continue
            if name in funcs:  # module-level helper in the test file
                self._scan(funcs[name], methods, funcs, reasons, seen)
                continue
            if last in RENDER:
                reasons.add("render")
            elif last in TIMING or name in ("time.time", "time.time_ns"):
                reasons.add("timing")
            elif (last in self.recorded and head not in ("<expr>", "<call>")) or name in INPUT_CONSTRUCTORS or last in INPUT_CONSTRUCTORS:
                continue
            elif "." in name and last in VALUE_METHODS:
                continue
            else:
                reasons.add("call:" + name)
