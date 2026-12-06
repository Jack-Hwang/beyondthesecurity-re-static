"""M3 인수시험 -- SA-09 룰 카탈로그.

계약:
  - 카탈로그 YAML 스키마 검증(위반 0건)
  - implemented 룰 = 실제 등록 체커와 1:1(id·severity·단계 게이트)
  - gap 룰 select 시 발견 0건 + 경고 로그(정직 커버리지)
  - `re-static rules [--state]` CLI 표 출력
"""
import logging
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

GAP_PREFIXES = {"MISRA-C-2012-": 20, "CERT-": 10}


def _catalog_doc():
    return yaml.safe_load(
        (ROOT / "data" / "rules" / "catalog.yaml").read_text("utf-8"))


def _registry_map():
    import re_static.checkers.cc_checkers  # noqa: F401 -- 등록 트리거
    import re_static.rules_flow  # noqa: F401 -- 등록 트리거
    from re_static.checkers import get_registry
    return {c["rule_id"]: c for c in get_registry()}


# ---------------------------------------------------------------------------
# 스키마 검증
# ---------------------------------------------------------------------------

def test_catalog_schema_valid():
    from re_static.catalog import validate_catalog
    errs = validate_catalog(_catalog_doc())
    assert not errs, f"catalog schema errors: {errs}"


def test_catalog_loads_45_rules_unique_ids():
    from re_static.catalog import load_catalog
    rules = load_catalog()
    assert len(rules) == 45
    ids = [r.id for r in rules]
    assert len(set(ids)) == len(ids)
    assert {"CC-001", "CC-010", "RDL-001", "RDL-005",
            "MISRA-C-2012-8.4", "CERT-INT33-C"} <= set(ids)


def test_validate_catalog_rejects_bad_documents():
    from re_static.catalog import validate_catalog
    assert validate_catalog(None)
    assert validate_catalog({})
    assert validate_catalog({"rules": []})
    bad = {"rules": [{"id": "X-1", "prefix": "X", "title": "t",
                      "severity": "bogus", "detection": {"kind": "pattern",
                                                         "ref": None},
                      "status": {"state": "gap"}}]}
    errs = validate_catalog(bad)
    assert any("severity" in e for e in errs)
    assert any("reason" in e for e in errs)      # gap 은 reason 필수
    dup = {"rules": [
        {"id": "Y-1", "prefix": "Y", "title": "t", "severity": "warning",
         "detection": {"kind": "pattern", "ref": "Y-1"},
         "status": {"state": "implemented"}},
        {"id": "Y-1", "prefix": "Y", "title": "t", "severity": "warning",
         "detection": {"kind": "pattern", "ref": "Y-1"},
         "status": {"state": "implemented"}},
    ]}
    assert any("중복" in e for e in validate_catalog(dup))


def test_gap_rules_have_reason_and_null_ref():
    from re_static.catalog import load_catalog
    rules = load_catalog()
    gaps = [r for r in rules if r.state == "gap"]
    assert len(gaps) == 30                      # 20 MISRA + 10 CERT
    for r in gaps:
        assert r.reason, f"gap rule without reason: {r.id}"
        assert r.detection_ref is None, \
            f"gap rule must not claim a detector: {r.id}"
    misra = [r for r in gaps if r.id.startswith("MISRA-C-2012-")]
    cert = [r for r in gaps if r.id.startswith("CERT-")]
    assert len(misra) == 20
    assert len(cert) == 10
    assert all(r.standard == "MISRA-C-2012" for r in misra)
    assert all(r.standard == "CERT-C" for r in cert)


# ---------------------------------------------------------------------------
# implemented 1:1 대조 -- 인수시험 핵심
# ---------------------------------------------------------------------------

def test_implemented_matches_registry_1to1():
    from re_static.catalog import load_catalog
    registry = _registry_map()
    implemented = {r.id: r for r in load_catalog() if r.state == "implemented"}
    assert set(implemented) == set(registry), (
        f"catalog-only: {set(implemented) - set(registry)}, "
        f"registry-only: {set(registry) - set(implemented)}")
    for rid, rule in implemented.items():
        entry = registry[rid]
        assert rule.severity == entry["severity"], \
            f"{rid}: catalog severity {rule.severity} != registry " \
            f"{entry['severity']}"
        assert rule.detection_ref == rid, \
            f"{rid}: detection.ref must point at its own checker id"
        # 단계 게이트: compile 카테고리는 L0, flow 는 L2
        if rule.category == "compile":
            assert entry["min_level"] == "L0", f"{rid}: stage gate"
        elif rule.category == "flow":
            assert entry["min_level"] == "L2", f"{rid}: stage gate"
        else:
            raise AssertionError(f"{rid}: implemented rule without stage")


def test_registry_min_levels_gate_stages():
    registry = _registry_map()
    assert registry["CC-001"]["min_level"] == "L0"
    assert registry["RDL-001"]["min_level"] == "L2"


# ---------------------------------------------------------------------------
# gap 항목 select -> 발견 0건 + 경고 로그
# ---------------------------------------------------------------------------

def test_gap_select_yields_zero_findings_and_warning(caplog):
    from re_static.checkers import run_all
    from re_static.frontend_ts import parse_file
    gap_ids = ["MISRA-C-2012-2.1", "CERT-INT33-C", "CERT-MEM30-C"]
    parsed = [parse_file(ROOT / "golden" / "static" / "m1" / "smoke.c")]
    caplog.set_level(logging.WARNING, logger="re.checkers")
    with caplog.at_level(logging.WARNING, logger="re.checkers"):
        findings = run_all(parsed, select=list(gap_ids), deselect=[])
    assert findings == [], f"gap selection must find nothing: {findings}"
    for rid in gap_ids:
        assert rid in caplog.text, f"no gap warning logged for {rid}"
    assert "not implemented" in caplog.text


def test_gap_select_glob_pattern_warns_once_per_rule(caplog):
    from re_static.checkers import run_all
    from re_static.frontend_ts import parse_file
    parsed = [parse_file(ROOT / "golden" / "static" / "m1" / "smoke.c")]
    caplog.set_level(logging.WARNING, logger="re.checkers")
    with caplog.at_level(logging.WARNING, logger="re.checkers"):
        findings = run_all(parsed, select=["CERT-*"], deselect=[])
    assert findings == []
    assert caplog.text.count("selected but not implemented") == 10


# ---------------------------------------------------------------------------
# CLI: rules 표 + --state 필터
# ---------------------------------------------------------------------------

def test_rules_cli_prints_full_catalog(capsys):
    from re_static.cli import main
    assert main(["rules"]) == 0
    out = capsys.readouterr().out
    assert out.count("\n") >= 45
    for header in ("id", "title", "stage", "status"):
        assert header in out.splitlines()[0]
    for rid in ("CC-001", "RDL-001", "MISRA-C-2012-8.4", "CERT-INT33-C"):
        assert rid in out
    assert "45 rules (state=all" in out


@pytest.mark.parametrize("state,count", [("gap", 30),
                                         ("implemented", 15)])
def test_rules_cli_state_filter(state, count, capsys):
    from re_static.cli import main
    assert main(["rules", "--state", state]) == 0
    out = capsys.readouterr().out
    assert f"{count} rules (state={state}" in out
    rows = [ln for ln in out.splitlines()
            if ln.startswith(("CC-", "RDL-", "MISRA-", "CERT-"))]
    assert len(rows) == count
    assert all(state in ln for ln in rows)


def test_rules_cli_rejects_unknown_state():
    from re_static.cli import main
    with pytest.raises(SystemExit):
        main(["rules", "--state", "bogus"])
