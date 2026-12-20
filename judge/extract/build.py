"""judge/extract/build.py — turn raw recordings (record.py) into golden files and a coverage report.

Input:  one or more raw .jsonl files from judge/extract/record.py.
Output: judge/goldens/<package>.jsonl      one case per line, sorted by id (byte-stable)
        judge/goldens/<package>.large.jsonl.gz  cases over 64 KiB (gzip, mtime 0)
        judge/goldens/environment.json     baseline settings of the recording run
        judge/goldens/not-emitted.tsv      every dropped record and why (counted, never hidden)
        judge/reports/layer-a-tests.tsv    per upstream test: how much Layer A covers it

A case is the exact input (engine config / function + args) plus the ambient state.
Its id is the sha256 of the canonical JSON of {kind, input, ambient}. Records with the
same id must agree on the result, and pass two or more recording runs: a case is kept only
if every run produced it (inputs built from the clock or randomness change between runs).
Finally every case is replayed on real Django in a fresh process (judge/run.py); a case the
reference cannot reproduce from its recorded inputs is "irreproducible-on-reference".
Anything else goes to not-emitted.tsv instead of the goldens.

Coverage of an upstream test (reports/layer-a-tests.tsv) is "full-<tier>" only if every record
it made became a golden AND judge/extract/scan_tests.py finds nothing in its source that the
seams cannot see (mocks, logging, other renders, unrecorded calls ...); otherwise "partial",
with the scanner's reasons in the not_captured column.

Tiers (what a replayer needs besides the engine itself):
  builtin           nothing outside the case
  fixture-library   template tag/filter libraries defined in Django's test suite
  environment       filesystem templates, URLconf, installed-app libraries, locale catalogs,
                    current time, ... (reasons listed per case)

Usage: .venv/bin/python -B judge/extract/build.py RUN1.jsonl RUN2.jsonl [RUN3.jsonl ...]
"""
import collections
import fnmatch
import gzip
import hashlib
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "judge"))
sys.path.insert(0, os.path.join(ROOT, "judge", "extract"))
os.chdir(ROOT)
import codec  # noqa: E402

GOLDENS = os.path.join(ROOT, "judge", "goldens")
REPORTS = os.path.join(ROOT, "judge", "reports")
LARGE = 64 * 1024  # bytes per golden line; longer cases go to <package>.large.jsonl.gz

DEFAULT_BUILTINS = ["django.template.defaulttags", "django.template.defaultfilters",
                    "django.template.loader_tags"]
SHIPPED_LIBRARIES = {"i18n", "l10n", "tz", "static", "cache", "admin_list", "admin_modify",
                     "admin_urls", "log", "humanize", "flatpages"}
ENV_TAGS = {"url": "urlconf", "now": "current-time", "csrf_token": "csrf", "static": "staticfiles",
            "get_static_prefix": "staticfiles", "get_media_prefix": "staticfiles"}
LOAD_RE = re.compile(r"{%\s*load\s+(.*?)\s*%}")
TAG_RE = re.compile(r"{%\s*(\w+)")
ENGLISH = {"en", "en-us"}


def decoded_templates(loaders):
    """{name: source} for the locmem loaders in an encoded loaders config, plus 'pure' flag."""
    found, pure = {}, True

    def walk(node):
        nonlocal pure
        if isinstance(node, dict) and "$tuple" in node:
            items = node["$tuple"]
            name = items[0] if items and isinstance(items[0], str) else None
            if name == "django.template.loaders.locmem.Loader":
                for k, v in items[1]["$dict"]:
                    found[k] = v
            elif name == "django.template.loaders.cached.Loader":
                for child in items[1]:
                    walk(child)
            else:
                pure = False
        elif isinstance(node, str):
            pure = False  # a bare loader path: filesystem / app_directories / custom
        else:
            pure = False

    for loader in loaders:
        walk(loader)
    return found, pure


