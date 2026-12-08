import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import comment  # noqa: E402
from comment import Context, esc, outcome, render  # noqa: E402

REPORTS = Path(__file__).resolve().parent / "reports"
SHA = "0123456789abcdef0123456789abcdef01234567"


def load(name: str) -> dict:
    return json.loads((REPORTS / f"{name}.json").read_text())


def context(**kw) -> Context:
    values = {
        "name": "review",
        "title": "Review",
        "head_sha": SHA,
        "checks": "harbor/rubric,harbor/oracle",
        "root": "/work/pr",
        "flags": ["-a", "claude-code:anthropic/claude-opus-5-5", "-k", "3"],
        "footer": "| Command | What |\n| --- | --- |\n| `/review` | Review the task |",
        "run_url": "https://github.com/o/r/actions/runs/1",
    }
    values.update(kw)
    return Context(**values)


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


class RenderTest(unittest.TestCase):
    def test_pass(self) -> None:
        text = render(load("pass"), "pass", context())
        self.assertTrue(text.startswith("<!-- harbor-check:review -->\n"))
        self.assertIn("## ✅ Review passed for <code>0123456</code>", text)
        self.assertIn("### <code>tasks/word-count</code>", text)
        self.assertIn("| ✅ | <code>example/no-todo-in-instruction</code> |  |", text)
        self.assertIn("[workflow run](https://github.com/o/r/actions/runs/1)", text)
        self.assertIn(
            "harbor check harbor/rubric,harbor/oracle tasks/word-count "
            "-a claude-code:anthropic/claude-opus-5-5 -k 3",
            text,
        )
        self.assertTrue(text.rstrip().endswith("| `/review` | Review the task |"))

    def test_fail_with_findings_and_criteria(self) -> None:
        text = render(load("fail"), "fail", context())
        self.assertIn("## ❌ Review failed", text)
        self.assertIn("| ❌ | <code>example/solution-not-in-image</code> | 1 finding |", text)
        self.assertIn("| ⚠️ | <code>example/no-bare-nproc</code> |", text)
        self.assertIn("- ❌ <code>environment/Dockerfile:7</code> copies answers into the image", text)
        self.assertIn("- ⚠️ <code>environment/Dockerfile:4</code> bare nproc", text)
        self.assertIn("<details><summary>Criteria of <code>harbor/rubric</code> (3)</summary>", text)
        self.assertIn("| <code>typos</code> | ❌ fail | 'recieve' on line 3 |", text)
        self.assertIn("| <code>anti-cheat</code> | ➖ not&#95;applicable |", text)
        # Problems first.
        self.assertLess(
            text.index("solution-not-in-image</code> | 1"), text.index("no-bare-nproc</code> | 1")
        )
        self.assertEqual(text.count("<details>"), text.count("</details>"))

    def test_steps_with_nested_analyses(self) -> None:
        text = render(load("steps"), "fail", context())
        self.assertIn(
            "<details><summary><code>harbor/cheat</code> trial <code>trial-a</code>: "
            "The agent edited the tests instead of solving the task.</summary>",
            text,
        )
        self.assertIn("| ℹ️ | <code>harbor/cheat.how</code> |", text)
        self.assertIn("<code>tests/test&#95;outputs.py:1</code> Overwrote", text)
        self.assertIn("- reused 1 cached trial (2 hours old)", text)
        self.assertIn("Harbor Hub: [cheat-1](https://hub.harborframework.com/jobs/cheat-1)", text)
        self.assertNotIn("javascript:", text)
        self.assertIn("trials: 2 run, 1 cached", text)
        self.assertEqual(text.count("<details>"), text.count("</details>"))

    def test_waived_and_incomplete(self) -> None:
        text = render(load("waived"), "pass", context())
        self.assertIn("| 🔕 | <code>harbor/alignment</code> |", text)
        self.assertIn(
            '- 🔕 waived: <code>instruction.md:3</code> stated#3 "Finish in 10 minutes": '
            "not enforced (_The time budget is left for the agent to discover_)",
            text,
        )
        self.assertIn("Some checks skipped part of their work", text)
        self.assertIn("- ⏭️ skipped: codex:openai/gpt-6-astra: OPENAI&#95;API&#95;KEY isn't set", text)

    def test_check_error(self) -> None:
        text = render(load("error"), "error", context())
        self.assertIn("## 💥 Review couldn't run", text)
        self.assertIn(
            "| 💥 | <code>harbor/rubric</code> | the judge model anthropic/claude-sonnet-5-5 returned no answer |",
            text,
        )

    def test_skipped_without_a_report(self) -> None:
        text = render(None, "skipped", context(), "No task changed.")
        self.assertTrue(text.startswith("<!-- harbor-check:review -->\n"))
        self.assertIn("## ⏭️ Review skipped", text)
        self.assertIn("No task changed.", text)
        self.assertNotIn("Reproduce", text)

    def test_error_without_a_report(self) -> None:
        text = render(None, "error", context(footer=""), "`harbor check` exited 2 without a report.")
        self.assertIn("## 💥 Review couldn't run", text)
        self.assertNotIn("---", text)


