import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

from check import harbor_args, pull_request, skip_reason, trial_dirs, trial_flags, trial_summary  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"
TESTS = Path(__file__).resolve().parent
REPORT = TESTS / "reports" / "fail.json"
TRIALS = TESTS / "trials"


class ArgsTest(unittest.TestCase):
    def args(self, **kw) -> list[str]:
        values = {
            "dataset": "/base/tasks/dataset.toml",
            "output": "/out/report.json",
            "org": "tb",
            "stored_secrets": "ANTHROPIC_API_KEY, OPENAI_API_KEY",
            "flags": ["-a", "codex:openai/gpt-6"],
        }
        values.update(kw)
        return harbor_args("harbor/rubric,harbor/oracle", ["/pr/tasks/a", "/pr/tasks/-b"], **values)

    def test_always_on_harbor_hub(self) -> None:
        self.assertEqual(
            self.args(),
            [
                "harbor", "check", "harbor/rubric,harbor/oracle",
                "--launch", "--yes", "--org", "tb",
                "--stored-secret", "ANTHROPIC_API_KEY", "--stored-secret", "OPENAI_API_KEY",
                "--dataset", "/base/tasks/dataset.toml",
                "--output", "/out/report.json",
                "-a", "codex:openai/gpt-6",
                "--", "/pr/tasks/a", "/pr/tasks/-b",
            ],
        )  # fmt: skip

    def test_no_org_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.args(org="")

    def test_values_cannot_be_options(self) -> None:
        for kw in (
            {"org": "--help"},
            {"stored_secrets": "-e"},
            {"stored_secrets": "A B"},
        ):
            with self.subTest(**kw), self.assertRaises(ValueError):
                self.args(**kw)
        for checks in ("", "list", "harbor/rubric,--env=docker", "harbor/x -e docker"):
            with self.subTest(checks=checks), self.assertRaises(ValueError):
                harbor_args(checks, [], dataset="d", output="o", org="tb", stored_secrets="", flags=[])

    def test_trial_flags(self) -> None:
        self.assertEqual(trial_flags("", "1", "", ""), [])
        self.assertEqual(
            trial_flags("claude-code:anthropic/claude-opus-5-5,codex:openai/gpt-6", "3", "claude-code", "anthropic/claude-sonnet-5-5"),
            [
                "-a", "claude-code:anthropic/claude-opus-5-5", "-a", "codex:openai/gpt-6",
                "-k", "3",
                "--judge-agent", "claude-code", "--judge-model", "anthropic/claude-sonnet-5-5",
            ],
        )  # fmt: skip
        for bad in (("-e", "1", "", ""), ("", "0", "", ""), ("", "x", "", ""), ("", "1", "--launch", "")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                trial_flags(*bad)

    def test_pull_request(self) -> None:
        self.assertEqual(pull_request("", {"pull_request": {"number": 7}}), 7)
        self.assertEqual(pull_request("", {"issue": {"number": 8}}), 8)
        self.assertEqual(pull_request("", {"inputs": {"pr": "9"}}), 9)
        self.assertEqual(pull_request("10", {"issue": {"number": 8}}), 10)
        with self.assertRaises(ValueError):
            pull_request("", {})

    def test_skip_reasons(self) -> None:
        self.assertEqual(skip_reason("no-tasks", ""), "No task changed.")
        self.assertIn(
            "A maintainer can run the checks with the command below", skip_reason("no-key", "| /review |")
        )
        self.assertIn("with a slash command", skip_reason("no-key", ""))


class TrialsTest(unittest.TestCase):
    def test_summaries(self) -> None:
        self.assertEqual(
            trial_summary(str(TRIALS / "cheat")),
            {
                "agent": "claude-code",
                "model": "anthropic/claude-sonnet-4-6",
                "version": "2.1.326",
                "reward": 0.0,
                "agent_sec": 15.72337,
                "verifier_sec": 17.38104,
                "cost_usd": 0.0164952,
                "exception": None,
                "started_at": "2026-11-17T01:42:38.025466Z",
            },
        )
        oracle = trial_summary(str(TRIALS / "oracle"))
        self.assertEqual(
            (oracle["agent"], oracle["model"], oracle["reward"], oracle["cost_usd"]),
            ("oracle", None, 1.0, None),
        )
        error = trial_summary(str(TRIALS / "nop-error"))
        self.assertEqual(
            (error["exception"], error["reward"], error["agent_sec"]), ("CancelledError", None, None)
        )

    def test_bad_results(self) -> None:
        self.assertIsNone(trial_summary(str(TRIALS / "missing")))
        self.assertIsNone(trial_summary("relative/trial"))
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)
            (trial / "result.json").write_text("[1]")
            self.assertIsNone(trial_summary(tmp))
            (trial / "result.json").write_text("{not json")
            self.assertIsNone(trial_summary(tmp))
            payload = {
                "config": {"agent": {"name": 7, "model_name": "x" * 500}},
                "verifier_result": {"rewards": {"reward": True}},
                "agent_result": {"cost_usd": "1"},
                "agent_execution": {"started_at": "yesterday", "finished_at": None},
            }
            (trial / "result.json").write_text(json.dumps(payload))
            summary = trial_summary(tmp)
            self.assertEqual(
                (summary["agent"], summary["reward"], summary["cost_usd"], summary["agent_sec"]),
                (None, None, None, None),
            )
            self.assertEqual(len(summary["model"]), 200)
            # A trial can't point the runner at another file.
            (trial / "result.json").unlink()
            (trial / "result.json").symlink_to(TRIALS / "cheat" / "result.json")
            self.assertIsNone(trial_summary(tmp))

    def test_trial_dirs(self) -> None:
        report = json.loads((TESTS / "reports" / "steps.json").read_text())
        self.assertEqual(
            trial_dirs(report),
            [
                "/home/runner/.cache/harbor/checks/jobs/cheat-1/trial-a",
                "/home/runner/.cache/harbor/checks/jobs/cheat-1/trial-b",
                "/home/runner/.cache/harbor/checks/jobs/oracle-1/trial-c",
            ],
        )


