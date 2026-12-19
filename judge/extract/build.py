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

Tiers (what a replayer needs besides the engine itself):
  builtin           nothing outside the case
  fixture-library   template tag/filter libraries defined in Django's test suite
  environment       filesystem templates, URLconf, installed-app libraries, locale catalogs,
                    current time, ... (reasons listed per case)

Usage: .venv/bin/python -B judge/extract/build.py RUN1.jsonl RUN2.jsonl [RUN3.jsonl ...]
"""
import collections
import gzip
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "judge"))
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
    custom = {k for k, _ in eng["libraries"]["$dict"]}
    fixture = eng["builtins"] != DEFAULT_BUILTINS
    for src in templates.values():
        for m in LOAD_RE.finditer(src):
            words = m.group(1).split()
            libs = words[words.index("from") + 1:] if "from" in words else words
            for lib in libs:
                if lib in custom:
                    fixture = True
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
        return "environment", sorted(reasons)
    return ("fixture-library", ["fixture:libraries"]) if fixture else ("builtin", [])


def call_tier(inp, amb):
    if amb["language"] not in ENGLISH:
        return "environment", ["env:locale-" + str(amb["language"])]
    return "builtin", []


def package_of(test_id):
    return test_id.split(".", 1)[0]


def main(paths):
    baseline = None
    cases = {}
    conflicts = set()
    dropped = []  # (test, kind, reason)
    per_test = collections.defaultdict(lambda: {"emitted": 0, "dropped": 0, "tiers": set(), "status": None})
    statuses = {}
    seen = collections.defaultdict(set)  # case id -> indexes of the runs that produced it
    for run, path in enumerate(paths):
        with open(path, encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if r["kind"] == "baseline":
                    if baseline is None:
                        baseline = r["settings"]
                    continue
                test, status = r["test"], r["test_status"]
                statuses[test] = status
                t = per_test[test]
                if r["kind"] == "test":
                    continue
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
                if cid in cases:
                    c = cases[cid]
                    if codec.canonical(c["expected"]) != codec.canonical(expected):
                        conflicts.add(cid)
                    c["origins"].add(test)
                else:
                    tier, reasons = (template_tier if r["kind"] == "template" else call_tier)(
                        r["input"], r["ambient"])
                    cases[cid] = dict(key, id=cid, tier=tier, tier_reasons=reasons,
                                      expected=expected, origins={test})
                t["cid"] = t.get("cid", set()) | {cid}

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
    with open(os.path.join(GOLDENS, "environment.json"), "w", encoding="utf-8") as f:
        f.write(json.dumps({"django": "6.1.4", "reference_commit": "839abf0081a919cce3b73c11830df1a3482f2443",
                            "settings": baseline}, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    # Replay every case on real Django in a fresh process. A case the reference cannot reproduce
    # from its recorded inputs depends on hidden state (mocks, cache contents, random seeds,
    # interpreter internals): it is not a golden. Such cases are listed, never silently dropped.
    import run

    answers, _ = run.replay(sorted(cases.values(), key=lambda c: c["id"]),
                            [sys.executable, "-B", "judge/drivers/django_driver.py"])
    for cid in sorted(cases):
        if codec.canonical(answers.get(cid)) != codec.canonical(cases[cid]["expected"]):
            c = cases.pop(cid)
            for test in sorted(c["origins"]):
                dropped.append((test, c["kind"], "irreproducible-on-reference"))

    # Per-test coverage after conflicts and irreproducible cases are removed.
    for test, t in per_test.items():
        ids = t.pop("cid", set())
        live = [cases[i] for i in ids if i in cases]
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
        with open(os.path.join(GOLDENS, pkg + ".jsonl"), "w", encoding="utf-8") as f:
            f.writelines(l for l in lines if len(l) <= LARGE)
        large = [l for l in lines if len(l) > LARGE]
        if large:  # huge inputs (performance tests): gzip, byte-stable (mtime 0, no file name)
            with open(os.path.join(GOLDENS, pkg + ".large.jsonl.gz"), "wb") as raw:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as f:
                    f.write("".join(large).encode("utf-8"))
    with open(os.path.join(GOLDENS, "not-emitted.tsv"), "w", encoding="utf-8") as f:
        f.write("test\tkind\treason\n")
        for row in sorted(set(dropped)):
            f.write("\t".join(row) + "\n")
    with open(os.path.join(REPORTS, "layer-a-tests.tsv"), "w", encoding="utf-8") as f:
        f.write("test\tstatus\tcases_emitted\trecords_dropped\tcoverage\n")
        for test in sorted(per_test):
            t = per_test[test]
            f.write("%s\t%s\t%d\t%d\t%s\n" % (test, statuses[test], t["emitted"], t["dropped"],
                                              classify(t, statuses[test])))
    counts = collections.Counter(classify(t, statuses[k]) for k, t in per_test.items())
    print("cases:", len(cases), "conflicts:", len(conflicts), "not-emitted rows:", len(set(dropped)))
    print("tests by coverage:", dict(sorted(counts.items())))


def classify(t, status):
    """Layer A coverage of one upstream test (only passing tests can be covered)."""
    if status != "pass":
        return "not-run:" + status
    if t["emitted"] == 0:
        return "none" if t["dropped"] == 0 else "none-unencodable"
    if t["dropped"]:
        return "partial"
    for tier in ("environment", "fixture-library", "builtin"):
        if tier in t["tiers"]:
            return "full-" + tier


if __name__ == "__main__":
    main(sys.argv[1:])
