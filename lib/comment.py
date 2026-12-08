"""The pull request comment for a `harbor check` report, in Markdown.

The report's text comes from the pull request (task names, files, and model
judges' messages about them), so all of it is escaped: no HTML, no
@mentions, no Markdown structure of its own.
"""

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# GitHub's limit is 65536 characters; leave room for its own accounting.
LIMIT = 65000
# One finding or explanation, so no single one crowds out the rest.
ITEM_LIMIT = 2000

OUTCOMES = {
    "pass": ("✅", "passed"),
    "fail": ("❌", "failed"),
    "error": ("💥", "couldn't run"),
    "skipped": ("⏭️", "skipped"),
}
# A status's icon; a fail whose open findings are all warnings is a warning.
ICONS = {
    "pass": "✅",
    "fail": "❌",
    "warn": "⚠️",
    "info": "ℹ️",
    "n/a": "➖",
    "error": "💥",
    "skipped": "⏭️",
    "waived": "🔕",
}
ORDER = ["error", "fail", "warn", "waived", "info", "pass", "n/a", "skipped"]
SEVERITY_ICONS = {"error": "❌", "warning": "⚠️", "info": "ℹ️"}

_ESCAPES = {
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "|": "&#124;",
    "\\": "&#92;",
    "`": "&#96;",
    "*": "&#42;",
    "_": "&#95;",
    "[": "&#91;",
    "]": "&#93;",
    "~": "&#126;",
}
_ZWSP = "\u200b"