class MainTest(unittest.TestCase):
    """check.py end to end, with a fake harbor on PATH."""

    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.bin, self.out = root / "bin", root / "out"
        self.pr, self.base = root / "pr", root / "base"
        for directory in (self.bin, self.pr, self.base):
            directory.mkdir()
        self.list = root / "list"
        self.list.write_text("tasks/word-count\0")
        self.outputs = root / "outputs"

    def tearDown(self) -> None:
        self.dir.cleanup()

    def harbor(self, script: str) -> None:
        path = self.bin / "harbor"
        path.write_text(f"#!/bin/sh\n{script}\n")
        path.chmod(0o755)

    def run_check(self, **env: str) -> tuple[subprocess.CompletedProcess[str], dict]:
        values = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "NAME": "review",
            "TITLE": "Review",
            "HEAD_SHA": SHA,
            "CHECKS": "harbor/rubric",
            "ORG": "tb",
            "DATASET": str(self.base / "tasks/dataset.toml"),
            "LIST": str(self.list),
            "PR_ROOT": str(self.pr),
            "BASE_ROOT": str(self.base),
            "OUT": str(self.out),
            "PR": "5",
            "GITHUB_OUTPUT": str(self.outputs),
        }
        values.update(env)
        done = subprocess.run(
            [sys.executable, "-I", str(LIB / "check.py")], env=values, capture_output=True, text=True
        )
        meta = json.loads((self.out / "meta.json").read_text()) if (self.out / "meta.json").exists() else {}
        return done, meta

    def test_findings_fail_without_failing_the_step(self) -> None:
        # The fake harbor records its arguments and directory, and writes a report.
        self.harbor(
            f'echo "$PWD" "$@" > {self.dir.name}/argv\n'
            'while [ "$1" != --output ]; do shift; done\n'
            f'cp {REPORT} "$2"\n'
            'echo "::warning::from a task"\n'
            "exit 1"
        )
        done, meta = self.run_check()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            meta, {"pr": 5, "head_sha": SHA, "outcome": "fail", "name": "review", "title": "Review"}
        )
        argv = Path(self.dir.name, "argv").read_text().split()
        self.assertEqual(argv[0], str(self.base))
        self.assertIn("--launch", argv)
        self.assertEqual(argv[-1], str(self.pr / "tasks/word-count"))
        self.assertTrue((self.out / "report.json").exists())
        self.assertTrue((self.out / "comment.md").read_text().startswith("<!-- harbor-check:review -->"))
        # Workflow commands are off while harbor runs.
        lines = done.stdout.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith("::stop-commands::"))
        token = lines[start].split("::")[2]
        self.assertIn(f"::{token}::", lines[start + 1 :])
        self.assertIn("outcome<<", self.outputs.read_text())

    def test_trials_json_and_title(self) -> None:
        # A report whose cheat trial's directory is on the runner.
        report = json.loads((TESTS / "reports" / "steps.json").read_text())
        trial = str(TRIALS / "cheat")
        cheat = report["subjects"][0]["results"][0]
        report["subjects"][0]["results"] = [cheat]
        cheat["trials"] = [trial]
        cheat["findings"][0]["details"]["trial_dirs"] = [trial]
        cheat["analyses"][0]["path"] = trial
        path = Path(self.dir.name, "report.json")
        path.write_text(json.dumps(report))
        self.harbor(f'while [ "$1" != --output ]; do shift; done\ncp {path} "$2"\nexit 1')
        done, meta = self.run_check(TITLE="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(meta["title"], "Cheating Agent Trial Results")
        trials = json.loads((self.out / "trials.json").read_text())
        self.assertEqual(list(trials), [trial])
        self.assertEqual(trials[trial]["agent"], "claude-code")
        text = (self.out / "comment.md").read_text()
        self.assertIn("**Cheating Agent Trial Results**", text)
        self.assertIn(
            "(<code>claude-code</code>)<br><sub><code>version=2.1.326</code></sub> | ✅<br><sub>16s · 1.6¢</sub> |",
            text,
        )

    def test_no_report_is_an_error(self) -> None:
        self.harbor("echo usage >&2\nexit 2")
        done, meta = self.run_check()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(meta["outcome"], "error")
        self.assertIn("exited 2 without a report", (self.out / "comment.md").read_text())

    def test_skipped_runs_nothing(self) -> None:
        self.harbor("exit 99")
        done, meta = self.run_check(SKIP="no-key", FOOTER="| `/review` | |")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(meta["outcome"], "skipped")
        self.assertIn("HARBOR_API_KEY", (self.out / "comment.md").read_text())
        self.assertFalse((self.out / "report.json").exists())

    def test_bad_inputs_fail_the_step(self) -> None:
        done, _ = self.run_check(NAME="a b")
        self.assertEqual(done.returncode, 1)


if __name__ == "__main__":
    unittest.main()
