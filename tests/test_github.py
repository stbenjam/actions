import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from github import _next_link, write_outputs  # noqa: E402


class OutputsTest(unittest.TestCase):
    def test_a_value_cannot_set_another_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "output"
            write_outputs({"args": "x\nrun=true\nEOF", "run": "false"}, str(path))
            lines = path.read_text().splitlines()
        delimiter = lines[0].split("<<", 1)[1]
        self.assertEqual(lines[:5], [f"args<<{delimiter}", "x", "run=true", "EOF", delimiter])
        self.assertTrue(lines[5].startswith("run<<"))
        self.assertEqual(lines[6], "false")


class PaginationTest(unittest.TestCase):
    def test_next_link(self) -> None:
        header = (
            '<https://api.github.com/x?page=2>; rel="next", <https://api.github.com/x?page=5>; rel="last"'
        )
        self.assertEqual(_next_link(header), "https://api.github.com/x?page=2")
        self.assertIsNone(_next_link('<https://api.github.com/x?page=1>; rel="prev"'))
        self.assertIsNone(_next_link(""))


if __name__ == "__main__":
    unittest.main()
