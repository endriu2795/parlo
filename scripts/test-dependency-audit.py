"""Verify that maintenance notices stay visible and security findings still fail."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
import unittest

review = runpy.run_path(Path(__file__).with_name("check-dependency-audit.py"))["review_report"]


class DependencyAuditTests(unittest.TestCase):
    def review(self, *advisories, status=1):
        package = {"name": "example", "ecosystem": "crates.io", "version": "1.0.0"}
        report = {"results": [{"packages": [{"package": package, "vulnerabilities": advisories}]}]}
        output = StringIO()
        with redirect_stdout(output):
            code = review(report, status)
        return code, output.getvalue()

    def advisory(self, informational, **fields):
        return {
            "id": "RUSTSEC-2000-0001",
            "affected": [{
                "package": {"name": "example", "ecosystem": "crates.io"},
                "database_specific": {"informational": informational, **fields},
            }],
        }

    def test_explicit_maintenance_notice_is_visible_and_nonblocking(self):
        code, output = self.review(self.advisory("unmaintained"))
        self.assertEqual(code, 0)
        self.assertIn("::warning::Unmaintained dependency: example 1.0.0", output)

    def test_security_findings_block_with_or_without_a_severity_score(self):
        for advisory in (self.advisory(None), self.advisory("unsound"),
                         self.advisory("unmaintained", categories=["crypto-failure"])):
            with self.subTest(advisory=advisory):
                code, output = self.review(self.advisory("unmaintained"), advisory)
                self.assertEqual(code, 1)
                self.assertIn("::warning::", output)
                self.assertIn("::error::Security finding", output)

    def test_missing_metadata_is_a_security_finding(self):
        self.assertEqual(self.review({"id": "RUSTSEC-2000-0002"})[0], 1)

    def test_scanner_status_must_agree_with_an_empty_report(self):
        self.assertEqual(self.review(status=0)[0], 0)
        self.assertEqual(self.review(status=1)[0], 1)


if __name__ == "__main__":
    unittest.main()
