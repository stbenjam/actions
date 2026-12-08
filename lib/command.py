"""Decide whether a workflow run should check a pull request, and which commit.

    python3 -I command.py   # COMMAND and GITHUB_TOKEN in the environment

- pull_request: yes, the event's head and base.
- issue_comment, created on a pull request, whose first line is
  `/<COMMAND>` or `/<COMMAND> <args>`, by a user with write, maintain or
  admin permission: yes, with the pull request's head now and its base
  branch's tip, and a rocket reaction on the comment.
- workflow_dispatch with a `pr` input: yes, as for a comment.
- Anything else: no.

Writes the step outputs run, pr, head-sha, base-sha, base-ref and args.
Checks nothing out.
"""

import os
import re
import sys
import urllib.parse
from collections.abc import Callable
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from github import GitHub, HTTPError, event, write_outputs  # noqa: E402

Api = Callable[..., Any]
NO = {"run": "false", "pr": "", "head-sha": "", "base-sha": "", "base-ref": "", "args": ""}


def parse(body: str, command: str) -> str | None:
    """The command's arguments if the body's first line is the command, else
    None."""
    lines = (body or "").strip().splitlines()
    first = lines[0].strip() if lines else ""
    match = re.fullmatch(rf"/{re.escape(command)}(?:\s+(.*))?", first)
    if match is None:
        return None
    return " ".join((match.group(1) or "").split())


def can_write(api: Api, user: str) -> bool:
    """Whether the user may push: `permission` reports maintain as write."""
    try:
        found = api("GET", f"collaborators/{urllib.parse.quote(user, safe='')}/permission")
    except HTTPError as exc:
        if exc.code != 404:
            raise
        exc.close()
        return False
    return (found or {}).get("permission") in ("admin", "write")


def resolve(api: Api, number: int, args: str) -> dict[str, str]:
    """The pull request's head now, and its base branch's tip."""
    pr = api("GET", f"pulls/{number}")
    base_ref = pr["base"]["ref"]
    ref = api("GET", f"git/ref/heads/{urllib.parse.quote(base_ref, safe='/')}")
    return {
        "run": "true",
        "pr": str(number),
        "head-sha": pr["head"]["sha"],
        "base-sha": ref["object"]["sha"],
        "base-ref": base_ref,
        "args": args,
    }


def decide(name: str, payload: dict[str, Any], command: str, api: Api) -> dict[str, str]:
    if name == "pull_request":
        pr = payload["pull_request"]
        return {
            "run": "true",
            "pr": str(pr["number"]),
            "head-sha": pr["head"]["sha"],
            "base-sha": pr["base"]["sha"],
            "base-ref": pr["base"]["ref"],
            "args": "",
        }
    if name == "workflow_dispatch":
        inputs = payload.get("inputs") or {}
        number = str(inputs.get("pr") or "").strip()
        if not number.isdigit():
            print("workflow_dispatch needs a pr input with the pull request's number.", file=sys.stderr)
            return NO
        return resolve(api, int(number), " ".join(str(inputs.get("args") or "").split()))
    if name != "issue_comment" or payload.get("action") != "created":
        return NO
    issue, comment = payload.get("issue") or {}, payload.get("comment") or {}
    if not issue.get("pull_request"):
        return NO
    args = parse(comment.get("body", ""), command)
    if args is None:
        return NO
    user = (comment.get("user") or {}).get("login", "")
    if not can_write(api, user):
        print(f"/{command}: {user} can't push to this repository, so it doesn't run.")
        return NO
    try:
        api("POST", f"issues/comments/{comment['id']}/reactions", {"content": "rocket"})
    except HTTPError as exc:
        exc.close()
        print(f"::warning::Couldn't react to the comment (HTTP {exc.code}).")
    return resolve(api, int(issue["number"]), args)


def main() -> int:
    command = os.environ["COMMAND"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", command):
        print(f"command must be a word, without the slash: {command!r}", file=sys.stderr)
        return 1
    api = GitHub.from_env(os.environ["GITHUB_TOKEN"])
    outputs = decide(os.environ["GITHUB_EVENT_NAME"], event(), command, api)
    for key in ("head-sha", "base-sha"):
        if outputs["run"] == "true" and not re.fullmatch(r"[0-9a-f]{40}", outputs[key]):
            raise ValueError(f"{key} isn't a commit SHA: {outputs[key]!r}")
    write_outputs(outputs)
    print(f"run={outputs['run']} pr={outputs['pr']} head-sha={outputs['head-sha']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
