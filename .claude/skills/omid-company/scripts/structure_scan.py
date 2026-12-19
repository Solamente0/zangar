#!/usr/bin/env python3
"""omid-company/scripts/structure_scan.py — compact project fingerprint (<= 60 lines).

Detects stacks from manifest files, frameworks from dependency names, monorepo
layout, top-level dirs, file-naming conventions, test layout, lint/format/CI
configs and existing agent docs — without reading source files. Run it to seed
or refresh STRUCTURE.md instead of browsing the tree.
"""
import argparse
import collections
import os
import re
import subprocess
import sys

MANIFESTS = (
    ("pyproject.toml requirements.txt setup.py setup.cfg Pipfile uv.lock poetry.lock", "Python"),
    ("package.json", "Node/JS"), ("tsconfig.json", "TypeScript"), ("deno.json deno.jsonc", "Deno"),
    ("go.mod", "Go"), ("Cargo.toml", "Rust"), ("pom.xml", "Java (Maven)"),
    ("build.gradle build.gradle.kts settings.gradle settings.gradle.kts", "JVM (Gradle)"),
    ("*.csproj *.sln *.fsproj global.json", ".NET"), ("composer.json", "PHP"), ("Gemfile", "Ruby"),
    ("Package.swift *.xcodeproj *.xcworkspace Podfile", "Swift/iOS"), ("pubspec.yaml", "Dart/Flutter"),
    ("AndroidManifest.xml", "Android"), ("mix.exs", "Elixir"), ("build.sbt", "Scala"),
    ("CMakeLists.txt meson.build", "C/C++"), ("*.tf", "Terraform"), ("Chart.yaml", "Helm"),
    ("Dockerfile docker-compose.yml docker-compose.yaml compose.yml compose.yaml", "Docker"),
    ("kustomization.yaml skaffold.yaml", "Kubernetes"), ("serverless.yml", "Serverless"),
    ("Pulumi.yaml", "Pulumi"), ("ansible.cfg", "Ansible"), ("Makefile justfile Taskfile.yml", "task runner"),
)
MONOREPO = "pnpm-workspace.yaml lerna.json nx.json turbo.json rush.json go.work WORKSPACE WORKSPACE.bazel".split()
FRAMEWORKS = {  # manifest name -> dependency names worth reporting
    "pyproject.toml requirements.txt Pipfile setup.py":
        "django djangorestframework fastapi flask starlette celery channels sqlalchemy pydantic pytest airflow torch",
    "package.json":
        "next react react-native expo vue nuxt svelte @angular/core express @nestjs/core fastify vite astro "
        "tailwindcss prisma drizzle-orm jest vitest playwright cypress electron typescript",
    "go.mod": "gin-gonic/gin labstack/echo gofiber/fiber go-chi/chi gorm.io/gorm spf13/cobra grpc",
    "Cargo.toml": "actix-web axum tokio rocket serde diesel sqlx clap tauri",
    "pom.xml build.gradle build.gradle.kts": "spring-boot quarkus micronaut ktor hibernate junit compose",
    "composer.json": "laravel/framework symfony phpunit",
    "Gemfile": "rails sinatra rspec sidekiq",
    "pubspec.yaml": "flutter riverpod bloc",
    "mix.exs": "phoenix ecto",
}
LINT = (".editorconfig .pre-commit-config.yaml ruff.toml .ruff.toml .flake8 mypy.ini .pylintrc tox.ini "
        ".eslintrc .eslintrc.js .eslintrc.cjs .eslintrc.json eslint.config.js eslint.config.mjs eslint.config.ts "
        ".prettierrc .prettierrc.json prettier.config.js biome.json .stylelintrc .golangci.yml .golangci.yaml "
        "rustfmt.toml clippy.toml .rubocop.yml phpcs.xml phpstan.neon .swiftlint.yml analysis_options.yaml "
        "checkstyle.xml detekt.yml .clang-format sonar-project.properties commitlint.config.js .commitlintrc").split()
CI = (".gitlab-ci.yml .github/workflows Jenkinsfile .circleci azure-pipelines.yml bitbucket-pipelines.yml "
      ".drone.yml .buildkite .travis.yml .argo .deploy deploy k8s helm charts").split()
DOCS = ("CLAUDE.md AGENTS.md STRUCTURE.md README.md CONTRIBUTING.md ARCHITECTURE.md DESIGN.md docs "
        ".claude/skills .claude/agents .claude/commands .cursor/rules .github/copilot-instructions.md").split()
PRUNE = {"node_modules", ".git", "vendor", "dist", "build", "target", ".next", ".venv", "venv", "__pycache__",
         "coverage", ".dart_tool", "Pods", ".gradle", ".idea", ".vscode", "out", "obj", ".terraform", ".claude"}
CODE = set("py js jsx ts tsx go rs java kt swift cs php rb dart ex scala vue svelte c cpp h".split())
TEST_FILE = re.compile(r"(^test_.*\.py$|_test\.(py|go|rb|dart|exs)$|\.(test|spec)\.[jt]sx?$|Tests?\.(java|kt|cs|swift|php)$|_spec\.rb$)")
TEST_DIRS = {"tests", "test", "__tests__", "spec", "specs", "e2e", "cypress", "integration", "androidTest", "UITests"}


