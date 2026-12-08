import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from harbor_package import requirement  # noqa: E402

SHA = "20e80c7286be36d5243e9f509c8f9b912fb5a2be"
GIT = f"git+https://github.com/stbenjam/harbor@{SHA}"


class RequirementTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.file = Path(self.dir.name) / "harbor-version"

    def tearDown(self) -> None:
        self.dir.cleanup()

    def test_package_wins(self) -> None:
        self.file.write_text("0.28.0\n")
        self.assertEqual(requirement("harbor==1.0", "0.27.0", self.file), "harbor==1.0")

    def test_package_as_a_direct_reference(self) -> None:
        self.assertEqual(requirement(f"harbor @ {GIT}"), f"harbor @ {GIT}")

    def test_version_input_then_file(self) -> None:
        self.file.write_text("0.28.0\n")
        self.assertEqual(requirement(version="0.27.0", version_file=self.file), "harbor==0.27.0")
        self.assertEqual(requirement(version_file=self.file), "harbor==0.28.0")

    def test_git_requirement_pinned_to_a_commit(self) -> None:
        self.file.write_text(f"{GIT}\n")
        self.assertEqual(requirement(version_file=self.file), GIT)
        self.assertEqual(requirement(version=GIT), GIT)

    def test_refused(self) -> None:
        for version in (
            "",
            "latest",
            ">=0.28",
            "git+https://github.com/stbenjam/harbor@main",
            f"git+https://github.com/stbenjam/harbor@{SHA[:12]}",
            f"git+ssh://github.com/stbenjam/harbor@{SHA}",
            f"{GIT} --index-url https://evil",
            "0.28.0\nfoo=bar",
        ):
            with self.subTest(version=version), self.assertRaises(ValueError):
                requirement(version=version, version_file=self.file)
        with self.assertRaises(ValueError):
            requirement(package="harbor==1.0\nfoo=bar")


if __name__ == "__main__":
    unittest.main()
