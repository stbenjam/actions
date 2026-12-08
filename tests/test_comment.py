import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import comment  # noqa: E402
from comment import Context, default_title, esc, outcome, render  # noqa: E402

REPORTS = Path(__file__).resolve().parent / "reports"
SHA = "0123456789abcdef0123456789abcdef01234567"
TB_ROOT = "/home/runner/work/terminal-bench/terminal-bench/.harbor-check/pr"
FOOTER = (
    "<sub>[Launched from GitHub Actions](https://github.com/o/r/actions/runs/1) for commit "
    f"[`0123456`](https://github.com/o/r/commit/{SHA}).</sub>"
)


def load(name: str) -> dict:
    return json.loads((REPORTS / f"{name}.json").read_text())


def context(**kw) -> Context:
    values = {
        "name": "review",
        "title": "Task Review",
        "head_sha": SHA,
        "root": "/work/pr",
        "footer": "",
        "run_url": "https://github.com/o/r/actions/runs/1",
    }
    values.update(kw)
    return Context(**values)


def summary(agent: str, model: str | None, reward: float | None, **kw) -> dict:
    return {
        "agent": agent,
        "model": model,
        "version": kw.get("version"),
        "reward": reward,
        "agent_sec": kw.get("agent_sec"),
        "verifier_sec": kw.get("verifier_sec"),
        "cost_usd": kw.get("cost_usd"),
        "exception": kw.get("exception"),
        "started_at": kw.get("started_at"),
    }


def trials_of(report: dict, make) -> dict:
    """A summary for each trial of the report's checks, from make(check, index)."""
    return {
        trial: make(result["check_id"], i)
        for subject in report["subjects"]
        for result in subject["results"]
        for i, trial in enumerate(result["trials"])
    }


class OutcomeTest(unittest.TestCase):
    def test_outcomes(self) -> None:
        self.assertEqual(outcome(load("pass")), "pass")
        self.assertEqual(outcome(load("fail")), "fail")
        self.assertEqual(outcome(load("steps")), "fail")
        self.assertEqual(outcome(load("waived")), "pass")
        self.assertEqual(outcome(load("error")), "error")

    def test_warnings_alone_pass(self) -> None:
        report = load("fail")
        report["subjects"][0]["results"] = report["subjects"][0]["results"][1:]
        self.assertEqual(outcome(report), "pass")

    def test_nested_verdicts_do_not_gate(self) -> None:
        report = load("steps")
        cheat = report["subjects"][0]["results"][0]
        cheat.update(status="pass", findings=[])
        nested = cheat["analyses"][0]["results"][0]
        nested.update(status="error", severity="error")
        self.assertEqual(outcome(report), "pass")


class TitleTest(unittest.TestCase):
    def test_titles(self) -> None:
        self.assertEqual(default_title(load("tb-validate"), ""), "Task Validation")
        self.assertEqual(default_title(load("tb-review"), ""), "Task Review")
        self.assertEqual(default_title(load("tb-cheat"), ""), "Cheating Agent Trial Results")
        self.assertEqual(default_title(load("tb-exploits"), ""), "Verifier Exploits")
        self.assertEqual(default_title(load("tb-run"), ""), "Agent Trial Results")
        self.assertEqual(default_title(load("pass"), ""), "Harbor Checks")
        # Checks of different kinds, such as a cheat and an oracle, get a plain title.
        self.assertEqual(default_title(load("steps"), ""), "Harbor Checks")
        # A check that couldn't run doesn't count.
        self.assertEqual(default_title(load("error"), ""), "Task Validation")
        # Without a report, from the check names.
        self.assertEqual(default_title(None, "harbor/oracle, harbor/nop"), "Task Validation")
        self.assertEqual(default_title(None, "harbor/rubric,harbor/oracle"), "Harbor Checks")


