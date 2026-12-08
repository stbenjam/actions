"""Run `harbor check` on a pull request's changed tasks, on Harbor Hub, and
write the artifact the report action posts.

    python3 -I check.py   # its inputs are in the environment; see action.yml

Trials always run on Harbor Hub (`--launch`): nothing from the pull request
runs on the runner. Writes report.json (when harbor check wrote one),
comment.md and meta.json to $OUT, and the step outputs `outcome` and
`artifact`. Findings don't fail the step; the report action does that.
"""

import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from comment import Context, outcome, render  # noqa: E402
from github import event, run_url, write_outputs  # noqa: E402

NAME = re.compile(r"[A-Za-z0-9_.-]{1,64}")
SHA = re.compile(r"[0-9a-f]{40}")


def _value(input_name: str, value: str) -> str:
    """A value given to harbor as an argument: never an option of its own."""
    if not value or value.startswith("-") or any(c.isspace() for c in value):
        raise ValueError(f"{input_name} must be a value without spaces, not starting with '-': {value!r}")
    return value


def _list(input_name: str, value: str) -> list[str]:
    return [_value(input_name, item.strip()) for item in value.split(",") if item.strip()]


def trial_flags(agents: str, attempts: str, judge_agent: str, judge_model: str) -> list[str]:
    """The flags that choose who runs and judges: the same in CI and locally."""
    flags = [arg for agent in _list("agents", agents) for arg in ("-a", agent)]
    if not attempts.isdigit() or int(attempts) < 1:
        raise ValueError(f"attempts must be a positive integer: {attempts!r}")
    if int(attempts) > 1:
        flags += ["-k", attempts]
    if judge_agent:
        flags += ["--judge-agent", _value("judge-agent", judge_agent)]
    if judge_model:
        flags += ["--judge-model", _value("judge-model", judge_model)]
    return flags


def harbor_args(
    checks: str,
    tasks: list[str],
    *,
    dataset: str,
    output: str,
    org: str,
    stored_secrets: str,
    flags: list[str],
) -> list[str]:
    """harbor check's arguments. --launch is unconditional: trials and agent
    judges run on Harbor Hub, never here."""
    names = _list("checks", checks)
    if not names or not all("/" in name for name in names):
        raise ValueError(f"checks must be check names or globs, such as harbor/rubric: {checks!r}")
    secrets_ = [arg for name in _list("stored-secrets", stored_secrets) for arg in ("--stored-secret", name)]
    return [
        "harbor", "check", ",".join(names),
        "--launch", "--yes", "--org", _value("org", org),
        *secrets_,
        "--dataset", dataset,
        "--output", output,
        *flags,
        "--", *tasks,
    ]  # fmt: skip


def pull_request(given: str, payload: dict) -> int:
    """The pull request's number: the input, or the event's."""
    candidates = [
        given,
        (payload.get("pull_request") or {}).get("number"),
        (payload.get("issue") or {}).get("number"),
        (payload.get("inputs") or {}).get("pr"),
    ]
    for value in candidates:
        if str(value or "").strip().isdigit():
            return int(str(value).strip())
    raise ValueError("No pull request: set the pr input.")


def skip_reason(skip: str, footer: str) -> str:
    if skip == "no-tasks":
        return "No task changed."
    if skip == "no-key":
        how = "with the command below" if footer.strip() else "with a slash command"
        return (
            "Not run: `HARBOR_API_KEY` isn't available to this workflow run, as for a "
            f"pull request from a fork. A maintainer can run the checks {how}."
        )
    raise ValueError(f"Unknown skip reason {skip!r}")


def run_harbor(args: list[str], cwd: str) -> int:
    """Run harbor check, with workflow commands off: its output quotes the
    pull request."""
    token = secrets.token_hex(16)
    print(f"::stop-commands::{token}", flush=True)
    try:
        return subprocess.run(args, cwd=cwd, check=False).returncode
    finally:
        print(f"::{token}::", flush=True)


def main() -> int:
    env = os.environ
    name, head_sha = env["NAME"], env["HEAD_SHA"]
    if not NAME.fullmatch(name):
        raise ValueError(f"name must be letters, digits, '.', '_' or '-': {name!r}")
    if not SHA.fullmatch(head_sha):
        raise ValueError(f"head-sha must be a full commit SHA: {head_sha!r}")
    out = Path(env["OUT"])
    out.mkdir(parents=True, exist_ok=True)
    pr_root = str(Path(env["PR_ROOT"]).resolve())
    footer = env.get("FOOTER", "")
    flags = trial_flags(
        env.get("AGENTS", ""),
        env.get("ATTEMPTS", "1"),
        env.get("JUDGE_AGENT", ""),
        env.get("JUDGE_MODEL", ""),
    )
    context = Context(
        name=name,
        title=env.get("TITLE") or "Harbor checks",
        head_sha=head_sha,
        checks=env["CHECKS"],
        root=pr_root,
        flags=flags,
        footer=footer,
        run_url=run_url(),
    )
    number = pull_request(env.get("PR", ""), event())

    report = None
    reason = ""
    if env.get("SKIP"):
        result = "skipped"
        reason = skip_reason(env["SKIP"], footer)
    else:
        tasks = [t for t in Path(env["LIST"]).read_text().split("\0") if t]
        output = out / "report.json"
        args = harbor_args(
            env["CHECKS"],
            [os.path.join(pr_root, task) for task in tasks],
            dataset=env["DATASET"],
            output=str(output),
            org=env.get("ORG", ""),
            stored_secrets=env.get("STORED_SECRETS", ""),
            flags=flags,
        )
        code = run_harbor(args, cwd=env["BASE_ROOT"])
        if output.is_file():
            report = json.loads(output.read_text())
        if report is not None and code in (0, 1, 2):
            result = outcome(report)
        else:
            result = "error"
            missing = "" if report else " without a report"
            reason = f"`harbor check` exited {code}{missing}; its log is in the workflow run."

    (out / "comment.md").write_text(render(report, result, context, reason))
    meta = {"pr": number, "head_sha": head_sha, "outcome": result, "name": name, "title": context.title}
    (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"outcome: {result}")
    write_outputs({"outcome": result, "artifact": name})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
