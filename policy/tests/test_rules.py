"""POL-01: the rules' own unit tests run with OPA's test runner; all pass; rule coverage is
reported. And the traceability of the test plan: every case of docs/test-plans/policy-bundle.md
has test code.

The image's opa-test stage runs the same tests with the image itself (the build fails
otherwise). Here they run again with the same binary to read the coverage report.
"""

from __future__ import annotations

import json
import re

from conftest import ROOT, run_opa

MIN_COVERAGE = 95.0


def test_pol01_opa_check_strict(bundle_dir, rego_tests_dir):
    run_opa("check", "--strict", "--bundle", str(bundle_dir))
    run_opa("check", "--strict", str(bundle_dir), str(rego_tests_dir))


def test_pol01_unit_tests_pass_and_coverage_is_reported(bundle_dir, rego_tests_dir):
    result = run_opa("test", "--coverage", "--format", "json", str(bundle_dir), str(rego_tests_dir), check=False)
    report = json.loads(result.stdout)
    print("\nPOL-01 rule coverage:")
    files = {path: entry for path, entry in report["files"].items() if path.startswith(str(bundle_dir))}
    for path, entry in sorted(files.items()):
        missed = [r["start"]["row"] for r in entry.get("not_covered", [])]
        print(f"  {path[len(str(bundle_dir)) + 1:]:<22} {entry.get('coverage', 0):6.2f} %  lines not covered: {missed or 'none'}")
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert len(files) == 5
    for path, entry in files.items():
        assert entry.get("coverage", 0) >= MIN_COVERAGE, path


def test_pol01_every_test_passes_and_none_is_skipped(bundle_dir, rego_tests_dir):
    result = run_opa("test", "--format", "json", str(bundle_dir), str(rego_tests_dir), check=False)
    outcomes = json.loads(result.stdout)
    failed = [t["name"] for t in outcomes if t.get("fail") or t.get("error")]
    skipped = [t["name"] for t in outcomes if t.get("skip")]
    print(f"\nPOL-01: {len(outcomes)} Rego tests, {len(failed)} failed, {len(skipped)} skipped")
    assert not failed and not skipped
    assert len(outcomes) >= 150


def test_pol01_a_failing_rule_test_fails_the_run(bundle_dir, tmp_path):
    (tmp_path / "broken_test.rego").write_text(
        "package broken_test\n\ntest_fails if {\n\tdata.ifp.session.allow with input as {}\n}\n", encoding="ascii"
    )
    result = run_opa("test", str(bundle_dir), str(tmp_path), check=False)
    assert result.returncode != 0


# ---------------------------------------------------------------- traceability of the plan

def _test_names() -> str:
    names = []
    for path in list((ROOT / "policy" / "rego").glob("*_test.rego")):
        names += re.findall(r"^(test_\w+)", path.read_text(encoding="utf-8"), flags=re.M)
    for path in list((ROOT / "policy" / "tests").glob("test_*.py")):
        names += re.findall(r"^def (test_\w+)", path.read_text(encoding="utf-8"), flags=re.M)
    for path in (ROOT / "deploy" / "images" / "opa" / "tests").rglob("*"):
        if path.is_file() and path.suffix in {".py", ".sh", ".yaml"}:
            names += re.findall(r"\b(?:test_)?(pol\d\d\w*)", path.read_text(encoding="utf-8"))
    return "\n".join(names)


def test_every_case_of_the_test_plan_has_test_code():
    plan = (ROOT / "docs" / "test-plans" / "policy-bundle.md").read_text(encoding="utf-8")
    ids = sorted(set(re.findall(r"\| POL-(\d\d) \|", plan)))
    assert ids == [f"{n:02d}" for n in range(1, 30)]   # POL-26 to POL-29: query plans (branch 56b)
    names = _test_names()
    missing = [f"POL-{i}" for i in ids if not re.search(rf"pol{i}", names)]
    assert not missing