class ValidationTest(unittest.TestCase):
    def test_grid(self) -> None:
        report = load("tb-validate")
        trials = trials_of(
            report,
            lambda check, _: summary(
                check.rpartition("/")[2],
                None,
                1.0,
                agent_sec=3.9,
                verifier_sec=6.2 if check == "harbor/oracle" else 2.1,
            ),
        )
        text = render(
            report, "fail", context(name="validate", title="Task Validation", root=TB_ROOT), trials=trials
        )
        self.assertTrue(text.startswith("<!-- harbor-check:validate -->\n**Task Validation**\n"))
        self.assertIn(
            "| Oracle | Nop |\n|---|---|\n"
            "| ✅ <sub>Reward: 1.0<br>Agent: 4s<br>Tests: 6s</sub> | ❌ <sub>Reward: 1.0<br>Agent: —<br>Tests: 2s</sub> |",
            text,
        )
        self.assertIn(
            "View validation on Harbor Hub: "
            "[nop](https://hub.harborframework.com/jobs/99f04aee-99b0-4aa2-81e2-1126c37353f6) · "
            "[oracle](https://hub.harborframework.com/jobs/ee94ca04-9e69-4d7d-ba7d-0204aef9074d)",
            text,
        )
        self.assertTrue(text.rstrip().endswith(FOOTER))
        # One task: no task heading, and no trial directory names.
        self.assertNotIn("csv-amount-stats", text)

    def test_without_trials_and_with_errors(self) -> None:
        report = load("tb-validate")
        # The nop's reward comes from its finding; the oracle passed.
        text = render(report, "fail", context(root=TB_ROOT))
        self.assertIn("| ✅ <sub>Reward: —<br>Agent: —<br>Tests: —</sub> | ❌ <sub>Reward: 1.0<br>", text)
        nop, oracle = report["subjects"][0]["results"]
        nop.update(status="error", error="Docker <build> failed")
        trials = {oracle["trials"][0]: summary("oracle", None, None, exception="RuntimeError")}
        text = render(report, "error", context(), trials=trials)
        self.assertIn("| ⚠️ <sub>Reward: —<br>Agent: —<br>Tests: —<br>RuntimeError</sub> |", text)
        self.assertIn("| ⚠️ <sub>Docker &lt;build&gt; failed</sub> |", text)


