"""M2 단위시험 -- SA-08 흐름 분석: def-use/도달 정의, 역방향 라이브 변수,
상수 전파, Andersen 별칭. 3종 분석 결과의 팩트 노출을 검증한다."""
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

M2 = ROOT / "golden" / "static" / "m2"


def _analyze(src: str, name: str = "t.c"):
    from re_static import flow
    from re_static.frontend_ts import parse_file
    from re_static.ir_build import build_program
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / name
        p.write_text(src, encoding="utf-8")
        prog = build_program([parse_file(p)])
    return prog, flow.analyze(prog)


# ---------------------------------------------------------------------------
# def-use / 도달 정의
# ---------------------------------------------------------------------------

def test_def_use_chain_straight_line():
    src = ("int f(void) {\n"
           "    int x = 1;\n"
           "    int y = x + 1;\n"
           "    return y;\n"
           "}\n")
    _p, fr = _analyze(src)
    assert ("f", "x", 2, 3) in fr.def_use
    assert ("f", "y", 3, 4) in fr.def_use
    # 재정의 후에는 이전 정의가 도달하지 않는다
    assert ("f", "y", 3, 5) not in fr.def_use


def test_def_use_kill_by_redefinition():
    src = ("int f(int n) {\n"
           "    int x = 1;\n"
           "    x = 2;\n"
           "    return x;\n"
           "}\n")
    _p, fr = _analyze(src)
    # x@3 이 x@4 에 도달, x@2 는 kill 되어 도달하지 않는다
    assert ("f", "x", 3, 4) in fr.def_use
    assert ("f", "x", 2, 4) not in fr.def_use


def test_def_use_loop_back_edge():
    src = ("int f(int n) {\n"
           "    int i = 0;\n"
           "    while (i < n) {\n"
           "        i = i + 1;\n"
           "    }\n"
           "    return i;\n"
           "}\n")
    _p, fr = _analyze(src)
    # 루프 안 정의(i@4)가 조건(i@3)과 반환(i@6)에 역방향으로 도달
    assert ("f", "i", 4, 3) in fr.def_use
    assert ("f", "i", 4, 6) in fr.def_use
    assert ("f", "i", 2, 3) in fr.def_use


def test_def_use_on_recursive_golden():
    """재귀 함수(fib) 골든에서도 팩트 산출이 유한·결정적으로 끝난다."""
    from re_static import flow
    from re_static.frontend_ts import parse_file
    from re_static.ir_build import build_program
    prog = build_program([parse_file(M2 / "m2_combined.c")])
    fr = flow.analyze(prog)
    assert ("fib", "n", 7, 8) in fr.def_use      # 매개변수 -> if 조건
    assert ("fib", "n", 7, 11) in fr.def_use     # 매개변수 -> 재귀 인수
    assert fr.notes == []


# ---------------------------------------------------------------------------
# 라이브 변수(역방향) -- dead store 근거
# ---------------------------------------------------------------------------

def test_live_out_matches_golden_dead_stores():
    """RDL-003 골든과 동일 부위: value@6, orphan@12 (m2_dead_store.c)."""
    from re_static import flow
    from re_static.frontend_ts import parse_file
    from re_static.ir_build import build_program
    prog = build_program([parse_file(M2 / "m2_dead_store.c")])
    fr = flow.analyze(prog)
    assert ("overwrite_without_read", "value", 6) not in fr.var_live_out
    assert ("overwrite_without_read", "value", 7) in fr.var_live_out
    assert ("assigned_never_used", "orphan", 12) not in fr.var_live_out
    assert ("assign_then_use", "value", 17) in fr.var_live_out


# ---------------------------------------------------------------------------
# 상수 전파 (순방향 AND, join=일치 유지/불일치 top)
# ---------------------------------------------------------------------------

