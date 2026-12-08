import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from report import fails, load_meta, state  # noqa: E402

SHA = "0123456789abcdef0123456789abcdef01234567"
META = {"pr": 5, "head_sha": SHA, "outcome": "fail", "name": "review", "title": "Review"}


class MetaTest(unittest.TestCase):
    def test_valid(self) -> None:
        self.assertEqual(load_meta(json.dumps(META)), META)

    def test_invalid(self) -> None:
        for change in (
            {"pr": "5"},
            {"pr": 0},
            {"head_sha": "main"},
            {"outcome": "passed"},
            {"name": "a -->"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                load_meta(json.dumps({**META, **change}))
        with self.assertRaises(ValueError):
            load_meta("[]")


class StatusTest(unittest.TestCase):
    def test_state(self) -> None:
        self.assertEqual(state("pass", ""), "success")
        self.assertEqual(state("fail", ""), "failure")
        self.assertEqual(state("error", ""), "error")
        self.assertIsNone(state("skipped", ""))
        self.assertEqual(state("skipped", "success"), "success")

    def test_fails(self) -> None:
        self.assertTrue(fails("fail", "fail,error"))
        self.assertTrue(fails("error", " fail , error "))
        self.assertFalse(fails("pass", "fail,error"))
        self.assertFalse(fails("skipped", "fail,error"))
        self.assertTrue(fails("skipped", "fail,error,skipped"))
        self.assertFalse(fails("fail", ""))


if __name__ == "__main__":
    unittest.main()
