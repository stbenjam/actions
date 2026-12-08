"""Post a check's comment on its pull request, and set its commit status.

    python3 -I report.py   # its inputs are in the environment; see action.yml

Reads meta.json and comment.md from $DIR, the check action's artifact.
Edits the bot's comment that starts with the check's marker, or adds one;
sets the commit status `STATUS_CONTEXT` on the head commit; and exits 1 if
the outcome is one of FAIL_ON. Without permission to comment (a pull
request from a fork gets a read-only token), the comment goes to the step
summary instead.
"""

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from github import GitHub, HTTPError, run_url  # noqa: E402

OUTCOMES = ("pass", "fail", "error", "skipped")
STATES = {"pass": "success", "fail": "failure", "error": "error"}
DESCRIPTIONS = {
    "pass": "passed",
    "fail": "failed",
    "error": "couldn't run",
    "skipped": "skipped",
}


def load_meta(text: str) -> dict[str, Any]:
    meta = json.loads(text)
    if not isinstance(meta, dict):
        raise ValueError("meta.json isn't an object")
    if not isinstance(meta.get("pr"), int) or meta["pr"] < 1:
        raise ValueError("meta.json: pr isn't a pull request number")
    if not re.fullmatch(r"[0-9a-f]{40}", str(meta.get("head_sha"))):
        raise ValueError("meta.json: head_sha isn't a commit SHA")
    if meta.get("outcome") not in OUTCOMES:
        raise ValueError(f"meta.json: outcome isn't one of {', '.join(OUTCOMES)}")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(meta.get("name"))):
        raise ValueError("meta.json: name isn't a check name")
    return meta


def marker(name: str) -> str:
    return f"<!-- harbor-check:{name} -->"


def find_comment(comments: list[dict[str, Any]], name: str) -> int | None:
    """The last comment a bot posted for this check. Anyone can write the
    marker; only a bot's comment counts."""
    found = None
    for comment in comments:
        user = comment.get("user") or {}
        if user.get("type") == "Bot" and (comment.get("body") or "").startswith(marker(name)):
            found = comment["id"]
    return found


def state(outcome: str, skipped_status: str) -> str | None:
    """The commit status for the outcome; a skipped run sets none unless
    asked to."""
    if outcome == "skipped":
        return skipped_status or None
    return STATES[outcome]


def fails(outcome: str, fail_on: str) -> bool:
    return outcome in {o.strip() for o in fail_on.split(",") if o.strip()}


def post(api: GitHub, meta: dict[str, Any], body: str) -> None:
    comments = api.paginate(f"issues/{meta['pr']}/comments")
    existing = find_comment(comments, meta["name"])
    if existing is None:
        api("POST", f"issues/{meta['pr']}/comments", {"body": body})
    else:
        api("PATCH", f"issues/comments/{existing}", {"body": body})


def main() -> int:
    env = os.environ
    directory = Path(env["DIR"])
    meta = load_meta((directory / "meta.json").read_text())
    body = (directory / "comment.md").read_text()
    if not body.startswith(marker(meta["name"])):
        raise ValueError("comment.md doesn't start with the check's marker")
    skipped_status = env.get("SKIPPED_STATUS", "")
    if skipped_status not in ("", "success", "failure", "error", "pending"):
        raise ValueError("skipped-status must be success, failure, error or pending")
    for outcome in (o.strip() for o in env.get("FAIL_ON", "").split(",") if o.strip()):
        if outcome not in OUTCOMES:
            raise ValueError(f"fail-on: {outcome!r} isn't one of {', '.join(OUTCOMES)}")

    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write(body)

    api = GitHub.from_env(env["GITHUB_TOKEN"])
    try:
        post(api, meta, body)
    except HTTPError as exc:
        if exc.code != 403:
            raise
        exc.close()
        print(
            f"::warning::Couldn't comment on pull request #{meta['pr']} (HTTP 403): a "
            "pull request from a fork gets a read-only token. The comment is in the step summary."
        )

    context = env.get("STATUS_CONTEXT", "")
    status = state(meta["outcome"], skipped_status)
    if context and status:
        payload = {
            "state": status,
            "context": context,
            "description": f"{meta.get('title') or meta['name']} {DESCRIPTIONS[meta['outcome']]}"[:140],
        }
        if url := run_url():
            payload["target_url"] = url
        try:
            api("POST", f"statuses/{meta['head_sha']}", payload)
        except HTTPError as exc:
            if exc.code != 403:
                raise
            exc.close()
            print(f"::warning::Couldn't set the commit status {context} (HTTP 403).")

    print(f"{meta['name']}: {meta['outcome']}")
    return 1 if fails(meta["outcome"], env.get("FAIL_ON", "")) else 0


if __name__ == "__main__":
    sys.exit(main())
