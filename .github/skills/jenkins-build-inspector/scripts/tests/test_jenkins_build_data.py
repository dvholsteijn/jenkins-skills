import importlib.util
import sys
from pathlib import Path
import unittest

MODULE_PATH = Path(__file__).resolve().parents[1] / "jenkins_build_data.py"
SPEC = importlib.util.spec_from_file_location("jenkins_build_data", MODULE_PATH)
module = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = module
SPEC.loader.exec_module(module)

normalize_build_url = module.normalize_build_url
summarize_tests = module.summarize_tests


class JenkinsBuildDataTests(unittest.TestCase):
    def test_normalize_build_url_appends_last_build(self) -> None:
        self.assertEqual(
            normalize_build_url("https://jenkins.example.com/job/team/job/app", "lastBuild"),
            "https://jenkins.example.com/job/team/job/app/lastBuild",
        )

    def test_normalize_build_url_preserves_build_url(self) -> None:
        self.assertEqual(
            normalize_build_url("https://jenkins.example.com/job/team/job/app/12/", "lastBuild"),
            "https://jenkins.example.com/job/team/job/app/12",
        )

    def test_summarize_tests_collects_failures(self) -> None:
        report = {
            "failCount": 1,
            "skipCount": 0,
            "passCount": 4,
            "totalCount": 5,
            "suites": [
                {
                    "cases": [
                        {"className": "A", "name": "ok", "status": "PASSED"},
                        {"className": "B", "name": "bad", "status": "FAILED", "errorDetails": "boom"},
                    ]
                }
            ],
        }
        summary = summarize_tests(report)
        self.assertEqual(summary["failCount"], 1)
        self.assertEqual(len(summary["failingTests"]), 1)
        self.assertEqual(summary["failingTests"][0]["name"], "bad")


if __name__ == "__main__":
    unittest.main()