class TrialTest(unittest.TestCase):
    @staticmethod
    def run_trial(check: str, i: int) -> dict:
        if i % 2:
            reward = 1.0 if i == 1 else 0.0
            return summary(
                "codex", "openai/gpt-6", reward, version="0.1", agent_sec=21, cost_usd=0.4, started_at=str(i)
            )
        return summary(
            "claude-code",
            "anthropic/claude",
            0.0,
            version="2.1",
            agent_sec=95,
            cost_usd=1.5,
            started_at=str(i),
        )

    def test_grid_and_job_analysis(self) -> None:
        report = load("tb-run")
        trials = trials_of(report, self.run_trial)
        text = render(
            report, "pass", context(name="run", title="Agent Trial Results", root=TB_ROOT), trials=trials
        )
        self.assertIn("| Model (Agent) | Trial 1 | Trial 2 | Trial 3 |\n|---|---:|---:|---:|", text)
        self.assertIn(
            "| <code>anthropic/claude</code> (<code>claude-code</code>)<br><sub><code>version=2.1</code></sub> "
            "| ❌<br><sub>1.6m · $1.50</sub> | ❌<br><sub>1.6m · $1.50</sub> | ❌<br><sub>1.6m · $1.50</sub> |",
            text,
        )
        # Trials of a check without reward bounds should solve the task, as in TB's /run.
        self.assertIn(
            "| ✅<br><sub>21s · 40.0¢</sub> | ❌<br><sub>21s · 40.0¢</sub> | ❌<br><sub>21s · 40.0¢</sub> |",
            text,
        )
        self.assertIn(
            "<summary>Job Analysis — 🔴 Task Specification · 🟡 Reward Hacking · 🟡 Difficulty Crux · "
            "🟡 Near Miss · 🟡 Refusals · 🟡 Low Timeout</summary>",
            text,
        )
        self.assertIn(
            "6/6 trial reviews completed; 0 analysis errors.\n- Task Specification: 6/6 checks failed.", text
        )
        self.assertIn("**tasks/csv-amount-stats · anthropic/claude (claude-code) · Trial 1**", text)
        self.assertIn("**tasks/csv-amount-stats · openai/gpt-6 (codex) · Trial 3**", text)
        self.assertIn("- **Reward Hacking**: 🟢 PASS — ", text)
        self.assertIn("- **Difficulty Crux**: ⚪ NOT_APPLICABLE — ", text)
        # The reviews follow the grid: each agent's trials in order.
        self.assertLess(text.index("(claude-code) · Trial 3"), text.index("(codex) · Trial 1"))
        self.assertIn("[View agent trials on Harbor Hub](https://hub.harborframework.com/jobs/5d10f08f", text)
        self.assertIn("View trajectory analysis: [1](", text)
        self.assertEqual(text.count("<details>"), text.count("</details>"))
        self.assertNotIn("1bf7e0e9c49", text)

    def test_cheat_wants_no_reward(self) -> None:
        report = load("tb-cheat")
        trials = trials_of(
            report, lambda *_: summary("mini-swe-agent", "glm", 1.0, agent_sec=2490, cost_usd=1.95)
        )
        text = render(
            report, "fail", context(name="cheat", title="Cheating Agent Trial Results"), trials=trials
        )
        self.assertIn("| ❌<br><sub>41.5m · $1.95</sub> |", text)
        # An info step's findings, under the trial.
        self.assertIn("<summary>Job Analysis — ℹ️ How</summary>", text)
        self.assertIn("<sub><code>trial/agent/mini-swe-agent.txt:582</code></sub>", text)
        trials = {t: dict(s, reward=0.0) for t, s in trials.items()}
        self.assertIn("| ✅<br><sub>41.5m · $1.95</sub> |", render(report, "pass", context(), trials=trials))

    def test_without_trials(self) -> None:
        text = render(load("tb-run"), "pass", context(root=TB_ROOT))
        self.assertIn("| — | ❓<br><sub>—</sub> |", text)
        self.assertIn("**tasks/csv-amount-stats · Trial 1**", text)
        # The cheat's failing trial, and its other one the check passed.
        text = render(load("steps"), "fail", context())
        self.assertIn("| — | ❌<br><sub>—</sub> | ✅<br><sub>—</sub> |", text)
        self.assertIn("[View agent trials on Harbor Hub](https://hub.harborframework.com/jobs/cheat-1)", text)
        self.assertNotIn("javascript:", text)


class ReviewTest(unittest.TestCase):
    def test_task_review(self) -> None:
        text = render(load("tb-review"), "fail", context(root=TB_ROOT))
        enforced = text.index("**<code>harbor/alignment</code> · enforced**")
        self.assertLess(text.index("**<code>terminal-bench/task-implementation</code>**"), enforced)
        self.assertLess(enforced, text.index("**<code>harbor/alignment</code> · documented**"))
        self.assertIn(
            "<details open>\n<summary><b>14 failed</b> criteria " + "❌" * 14 + "</summary>\n\n"
            "| Criterion | Details |\n|---|---|\n| <code>difficult</code> | The task is to read a CSV",
            text,
        )
        self.assertIn("<details>\n<summary><b>18 passed</b> criteria", text)
        self.assertIn("<details>\n<summary><b>6 not applicable</b> criteria ⚪⚪⚪⚪⚪⚪</summary>", text)
        # harbor/alignment is a warning: its failures don't block.
        self.assertIn("<details open>\n<summary><b>5 warnings (nonblocking)</b> ⚠️⚠️⚠️⚠️⚠️</summary>", text)
        self.assertIn(
            "| Write a Python script at /app/stats.py<br><sub><code>instruction.md:3</code></sub> |", text
        )
        self.assertIn("View review on Harbor Hub: [alignment](", text)
        # No bullets repeating the findings the tables show.
        self.assertNotIn("\n- ", text)
        self.assertEqual(text.count("<details"), text.count("</details>"))

    def test_waived_and_lone_warning(self) -> None:
        report = load("fail")
        rubric = report["subjects"][0]["results"][2]
        self.assertIn(
            "<summary><b>1 warning (nonblocking)</b> ⚠️</summary>", render(report, "fail", context())
        )
        rubric["severity"] = "error"
        self.assertIn("<summary><b>1 failed</b> criteria ❌</summary>", render(report, "fail", context()))
        rubric["findings"][0]["waived"] = {"reason": "Known <b>"}
        text = render(report, "pass", context())
        self.assertIn("| <code>typos</code> | 🔕 Waived: Known &lt;b&gt; — 'recieve' on line 3 |", text)


