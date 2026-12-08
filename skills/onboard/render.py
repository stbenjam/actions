"""Render the onboarding templates into a benchmark repository.

    python3 -I render.py --flows lint,validate,review --values values.json --out REPO

Writes the chosen flows' files under REPO (never overwriting one unless
--force), and prints the [metadata.harbor.checks] block to merge into the
dataset.toml. A template's `@@KEY@@` is a value; lines between `@@if FLOW@@`
and `@@end@@` markers (comment lines, which nest) are kept only when FLOW is
chosen.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent / "templates"
FLOWS = ("lint", "validate", "review", "rubric", "cheat", "exploits", "run")
SLASH = {"validate", "review", "cheat", "exploits", "run"}
PLACEHOLDER = re.compile(r"@@([A-Z][A-Z0-9_]*)@@")
# A marker is a comment line of its own: `# @@if run@@` or `<!-- @@end@@ -->`.
MARKER = re.compile(r"\s*(?:#|<!--) @@(?:if ([a-z]+)|(end))@@(?: -->)?\s*")
# Values go into YAML and TOML unquoted or in double quotes.
SAFE = re.compile(r"[A-Za-z0-9_.,:/*@+=-]*")

# (flow the file needs, template, destination)
FILES = [
    ("slash", "workflows/harbor-check.yml", ".github/workflows/harbor-check.yml"),
    ("lint", "workflows/lint-tasks.yml", ".github/workflows/lint-tasks.yml"),
    *((f, f"workflows/{f}.yml", f".github/workflows/{f}.yml") for f in sorted(SLASH)),
    ("any", "harbor-version", ".github/harbor-version"),
    ("rubric", "checks/task-review/check.toml", "@@CHECKS_DIR@@/task-review/check.toml"),
    ("rubric", "checks/task-review/prompt.md", "@@CHECKS_DIR@@/task-review/prompt.md"),
    ("run", "checks/agent-runs/check.toml", "@@CHECKS_DIR@@/agent-runs/check.toml"),
    ("run", "checks/agent-runs/prompt.md", "@@CHECKS_DIR@@/agent-runs/prompt.md"),
    ("any", "docs/TASK_REVIEW_AUTOMATION.md", "docs/TASK_REVIEW_AUTOMATION.md"),
]


def conditions(flows: set[str]) -> set[str]:
    """The chosen flows, plus the groups templates test for."""
    unknown = flows - set(FLOWS)
    if unknown:
        raise ValueError(f"unknown flows: {', '.join(sorted(unknown))}")
    if "rubric" in flows and "review" not in flows:
        raise ValueError("rubric needs review")
    groups = {"any"}
    if flows & SLASH:
        groups.add("slash")
    if flows & {"rubric", "run"}:
        groups.add("checks")
    if flows & {"review", "cheat", "run"}:
        groups.add("judges")
    return flows | groups


def derive(values: dict[str, str], flows: set[str]) -> dict[str, str]:
    """Add the values computed from others."""
    values = dict(values)
    for key, value in values.items():
        if not SAFE.fullmatch(value):
            raise ValueError(f"{key}={value!r} has a character templates can't hold")
    version = values.get("HARBOR_VERSION", "")
    values["HARBOR_REQUIREMENT"] = version if version.startswith("git+") else f"harbor=={version}"
    tasks = values.get("TASKS", "")
    tasks_dir = re.split(r"[*?\[]", tasks, maxsplit=1)[0].rstrip("/")
    if not tasks_dir:
        raise ValueError("TASKS must be a glob under a directory, such as tasks/*")
    values["TASKS_DIR"] = tasks_dir
    if "DATASET" in values and "CHECKS_DIR" in values:
        dataset_dir = os.path.dirname(values["DATASET"]) or "."
        values["CHECKS_USE"] = os.path.relpath(values["CHECKS_DIR"], dataset_dir)
    if "NAMESPACE" in values:
        rubric = f"{values['NAMESPACE']}/task-review" if "rubric" in flows else "harbor/rubric"
        values["REVIEW_CHECKS"] = f"{rubric},harbor/alignment"
    for key in ("CHEAT_AGENTS", "RUN_AGENTS"):
        if key in values:
            agents = [a for a in values[key].split(",") if a]
            values[f"{key}_TOML"] = json.dumps(agents)
    return values


def render(text: str, values: dict[str, str], keep: set[str]) -> str:
    """Drop the blocks of flows not in keep, then fill in the values."""
    lines, stack = [], []
    for line in text.splitlines(keepends=True):
        marker = MARKER.fullmatch(line)
        if marker is None and ("@@if " in line or "@@end@@" in line):
            raise ValueError(f"a marker must be a comment line of its own: {line!r}")
        if marker and marker.group(1):
            stack.append(marker.group(1) in keep)
        elif marker:
            if not stack:
                raise ValueError("@@end@@ without @@if@@")
            stack.pop()
        elif all(stack):
            lines.append(line)
    if stack:
        raise ValueError("@@if@@ without @@end@@")
    out = "".join(lines)
    missing = sorted({m for m in PLACEHOLDER.findall(out) if m not in values})
    if missing:
        raise ValueError(f"missing values: {', '.join(missing)}")
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], out)


def render_all(flows: set[str], values: dict[str, str]) -> tuple[dict[str, str], str]:
    """Each destination path's content, and the dataset.toml block."""
    keep = conditions(flows)
    values = derive(values, flows)
    files = {}
    for need, template, dest in FILES:
        if need in keep:
            path = render(dest, values, keep)
            files[path] = render((TEMPLATES / template).read_text(), values, keep)
    block = render((TEMPLATES / "dataset-checks.toml").read_text(), values, keep)
    return files, block


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--flows", required=True, help=f"comma-separated: {','.join(FLOWS)}")
    parser.add_argument("--values", required=True, type=Path, help="a JSON object of KEY: value")
    parser.add_argument("--out", required=True, type=Path, help="the repository's root")
    parser.add_argument("--force", action="store_true", help="overwrite existing files")
    args = parser.parse_args()
    flows = {f for f in args.flows.split(",") if f}
    try:
        files, block = render_all(flows, json.loads(args.values.read_text()))
    except ValueError as e:
        print(f"render.py: {e}", file=sys.stderr)
        return 2
    for rel, content in files.items():
        path = args.out / rel
        if path.exists() and not args.force:
            print(f"exists, skipped: {rel}", file=sys.stderr)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        print(f"wrote {rel}", file=sys.stderr)
    print(block, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
