"""judge/run.py — replay the Layer A goldens against a driver and diff every answer.

The driver is any command that speaks the protocol in judge/README.md: the reference
driver (real Django, judge/drivers/django_driver.py) or, later, the Zangar (Rust) driver.
A case passes only if the driver's answer is byte-identical (canonical JSON) to the golden:
same output text, same encoded value and type, or same error type AND exact message -- except
where the golden marks the message as written by Python itself ("origin": "interpreter",
codec.message_origin): there only the error type is compared (owner decision, Stage 0b).

Usage:
  .venv/bin/python -B judge/run.py [--tier builtin,fixture-library,environment] [--package P]
                                   [--order id|reverse|shuffle:SEED] [--report PATH] -- DRIVER COMMAND ...
Default driver: the reference driver with this interpreter. Exit status 1 if any case fails.
"""
import collections
import glob
import gzip
import json
import os
import subprocess
import sys
import queue
import random
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDENS = os.path.join(ROOT, "judge", "goldens")
CASE_TIMEOUT = 60  # seconds without any answer before the driver counts as hung
sys.path.insert(0, os.path.join(ROOT, "judge"))
import codec  # noqa: E402


def load_cases(packages=None, tiers=None):
    cases = []
    for path in sorted(glob.glob(os.path.join(GOLDENS, "*.jsonl")) + glob.glob(os.path.join(GOLDENS, "*.jsonl.gz"))):
        pkg = os.path.basename(path).split(".")[0]
        if packages and pkg not in packages:
            continue
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8") as f:
            for line in f:
                c = json.loads(line)
                if tiers and c["tier"] not in tiers:
                    continue
                c["package"] = pkg
                cases.append(c)
    cases.sort(key=lambda c: c["id"])
    return cases


def replay(cases, cmd):
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, cwd=ROOT,
                            text=True, encoding="utf-8")

    def feed():
        for c in cases:
            req = {"id": c["id"], "kind": c["kind"], "input": c["input"], "ambient": c["ambient"]}
            if c.get("repeat", 1) > 1:
                req["repeat"] = c["repeat"]
            proc.stdin.write(codec.canonical(req) + "\n")
        proc.stdin.close()

    threading.Thread(target=feed, daemon=True).start()
    lines = queue.Queue()

    def drain():
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=drain, daemon=True).start()
    answers = {}
    while True:
        try:
            line = lines.get(timeout=CASE_TIMEOUT)
        except queue.Empty:  # a hung case: stop, and every unanswered case fails as NO ANSWER
            proc.kill()
            print("driver gave no answer for %ds; stopped" % CASE_TIMEOUT)
            break
        if line is None:
            break
        a = json.loads(line)
        answers[a["id"]] = a.get("result")
    proc.wait()
    return answers, proc.returncode


def main():
    argv = sys.argv[1:]
    cmd = argv[argv.index("--") + 1:] if "--" in argv else [sys.executable, "-B", "judge/drivers/django_driver.py"]
    opts = argv[:argv.index("--")] if "--" in argv else argv

    def opt(name):
        return opts[opts.index(name) + 1] if name in opts else None

    tiers = set(opt("--tier").split(",")) if opt("--tier") else None
    packages = set(opt("--package").split(",")) if opt("--package") else None
    cases = load_cases(packages, tiers)
    order = opt("--order") or "id"  # id | reverse | shuffle:SEED — answers must not depend on order
    if order == "reverse":
        cases.reverse()
    elif order.startswith("shuffle:"):
        random.Random(order.split(":", 1)[1]).shuffle(cases)
    answers, rc = replay(cases, cmd)
    stats = collections.Counter()
    failures = []
    for c in cases:
        got = answers.get(c["id"])
        key = (c["package"], c["tier"])
        exp_c, got_c = codec.comparable(c["expected"], got) if got is not None else (None, None)
        if got is not None and codec.canonical(got_c) == codec.canonical(exp_c):
            stats[key + ("pass",)] += 1
        else:
            stats[key + ("fail",)] += 1
            failures.append({"id": c["id"], "package": c["package"], "tier": c["tier"],
                             "origin": c["origins"][0], "expected": c["expected"],
                             "got": got if got is not None else "NO ANSWER"})
    total = len(cases)
    passed = total - len(failures)
    print("driver: %s   order: %s" % (" ".join(cmd), order))
    print("driver exit status: %s" % rc)
    for pkg, tier in sorted({k[:2] for k in stats}):
        print("  %-16s %-16s pass %5d  fail %5d" % (pkg, tier, stats[(pkg, tier, "pass")], stats[(pkg, tier, "fail")]))
    print("TOTAL: %d/%d pass, %d fail" % (passed, total, len(failures)))
    by_origin = collections.Counter(f["origin"].rsplit(".", 1)[0] for f in failures)
    for origin, n in by_origin.most_common(8):
        print("  failing in %s: %d" % (origin, n))
    report = opt("--report")
    if report:
        with open(report, "w", encoding="utf-8") as f:
            for x in failures:  # expected/got as canonical text, cut to 2000 chars to keep lines short
                x = dict(x, expected=codec.canonical(x["expected"])[:2000], got=codec.canonical(x["got"])[:2000])
                f.write(json.dumps(x, ensure_ascii=False, sort_keys=True) + "\n")
    sys.exit(1 if failures or rc else 0)


if __name__ == "__main__":
    main()