def esc(text: Any, limit: int = ITEM_LIMIT) -> str:
    """Untrusted text as inline Markdown: one line, literal, no HTML, no
    @mentions or #references, safe in a table cell."""
    text = " ".join(str(text or "").split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    # A zero-width space keeps GitHub from linking (and notifying) users,
    # teams and issues.
    text = re.sub(r"@(?=[\w-])", "@" + _ZWSP, text)
    text = re.sub(r"(?<!\w)#(?=\d)", "#" + _ZWSP, text)
    return "".join(_ESCAPES.get(c, c) for c in text)


def code(text: Any) -> str:
    return f"<code>{esc(text)}</code>"


def _fence(text: str, info: str = "") -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{info}\n{text}\n{fence}"


def _url(url: Any) -> str | None:
    url = str(url or "")
    return url if re.fullmatch(r"https://[^\s()<>\"'`]+", url) else None


def status(result: dict[str, Any]) -> str:
    """The result's status as harbor check shows it: a fail without an open
    error is a warning."""
    value = result.get("status", "")
    if value == "fail" and not blocks(result):
        return "warn"
    return value if value in ICONS else "error"


def _severity(result: dict[str, Any], finding: dict[str, Any]) -> str:
    return finding.get("severity") or result.get("severity") or "error"


def blocks(result: dict[str, Any]) -> bool:
    """Whether the check failed with an open error, as harbor's blocks()."""
    return result.get("status") == "fail" and any(
        _severity(result, f) == "error" and not f.get("waived") for f in result.get("findings") or []
    )


def outcome(report: dict[str, Any]) -> str:
    """pass, fail or error, from the checks the command ran. The review of a
    trial step's trials (`analyses`) is shown, not gated on."""
    results = [r for s in report.get("subjects") or [] for r in s.get("results") or []]
    if any(r.get("status") == "error" for r in results):
        return "error"
    if any(blocks(r) for r in results):
        return "fail"
    return "pass"


def _location(location: Any) -> str:
    if not isinstance(location, dict):
        return ""
    if location.get("file"):
        line = location.get("line")
        return f"{location['file']}:{line}" if line else str(location["file"])
    if location.get("trial"):
        step = location.get("step")
        return f"{location['trial']}:{step}" if step is not None else str(location["trial"])
    return ""


def _summary(result: dict[str, Any]) -> str:
    if result.get("status") == "error" and result.get("error"):
        return str(result["error"])
    if result.get("summary"):
        return str(result["summary"])
    findings = result.get("findings") or []
    if findings:
        return f"{len(findings)} finding{'' if len(findings) == 1 else 's'}"
    return ""


def _sorted(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(results, key=lambda r: (ORDER.index(status(r)), str(r.get("check_id"))))


def _table(results: list[dict[str, Any]]) -> str:
    rows = ["| | Check | Result |", "| --- | --- | --- |"]
    for result in results:
        rows.append(f"| {ICONS[status(result)]} | {code(result.get('check_id'))} | {esc(_summary(result))} |")
    return "\n".join(rows)


def _details(result: dict[str, Any]) -> list[str]:
    """What a check found: its findings, what it skipped, its notes."""
    lines = []
    for finding in result.get("findings") or []:
        where = _location(finding.get("location"))
        where = f"{code(where)} " if where else ""
        message = esc(finding.get("message"))
        waived = finding.get("waived")
        if waived:
            reason = esc(waived.get("reason") if isinstance(waived, dict) else "")
            lines.append(f"- 🔕 waived: {where}{message} (_{reason}_)")
        else:
            lines.append(f"- {SEVERITY_ICONS.get(_severity(result, finding), '❌')} {where}{message}")
    for why in result.get("skipped") or []:
        lines.append(f"- ⏭️ skipped: {esc(why)}")
    for note in result.get("notes") or []:
        lines.append(f"- {esc(note)}")
    if not lines:
        return []
    return [f"{ICONS[status(result)]} {code(result.get('check_id'))}\n\n" + "\n".join(lines)]


def _criteria(result: dict[str, Any]) -> list[str]:
    criteria = result.get("criteria") or []
    if not criteria:
        return []
    rows = ["| Criterion | Verdict | Explanation |", "| --- | --- | --- |"]
    for criterion in criteria:
        name = criterion.get("id") or criterion.get("name") or criterion.get("text")
        verdict = str(criterion.get("verdict") or "")
        icon = {"pass": "✅", "fail": "❌", "not_applicable": "➖"}.get(verdict, "")
        rows.append(f"| {code(name)} | {icon} {esc(verdict)} | {esc(criterion.get('explanation'))} |")
    return [
        f"<details><summary>Criteria of {code(result.get('check_id'))} ({len(criteria)})</summary>\n\n"
        + "\n".join(rows)
        + "\n\n</details>"
    ]


def _results(results: list[dict[str, Any]], depth: int = 0) -> list[str]:
    """A table of the checks, then a section for each that says more."""
    if not results:
        return []
    parts = [_table(_sorted(results))]
    for result in _sorted(results):
        parts += _details(result) + _criteria(result)
        if depth < 3:
            parts += [_analysis(a, result, depth) for a in result.get("analyses") or []]
    return parts


def _analysis(subject: dict[str, Any], parent: dict[str, Any], depth: int) -> str:
    """A trial a trial step ran, as the steps that review it found it."""
    summary = f": {esc(subject.get('summary'))}" if subject.get("summary") else ""
    body = "\n\n".join(_results(subject.get("results") or [], depth + 1))
    return (
        f"<details><summary>{code(parent.get('check_id'))} trial {code(subject.get('name'))}"
        f"{summary}</summary>\n\n{body}\n\n</details>"
    )


@dataclass
class Context:
    """What the comment says beyond the report."""

    name: str
    title: str
    head_sha: str
    checks: str
    # The pull request's checkout: task paths are shown relative to it.
    root: str = ""
    flags: list[str] = field(default_factory=list)
    footer: str = ""
    run_url: str = ""


def _relative(path: str, root: str) -> str:
    if root:
        try:
            return Path(path).relative_to(root).as_posix()
        except ValueError:
            pass
    return path


def _subject(subject: dict[str, Any], report: dict[str, Any], context: Context) -> list[str]:
    path = _relative(str(subject.get("path") or subject.get("name") or ""), context.root)
    head = f"### {code(path)}"
    if subject.get("summary"):
        head += f"\n\n{esc(subject['summary'])}"
    blocks = [head] + _results(subject.get("results") or [])
    hub = report.get("hub_jobs") or {}
    jobs: dict[str, str] = {}
    for result in subject.get("results") or []:
        for trial in result.get("trials") or []:
            job = str(Path(str(trial)).parent)
            if (url := _url(hub.get(job))) is not None:
                jobs[url] = Path(job).name
    if jobs:
        links = ", ".join(f"[{esc(name)}]({url})" for url, name in sorted(jobs.items()))
        blocks.append(f"Harbor Hub: {links}")
    command = shlex.join(["harbor", "check", context.checks, path, *context.flags])
    blocks.append("Reproduce locally:\n\n" + _fence(command, "shell"))
    return blocks


def render(report: dict[str, Any] | None, result: str, context: Context, reason: str = "") -> str:
    """The comment: a marker GitHub doesn't show, the outcome, each task's
    checks, and the footer. `reason` says why there is no report."""
    icon, verb = OUTCOMES[result]
    head = [
        f"<!-- harbor-check:{context.name} -->",
        f"## {icon} {esc(context.title)} {verb} for <code>{esc(context.head_sha[:7])}</code>",
    ]
    meta = []
    if report and report.get("harbor_version"):
        meta.append(f"harbor {esc(report['harbor_version'])}")
    if report and (report.get("trials_run") or report.get("trials_cached")):
        meta.append(f"trials: {report.get('trials_run', 0)} run, {report.get('trials_cached', 0)} cached")
    if context.run_url:
        meta.append(f"[workflow run]({context.run_url})")
    if meta:
        head.append(f"<sub>{' · '.join(meta)}</sub>")
    if reason:
        head.append(reason)
    if report and report.get("complete") is False:
        head.append(
            "⚠️ Some checks skipped part of their work (marked ⏭️ below), so not "
            "every configured check ran in full."
        )
    blocks: list[str] = []
    for subject in (report or {}).get("subjects") or []:
        blocks += _subject(subject, report or {}, context)
    tail = ["---\n" + context.footer.strip()] if context.footer.strip() else []
    return _fit("\n\n".join(head), blocks, "\n\n".join(tail), context)


def _fit(head: str, blocks: list[str], tail: str, context: Context) -> str:
    """Join the parts, dropping blocks from the end to fit GitHub's limit;
    the marker, the outcome and the footer always stay."""
    where = f"the [workflow run]({context.run_url})" if context.run_url else "the workflow run"
    note = f"_The report is too long for a comment; the rest is in {where}'s `{context.name}` artifact._"
    budget = LIMIT - len(head) - len(tail) - len(note) - 8
    kept = []
    for block in blocks:
        if len(block) + 2 > budget:
            kept.append(note)
            break
        kept.append(block)
        budget -= len(block) + 2
    return "\n\n".join(p for p in [head, *kept, tail] if p) + "\n"
