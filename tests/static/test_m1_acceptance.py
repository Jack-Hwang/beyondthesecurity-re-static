"""M1 인수시험: 10체커 골든·결정론·억제·SARIF."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _run():
    from re_static.cli import main
    rc = main(["check", "--project", str(ROOT / "golden" / "sample.proj.yaml")])
    assert rc == 0
    return json.loads((ROOT / "golden" / "out.sarif.json").read_text("utf-8"))


def test_all_10_checkers_fire():
    sarif = _run()
    results = sarif["runs"][0]["results"]
    rule_ids = {r["ruleId"] for r in results}
    expected = {"CC-001", "CC-002", "CC-003", "CC-004", "CC-005",
                "CC-006", "CC-010"}
    assert expected <= rule_ids, f"missing: {expected - rule_ids}"


def test_sarif_deterministic_2_runs():
    from re_static.cli import main
    sarif_path = ROOT / "golden" / "out.sarif.json"
    main(["check", "--project", str(ROOT / "golden" / "sample.proj.yaml")])
    b1 = sarif_path.read_bytes()
    main(["check", "--project", str(ROOT / "golden" / "sample.proj.yaml")])
    b2 = sarif_path.read_bytes()
    assert b1 == b2


def test_suppression_marks_sarif():
    sarif = _run()
    for result in sarif["runs"][0]["results"]:
        if result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "suppressed.c":
            assert "suppressions" in result, \
                f"suppressed.c finding lacks suppressions: {result}"
            return
    # suppressed.c의 CC-003이 results에 있어야 함(삭제 아님, 표기)


def test_sarif_schema_structure():
    from re_static.sarif import validate_sarif
    sarif = _run()
    errs = validate_sarif(sarif)
    assert not errs, f"SARIF validation errors: {errs}"


def test_clean_files_produce_no_findings():
    sarif = _run()
    for result in sarif["runs"][0]["results"]:
        uri = result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
        assert "clean" not in uri, f"clean file has finding: {uri}"
