"""Report RustSec maintenance advisories without blocking the vulnerability check."""

import argparse
import json
from pathlib import Path
from urllib.parse import quote


def maintenance_only(package, advisory):
    if package["ecosystem"] != "crates.io" or not advisory["id"].startswith("RUSTSEC-"):
        return False
    if advisory.get("severity") or any(alias.startswith("CVE-") for alias in advisory.get("aliases", [])):
        return False
    affected = [
        entry.get("database_specific", {})
        for entry in advisory.get("affected", [])
        if entry.get("package", {}).get("name") == package["name"]
        and entry.get("package", {}).get("ecosystem") == package["ecosystem"]
    ]
    return bool(affected) and all(
        entry.get("informational") == "unmaintained" and not entry.get("categories") and not entry.get("cvss")
        for entry in affected
    )


def annotation(level, message):
    escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::{level}::{escaped}")


def review_report(report, scanner_status):
    warnings = errors = 0
    for source in report["results"] or []:
        for result in source["packages"]:
            package = result["package"]
            for advisory in result.get("vulnerabilities", []):
                notice = maintenance_only(package, advisory)
                warnings += notice
                errors += not notice
                message = f'{package["name"]} {package["version"]} ({package["ecosystem"]})'
                link = f'https://osv.dev/{quote(advisory["id"], safe="")}'
                if notice:
                    annotation("warning", f"Unmaintained dependency: {message}. {link}")
                else:
                    annotation("error", f"Security finding: {message}. {link}")
    if scanner_status == 1 and not (warnings or errors):
        annotation("error", "OSV reported findings but the report contained none.")
        return 1
    print(f"Security findings: {errors}. Maintenance notices: {warnings}.")
    return int(errors > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("scanner_status", type=int)
    args = parser.parse_args()
    if args.scanner_status not in (0, 1):
        annotation("error", f"OSV-Scanner did not complete successfully (exit {args.scanner_status}).")
        return args.scanner_status
    try:
        return review_report(json.loads(args.report.read_text(encoding="utf-8")), args.scanner_status)
    except (OSError, ValueError, TypeError, KeyError) as error:
        annotation("error", f"Invalid OSV-Scanner report: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