def list_files(root, cap):
    try:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=root,
                             capture_output=True, text=True, timeout=20)
        if out.returncode == 0 and out.stdout:
            return [p for p in out.stdout.splitlines() if not PRUNE.intersection(p.split("/")[:-1])][:cap]
    except Exception:
        pass
    found = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in PRUNE]
        rel = os.path.relpath(base, root)
        found += [n if rel == "." else rel.replace(os.sep, "/") + "/" + n for n in names]
        if len(found) >= cap:
            break
    return found[:cap]


def style(stem):
    if re.fullmatch(r"[a-z0-9]+", stem):
        return "lower"
    if re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)+", stem):
        return "kebab-case"
    if re.fullmatch(r"_*[a-z0-9]+(_[a-z0-9]+)*_*", stem):
        return "snake_case"
    if re.fullmatch(r"[A-Z][A-Za-z0-9]*", stem):
        return "PascalCase"
    if re.fullmatch(r"[a-z][A-Za-z0-9]*", stem):
        return "camelCase"
    return "mixed"


def top(counter, n, fmt="%s(%d)"):
    return ", ".join(fmt % kv for kv in counter.most_common(n)) or "-"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("root", nargs="?", default=".", help="project root (default: current dir)")
    ap.add_argument("--max-files", type=int, default=30000, help="file cap for the scan (default 30000)")
    args = ap.parse_args()
    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        sys.exit("structure_scan: not a directory: %s" % root)
    files = list_files(root, args.max_files)
    names = collections.defaultdict(list)
    for path in files:
        names[path.rsplit("/", 1)[-1]].append(path)

    def hits(pattern):
        if pattern.startswith("*"):
            return [p for n, ps in names.items() if n.endswith(pattern[1:]) for p in ps]
        return names.get(pattern, [])

    def present(items):
        return [i for i in items if os.path.exists(os.path.join(root, i))]

    out = ["# Project fingerprint: %s (%d files scanned)" % (os.path.basename(root), len(files)), "", "## Stacks"]
    for patterns, label in MANIFESTS:
        found = sorted({p for pat in patterns.split() for p in hits(pat)}, key=lambda p: (p.count("/"), p))
        if found:
            dirs = sorted({os.path.dirname(p) or "." for p in found}, key=lambda d: (d.count("/"), d))
            out.append("- %s: %s%s" % (label, ", ".join(dirs[:4]), " +%d" % (len(dirs) - 4) if len(dirs) > 4 else ""))
    if len(out) == 3:
        out.append("- none detected from manifests")
    mono = present(MONOREPO)
    roots = {os.path.dirname(p) for n in ("package.json", "pyproject.toml", "go.mod", "Cargo.toml", "pom.xml",
                                          "pubspec.yaml", "composer.json", "Gemfile") for p in names.get(n, [])}
    if mono or len(roots) > 1:
        out.append("- Monorepo: %s; %d package roots" % (", ".join(mono) or "no workspace file", len(roots)))

    fw = []
    for manifests, wanted in FRAMEWORKS.items():
        deps = ""
        for n in manifests.split():
            for path in sorted(names.get(n, []), key=lambda p: p.count("/"))[:3]:
                try:
                    with open(os.path.join(root, path), encoding="utf-8", errors="replace") as fh:
                        deps += fh.read(60000).lower() + "\n"
                except OSError:
                    pass
        fw += [f for f in wanted.split() if f not in fw
               and re.search(r"(?<![\w@/-])%s(?![\w-])" % re.escape(f), deps)]
    out += ["", "## Frameworks/libs (from manifests)", "- " + (", ".join(fw[:24]) or "none recognized")]

    tops, exts = collections.Counter(), collections.Counter()
    naming = collections.defaultdict(collections.Counter)
    test_dirs, test_files = collections.Counter(), 0
    for path in files:
        parts = path.split("/")
        tops[parts[0] + "/" if len(parts) > 1 else "(root files)"] += 1
        name = parts[-1]
        ext = name.rsplit(".", 1)[-1].lower() if "." in name[1:] else ""
        if ext:
            exts[ext] += 1
        if ext in CODE:
            naming[ext][style(name.split(".")[0])] += 1
        if TEST_FILE.search(name):
            test_files += 1
        for d in parts[:-1]:
            if d in TEST_DIRS:
                test_dirs["/".join(parts[:parts.index(d) + 1])] += 1
                break
    out += ["", "## Top-level layout (files)", "- " + top(tops, 14), "", "## File types", "- " + top(exts, 12),
            "", "## File naming (by extension)"]
    for ext, _ in exts.most_common():
        if ext in naming and len(out) < 44:
            out.append("- .%s: %s" % (ext, top(naming[ext], 3)))
    out += ["", "## Tests", "- test files by name: %d; test dirs: %s" % (test_files, top(test_dirs, 6))]
    lint = [n for n in LINT if n in names or os.path.exists(os.path.join(root, n))]
    out += ["", "## Lint/format/type configs", "- " + (", ".join(lint[:14]) or "none found"),
            "", "## CI/deploy", "- " + (", ".join(present(CI)) or "none found"),
            "", "## Docs and agent rules (read these first; they outrank this scan)",
            "- " + (", ".join(present(DOCS)) or "none found")]
    skills = os.path.join(root, ".claude", "skills")
    if os.path.isdir(skills):
        listed = sorted(d for d in os.listdir(skills) if os.path.isdir(os.path.join(skills, d)))
        out.append("- project skills (%d): %s%s" % (len(listed), ", ".join(listed[:20]), " …" if len(listed) > 20 else ""))
    print("\n".join(out[:60]))


if __name__ == "__main__":
    main()
