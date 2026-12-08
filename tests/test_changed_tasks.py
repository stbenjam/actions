import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from changed_tasks import changed_tasks, escape, normalize  # noqa: E402


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def write(path: str, text: str = "x\n") -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)


class ChangedTasksTest(unittest.TestCase):
    """Each test builds a base commit, changes it like a pull request, and
    merges that into the base, as GitHub's merge commit does."""

    def setUp(self) -> None:
        self.cwd = os.getcwd()
        self.dir = tempfile.TemporaryDirectory()
        os.chdir(self.dir.name)
        git("init", "-q", "-b", "main")
        git("config", "user.email", "t@example.com")
        git("config", "user.name", "t")
        git("config", "commit.gpgsign", "false")
        write("tasks/foo/task.toml")
        write("tasks/foo/instruction.md")
        write("tasks/bar/task.toml")
        write("tasks/README.md")
        write("tasks/checks/rule.py")
        self.commit("base")
        git("checkout", "-q", "-b", "pr")

    def tearDown(self) -> None:
        os.chdir(self.cwd)
        self.dir.cleanup()

    def commit(self, message: str) -> None:
        git("add", "-A")
        git("commit", "-q", "--allow-empty", "-m", message)

    def merge(self) -> None:
        """Commit the pull request and check out its merge into main."""
        self.commit("pr")
        git("checkout", "-q", "main")
        git("merge", "-q", "--no-ff", "--no-edit", "pr")

    def test_changed_task(self) -> None:
        write("tasks/foo/instruction.md", "changed\n")
        self.merge()
        self.assertEqual(changed_tasks("tasks/*"), (["tasks/foo"], []))

    def test_glob_spellings(self) -> None:
        write("tasks/foo/instruction.md", "changed\n")
        self.merge()
        for glob in ("./tasks/*", "tasks/*/"):
            self.assertEqual(changed_tasks(glob)[0], ["tasks/foo"])

    def test_base_edits_are_in_the_merge(self) -> None:
        write("tasks/foo/instruction.md", "pr\n")
        self.commit("pr")
        git("checkout", "-q", "main")
        write("tasks/foo/environment/Dockerfile", "FROM base\n")
        self.commit("main moves on")
        git("merge", "-q", "--no-ff", "--no-edit", "pr")
        self.assertEqual(changed_tasks("tasks/*")[0], ["tasks/foo"])
        self.assertEqual(Path("tasks/foo/environment/Dockerfile").read_text(), "FROM base\n")

    def test_new_task_without_task_toml(self) -> None:
        write("tasks/new/instruction.md")
        self.merge()
        self.assertEqual(changed_tasks("tasks/*")[0], ["tasks/new"])

    def test_task_losing_both_markers_is_still_a_task(self) -> None:
        os.remove("tasks/foo/task.toml")
        os.remove("tasks/foo/instruction.md")
        write("tasks/foo/solution/solve.sh")
        self.merge()
        self.assertEqual(changed_tasks("tasks/*")[0], ["tasks/foo"])

    def test_files_beside_tasks_and_rule_folders_are_skipped(self) -> None:
        write("tasks/README.md", "changed\n")
        write("tasks/checks/rule.py", "changed\n")
        self.merge()
        self.assertEqual(changed_tasks("tasks/*"), ([], []))

    def test_deleted_task_is_skipped(self) -> None:
        git("rm", "-q", "-r", "tasks/bar")
        self.merge()
        self.assertEqual(changed_tasks("tasks/*"), ([], []))

    def test_nested_decoy_task_toml_does_not_hide_its_task(self) -> None:
        write("tasks/foo/environment/task.toml")
        self.merge()
        self.assertEqual(changed_tasks("tasks/*")[0], ["tasks/foo"])

    def test_grouped_tasks(self) -> None:
        write("tasks/group/one/task.toml")
        self.merge()
        self.assertEqual(changed_tasks("tasks/*/*")[0], ["tasks/group/one"])

    def test_symlinked_task_is_refused(self) -> None:
        os.symlink("foo", "tasks/link")
        self.merge()
        tasks, errors = changed_tasks("tasks/*")
        self.assertEqual(tasks, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("tasks/link", errors[0])

    def test_symlink_out_of_a_task_is_refused(self) -> None:
        os.symlink("../../../etc/hostname", "tasks/foo/leak")
        self.merge()
        self.assertEqual(len(changed_tasks("tasks/*")[1]), 1)

    def test_symlink_inside_a_task_is_fine(self) -> None:
        os.symlink("instruction.md", "tasks/foo/alias.md")
        self.merge()
        self.assertEqual(changed_tasks("tasks/*"), (["tasks/foo"], []))

    def test_head_against_a_base_that_moved_on(self) -> None:
        """--base: the changes since the merge base, not the base's own."""
        write("tasks/foo/instruction.md", "pr\n")
        self.commit("pr")
        git("checkout", "-q", "main")
        write("tasks/bar/task.toml", "main moves on\n")
        self.commit("main moves on")
        base = git("rev-parse", "HEAD")
        git("checkout", "-q", "pr")
        self.assertEqual(changed_tasks("tasks/*", base=base), (["tasks/foo"], []))

    def test_odd_file_names(self) -> None:
        write("tasks/foo/we,ird:\nname.md")
        self.merge()
        self.assertEqual(changed_tasks("tasks/*")[0], ["tasks/foo"])


class HelpersTest(unittest.TestCase):
    def test_escape(self) -> None:
        self.assertEqual(escape("a,b:c%\n::error"), "a%2Cb%3Ac%25%0A%3A%3Aerror")

    def test_normalize_rejects_paths_outside_the_repository(self) -> None:
        for glob in ("", "/tasks/*", "../tasks/*", "tasks/../x/*"):
            with self.assertRaises(ValueError):
                normalize(glob)


if __name__ == "__main__":
    unittest.main()
