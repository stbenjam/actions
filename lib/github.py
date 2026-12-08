"""The GitHub API and workflow files, for the actions' scripts."""

import json
import os
import secrets
import urllib.error
import urllib.request
from typing import Any


class GitHub:
    """Calls the REST API of the repository the workflow runs in."""

    def __init__(self, token: str, repository: str, api_url: str = "https://api.github.com") -> None:
        self.token = token
        self.repository = repository
        self.api_url = api_url.rstrip("/")

    @classmethod
    def from_env(cls, token: str) -> "GitHub":
        return cls(
            token,
            os.environ["GITHUB_REPOSITORY"],
            os.environ.get("GITHUB_API_URL", "https://api.github.com"),
        )

    def __call__(self, method: str, path: str, body: Any = None) -> Any:
        """`path` is relative to the repository, as in "pulls/1"."""
        return self._request(method, f"{self.api_url}/repos/{self.repository}/{path}", body)[0]

    def paginate(self, path: str) -> list[Any]:
        url: str | None = f"{self.api_url}/repos/{self.repository}/{path}?per_page=100"
        items: list[Any] = []
        while url:
            page, link = self._request("GET", url, None)
            items += page
            url = _next_link(link)
        return items

    def _request(self, method: str, url: str, body: Any) -> tuple[Any, str]:
        request = urllib.request.Request(
            url,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "harbor-actions",
            },
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            text = response.read().decode()
            return (json.loads(text) if text else None), response.headers.get("Link", "")


HTTPError = urllib.error.HTTPError


def _next_link(header: str) -> str | None:
    for part in header.split(","):
        url, _, rel = part.partition(";")
        if rel.strip() == 'rel="next"':
            return url.strip().strip("<>")
    return None


def write_outputs(outputs: dict[str, str], path: str | None = None) -> None:
    """Append step outputs to $GITHUB_OUTPUT, each under a random delimiter,
    so a value can't end its block early and set another output."""
    path = path or os.environ["GITHUB_OUTPUT"]
    lines = []
    for name, value in outputs.items():
        delimiter = f"EOF_{secrets.token_hex(16)}"
        lines += [f"{name}<<{delimiter}", value, delimiter]
    with open(path, "a", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")


def event() -> dict[str, Any]:
    """The payload of the event that triggered the workflow."""
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path or not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def run_url() -> str:
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    return f"{server}/{repository}/actions/runs/{run_id}" if repository and run_id else ""
