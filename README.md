<!-- README.md — what Zangar is, current status, repo layout and how to start -->
# Zangar (زنگار)

**A behavioral port of Django 6.1.4 to Rust.** *Zangar* is Persian for "rust".

> **فارسی، خلاصه:** زنگار پروژه‌ای است برای بازنویسی جنگو ۶.۱.۴ به زبان Rust، طوری که برای ورودی یکسان، خروجی یکسان بدهد (پاسخ HTTP، SQL، مایگریشن، قالب‌ها، دستورات خط فرمان، تنظیمات، پیام‌های خطا). نقشهٔ کامل کار در [`docs/zangar-guide.md`](docs/zangar-guide.md) است. کار مرحله‌به‌مرحله و با «داور» (judge) جلو می‌رود: هیچ کدی ترجمه نمی‌شود تا داوری ساخته شود که ثابت کند خروجی Rust با جنگو یکی است. وضعیت فعلی: **مرحلهٔ 0b، داور** — لایهٔ A برای قالب‌ها، utils، امضا (signing)، فیلدها و ویجت‌های فرم و validatorها ساخته و آزموده شده؛ روش داور تأیید شده و قفل نهایی منتظر تصمیم مالک است ([گزارش](migration/stage-0b/REPORT.md)).

## What "the same as Django" means here

**Behavioral parity:** for the same project definition and the same input, Zangar must produce the same
HTTP responses (status, headers, body), the same SQL, the same schema and migration behavior, the same
rendered templates, the same CLI commands and output, the same settings names and defaults, the same
system-check IDs and the same error messages as Django 6.1.4.

Some parts of Django are Python itself (`settings.py` modules, metaclass models, Python migration files,
third-party Python apps). Those need a Rust design, not a translation: see guide §4.

"Nothing missed" is enforced by machines, not by care: a generated inventory of every public Django symbol
(`migration/manifest.tsv`) and a **judge** that runs Django and Zangar side by side (guide §3, §8).

## Status

| Stage | What | State |
|---|---|---|
| Setup | Repo, pinned Django reference, migration kit, skills, guard hooks | done |
| 0 | Feasibility report and verdict (`migration/feasibility/`) | done — signed off 2026-12-19 |
| 0b | Judge (golden corpus, differential HTTP, shared-DB) | Layer A for templates, utils, signing, form fields/widgets and validators built and validated; method approved, seal pending ([report](migration/stage-0b/REPORT.md)) |
| 1–2 | Manifest, rulebook, dependency map, shakedown | not started |
| M1–M12 | Milestones from guide §6 | not started |

## Layout

```
docs/zangar-guide.md     the plan of record (playbook)
reference/django/        Django 6.1.4 (git submodule, commit 839abf0081a9) — READ-ONLY specification
migration-kit/           Anthropic's Code Migration Kit (git submodule) — prompts, templates, scripts
migration/               feasibility report, manifest, rulebook, cost log (created stage by stage)
judge/                   parity judge (Stage 0b) — see judge/README.md; READ-ONLY to agents once sealed
crates/                  zangar-* crates (from milestone M1)
.claude/                 project skills, agents, hooks and settings for Claude Code
CLAUDE.md                always-loaded rules for Claude Code sessions
LICENSE                  Zangar's BSD-3-Clause license
LICENSE-DJANGO           Django's BSD-3-Clause license (Zangar is a derivative work)
```

## Getting started

```bash
git clone --recurse-submodules --shallow-submodules https://github.com/Solamente0/zangar
cd zangar
python3 -m venv .venv && .venv/bin/pip install "Django==6.1.4"
```

Undo: delete the `zangar` folder.

Then open Claude Code in the folder. Each stage is started by a human, one session per stage, and ends at
a sign-off gate (guide §7.4).

## Legal

- Django is BSD-3-Clause, © Django Software Foundation and individual contributors. Its license text is kept
  in [`LICENSE-DJANGO`](LICENSE-DJANGO). Zangar itself is BSD-3-Clause ([`LICENSE`](LICENSE)).
- "Django" is a trademark of the Django Software Foundation. Zangar is not affiliated with or endorsed by it,
  and no crate or binary uses the name.
- Third-party skills under `.claude/skills/` keep their own `LICENSE` files.
