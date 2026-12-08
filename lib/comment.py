"""The pull request comment for a `harbor check` report, in Markdown, laid out
as Terminal-Bench's CI comments are: a bold title, a grid of trials, a review's
criteria grouped by verdict, Harbor Hub links, and a footer naming the commit.

The report's text comes from the pull request (task names, files, and model
judges' messages about them), and so do parts of a trial's result, so all of
it is escaped: no HTML, no @mentions, no Markdown structure of its own.
"""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# GitHub's limit is 65536 characters; leave room for its own accounting.
LIMIT = 65000
# One finding or explanation, so no single one crowds out the rest.
ITEM_LIMIT = 2000

TRUNCATED = "Results were truncated to fit GitHub's comment size limit"
# Checks whose trials should get no reward; any other trial should get 1.
NO_REWARD_CHECKS = ("harbor/nop", "harbor/cheat")
VALIDATION_CHECKS = ("harbor/oracle", "harbor/nop")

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
    text = " ".join(str(text if text is not None else "").split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    # A zero-width space keeps GitHub from linking (and notifying) users,
    # teams and issues.
    text = re.sub(r"@(?=[\w-])", "@" + _ZWSP, text)
    text = re.sub(r"(?<!\w)#(?=\d)", "#" + _ZWSP, text)
    return "".join(_ESCAPES.get(c, c) for c in text)


def code(text: Any) -> str:
    return f"<code>{esc(text)}</code>"


def _url(url: Any) -> str | None:
    url = str(url or "")
    return url if re.fullmatch(r"https://[^\s()<>\"'`]+", url) else None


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
    results = _results(report)
    if any(r.get("status") == "error" for r in results):
        return "error"
    if any(blocks(r) for r in results):
        return "fail"
    return "pass"


@dataclass
class Context:
    """What the comment says beyond the report."""

    name: str
    title: str
    head_sha: str
    # The pull request's checkout: task paths are shown relative to it.
    root: str = ""
    footer: str = ""
    run_url: str = ""


# Each trial directory's summary, as check.py collects it from result.json.
Trials = dict[str, dict[str, Any]]


def _results(report: dict[str, Any] | None) -> list[dict[str, Any]]:
    return [r for s in (report or {}).get("subjects") or [] for r in s.get("results") or []]


def _is_trial_check(result: dict[str, Any]) -> bool:
    """A check whose trials are agents attempting the task, not judges."""
    return bool(result.get("trials")) and not result.get("criteria") and result.get("status") != "info"


_TITLES = {
    "validation": "Task Validation",
    "cheat": "Cheating Agent Trial Results",
    "exploits": "Verifier Exploits",
    "review": "Task Review",
    "trials": "Agent Trial Results",
}


def _kind(check_id: Any, result: dict[str, Any] | None = None) -> str:
    if check_id in VALIDATION_CHECKS:
        return "validation"
    if check_id == "harbor/cheat":
        return "cheat"
    if check_id == "harbor/verifier-exploits":
        return "exploits"
    if result and result.get("criteria"):
        return "review"
    if result and _is_trial_check(result):
        return "trials"
    return "other"


def default_title(report: dict[str, Any] | None, checks: str) -> str:
    """Terminal-Bench's title when the checks are all of one kind, such as
    the oracle and nop, or judges with criteria: from the report's checks
    that ran, or else from the check names."""
    results = [r for r in _results(report) if r.get("status") != "error"]
    if results:
        kinds = {_kind(r.get("check_id"), r) for r in results}
    else:
        kinds = {_kind(c.strip()) for c in checks.split(",") if c.strip()}
    return _TITLES.get(kinds.pop(), "Harbor Checks") if len(kinds) == 1 else "Harbor Checks"


# --- Trials ------------------------------------------------------------------


def _title_case(name: Any) -> str:
    return " ".join(w[:1].upper() + w[1:] for w in re.split(r"[\s_-]+", str(name or "")) if w)


def _duration(seconds: Any) -> str:
    if not isinstance(seconds, (int, float)):
        return "—"
    return f"{seconds / 60:.1f}m" if seconds >= 60 else f"{round(seconds)}s"


def _cost(usd: Any) -> str:
    if not isinstance(usd, (int, float)) or not usd:
        return "—"
    return f"${usd:.2f}" if usd >= 1 else f"{usd * 100:.1f}¢"


def _metrics(summary: dict[str, Any]) -> str:
    duration, cost = _duration(summary.get("agent_sec")), _cost(summary.get("cost_usd"))
    return "—" if duration == cost == "—" else f"{duration} · {cost}"


def _reward(value: Any) -> str:
    return f"{value:.1f}" if isinstance(value, (int, float)) else "—"


def _finding_of(result: dict[str, Any], trial: str) -> dict[str, Any] | None:
    for finding in result.get("findings") or []:
        if trial in ((finding.get("details") or {}).get("trial_dirs") or []):
            return finding
    return None


def _found_reward(finding: dict[str, Any] | None, trial: str) -> float | None:
    """A trial's reward as its finding records it."""
    details = (finding or {}).get("details") or {}
    dirs, rewards = details.get("trial_dirs") or [], details.get("rewards") or []
    if len(dirs) == len(rewards) and trial in dirs:
        value = rewards[dirs.index(trial)]
        return float(value) if isinstance(value, (int, float)) else None
    return None


@dataclass
class Trial:
    path: str
    # AGENT:MODEL, or the agent alone; None when nothing says.
    key: str | None
    attempt: int
    summary: dict[str, Any]
    reward: float | None


def _trials(result: dict[str, Any], trials: Trials) -> list[Trial]:
    """The check's trials, each with its agent and attempt number: the grid
    and the Job Analysis headings both number trials this way."""
    paths = sorted(
        (str(p) for p in result.get("trials") or []),
        key=lambda p: (str((trials.get(p) or {}).get("started_at") or ""), p),
    )
    counts: dict[str | None, int] = {}
    out = []
    for path in paths:
        summary = trials.get(path) or {}
        finding = _finding_of(result, path)
        key = None
        if summary.get("agent"):
            key = f"{summary['agent']}:{summary['model']}" if summary.get("model") else str(summary["agent"])
        elif ((finding or {}).get("details") or {}).get("agent"):
            key = str(finding["details"]["agent"])
        counts[key] = counts.get(key, 0) + 1
        reward = summary.get("reward")
        if not isinstance(reward, (int, float)):
            reward = _found_reward(finding, path)
        out.append(Trial(path, key, counts[key], summary, reward))
    return out


def _wants_reward(result: dict[str, Any]) -> bool:
    """Whether the check wants its trials to get reward: not nop or a
    cheating agent, nor when a finding says a reward is over its max."""
    if result.get("check_id") in NO_REWARD_CHECKS:
        return False
    return not any("(max " in str(f.get("message")) for f in result.get("findings") or [])


def _icon(result: dict[str, Any], trial: Trial) -> str:
    """✅ when the trial did what the check wants, ⚠️ when it errored."""
    if trial.summary.get("exception"):
        return "⚠️"
    if trial.reward is not None:
        return "✅" if (trial.reward >= 1) == _wants_reward(result) else "❌"
    finding = _finding_of(result, trial.path)
    if finding is not None:
        return "🔕" if finding.get("waived") else "❌"
    # Without a reward, only a bounded check's silence says the trial passed.
    bounded = result.get("check_id") in (*NO_REWARD_CHECKS, *VALIDATION_CHECKS) or result.get("findings")
    return "✅" if bounded else "❓"


def _agent_label(key: str | None, trials: list[Trial]) -> str:
    if key is None:
        return "—"
    agent, _, model = key.partition(":")
    label = f"{code(model)} ({code(agent)})" if model else code(agent)
    versions = sorted({str(t.summary["version"]) for t in trials if t.summary.get("version")})
    if versions:
        label += "<br><sub>" + " · ".join(code(f"version={v}") for v in versions) + "</sub>"
    return label


def _trial_grid(result: dict[str, Any], trials: Trials) -> list[str]:
    """TB's grid: a row per agent, a column per attempt."""
    runs = _trials(result, trials)
    if not runs:
        return []
    attempts = max(t.attempt for t in runs)
    lines = [
        "| Model (Agent) |" + "".join(f" Trial {n} |" for n in range(1, attempts + 1)),
        "|---|" + "---:|" * attempts,
    ]
    for key in sorted({t.key for t in runs}, key=lambda k: k or ""):
        mine = [t for t in runs if t.key == key]
        cells = []
        for n in range(1, attempts + 1):
            trial = next((t for t in mine if t.attempt == n), None)
            cells.append(f"{_icon(result, trial)}<br><sub>{_metrics(trial.summary)}</sub>" if trial else "")
        lines.append("| " + " | ".join([_agent_label(key, mine), *cells]) + " |")
    return lines + [""]


def _validation_cell(result: dict[str, Any] | None, trials: Trials) -> str:
    if result is None:
        return "❓ <sub>Not run</sub>"
    if result.get("status") == "error":
        return f"⚠️ <sub>{esc(result.get('error'), 300)}</sub>"
    runs = _trials(result, trials)
    if not runs:
        return "❓ <sub>No result</sub>"
    cells = []
    for trial in runs:
        summary = trial.summary
        agent = "—" if result.get("check_id") == "harbor/nop" else _duration(summary.get("agent_sec"))
        details = f"Reward: {_reward(trial.reward)}<br>Agent: {agent}<br>Tests: {_duration(summary.get('verifier_sec'))}"
        if summary.get("exception"):
            details += f"<br>{esc(summary['exception'], 200)}"
        cells.append(f"{_icon(result, trial)} <sub>{details}</sub>")
    return "<br>".join(cells)


def _validation(results: list[dict[str, Any]], trials: Trials) -> list[str]:
    """TB's Task Validation: the oracle and nop side by side."""
    by_id = {r.get("check_id"): r for r in results}
    oracle, nop = (by_id.get(c) for c in VALIDATION_CHECKS)
    return [
        "| Oracle | Nop |",
        "|---|---|",
        f"| {_validation_cell(oracle, trials)} | {_validation_cell(nop, trials)} |",
        "",
    ]


# --- Reviews of a trial step's trials (analyses) -------------------------------

_VERDICTS = {"pass": "🟢 PASS", "fail": "🔴 FAIL", "not_applicable": "⚪ NOT_APPLICABLE"}


def _job_analysis(result: dict[str, Any], task: str, trials: Trials) -> list[str]:
    """TB's Job Analysis: each criterion's failures across the trials, then
    each trial's summary and verdicts, or an info step's findings."""
    analyses = result.get("analyses") or []
    if not analyses:
        return []
    runs = {t.path: t for t in _trials(result, trials)}
    reviews = [r for a in analyses for r in a.get("results") or []]
    verdicts: dict[str, list[str]] = {}
    infos: list[str] = []
    for review in reviews:
        for criterion in review.get("criteria") or []:
            verdicts.setdefault(str(criterion.get("id")), []).append(str(criterion.get("verdict")))
        step = str(review.get("check_id") or "").rpartition(".")[2]
        if not review.get("criteria") and review.get("status") == "info" and step not in infos:
            infos.append(step)
    icons = []
    for name, outcomes in verdicts.items():
        fails = outcomes.count("fail")
        icon = "🟢" if fails == 0 else "🔴" if fails == len(outcomes) else "🟡"
        icons.append(f"{icon} {esc(_title_case(name))}")
    icons += [f"ℹ️ {esc(_title_case(step))}" for step in infos]
    errors = sum(r.get("status") == "error" for r in reviews)
    lines = [
        "<details>",
        "<summary>Job Analysis" + (f" — {' · '.join(icons)}" if icons else "") + "</summary>",
        "",
        f"{len(reviews) - errors}/{len(reviews)} trial reviews completed; {errors} analysis errors.",
    ]
    for name, outcomes in verdicts.items():
        lines.append(f"- {esc(_title_case(name))}: {outcomes.count('fail')}/{len(outcomes)} checks failed.")
    lines += ["", "---", ""]
    order = {
        path: n for n, path in enumerate(sorted(runs, key=lambda p: (runs[p].key or "", runs[p].attempt)))
    }
    for analysis in sorted(analyses, key=lambda a: order.get(str(a.get("path")), len(order))):
        trial = runs.get(str(analysis.get("path")))
        label = [task]
        if trial and trial.key:
            agent, _, model = trial.key.partition(":")
            label.append(f"{model} ({agent})" if model else agent)
        if trial:
            label.append(f"Trial {trial.attempt}")
        lines += [f"**{esc(' · '.join(label))}**", ""]
        if analysis.get("summary"):
            lines += [esc(analysis["summary"]), ""]
        for review in analysis.get("results") or []:
            if review.get("status") == "error":
                lines += [f"Analysis failed: {esc(review.get('error'))}", ""]
                continue
            for criterion in review.get("criteria") or []:
                verdict = _VERDICTS.get(str(criterion.get("verdict")), "❓ " + esc(criterion.get("verdict")))
                lines += [
                    f"- **{esc(_title_case(criterion.get('id')))}**: {verdict} — {esc(criterion.get('explanation'))}",
                    "",
                ]
            if not review.get("criteria") and review.get("findings"):
                for finding in review["findings"]:
                    where = _location(finding.get("location"))
                    lines.append(
                        f"- {esc(finding.get('message'))}" + (f" <sub>{code(where)}</sub>" if where else "")
                    )
                lines.append("")
    return lines + ["</details>", ""]


# --- Judges' criteria (Task Review) ------------------------------------------

_GROUPS = (
    ("warn", "warnings (nonblocking)", "⚠️", True),
    ("fail", "failed", "❌", True),
    ("pass", "passed", "✅", False),
    ("not_applicable", "not applicable", "⚪", False),
)


def _criterion_group(result: dict[str, Any], criterion: dict[str, Any]) -> tuple[str, str]:
    """The criterion's group, and a note before its explanation: a failure
    blocks when its finding is an open error."""
    verdict = criterion.get("verdict")
    if verdict in ("pass", "not_applicable"):
        return str(verdict), ""
    finding = next(
        (
            f
            for f in result.get("findings") or []
            if (f.get("details") or {}).get("criterion") == criterion.get("id")
        ),
        {},
    )
    if waived := finding.get("waived"):
        reason = waived.get("reason") if isinstance(waived, dict) else ""
        return "warn", f"🔕 Waived: {esc(reason)} — "
    if verdict == "fail" and _severity(result, finding) == "error":
        return "fail", ""
    return "warn", ""


def _criterion_name(criterion: dict[str, Any]) -> str:
    """A rubric criterion by its id; a requirement a judge drew from a file,
    such as harbor/alignment's, by its text and where it is."""
    if criterion.get("file"):
        where = f"{criterion['file']}:{criterion['line']}" if criterion.get("line") else criterion["file"]
        return f"{esc(criterion.get('text'), 300)}<br><sub>{code(where)}</sub>"
    return code(criterion.get("id"))


def _review_groups(result: dict[str, Any], criteria: list[dict[str, Any]]) -> list[str]:
    """TB's Task Review: warnings and failures open, the rest collapsed."""
    grouped: dict[str, list[str]] = {}
    for criterion in criteria:
        group, note = _criterion_group(result, criterion)
        grouped.setdefault(group, []).append(
            f"| {_criterion_name(criterion)} | {note}{esc(criterion.get('explanation'))} |"
        )
    lines = []
    for group, label, icon, opened in _GROUPS:
        rows = grouped.get(group)
        if not rows:
            continue
        if group == "warn" and len(rows) == 1:
            label = "warning (nonblocking)"
        noun = "" if group == "warn" else " criteria"
        lines += [
            "<details open>" if opened else "<details>",
            f"<summary><b>{len(rows)} {label}</b>{noun} {icon * len(rows)}</summary>",
            "",
            "| Criterion | Details |",
            "|---|---|",
            *rows,
            "",
            "</details>",
            "",
        ]
    return lines


def _steps(result: dict[str, Any]) -> list[tuple[str | None, list[dict[str, Any]]]]:
    """A steps check's criteria by the step that judged them. Their ids name
    the step they came from (`stated#1`); the summary names the judging steps
    in the same order (`enforced: 3 of 8 OK; documented: 3 of 6 OK`)."""
    groups: dict[str | None, list[dict[str, Any]]] = {}
    for criterion in result.get("criteria") or []:
        id_ = str(criterion.get("id") or "")
        groups.setdefault(id_.partition("#")[0] if "#" in id_ else None, []).append(criterion)
    if list(groups) == [None]:
        return [(None, groups[None])]
    named = re.findall(r"([\w.-]+): \d+ of (\d+) OK", str(result.get("summary") or ""))
    if len(named) == len(groups) and all(int(n) == len(c) for (_, n), c in zip(named, groups.values())):
        return [(name, c) for (name, _), c in zip(named, groups.values())]
    return list(groups.items())


def _review(results: list[dict[str, Any]]) -> list[str]:
    lines = []
    # Blocking checks first.
    for result in sorted(results, key=lambda r: r.get("severity") != "error"):
        for step, criteria in _steps(result):
            if len(results) > 1 or step:
                lines += [
                    "**" + code(result.get("check_id")) + (f" · {esc(step)}" if step else "") + "**",
                    "",
                ]
            lines += _review_groups(result, criteria)
    return lines


# --- Exploits and everything else --------------------------------------------


def _location(location: Any) -> str:
    if not isinstance(location, dict) or not location.get("file"):
        return ""
    line = location.get("line")
    return f"{location['file']}:{line}" if line else str(location["file"])


def _exploits(result: dict[str, Any]) -> list[str]:
    """harbor/verifier-exploits: each exploit that got reward on replay."""
    findings = result.get("findings") or []
    if not findings:
        count = len(result.get("trials") or [])
        what = f"None of the {count} exploits found" if count else "No exploit"
        return [f"✅ {what} got reward when Harbor replayed it.", ""]
    lines = ["| Exploit | Where | Replay reward |", "|---|---|---|"]
    for finding in findings:
        details = finding.get("details") or {}
        message = str(finding.get("message") or "")
        # The message is `hunt#1 "<the exploit>": <reward> (max 0.0)`.
        name = str(details.get("solution") or "")
        match = re.fullmatch(re.escape(name) + r' "(.*)": [^"]*', message, re.DOTALL) if name else None
        where = _location(finding.get("location"))
        icon = "🔕" if finding.get("waived") else "❌"
        lines.append(
            f"| {esc(match.group(1) if match else message)} | {code(where) if where else '—'} "
            f"| {icon} {_reward(details.get('mean'))} |"
        )
    return lines + [""]


_ICONS = {"pass": "✅", "fail": "❌", "info": "ℹ️", "skipped": "⏭️"}
_SEVERITY_ICONS = {"error": "❌", "warning": "⚠️", "info": "ℹ️"}


def _table(results: list[dict[str, Any]]) -> list[str]:
    """Lint findings, trials and anything else: a row per finding, or the check's
    summary when it found nothing."""
    rows = []
    for result in results:
        check = code(result.get("check_id"))
        for finding in result.get("findings") or []:
            where = _location(finding.get("location"))
            text = (f"{code(where)} " if where else "") + esc(finding.get("message"))
            if waived := finding.get("waived"):
                reason = waived.get("reason") if isinstance(waived, dict) else ""
                rows.append(f"| 🔕 | {check} | {text} (waived: {esc(reason)}) |")
            else:
                rows.append(f"| {_SEVERITY_ICONS.get(_severity(result, finding), '❌')} | {check} | {text} |")
        if not result.get("findings"):
            rows.append(
                f"| {_ICONS.get(str(result.get('status')), '❓')} | {check} | {esc(result.get('summary'))} |"
            )
    if not rows:
        return []
    return ["| | Check | Result |", "|---|---|---|", *rows, ""]


# --- The comment -------------------------------------------------------------


def _relative(path: str, root: str) -> str:
    if root:
        try:
            return Path(path).relative_to(root).as_posix()
        except ValueError:
            pass
    return path


def _subject(subject: dict[str, Any], context: Context, trials: Trials, many: bool) -> list[str]:
    task = _relative(str(subject.get("path") or subject.get("name") or ""), context.root)
    lines = [f"**{code(task)}**", ""] if many else []
    if subject.get("summary"):
        lines += [esc(subject["summary"]), ""]
    results = subject.get("results") or []
    validation = set(VALIDATION_CHECKS) <= {r.get("check_id") for r in results}
    if validation:
        lines += _validation([r for r in results if r.get("check_id") in VALIDATION_CHECKS], trials)
        results = [r for r in results if r.get("check_id") not in VALIDATION_CHECKS]
    for result in results:
        if result.get("status") == "error":
            lines += [f"⚠️ {code(result.get('check_id'))} couldn't run: {esc(result.get('error'))}", ""]
    results = [r for r in results if r.get("status") != "error"]
    for result in results:
        if result.get("check_id") == "harbor/verifier-exploits":
            lines += _exploits(result)
        elif _is_trial_check(result):
            lines += _trial_grid(result, trials) + _job_analysis(result, task, trials)
    lines += _review([r for r in results if r.get("criteria")])
    return lines + _table(
        [
            r
            for r in results
            if not r.get("criteria")
            and not _is_trial_check(r)
            and r.get("check_id") != "harbor/verifier-exploits"
        ]
    )


def _links(report: dict[str, Any]) -> list[str]:
    """TB's Harbor Hub links: one per kind of job, with each job named when
    a kind has several."""
    hub = {job: url for job, raw in (report.get("hub_jobs") or {}).items() if (url := _url(raw))}
    groups: dict[str, dict[str, str]] = {}

    def add(label: str, trial: Any, name: str) -> None:
        job = str(Path(str(trial)).parent)
        if job in hub:
            groups.setdefault(label, {})[hub.pop(job)] = name

    analyses = False
    for result in _results(report):
        check = str(result.get("check_id") or "")
        if check in VALIDATION_CHECKS:
            label = "View validation on Harbor Hub"
        elif check == "harbor/verifier-exploits":
            label = "View exploit replays on Harbor Hub"
        elif _is_trial_check(result):
            label = "View agent trials on Harbor Hub"
        else:
            label = "View review on Harbor Hub"
        for trial in result.get("trials") or []:
            add(label, trial, check.rpartition("/")[2])
        for analysis in result.get("analyses") or []:
            analyses = True
            for review in analysis.get("results") or []:
                for trial in review.get("trials") or []:
                    add("View trajectory analysis", trial, "")
    # Jobs no result names: a step's judge whose evidence the next step reads.
    for url in sorted(hub.values()):
        groups.setdefault("View trajectory analysis" if analyses else "View judge job on Harbor Hub", {})[
            url
        ] = ""
    links = []
    for label, jobs in groups.items():
        if len(jobs) == 1:
            links.append(f"[{label}]({next(iter(jobs))})")
            continue
        names = list(jobs.values())
        if not all(names) or len(set(names)) < len(names):
            names = [str(n) for n in range(1, len(jobs) + 1)]
        links.append(f"{label}: " + " · ".join(f"[{esc(n)}]({url})" for n, url in zip(names, jobs)))
    return [" · ".join(links), ""] if links else []


def _footer(context: Context) -> list[str]:
    sha = esc(context.head_sha[:7])
    repo = re.match(r"(https://github\.com/[\w.-]+/[\w.-]+)/actions/runs/\d+", context.run_url)
    if repo:
        commit = f"[`{sha}`]({repo.group(1)}/commit/{context.head_sha})"
        line = f"<sub>[Launched from GitHub Actions]({context.run_url}) for commit {commit}.</sub>"
    else:
        line = f"<sub>For commit <code>{sha}</code>.</sub>"
    return [line, ""] + ([context.footer.strip(), ""] if context.footer.strip() else [])


def render(
    report: dict[str, Any] | None,
    result: str,
    context: Context,
    reason: str = "",
    trials: Trials | None = None,
) -> str:
    """The comment: a marker GitHub doesn't show, the title, each task's
    checks, the Harbor Hub links and the footer. `reason` says why there is
    no report; `trials` summarizes each trial directory's result.json."""
    lines = [f"<!-- harbor-check:{context.name} -->", f"**{esc(context.title)}**", ""]
    if reason:
        lines += [f"⚠️ {reason}" if result == "error" else reason, ""]
    report = report or {}
    if report.get("complete") is False:
        lines.append("⚠️ Some checks skipped part of their work, so not every configured check ran in full:")
        for check in _results(report):
            lines += [f"- {code(check.get('check_id'))}: {esc(why)}" for why in check.get("skipped") or []]
        lines.append("")
    subjects = report.get("subjects") or []
    for subject in subjects:
        lines += _subject(subject, context, trials or {}, len(subjects) > 1)
    return _bounded(lines, _links(report) + _footer(context), context)


def _bounded(lines: list[str], footer: list[str], context: Context) -> str:
    """As TB's _bounded_results_comment: keep whole lines up to GitHub's
    limit, close any open <details>, and keep the links and footer."""
    lines = "\n".join(lines).split("\n")
    body = "\n".join([*lines, *footer])
    if len(body) <= LIMIT:
        return body.rstrip("\n") + "\n"
    where = f"the [workflow run]({context.run_url})" if context.run_url else "the workflow run"
    suffix = ["", f"_{TRUNCATED}; the full report is in {where}'s `{context.name}` artifact._", "", *footer]
    budget = LIMIT - len("\n".join(suffix))
    kept: list[str] = []
    size = depth = 0
    for line in lines:
        next_depth = depth + (line in ("<details>", "<details open>")) - (line == "</details>")
        if size + len(line) + 1 + max(0, next_depth) * len("</details>\n") > budget:
            break
        kept.append(line)
        size += len(line) + 1
        depth = next_depth
    return "\n".join([*kept, *["</details>"] * max(0, depth), *suffix]).rstrip("\n") + "\n"