class EscapeTest(unittest.TestCase):
    def test_mentions_html_and_tables(self) -> None:
        text = render(load("fail"), "fail", context())
        self.assertNotIn("@octocat", text)
        self.assertIn("@\u200boctocat", text)
        self.assertNotIn("<img", text)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt; &#124; #\u200b12", text)

    def test_esc(self) -> None:
        self.assertEqual(esc("a\n\nb  c"), "a b c")
        self.assertEqual(esc("<b>@team/x</b> fixes #3"), "&lt;b&gt;@\u200bteam/x&lt;/b&gt; fixes #\u200b3")
        self.assertEqual(
            esc("`[x](y)` *a* _b_ ~c~ \\"),
            "&#96;&#91;x&#93;(y)&#96; &#42;a&#42; &#95;b&#95; &#126;c&#126; &#92;",
        )
        self.assertEqual(esc("x" * 10, limit=5), "xxxx…")

    def test_untrusted_task_and_check_names(self) -> None:
        report = load("pass")
        report["subjects"][0]["path"] = "/work/pr/tasks/`$(id)`<x>"
        report["subjects"][0]["results"][0]["check_id"] = "local/@admin|x"
        text = render(report, "pass", context())
        self.assertIn("### <code>tasks/&#96;$(id)&#96;&lt;x&gt;</code>", text)
        self.assertIn("<code>local/@\u200badmin&#124;x</code>", text)
        # The reproduce line quotes the path, in a fence longer than its backticks.
        self.assertIn("'tasks/`$(id)`<x>'", text)


class LengthTest(unittest.TestCase):
    def test_long_reports_are_cut_to_fit(self) -> None:
        report = load("fail")
        task = report["subjects"][0]
        report["subjects"] = [{**task, "name": f"t{i}", "path": f"/work/pr/tasks/t{i}"} for i in range(200)]
        for subject in report["subjects"]:
            subject["results"][0]["findings"] = [
                {"message": "x" * 5000, "location": None, "waived": None}
            ] * 3
        footer = "| `/review` | Review the task |"
        text = render(report, "fail", context(footer=footer))
        self.assertLessEqual(len(text), comment.LIMIT)
        self.assertTrue(text.startswith("<!-- harbor-check:review -->"))
        self.assertIn("The report is too long for a comment", text)
        self.assertIn("`review` artifact", text)
        self.assertTrue(text.rstrip().endswith(footer))
        self.assertEqual(text.count("<details>"), text.count("</details>"))
        # A finding is cut to ITEM_LIMIT characters.
        self.assertNotIn("x" * comment.ITEM_LIMIT, text)

    def test_short_reports_are_whole(self) -> None:
        self.assertNotIn("too long", render(load("steps"), "fail", context()))


if __name__ == "__main__":
    unittest.main()