def template_tier(inp, amb):
    eng = inp["engine"]
    reasons = set()
    templates, pure = decoded_templates(eng["loaders"])
    if not pure or eng["dirs"] or eng["app_dirs"]:
        reasons.add("env:template-files")
    if eng["context_processors"]:
        reasons.add("env:context-processors")
    custom = {k: v for k, v in eng["libraries"]["$dict"]}
    fixture = eng["builtins"] != DEFAULT_BUILTINS
    # Engine() imports every registered library, loaded or not: a test-suite module there is
    # part of the case's environment even when no template loads it.
    if any(not str(v).startswith("django.") for v in custom.values()):
        fixture = True
    for src in templates.values():
        for m in LOAD_RE.finditer(src):
            words = m.group(1).split()
            libs = words[words.index("from") + 1:] if "from" in words else words
            for lib in libs:
                if lib in custom and not str(custom[lib]).startswith("django."):
                    fixture = True
                elif lib in custom:  # a shipped library registered through libraries=
                    reasons.add("env:library-" + lib)
                elif lib in SHIPPED_LIBRARIES:
                    reasons.add("env:library-" + lib)
                else:
                    reasons.add("env:installed-library")
        for m in TAG_RE.finditer(src):
            if m.group(1) in ENV_TAGS:
                reasons.add("env:" + ENV_TAGS[m.group(1)])
    if amb["language"] not in ENGLISH:
        reasons.add("env:locale-" + str(amb["language"]))
    if reasons:
        return "environment", sorted(reasons | ({"fixture:libraries"} if fixture else set()))
    return ("fixture-library", ["fixture:libraries"]) if fixture else ("builtin", [])


ENV_RENDERERS = {"django.forms.renderers.TemplatesSetting": "env:templates-setting-renderer",
                 "django.forms.renderers.Jinja2": "env:jinja2-renderer",
                 "django.forms.renderers.Jinja2DivFormRenderer": "env:jinja2-renderer"}


def call_tier(inp, amb):
    """Function and method cases. Widget rendering through DjangoTemplates uses Django's own
    form templates (part of the port): builtin. Renderers that read the project's TEMPLATES
    setting or Jinja2 are environment."""
    reasons = []
    if amb["language"] not in ENGLISH:
        reasons.append("env:locale-" + str(amb["language"]))
    text = codec.canonical(inp)
    reasons += sorted({r for path, r in ENV_RENDERERS.items() if '"%s"' % path in text})
    if amb.get("frozen_time") is not None:
        reasons.append("env:frozen-time")
    if '"django.forms.fields.FilePathField"' in text:  # answers list a directory's files
        reasons.append("env:filesystem")
    return ("environment", reasons) if reasons else ("builtin", [])


def package_of(test_id):
    return test_id.split(".", 1)[0]


def sealed(path):
    """True if judge/SEALED lists `path` (same entry forms as .claude/hooks/guard_paths.py;
    an empty or unreadable SEALED seals everything)."""
    seal = os.path.join(ROOT, "judge", "SEALED")
    if not os.path.exists(seal):
        return False
    rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
    try:
        with open(seal, encoding="utf-8") as f:
            entries = [l.split("#", 1)[0].strip().lstrip("./").lstrip("/") for l in f]
    except OSError:
        return True
    entries = [e for e in entries if e]
    if not entries:
        return True
    return any(rel == e.rstrip("/") or rel.startswith(e.rstrip("/") + "/") or fnmatch.fnmatchcase(rel, e)
               for e in entries)


def write_file(path, data):
    """Write bytes, but never change a sealed file: the guard hook cannot see what a script
    writes, so the builder enforces the seal itself (identical content is allowed)."""
    if sealed(path) and os.path.exists(path):
        with open(path, "rb") as f:
            if f.read() != data:
                raise SystemExit("build.py: %s is sealed (judge/SEALED) and would change; only the "
                                 "owner changes a sealed golden. Nothing more was written." % os.path.relpath(path, ROOT))
        return
    with open(path, "wb") as f:
        f.write(data)


