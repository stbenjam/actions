"""The task directories a pull request changes, as they are in its checkout.

Run inside a checkout of the pull request: its merge commit, whose first
parent is the base (the defaults), or its head commit with --base:

    python3 -I changed_tasks.py --tasks 'tasks/*' --output FILE [--base REV]

Writes the task directories, NUL-separated, to FILE. The changes are those
since the merge base of --base and HEAD, so commits the base branch gained
since don't count. A changed path matches the glob component by component; a
directory there is a task if it has a task.toml or an instruction.md before
or after the change. Tasks the pull request deletes are skipped, and files beside the tasks (a README) aren't
tasks. Exits 1, with GitHub error annotations, if a changed task is a symlink
or submodule, or holds a symlink that leaves it.
"""

import argparse
import os
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path

MARKERS = ("task.toml", "instruction.md")
TREE, SYMLINK, SUBMODULE = "040000", "120000", "160000"


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "--literal-pathspecs", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
        check=check,
    )


def _exists(rev: str, path: str) -> bool:
    return _git("cat-file", "-e", f"{rev}:{path}", check=False).returncode == 0


def _mode(rev: str, path: str) -> str:
    """The tree entry's mode at `rev`, or "" if there is none."""
    entry = _git("ls-tree", rev, "--", path).stdout
    return entry.split(" ", 1)[0] if entry else ""


def escape(value: str) -> str:
    """A workflow-command property value: the pull request names its files."""
    for old, new in (("%", "%25"), ("\r", "%0D"), ("\n", "%0A"), (":", "%3A"), (",", "%2C")):
        value = value.replace(old, new)
    return value


def normalize(glob: str) -> list[str]:
    """The glob's components, matching Git's repository-relative paths."""
    glob = glob.removeprefix("./").rstrip("/")
    parts = glob.split("/")
    if not glob or glob.startswith("/") or any(p in ("", ".", "..") for p in parts):
        raise ValueError("tasks must be a glob relative to the repository root")
    return parts


def changed_tasks(
    glob: str, head: str = "HEAD", base: str = "HEAD^1"
) -> tuple[list[str], list[str]]:
    """The task directories changed between the merge base of `base` and
    `head`, and errors that should fail the run. The working tree is `head`."""
    pattern = normalize(glob)
    before = _git("merge-base", base, head).stdout.strip()
    diff = _git("diff", "-z", "--name-only", "--no-renames", before, head)
    tasks: dict[str, None] = {}
    errors: list[str] = []
    for file in filter(None, diff.stdout.split("\0")):
        parts = file.split("/")
        if len(parts) < len(pattern) or not all(
            fnmatchcase(part, glob_part) for part, glob_part in zip(parts, pattern)
        ):
            continue
        task = "/".join(parts[: len(pattern)])
        if task in tasks:
            continue
        mode = _mode(head, task)
        if mode in (SYMLINK, SUBMODULE):
            errors.append(f"::error file={escape(task)}::A task must be a directory, not a symlink or submodule.")
        elif mode == TREE and any(
            _exists(rev, f"{task}/{marker}") for rev in (head, before) for marker in MARKERS
        ):
            tasks[task] = None
    for task in tasks:
        root = os.path.realpath(task)
        for directory, dirs, files in os.walk(task):
            for name in dirs + files:
                entry = os.path.join(directory, name)
                if not os.path.islink(entry):
                    continue
                target = os.path.realpath(entry)
                if target != root and not target.startswith(root + os.sep):
                    errors.append(f"::error file={escape(entry)}::A symlink in a task must point inside the task.")
    return list(tasks), errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", required=True, help="Glob of task directories.")
    parser.add_argument("--output", required=True, type=Path, help="Where to write them.")
    parser.add_argument("--base", default="HEAD^1", help="The base commit (default: HEAD^1).")
    args = parser.parse_args()
    try:
        tasks, errors = changed_tasks(args.tasks, base=args.base)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    for error in errors:
        print(error)
    if errors:
        return 1
    args.output.write_text("".join(f"{task}\0" for task in tasks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