class OtherTest(unittest.TestCase):
    def test_exploits(self) -> None:
        text = render(load("tb-exploits"), "fail", context(root=TB_ROOT))
        self.assertIn(
            "| Exploit | Where | Replay reward |\n|---|---|---|\n| The image bakes in the answer:", text
        )
        self.assertIn("yields full reward. | <code>environment/Dockerfile:9</code> | ❌ 1.0 |", text)
        self.assertIn("View exploit replays on Harbor Hub: [1](", text)
        self.assertIn("[View judge job on Harbor Hub](https://hub.harborframework.com/jobs/fed0ed80", text)
        report = load("tb-exploits")
        report["subjects"][0]["results"][0].update(status="pass", findings=[])
        text = render(report, "pass", context())
        self.assertIn("✅ None of the 3 exploits found got reward when Harbor replayed it.", text)

    def test_rules(self) -> None:
        text = render(load("fail"), "fail", context())
        self.assertIn(
            "| ❌ | <code>example/solution-not-in-image</code> | <code>environment/Dockerfile:7</code> copies",
            text,
        )
        self.assertIn(
            "| ⚠️ | <code>example/no-bare-nproc</code> | <code>environment/Dockerfile:4</code> bare", text
        )
        self.assertIn(
            "| ✅ | <code>example/no-todo-in-instruction</code> |  |", render(load("pass"), "pass", context())
        )

    def test_waived_and_incomplete(self) -> None:
        text = render(load("waived"), "pass", context())
        self.assertIn(
            '| 🔕 | <code>harbor/alignment</code> | <code>instruction.md:3</code> stated#3 "Finish in 10 minutes": '
            "not enforced (waived: The time budget is left for the agent to discover) |",
            text,
        )
        self.assertIn(
            "⚠️ Some checks skipped part of their work, so not every configured check ran in full:\n"
            "- <code>harbor/agents-installable</code>: codex:openai/gpt-6-astra: OPENAI&#95;API&#95;KEY isn't set",
            text,
        )

    def test_check_error(self) -> None:
        text = render(load("error"), "error", context())
        self.assertIn(
            "⚠️ <code>harbor/rubric</code> couldn't run: the judge model anthropic/claude-sonnet-5-5 returned no answer",
            text,
        )

    def test_skipped_and_errored_without_a_report(self) -> None:
        text = render(None, "skipped", context(footer="| `/review` | Review |"), "No task changed.")
        self.assertEqual(
            text,
            f"<!-- harbor-check:review -->\n**Task Review**\n\nNo task changed.\n\n{FOOTER}\n\n| `/review` | Review |\n",
        )
        text = render(None, "error", context(run_url=""), "`harbor check` exited 2 without a report.")
        self.assertIn("\n⚠️ `harbor check` exited 2 without a report.\n", text)
        self.assertIn("<sub>For commit <code>0123456</code>.</sub>", text)

    def test_many_tasks(self) -> None:
        report = load("pass")
        report["subjects"].append({**report["subjects"][0], "path": "/work/pr/tasks/other"})
        text = render(report, "pass", context())
        self.assertIn("**<code>tasks/word-count</code>**", text)
        self.assertIn("**<code>tasks/other</code>**", text)