def main(paths):
    baseline = None
    cases = {}
    conflicts = set()
    dropped = []  # (test, kind, reason)
    per_test = collections.defaultdict(lambda: {"emitted": 0, "dropped": 0, "tiers": set(), "status": None})
    statuses = {}
    subtests_skipped = set()
    seen = collections.defaultdict(set)  # case id -> indexes of the runs that produced it
    # (run, test, case id) -> answers in call order. @setup renders each template twice with
    # one engine (cached loader cold, then warm): the 2nd answer is the warm one.
    occurrences = collections.defaultdict(list)
    for run, path in enumerate(paths):
        with open(path, encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if r["kind"] == "baseline":
                    if baseline is None:
                        baseline = r["settings"]
                    continue
                test, status = r["test"], r["test_status"]
                if status == "outside-test":  # module import / setUpClass: no test to credit
                    dropped.append((str(test), r["kind"], "recorded-outside-a-test"))
                    continue
                if status == "pass-subtests-skipped":  # the subtests that ran all passed: their
                    status = "pass"                    # records are good, the test is not covered
                    subtests_skipped.add(test)
                statuses[test] = status
                t = per_test[test]
                if r["kind"] == "test":
                    continue
                if r["kind"] == "method":  # for resolving the scanner's method:NAME reasons
                    t["methods"] = t.get("methods", set()) | {r.get("method")}
                if status != "pass":
                    dropped.append((test, r["kind"], "test-status:" + status))
                    continue
                if "skip" in r:
                    t["dropped"] += run == 0  # count each upstream record once, not once per run
                    dropped.append((test, r["kind"], r["skip"]))
                    continue
                key = {"kind": r["kind"], "input": r["input"], "ambient": r["ambient"]}
                cid = hashlib.sha256(codec.canonical(key).encode("utf-8")).hexdigest()[:20]
                expected = r["result"]
                seen[cid].add(run)
                occurrences[(run, test, cid)].append(expected)
                if cid in cases:
                    cases[cid]["origins"].add(test)
                else:
                    tier, reasons = (template_tier if r["kind"] == "template" else call_tier)(
                        r["input"], r["ambient"])
                    cases[cid] = dict(key, id=cid, tier=tier, tier_reasons=reasons,
                                      expected=expected, origins={test})
                t["cid"] = t.get("cid", set()) | {cid}

    # Expected answers: the first call of a (test, case) is "cold"; a second call of a template
    # case is "warm" (same engine). Every occurrence, in every run and test, must agree.
    by_case = collections.defaultdict(list)
    for (run, test, cid), answers in occurrences.items():
        by_case[cid].append(answers)
    for cid, seqs in by_case.items():
        c = cases[cid]
        colds = {codec.canonical(seq[0]) for seq in seqs}
        later = {codec.canonical(a) for seq in seqs for a in seq[2:]}
        warms = {codec.canonical(seq[1]) for seq in seqs if len(seq) > 1}
        if c["kind"] == "template":
            if len(colds) != 1 or len(warms) > 1 or (later - warms):
                conflicts.add(cid)
                continue
            if warms:
                c["repeat"] = 2
                c["expected"] = dict(c["expected"], warm=json.loads(warms.pop()))
        elif len(colds | warms | later) != 1:
            conflicts.add(cid)
    for cid in conflicts:
        c = cases.pop(cid)
        for test in sorted(c["origins"]):
            dropped.append((test, c["kind"], "nondeterministic-result:" + cid))
    # A case must be produced by every run: inputs built from the clock or randomness differ
    # between runs, so such cases cannot be replayed from a fixed golden.
    for cid in [i for i in cases if len(seen[i]) != len(paths)]:
        c = cases.pop(cid)
        for test in sorted(c["origins"]):
            dropped.append((test, c["kind"], "input-varies-between-runs"))

    # Write the environment first: the reference driver configures Django from it.
    os.makedirs(GOLDENS, exist_ok=True)
    write_file(os.path.join(GOLDENS, "environment.json"), (json.dumps(
        {"django": "6.1.4", "reference_commit": "839abf0081a919cce3b73c11830df1a3482f2443", "settings": baseline},
        indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))
    # Replay every case on real Django in a fresh process. A case the reference cannot reproduce
    # from its recorded inputs depends on hidden state (mocks, cache contents, random seeds,
    # interpreter internals): it is not a golden. Such cases are listed, never silently dropped.
    import run

    # Replayed twice, in id order and in reverse, so a case that only passes after some other
    # case (leftover cache entries, process time zone ...) is caught.
    driver = [sys.executable, "-B", "judge/drivers/django_driver.py"]
    ordered = sorted(cases.values(), key=lambda c: c["id"])
    answers, _ = run.replay(ordered, driver)
    answers_rev, _ = run.replay(ordered[::-1], driver)
    for cid in sorted(cases):
        want = codec.canonical(cases[cid]["expected"])
        if codec.canonical(answers.get(cid)) != want or codec.canonical(answers_rev.get(cid)) != want:
            c = cases.pop(cid)
            for test in sorted(c["origins"]):
                dropped.append((test, c["kind"], "irreproducible-on-reference"))

    # Per-test coverage after conflicts and irreproducible cases are removed.
    import django
    from django.conf import settings

    if not settings.configured:  # the scanner imports the recorded modules to list their functions
        settings.configure()
        django.setup()
    import scan_tests

    scanner = scan_tests.Scanner(os.path.join(ROOT, "reference", "django", "tests"))
    for test, t in per_test.items():
        unseen = scanner.unrecorded(test) if statuses.get(test) == "pass" else []
        made = t.pop("methods", set())
        resolved = set()
        for reason in unseen:  # a recorded method the test called but no record of it exists
            if reason.startswith("method:"):
                name = reason[len("method:"):]
                if name not in made:
                    resolved.add("render" if name == "render" else "call:" + name)
            else:
                resolved.add(reason)
        if test in subtests_skipped:
            resolved.add("subtests-skipped")
        ids = t.pop("cid", set())
        live = [cases[i] for i in ids if i in cases]
        if any(has_interpreter_message(c["expected"]) for c in live):
            # the judge compares only the type of a Python-written message; the test may
            # assert its text (assertRaisesMessage), which the goldens then do not pin
            resolved.add("interpreter-message")
        t["unseen"] = sorted(resolved)
        t["emitted"] = len(live)
        t["dropped"] += len(ids) - len(live)
        t["tiers"] = {c["tier"] for c in live}

    os.makedirs(REPORTS, exist_ok=True)
    by_pkg = collections.defaultdict(list)
    for c in cases.values():
        c["origins"] = sorted(c["origins"])
        by_pkg[package_of(c["origins"][0])].append(c)
    for pkg, items in sorted(by_pkg.items()):
        items.sort(key=lambda c: c["id"])
        lines = [codec.canonical(c) + "\n" for c in items]
        write_file(os.path.join(GOLDENS, pkg + ".jsonl"),
                   "".join(l for l in lines if len(l) <= LARGE).encode("utf-8"))
        large = [l for l in lines if len(l) > LARGE]
        if large:  # huge inputs (performance tests): gzip, byte-stable (mtime 0, no file name)
            raw = io.BytesIO()
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as f:
                f.write("".join(large).encode("utf-8"))
            write_file(os.path.join(GOLDENS, pkg + ".large.jsonl.gz"), raw.getvalue())
    with open(os.path.join(GOLDENS, "not-emitted.tsv"), "w", encoding="utf-8") as f:
        f.write("test\tkind\treason\n")
        for row in sorted(set(dropped)):
            f.write("\t".join(row) + "\n")
    with open(os.path.join(REPORTS, "layer-a-tests.tsv"), "w", encoding="utf-8") as f:
        f.write("test\tstatus\tcases_emitted\trecords_dropped\tcoverage\tnot_captured\n")
        for test in sorted(per_test):
            t = per_test[test]
            f.write("%s\t%s\t%d\t%d\t%s\t%s\n" % (test, statuses[test], t["emitted"], t["dropped"],
                                                  classify(t, statuses[test]), ",".join(t["unseen"])))
    counts = collections.Counter(classify(t, statuses[k]) for k, t in per_test.items())
    print("cases:", len(cases), "conflicts:", len(conflicts), "not-emitted rows:", len(set(dropped)))
    print("tests by coverage:", dict(sorted(counts.items())))


def has_interpreter_message(v):
    if isinstance(v, dict):
        return v.get("origin") == "interpreter" or any(has_interpreter_message(x) for x in v.values())
    if isinstance(v, list):
        return any(has_interpreter_message(x) for x in v)
    return False


def classify(t, status):
    """Layer A coverage of one upstream test (only passing tests can be covered)."""
    if status != "pass":
        return "not-run:" + status
    if t["emitted"] == 0:
        return "none" if t["dropped"] == 0 else "none-unencodable"
    if t["dropped"] or t["unseen"]:  # a dropped record, or test code the seams cannot see
        return "partial"
    for tier in ("environment", "fixture-library", "builtin"):
        if tier in t["tiers"]:
            return "full-" + tier


if __name__ == "__main__":
    main(sys.argv[1:])
