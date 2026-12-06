"""M2 단위시험 -- SA-07 RDL 엔진: 문법(파서 오류 줄·열), semi-naive 고정점,
내장 룰(RDL 판정 레이어) golden 교차 검증.

계약:
  - 문법 오류 3종 이상 -> 사람이 읽을 수 있는 파서 오류(줄·열 포함)
  - 재귀 규칙 고정점 수렴, 반복 상한 100회(무한 루프 금지)
  - golden/static/m2/*.c 의 기대 발견과 엔진 판정 일치
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

M2 = ROOT / "golden" / "static" / "m2"


# ---------------------------------------------------------------------------
# 파서 -- 정상 프로그램
# ---------------------------------------------------------------------------

def test_parse_program_directives_and_rules():
    from re_static.rdl import parse_program
    prog = parse_program("""
        .decl edge(symbol, symbol)
        .decl path(symbol, symbol)
        .output path
        path(x, y) :- edge(x, y).
        path(x, z) :- path(x, y), edge(y, z).  // 재귀
    """)
    assert [d.rel for d in prog.decls] == ["edge", "path"]
    assert [o.rel for o in prog.outputs] == ["path"]
    assert len(prog.rules) == 2
    head = prog.rules[1].head
    assert head.rel == "path" and len(head.args) == 2


def test_parse_string_and_number_constants():
    from re_static.rdl import parse_program
    from re_static.rdl.grammar import Const, Var
    prog = parse_program(
        '.decl r(symbol, number, symbol)\n'
        '.output r\n'
        'r("lit", 42, v) :- src("lit", 42, v).\n')
    args = prog.rules[0].head.args
    assert isinstance(args[0], Const) and args[0].value == "lit"
    assert isinstance(args[1], Const) and args[1].value == 42
    assert isinstance(args[2], Var) and args[2].name == "v"


# ---------------------------------------------------------------------------
# 파서 -- 문법 오류 3종 이상 (줄·열 보고 계약)
# ---------------------------------------------------------------------------

def test_syntax_error_missing_close_paren_reports_line_col():
    from re_static.rdl import RdlSyntaxError, parse_program
    with pytest.raises(RdlSyntaxError) as ei:
        parse_program(".decl e(symbol\n")
    err = ei.value
    assert err.line == 2 and err.col == 1
    assert "line 2, column 1" in str(err)
    assert "입력이 끝났다" in str(err)


def test_syntax_error_missing_rule_period_reports_line_col():
    from re_static.rdl import RdlSyntaxError, parse_program
    with pytest.raises(RdlSyntaxError) as ei:
        parse_program("r(x) :- e(x)")
    err = ei.value
    assert err.line == 1 and err.col == 13
    assert "line 1, column 13" in str(err)


def test_syntax_error_unknown_char_reports_line_col():
    from re_static.rdl import RdlSyntaxError, parse_program
    with pytest.raises(RdlSyntaxError) as ei:
        parse_program(".decl e(symbol)\nr(x) :- @.")
    err = ei.value
    assert err.line == 2 and err.col == 9
    assert "line 2, column 9" in str(err)
    assert "@" in str(err)


def test_syntax_error_unterminated_string_reports_line_col():
    from re_static.rdl import RdlSyntaxError, parse_program
    with pytest.raises(RdlSyntaxError) as ei:
        parse_program('.decl e(symbol)\nr(x) :- e("abc')
    err = ei.value
    assert err.line == 2 and err.col == 11
    assert "line 2, column 11" in str(err)


def test_syntax_error_unsafe_head_variable():
    from re_static.rdl import RdlSyntaxError, parse_program
    with pytest.raises(RdlSyntaxError) as ei:
        parse_program("r(x) :- e(y).")
    err = ei.value
    assert err.line == 1 and err.col == 3
    assert "안전성" in str(err)


# ---------------------------------------------------------------------------
# 평가기 -- semi-naive 고정점
# ---------------------------------------------------------------------------

def _path_program():
    from re_static.rdl import parse_program
    return parse_program("""
        .decl e(symbol, symbol)
        .decl path(symbol, symbol)
        .output path
        path(x, y) :- e(x, y).
        path(x, z) :- path(x, y), e(y, z).
    """)


def test_fixpoint_transitive_closure():
    from re_static.rdl import evaluate
    edges = [("a", "b"), ("b", "c"), ("c", "d")]
    res = evaluate(_path_program(), {"e": edges})
    assert res.converged
    assert res.outputs["path"] == sorted({("a", "b"), ("b", "c"),
                                          ("c", "d"), ("a", "c"),
                                          ("b", "d"), ("a", "d")})


def test_fixpoint_converges_on_cyclic_graph_no_infinite_loop():
    from re_static.rdl import evaluate
    res = evaluate(_path_program(), {"e": [("a", "b"), ("b", "c"),
                                           ("c", "a")]})
    assert res.converged
    assert res.iterations <= 100
    assert len(res.outputs["path"]) == 9      # 3 노드 완전 도달


def test_iteration_cap_100_reports_honestly():
    """500 노드 사슬: 상한 100회 도달 -> converged=False + 정직 노트."""
    from re_static.rdl import evaluate
    edges = [(str(i), str(i + 1)) for i in range(500)]
    res = evaluate(_path_program(), {"e": edges})
    assert res.converged is False
    assert res.iterations == 101
    assert res.notes and "100" in res.notes[0]


def test_recursive_function_graph_facts_converge():
    """재귀 함수(fib) 포함 골든 팩트 위의 재귀 규칙 -- 수렴·상한 내 종료."""
    from re_static.facts import all_facts
    from re_static.rdl import evaluate, parse_program
    from re_static.frontend_ts import parse_file
    from re_static.ir_build import build_program

    prog = build_program([parse_file(M2 / "m2_combined.c")])
    facts = all_facts(prog)
    calls = facts.get("func_call", [])
    # 호출 엣지 위의 도달 관계(재귀 그래프 포함) -- 고정점 수렴 계약
    rdl = parse_program("""
        .decl func_call(symbol, symbol, number)
        .decl reach(symbol, symbol)
        .output reach
        reach(a, b) :- func_call(a, b, l).
        reach(a, c) :- reach(a, b), func_call(b, c, l).
    """)
    res = evaluate(rdl, {"func_call": calls})
    assert res.converged
    assert res.iterations <= 100
    assert ("fib", "fib") in res.outputs["reach"]      # 자기 재귀 도달


def test_semantic_error_unknown_relation():
    from re_static.rdl import RdlError, parse_program, evaluate
    prog = parse_program("r(x) :- nosuch(x).")
    with pytest.raises(RdlError) as ei:
        evaluate(prog, {})
    assert "nosuch" in str(ei.value)


def test_semantic_error_arity_mismatch():
    from re_static.rdl import RdlError, parse_program, evaluate
    prog = parse_program(".decl e(symbol, symbol)\nr(x) :- e(x).")
    with pytest.raises(RdlError) as ei:
        evaluate(prog, {"e": [("a", "b")]})
    assert "항수" in str(ei.value)


def test_semantic_error_type_mismatch():
    """원자 리터럴 상수의 타입 불일치(number/symbol)는 오류다."""
    from re_static.rdl import RdlError, parse_program, evaluate
    prog = parse_program('.decl e(number)\nr(n) :- e(n), e("s").')
    with pytest.raises(RdlError) as ei:
        evaluate(prog, {"e": [(1,), (2,)]})
    assert "타입" in str(ei.value)


def test_comparison_filters_and_var_eq_var():
    from re_static.rdl import parse_program, evaluate
    prog = parse_program("""
        .decl f(symbol, number)
        .output gt
        .output same
        gt(x, n) :- f(x, n), n > 1.
        same(x, n) :- f(x, n), n == n.
    """)
    res = evaluate(prog, {"f": [("a", 1), ("b", 2), ("c", 3)]})
    assert res.outputs["gt"] == [("b", 2), ("c", 3)]
    assert res.outputs["same"] == [("a", 1), ("b", 2), ("c", 3)]


def test_results_deterministic_sorted_outputs():
    from re_static.rdl import evaluate
    r1 = evaluate(_path_program(), {"e": [("b", "a"), ("a", "b")]})
    r2 = evaluate(_path_program(), {"e": [("a", "b"), ("b", "a")]})
    assert r1.outputs["path"] == r2.outputs["path"]
    assert r1.outputs["path"] == sorted(r1.outputs["path"])


# ---------------------------------------------------------------------------
# 내장 룰(RDL 판정 레이어) -- golden 교차 검증
# ---------------------------------------------------------------------------

def _m2_builtin():
    from re_static.facts import all_facts
    from re_static.frontend_ts import parse_file
    from re_static.ir_build import build_program
    from re_static.rdl.builtin_rules import evaluate_builtin_rules

    names = sorted(p.name for p in M2.glob("*.c"))
    prog = build_program([parse_file(M2 / n) for n in names])
    facts = all_facts(prog)
    return facts, evaluate_builtin_rules(facts)


def test_builtin_rules_converge_on_golden():
    _, res = _m2_builtin()
    assert res.rdl.converged
    assert res.rdl.iterations <= 100
    assert res.rdl.notes == []


def test_builtin_const_branch_sites_match_golden():
    """RDL-002 골든 부위 일치 -- else 행은 if 문 위치(19)를 가리킨다."""
    _, res = _m2_builtin()
    as_trip = sorted((f, l, w) for (f, l, w) in res.outputs["fl_const_branch"])
    assert ("const_zero_then", 13, "then") in as_trip
    assert ("const_one_else", 19, "else") in as_trip
    assert ("const_while_body", 26, "then") in as_trip
    assert ("mixed", 24, "then") in as_trip
    # 동적 조건(m2_clean, if(mode==1) 등)은 한 건도 없다
    assert not any(f in ("fact", "dispatch", "dynamic_branch",
                         "checked_load") for (f, _l, _w) in as_trip)


def test_builtin_self_assign_matches_golden_lines():
    _, res = _m2_builtin()
    rows = sorted(res.outputs["fl_self_assign"])
    assert rows == [("mixed", "x", 22), ("self_assign_bad", "x", 5),
                    ("suppressed_self_assign", "x", 8),
                    ("unsuppressed_self_assign", "y", 13)]


def test_builtin_suspicious_cmp_matches_golden_lines():
    _, res = _m2_builtin()
    rows = sorted(res.outputs["fl_suspicious_cmp"])
    assert rows == [("eq_self_bad", 5, "==", "x"),
                    ("mixed", 23, "==", "x"),
                    ("ne_self_bad", 10, "!=", "x")]


def test_builtin_dead_store_matches_golden_lines():
    """RDL-003 골든(6, 12, 20)과 동일 부위 -- negation gap 은 드라이버 보집합."""
    _, res = _m2_builtin()
    rows = sorted(res.outputs["fl_dead_store"])
    assert rows == [("assigned_never_used", "orphan", 12),
                    ("mixed", "stale", 20),
                    ("overwrite_without_read", "value", 6)]


def test_builtin_null_deref_const_core_flags_only_definite_null():
    """상수 전파로 NULL 확정된 역참조만. 골든은 모두 매개변수 역참조라 0건.

    (등록 체커 RDL-001 은 무체크 역참조를 잡고, 이 코어는 확정 NULL 만
    잡는다 -- 정밀도 차이는 rules_flow 모듈 독스트링의 v0 한계 기록 참조.)
    """
    _, res = _m2_builtin()
    assert res.outputs["fl_null_deref"] == []

    from re_static.facts import all_facts
    from re_static.frontend_ts import parse_file
    from re_static.ir_build import build_program
    from re_static.rdl.builtin_rules import evaluate_builtin_rules
    import tempfile
    src = ("int definite_null(void) {\n"
           "    int *p = 0;\n"
           "    return *p;\n"
           "}\n"
           "int guarded(int *q) {\n"
           "    if (q != 0) { return *q; }\n"
           "    return 0;\n"
           "}\n")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "nd.c"
        p.write_text(src, encoding="utf-8")
        prog = build_program([parse_file(p)])
    facts = all_facts(prog)
    res2 = evaluate_builtin_rules(facts)
    assert res2.outputs["fl_null_deref"] == [("definite_null", "p", 3)]
