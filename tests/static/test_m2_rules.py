"""M2 인수시험: 5종 흐름 룰(RDL-001~005) 골든·결정론·억제·레벨 게이트.

계약:
  - 각 골든 파일의 기대 발견 JSON 일치(룰·줄·열까지 정확 일치)
  - 재귀 함수 포함 케이스 종료 보장(반복 상한 rules_flow.MAX_ITER == 100)
  - 억제는 삭제가 아니라 SARIF suppressions 표기
  - 기존 CC-001~CC-010 체커와 충돌 없음(m1/m2 clean 파일 전체 레지스트리 0건)
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

M2 = ROOT / "golden" / "static" / "m2"
M1 = ROOT / "golden" / "static" / "m1"

# 기대 발견 JSON -- (ruleId, 1-based line, 0-based column). RDL select 기준.
EXPECTED_JSON = {
    "m2_null_check.c": [
        ["RDL-001", 7, 11],
        ["RDL-001", 11, 11],
        ["RDL-001", 15, 11],
    ],
    "m2_const_branch.c": [
        ["RDL-002", 13, 11],
        ["RDL-002", 20, 4],
        ["RDL-002", 26, 14],
    ],
    "m2_dead_store.c": [
        ["RDL-003", 6, 8],
        ["RDL-003", 12, 8],
    ],
    "m2_self_assign.c": [
        ["RDL-004", 5, 4],
    ],
    "m2_suspicious_cmp.c": [
        ["RDL-005", 5, 11],
        ["RDL-005", 10, 8],
    ],
    "m2_combined.c": [
        ["RDL-001", 15, 11],
        ["RDL-002", 24, 11],
        ["RDL-003", 20, 8],
        ["RDL-004", 22, 4],
        ["RDL-005", 23, 8],
    ],
    "m2_suppressed.c": [
        ["RDL-004", 8, 4],
        ["RDL-004", 13, 4],
    ],
    "m2_clean.c": [],
}


def _run_rdl(name, select=("RDL-*",), deselect=(), level="L4"):
    """골든 파일 1개에 RDL 체커 실행(억제 적용 포함) -> Finding 목록."""
    import re_static.checkers.cc_checkers  # noqa: F401 -- 등록 트리거
    import re_static.rules_flow  # noqa: F401 -- 등록 트리거
    from re_static.checkers import CheckerContext, run_checkers
    from re_static.frontend_ts import parse_file
    from re_static.suppression import parse_suppressions

    path = M2 / name
    ctx = CheckerContext(
        parsed=parse_file(path), rel_path=name,
        suppressions=parse_suppressions(path),
        select=list(select), deselect=list(deselect), level=level)
    return run_checkers(ctx)


def _tuples(findings):
    return sorted((f.rule_id, f.start_line, f.start_column) for f in findings)


# ---------------------------------------------------------------------------
# 룰 카탈로그 계약
# ---------------------------------------------------------------------------

def test_registry_contains_five_flow_rules():
    from re_static.checkers import get_registry
    catalog = {c["rule_id"]: c for c in get_registry()}
    for rule_id in ("RDL-001", "RDL-002", "RDL-003", "RDL-004", "RDL-005"):
        assert rule_id in catalog, f"missing rule: {rule_id}"
        assert catalog[rule_id]["min_level"] == "L2", \
            f"{rule_id} must gate at flow level L2"


def test_rules_module_has_iteration_cap_of_100():
    """반복 상한 100회 계약 -- 종료 보장 상수 고정."""
    from re_static import rules_flow
    assert rules_flow.MAX_ITER == 100


def test_flow_rules_are_independent_of_rdl_engine():
    """RDL 엔진(facts/rdl/flow) 참조가 소스에 없어야 한다(독립 계약)."""
    import re
    src = (ROOT / "re_static" / "rules_flow.py").read_text(encoding="utf-8")
    engine_ref = re.compile(
        r"^\s*(from|import)\s+(re_static\.)?(facts|rdl|flow)\b", re.M)
    refs = engine_ref.findall(src)
    assert not refs, f"rules_flow must not reference the RDL engine: {refs}"
    # 실제로 엔진 없이 룰이 동작한다(-- select RDL-* 로 골든 1건 재확인)
    assert _tuples(_run_rdl("m2_self_assign.c")) == [("RDL-004", 5, 4)]


# ---------------------------------------------------------------------------
# 골든 -- 기대 발견 JSON 일치
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(EXPECTED_JSON))
def test_golden_expected_findings_json_match(name):
    expected = sorted(tuple(t) for t in EXPECTED_JSON[name])
    actual = _tuples(_run_rdl(name))
    assert actual == expected, f"{name}: expected {expected}, got {actual}"


def test_golden_findings_have_messages_and_severity():
    findings = _run_rdl("m2_combined.c")
    assert len(findings) == 5
    for f in findings:
        assert f.message, "finding must carry a message"
        assert f.severity in ("error", "warning", "note")
        assert f.file == "m2_combined.c"


# ---------------------------------------------------------------------------
# 클린·무충돌 (CC-001~CC-010 과의 충돌 없음)
# ---------------------------------------------------------------------------

def test_m2_clean_file_full_registry_zero_findings():
    """CC+RDL 전체 레지스트리(m2_clean.c) -- 0건."""
    findings = _run_rdl("m2_clean.c", select=())
    assert findings == [], \
        f"clean file has findings: {[ (f.rule_id, f.start_line) for f in findings ]}"


@pytest.mark.parametrize("name", ["cc001_clean.c", "cc003_clean.c",
                                  "cc004_clean.c", "cc005_clean.c",
                                  "cc006_clean.c", "cc010_clean.c"])
def test_m1_clean_files_full_registry_zero_findings(name):
    """기존 m1 클린 골든이 전체 레지스트리에서도 0건 -- 무충돌 증명."""
    import re_static.checkers.cc_checkers  # noqa: F401
    import re_static.rules_flow  # noqa: F401
    from re_static.checkers import CheckerContext, run_checkers
    from re_static.frontend_ts import parse_file

    ctx = CheckerContext(parsed=parse_file(M1 / name), rel_path=name,
                         select=(), deselect=(), level="L4")
    assert run_checkers(ctx) == []


def test_cc_findings_coexist_with_rdl_findings():
    """위반 파일에서 CC 와 RDL 이 상호 간섭 없이 함께 나온다."""
    findings = _run_rdl("m2_dead_store.c", select=())
    rules = {(f.rule_id, f.start_line) for f in findings}
    assert ("CC-003", 12) in rules, f"CC-003 missing: {rules}"
    assert ("RDL-003", 12) in rules, f"RDL-003 missing: {rules}"


# ---------------------------------------------------------------------------
# 레벨 게이트 (levels.py -- flow_rdl 은 L2 부터)
# ---------------------------------------------------------------------------

def test_rdl_rules_silent_below_l2():
    findings = _run_rdl("m2_combined.c", level="L0")
    assert findings == []
    findings = _run_rdl("m2_combined.c", level="L1")
    assert findings == []


def test_deselect_filters_single_flow_rule():
    findings = _run_rdl("m2_self_assign.c", deselect=("RDL-004",))
    assert _tuples(findings) == []
    findings = _run_rdl("m2_self_assign.c", deselect=("RDL-005",))
    assert _tuples(findings) == [("RDL-004", 5, 4)]


def test_cc_only_select_excludes_flow_rules():
    findings = _run_rdl("m2_dead_store.c", select=("CC-*",))
    assert all(f.rule_id.startswith("CC-") for f in findings)


# ---------------------------------------------------------------------------
# 억제 계약 -- 삭제가 아니라 SARIF suppressions 표기
# ---------------------------------------------------------------------------

def test_suppression_marks_finding_but_keeps_it():
    findings = _run_rdl("m2_suppressed.c")
    assert len(findings) == 2, "suppressed finding must be kept, not removed"
    by_line = {f.start_line: f for f in findings}
    suppressed = by_line[8]
    unsuppressed = by_line[13]
    assert suppressed.suppressions, "line 8 must carry suppressions"
    assert suppressed.suppressions[0]["kind"] == "inSource"
    assert "ignore" in suppressed.suppressions[0]["justification"]
    assert unsuppressed.suppressions == [], "line 13 must not be suppressed"


# ---------------------------------------------------------------------------
# 결정론·종료 보장
# ---------------------------------------------------------------------------

def test_findings_deterministic_across_runs():
    seen = []
    for _ in range(3):
        run = sorted(
            json.dumps({"rule": f.rule_id, "line": f.start_line,
                        "col": f.start_column, "msg": f.message},
                       ensure_ascii=False, sort_keys=True)
            for name in sorted(EXPECTED_JSON) for f in _run_rdl(name))
        seen.append(json.dumps(run, ensure_ascii=False))
    assert len(set(seen)) == 1, "repeat runs must produce identical bytes"


def test_recursive_cases_terminate_and_match():
    """재귀(fib/fact) 포함 골든이 무한 루프 없이 기대 발견과 일치."""
    combined = _tuples(_run_rdl("m2_combined.c"))
    clean = _tuples(_run_rdl("m2_clean.c", select=()))
    assert len(combined) == 5
    assert clean == []


def test_deep_nesting_within_iteration_cap():
    """상한(MAX_ITER=100) 초과의 기형 깊이에서도 룰이 안전 종료한다."""
    import tempfile

    import re_static.checkers.cc_checkers  # noqa: F401
    import re_static.rules_flow  # noqa: F401
    from re_static.checkers import CheckerContext, run_checkers
    from re_static.frontend_ts import parse_file

    # 150 겹 괄호 -- _unparen 상한(100)을 넘는 깊이
    inner = "return " + "(" * 150 + "1" + ")" * 150 + ";"
    src = "int deep(void) {\n    " + inner + "\n}\n"
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "deep.c"
        p.write_text(src, encoding="utf-8")
        ctx = CheckerContext(parsed=parse_file(p), rel_path=p.name,
                             select=(), deselect=(), level="L4")
        findings = run_checkers(ctx)  # 예외 없이 종료해야 한다
    assert isinstance(findings, list)


# ---------------------------------------------------------------------------
# 파이프라인 통합 -- L0 은 침묵, L2 에서 CC 와 공존
# ---------------------------------------------------------------------------

def _run_pipeline(tmp_path: Path, level: str) -> dict:
    from re_common.config import load_config
    from re_static.pipeline import run_pipeline, write_outputs

    sarif_out = tmp_path / "out.sarif.json"
    proj = tmp_path / "m2.proj.yaml"
    proj.write_text(
        "project:\n"
        f"  name: m2-golden\n"
        f"  root: \"{ROOT.as_posix()}\"\n"
        "  sources: [\"golden/static/m2/*.c\"]\n"
        "analysis:\n"
        f"  level: {level}\n"
        "  rules: {select: [], deselect: []}\n"
        "output:\n"
        f"  sarif: \"{sarif_out.as_posix()}\"\n"
        f"  sqlite: \"{(tmp_path / 'out.db').as_posix()}\"\n",
        encoding="utf-8")
    cfg = load_config(proj)
    result = run_pipeline(cfg)
    write_outputs(cfg, result)
    return json.loads(sarif_out.read_text(encoding="utf-8"))


def test_pipeline_l0_produces_no_flow_findings(tmp_path):
    doc = _run_pipeline(tmp_path, "L0")
    results = doc["runs"][0]["results"]
    assert not [r for r in results if r["ruleId"].startswith("RDL-")], \
        "flow rules must stay silent below L2"
    clean = [r for r in results
             if r["locations"][0]["physicalLocation"]["artifactLocation"]
             ["uri"] == "m2_clean.c"]
    assert clean == []


def test_pipeline_l2_runs_flow_rules_alongside_cc(tmp_path):
    doc = _run_pipeline(tmp_path, "L2")
    results = doc["runs"][0]["results"]
    rule_ids = {r["ruleId"] for r in results}
    assert {"RDL-001", "RDL-002", "RDL-003", "RDL-004", "RDL-005"} <= rule_ids
    assert "CC-003" in rule_ids, "CC checkers must still run at L2"
    clean = [r for r in results
             if r["locations"][0]["physicalLocation"]["artifactLocation"]
             ["uri"] == "m2_clean.c"]
    assert clean == []
    from re_static.sarif import validate_sarif
    assert validate_sarif(doc) == []
    # 결정론: 같은 입력 -> 같은 바이트
    first = (tmp_path / "out.sarif.json").read_bytes()
    _run_pipeline(tmp_path, "L2")
    assert first == (tmp_path / "out.sarif.json").read_bytes()