def test_const_prop_simple_and_join_mismatch_is_top():
    src = ("int f(int c) {\n"
           "    int x = 7;\n"
           "    int r = x + 1;\n"
           "    int u;\n"
           "    if (c) { u = 1; } else { u = 2; }\n"
           "    return r + u;\n"
           "}\n")
    _p, fr = _analyze(src)
    vals = {(v, l): val for (f, v, l, val) in fr.const_value if f == "f"}
    assert vals.get(("x", 3)) == "7"
    assert vals.get(("r", 6)) == "8"
    assert ("u", 6) not in vals                # 불일치 join -> top


def test_const_prop_meets_when_branches_agree():
    src = ("int f(int c) {\n"
           "    int u = 0;\n"
           "    if (c) { u = 5; } else { u = 5; }\n"
           "    return u;\n"
           "}\n")
    _p, fr = _analyze(src)
    vals = {l: val for (f, v, l, val) in fr.const_value
            if f == "f" and v == "u"}
    assert vals.get(4) == "5"                  # 양쪽 일치 -> 유지


def test_const_prop_null_pointer_for_deref_rule():
    src = ("int g(void) {\n"
           "    int *p = 0;\n"
           "    return *p;\n"
           "}\n")
    _p, fr = _analyze(src)
    assert ("g", "p", 3, "0") in fr.const_value


# ---------------------------------------------------------------------------
# Andersen 별칭 (필드 무시)
# ---------------------------------------------------------------------------

def test_alias_copy_chain_and_may_alias():
    src = ("void f(void) {\n"
           "    int x = 1;\n"
           "    int *p = &x;\n"
           "    int *q = p;\n"
           "    x = *q;\n"
           "}\n")
    _p, fr = _analyze(src)
    pts = set(fr.points_to)
    assert ("f", "p", "&x") in pts
    assert ("f", "q", "&x") in pts
    assert ("f", "p", "q") in fr.may_alias


def test_alias_distinct_targets_no_alias():
    src = ("void f(void) {\n"
           "    int x = 1;\n"
           "    int y = 2;\n"
           "    int *p = &x;\n"
           "    int *q = &y;\n"
           "    x = *p + *q;\n"
           "}\n")
    _p, fr = _analyze(src)
    assert ("f", "p", "q") not in fr.may_alias
    assert ("f", "p", "&x") in set(fr.points_to)
    assert ("f", "q", "&y") in set(fr.points_to)


def test_alias_shared_heap_location():
    src = ("void f(void) {\n"
           "    int *p = alloc();\n"
           "    int *q = p;\n"
           "    *p = 1;\n"
           "    *q = 2;\n"
           "}\n"
           "int *alloc(void) { return 0; }\n")
    _p, fr = _analyze(src)
    heaps = {t for (f, v, t) in fr.points_to if f == "f" and v == "p"
             and t.startswith("heap@")}
    assert heaps
    assert ("f", "p", "q") in fr.may_alias


def test_alias_array_decay_and_store():
    src = ("void f(void) {\n"
           "    int a[4];\n"
           "    int *p = a;\n"
           "    int b[4];\n"
           "    int *q = &b[0];\n"
           "    p[0] = 1;\n"
           "    q[1] = 2;\n"
           "}\n")
    _p, fr = _analyze(src)
    pts = set(fr.points_to)
    assert ("f", "p", "&a") in pts
    assert ("f", "q", "&b") in pts
    assert ("f", "p", "q") not in fr.may_alias


# ---------------------------------------------------------------------------
# 결정론
# ---------------------------------------------------------------------------

def test_flow_results_deterministic():
    from re_static import flow
    from re_static.frontend_ts import parse_file
    from re_static.ir_build import build_program
    prog = build_program([parse_file(M2 / "m2_dead_store.c"),
                          parse_file(M2 / "m2_combined.c")])
    fr1 = flow.analyze(prog)
    fr2 = flow.analyze(prog)
    assert fr1.as_facts() == fr2.as_facts()
    for rel, rows in fr1.as_facts().items():
        assert rows == sorted(rows)
