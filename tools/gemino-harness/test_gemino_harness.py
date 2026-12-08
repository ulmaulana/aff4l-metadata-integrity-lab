"""Unit tests of the pure parts of gemino_harness.py (no Qt, no pyaff4).

Run with: python -I test_gemino_harness.py
The routines themselves are exercised end to end by infra/ci/library-harness-dataset.sh.
"""

import importlib.util
import json
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "gemino_harness", Path(__file__).with_name("gemino_harness.py")
)
assert _SPEC is not None and _SPEC.loader is not None
harness = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(harness)

KEYS = {"harness_version", "library", "library_version", "verdict", "checks", "error"}


@dataclass
class Progress:
    status: int
    payload: dict


class VerdictTests(unittest.TestCase):
    def test_done_is_valid_and_error_hash_is_invalid(self) -> None:
        self.assertEqual(harness.verdict_for_status("done"), "valid")
        self.assertEqual(harness.verdict_for_status("error_hash"), "invalid")

    def test_every_other_status_has_no_verdict(self) -> None:
        for status in ("hashing", "idle", "", None, 4):
            self.assertIsNone(harness.verdict_for_status(status))


class FinalProgressTests(unittest.TestCase):
    def test_last_entry_with_a_status_wins(self) -> None:
        emitted = [
            Progress(4, {"c": {"status": "idle"}}),
            Progress(4, {"c": {"status": "hashing"}}),
            Progress(4, {"c": {"status": "done", "log": "x"}}),
            Progress(5, {}),
        ]
        self.assertEqual(harness.final_progress(emitted, "c"), {"status": "done", "log": "x"})

    def test_none_without_an_entry_for_the_container(self) -> None:
        self.assertIsNone(harness.final_progress([Progress(4, {"other": {"status": "done"}})], "c"))
        self.assertIsNone(harness.final_progress([], "c"))


class ReportTests(unittest.TestCase):
    def test_report_has_the_aff4_forensic_harness_keys(self) -> None:
        result = harness.report("valid", [harness.check("a", "b", "c")], None)
        self.assertEqual(set(result), KEYS)
        self.assertEqual(result["library"], "gemino")
        self.assertEqual(result["library_version"], "2.11.0")
        self.assertEqual(set(result["checks"][0]), {"name", "outcome", "detail"})
        json.dumps(result)

    def test_exit_codes(self) -> None:
        self.assertEqual(harness.exit_code_for(harness.report("valid", [], None)), 0)
        self.assertEqual(harness.exit_code_for(harness.report("invalid", [], None)), 0)
        self.assertEqual(harness.exit_code_for(harness.report("error", [], "x")), 3)

    def test_long_text_is_clipped_with_a_marker(self) -> None:
        text = "x" * (harness.MAX_TEXT_CHARS + 5)
        clipped = harness.clip(text)
        self.assertTrue(clipped.endswith("[clipped 5 more characters]"))
        self.assertEqual(harness.clip("short"), "short")


class ArgumentTests(unittest.TestCase):
    def test_wrong_argument_count_is_a_usage_error_without_checks(self) -> None:
        for args in ([], ["a", "b"]):
            result = harness.run(args, {})
            self.assertEqual(result["verdict"], "error")
            self.assertEqual(result["checks"], [])

    def test_missing_file_and_missing_gemino_src_are_usage_errors(self) -> None:
        self.assertEqual(harness.run(["/no/such/file"], {})["checks"], [])
        with tempfile.TemporaryDirectory() as directory:
            container = Path(directory) / "c.aff4"
            container.write_bytes(b"PK")
            result = harness.run([str(container)], {})
            self.assertEqual(result["verdict"], "error")
            self.assertIn("GEMINO_SRC", result["error"])
            self.assertEqual(result["checks"], [])


if __name__ == "__main__":
    unittest.main()
