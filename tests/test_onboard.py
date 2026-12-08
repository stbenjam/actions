import re
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "onboard"))

from render import FLOWS, render, render_all  # noqa: E402

SHA = "111028e198ff14d6c459224c3ec26e08200852a1"
VALUES = {
    "ACTIONS_SHA": SHA,
    "ACTIONS_REF": "check-actions",
    "HARBOR_VERSION": f"git+https://github.com/stbenjam/harbor@{SHA}",
    "TASKS": "tasks/*",
    "DATASET": "tasks/dataset.toml",
    "NAMESPACE": "acme",
    "CHECKS_DIR": "checks",
    "JUDGE_AGENT": "claude-code",
    "JUDGE_MODEL": "anthropic/claude-sonnet-5",
    "REVIEW_SECRETS": "ANTHROPIC_API_KEY",
    "CHEAT_AGENTS": "mini-swe-agent:openrouter/z-ai/glm-5.3",
    "CHEAT_SECRETS": "OPENROUTER_API_KEY,ANTHROPIC_API_KEY",
    "EXPLOITS_JUDGE_AGENT": "mini-swe-agent",
    "EXPLOITS_JUDGE_MODEL": "openrouter/z-ai/glm-5.3",
    "EXPLOITS_SECRETS": "OPENROUTER_API_KEY",
    "RUN_AGENTS": "claude-code:anthropic/claude-fable-5-2,codex:openai/gpt-6.2-astra",
    "RUN_ATTEMPTS": "3",
    "RUN_SECRETS": "ANTHROPIC_API_KEY,OPENAI_API_KEY",
}
LEFTOVER = re.compile(r"@@[A-Za-z]")
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)", re.MULTILINE)
PINNED = re.compile(r"[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}")
LOCAL = "./.github/workflows/harbor-check.yml"


class RenderTest(unittest.TestCase):
    def check(self, flows: set[str]) -> dict[str, str]:
        files, block = render_all(flows, VALUES)
        for path, content in {**files, "dataset block": block}.items():
            with self.subTest(flows=sorted(flows), path=path):
                self.assertIsNone(LEFTOVER.search(content))
                if path.endswith(".yml"):
                    for uses in USES.findall(content):
                        self.assertTrue(uses == LOCAL or PINNED.fullmatch(uses), uses)
                if path.endswith(".toml"):
                    tomllib.loads(content)
        tomllib.loads('[dataset]\nname = "acme/bench"\n' + block)
        return files

    def test_every_flow(self) -> None:
        files = self.check(set(FLOWS))
        workflows = {p for p in files if p.startswith(".github/workflows/")}
        self.assertEqual(
            workflows,
            {f".github/workflows/{f}.yml" for f in
             ("harbor-check", "lint-tasks", "validate", "review", "cheat", "exploits", "run")},
        )
        self.assertIn("checks/task-review/check.toml", files)
        self.assertIn("checks/agent-runs/check.toml", files)
        self.assertIn("checks: acme/task-review,harbor/alignment", files[".github/workflows/review.yml"].replace('"', ""))
        run = tomllib.loads(files["checks/agent-runs/check.toml"])
        self.assertEqual(run["check"]["name"], "acme/agent-runs")
        self.assertEqual(len(run["steps"][0]["trial"]["agents"]), 2)

    def test_defaults(self) -> None:
        files = self.check({"lint", "validate"})
        self.assertEqual(
            sorted(files),
            [".github/harbor-version", ".github/workflows/harbor-check.yml",
             ".github/workflows/lint-tasks.yml", ".github/workflows/validate.yml",
             "docs/TASK_REVIEW_AUTOMATION.md"],
        )
        doc = files["docs/TASK_REVIEW_AUTOMATION.md"]
        self.assertIn("/validate", doc)
        self.assertNotIn("/review", doc)
        self.assertIn(f"uv tool install '{VALUES['HARBOR_VERSION']}'", doc)

    def test_release_requirement(self) -> None:
        files, _ = render_all({"lint"}, {**VALUES, "HARBOR_VERSION": "0.29.0"})
        self.assertEqual(files[".github/harbor-version"], "0.29.0\n")
        self.assertIn("uv tool install 'harbor==0.29.0'", files["docs/TASK_REVIEW_AUTOMATION.md"])
        self.assertNotIn("--launch", files["docs/TASK_REVIEW_AUTOMATION.md"])

    def test_each_flow_alone(self) -> None:
        for flow in FLOWS:
            if flow != "rubric":
                self.check({flow})
        self.check({"review", "rubric"})

    def test_lint_alone_needs_no_slash_workflow(self) -> None:
        files = self.check({"lint"})
        self.assertNotIn(".github/workflows/harbor-check.yml", files)

    def test_dataset_block(self) -> None:
        _, block = render_all({"validate", "cheat", "run"}, VALUES)
        checks = tomllib.loads(block)["metadata"]["harbor"]["checks"]
        self.assertEqual(checks["use"], ["../checks"])
        self.assertEqual(checks["harbor/cheat"]["agents"], ["mini-swe-agent:openrouter/z-ai/glm-5.3"])
        _, block = render_all({"validate"}, VALUES)
        self.assertEqual(tomllib.loads(block)["metadata"]["harbor"]["checks"], {})

    def test_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "missing values: ACTIONS_SHA"):
            render_all({"lint"}, {k: v for k, v in VALUES.items() if k != "ACTIONS_SHA"})
        with self.assertRaisesRegex(ValueError, "character"):
            render_all({"lint"}, {**VALUES, "TASKS": 'tasks/*"\n  evil: 1'})
        with self.assertRaisesRegex(ValueError, "under a directory"):
            render_all({"lint"}, {**VALUES, "TASKS": "*"})
        with self.assertRaisesRegex(ValueError, "rubric needs review"):
            render_all({"rubric"}, VALUES)
        with self.assertRaisesRegex(ValueError, "unknown flows"):
            render_all({"regrade"}, VALUES)

    def test_blocks_nest(self) -> None:
        text = "a\n# @@if x@@\nb\n<!-- @@if y@@ -->\nc\n<!-- @@end@@ -->\n# @@end@@\nd\n"
        self.assertEqual(render(text, {}, {"x"}), "a\nb\nd\n")
        self.assertEqual(render(text, {}, {"x", "y"}), "a\nb\nc\nd\n")
        self.assertEqual(render(text, {}, {"y"}), "a\nd\n")
        with self.assertRaisesRegex(ValueError, "line of its own"):
            render("a # @@if x@@\n", {}, set())
        with self.assertRaisesRegex(ValueError, "without @@end@@"):
            render("# @@if x@@\n", {}, set())


if __name__ == "__main__":
    unittest.main()