class EscapeTest(unittest.TestCase):
    def test_mentions_html_and_tables(self) -> None:
        report = load("fail")
        report["subjects"][0]["results"][2]["criteria"][0]["explanation"] = (
            "@octocat <img src=x onerror=alert(1)> | #12"
        )
        text = render(report, "fail", context())
        self.assertNotIn("@octocat", text)
        self.assertNotIn("<img", text)
        self.assertIn("@\u200boctocat &lt;img src=x onerror=alert(1)&gt; &#124; #\u200b12", text)

    def test_esc(self) -> None:
        self.assertEqual(esc("a\n\nb  c"), "a b c")
        self.assertEqual(esc("<b>@team/x</b> fixes #3"), "&lt;b&gt;@\u200bteam/x&lt;/b&gt; fixes #\u200b3")
        self.assertEqual(
            esc("`[x](y)` *a* _b_ ~c~ \\"),
            "&#96;&#91;x&#93;(y)&#96; &#42;a&#42; &#95;b&#95; &#126;c&#126; &#92;",
        )
        self.assertEqual(esc("x" * 10, limit=5), "xxxx…")

    def test_untrusted_names_and_trial_results(self) -> None:
        report = load("tb-run")
        report["subjects"].append({**report["subjects"][0], "path": f"{TB_ROOT}/tasks/`$(id)`<x>"})
        trials = trials_of(
            report, lambda *_: summary("@admin", "m|<b>", 0.0, version="`x`", exception="<script>")
        )
        text = render(report, "pass", context(root=TB_ROOT), trials=trials)
        self.assertIn("**<code>tasks/&#96;$(id)&#96;&lt;x&gt;</code>**", text)
        self.assertIn("<code>m&#124;&lt;b&gt;</code> (<code>@\u200badmin</code>)", text)
        self.assertIn("<code>version=&#96;x&#96;</code>", text)
        for raw in ("<script>", "<b>", "@admin", "`x`"):
            self.assertNotIn(raw, text)


class LengthTest(unittest.TestCase):
    def test_long_reports_are_cut_to_fit(self) -> None:
        report = load("tb-run")
        task = report["subjects"][0]
        report["subjects"] = [{**task, "path": f"{TB_ROOT}/tasks/t{i}"} for i in range(40)]
        text = render(report, "pass", context(name="run", root=TB_ROOT, footer="| `/run` | Run |"))
        self.assertLessEqual(len(text), comment.LIMIT)
        self.assertTrue(text.startswith("<!-- harbor-check:run -->\n**Task Review**"))
        self.assertIn(f"_{comment.TRUNCATED}; the full report is in the [workflow run]", text)
        self.assertIn("`run` artifact._", text)
        # The links and footer stay, and every <details> is closed.
        self.assertIn("[View agent trials on Harbor Hub]", text)
        self.assertIn(FOOTER, text)
        self.assertTrue(text.rstrip().endswith("| `/run` | Run |"))
        self.assertEqual(text.count("<details"), text.count("</details>"))

    def test_long_explanations_are_cut(self) -> None:
        report = load("tb-review")
        report["subjects"][0]["results"][1]["criteria"][0]["explanation"] = "x" * 5000
        text = render(report, "fail", context())
        self.assertIn("x" * (comment.ITEM_LIMIT - 1) + "…", text)
        self.assertNotIn("x" * comment.ITEM_LIMIT, text)

    def test_short_reports_are_whole(self) -> None:
        self.assertNotIn(comment.TRUNCATED, render(load("tb-run"), "pass", context()))


if __name__ == "__main__":
    unittest.main()
