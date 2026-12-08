import sys
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from github import HTTPError  # noqa: E402

from command import NO, decide, parse  # noqa: E402

HEAD = "1" * 40
BASE = "2" * 40
TIP = "3" * 40


class FakeApi:
    """The API calls command.py makes, answered from a table."""

    def __init__(self, permission: str | None = "write", react: int | None = None) -> None:
        self.permission = permission
        self.react = react
        self.calls: list[tuple[str, str, Any]] = []

    def __call__(self, method: str, path: str, body: Any = None) -> Any:
        self.calls.append((method, path, body))
        if path.startswith("collaborators/"):
            if self.permission is None:
                raise HTTPError(path, 404, "Not Found", {}, None)  # type: ignore[arg-type]
            return {"permission": self.permission}
        if path.endswith("/reactions"):
            if self.react:
                raise HTTPError(path, self.react, "Forbidden", {}, None)  # type: ignore[arg-type]
            return {}
        if path == "pulls/12":
            return {"head": {"sha": HEAD}, "base": {"ref": "release/1.x", "sha": BASE}}
        if path == "git/ref/heads/release/1.x":
            return {"object": {"sha": TIP}}
        raise AssertionError(f"unexpected call {method} {path}")


def comment(body: str, login: str = "maintainer", action: str = "created", pr: bool = True) -> dict:
    issue: dict[str, Any] = {"number": 12}
    if pr:
        issue["pull_request"] = {"url": "https://api.github.com/repos/o/r/pulls/12"}
    return {"action": action, "issue": issue, "comment": {"id": 99, "body": body, "user": {"login": login}}}


RESOLVED = {"run": "true", "pr": "12", "head-sha": HEAD, "base-sha": TIP, "base-ref": "release/1.x"}


class ParseTest(unittest.TestCase):
    def test_parse(self) -> None:
        self.assertEqual(parse("/review", "review"), "")
        self.assertEqual(parse("  /review  agents=codex  -k 3\r\nthanks", "review"), "agents=codex -k 3")
        self.assertEqual(parse("/review\r\n", "review"), "")
        for body in ("/reviewer", "please /review", "review", "", "/ review", "/Review"):
            with self.subTest(body=body):
                self.assertIsNone(parse(body, "review"))


class DecideTest(unittest.TestCase):
    def test_pull_request_uses_the_event(self) -> None:
        payload = {"pull_request": {"number": 3, "head": {"sha": HEAD}, "base": {"sha": BASE, "ref": "main"}}}
        api = FakeApi()
        self.assertEqual(
            decide("pull_request", payload, "review", api),
            {"run": "true", "pr": "3", "head-sha": HEAD, "base-sha": BASE, "base-ref": "main", "args": ""},
        )
        self.assertEqual(api.calls, [])

    def test_comment_by_a_maintainer(self) -> None:
        api = FakeApi(permission="admin")
        self.assertEqual(
            decide("issue_comment", comment("/review -k 3"), "review", api), {**RESOLVED, "args": "-k 3"}
        )
        self.assertIn(("POST", "issues/comments/99/reactions", {"content": "rocket"}), api.calls)

    def test_comment_by_someone_without_write(self) -> None:
        for permission in ("read", "triage", "none", None):
            api = FakeApi(permission=permission)
            with self.subTest(permission=permission):
                self.assertEqual(decide("issue_comment", comment("/review"), "review", api), NO)
                self.assertFalse(any(path.endswith("/reactions") for _, path, _ in api.calls))

    def test_comments_that_are_not_the_command(self) -> None:
        api = FakeApi()
        for payload in (
            comment("/validate"),
            comment("/review", action="edited"),
            comment("/review", pr=False),
        ):
            with self.subTest(payload=payload):
                self.assertEqual(decide("issue_comment", payload, "review", api), NO)
        self.assertEqual(api.calls, [])

    def test_a_failed_reaction_still_runs(self) -> None:
        self.assertEqual(
            decide("issue_comment", comment("/review"), "review", FakeApi(react=403))["run"], "true"
        )

    def test_workflow_dispatch(self) -> None:
        payload = {"inputs": {"pr": "12", "args": "agents=codex"}}
        self.assertEqual(
            decide("workflow_dispatch", payload, "review", FakeApi()), {**RESOLVED, "args": "agents=codex"}
        )
        self.assertEqual(decide("workflow_dispatch", {"inputs": {"pr": "12; x"}}, "review", FakeApi()), NO)

    def test_other_events(self) -> None:
        self.assertEqual(decide("push", {}, "review", FakeApi()), NO)


if __name__ == "__main__":
    unittest.main()
