"""SA-07 -- 내장 흐름 룰 5종의 RDL(팩트+Datalog) 판정 레이어.

등록 프로덕션 체커(re_static/rules_flow, RDL-001~005)가 CST 직접 순회로
판정하는 것과 같은 부류의 판정을, SA-05 팩트 위의 RDL 규칙으로 수행한다.
이 모듈은 re_static.checkers 레지스트리에 등록되지 않는다(중복 방지) --
평가는 evaluate_builtin_rules(facts) 로 직접 호출한다.

구성(정직 표기):
  - fl_const_branch  (RDL-002 대응): 순수 RDL -- branch × branch_kind ×
    const_value 조인. do-while 은 제외(k != "do").
  - fl_self_assign   (RDL-004 대응): 순수 RDL -- var_assign × assign_rhs,
    rhs == var (변수 간 비교 -- 방언 확장).
  - fl_suspicious_cmp(RDL-005 대응): 순수 RDL -- expr_binop 의 좌우 동일
    원자(같은 변수 두 번 결합).
  - fl_null_deref    (RDL-001 대응의 흐름 코어): ptr_deref × const_value --
    상수 전파로 NULL 확정된 역참조. 가드 회피(경로 민감도)는 미포함이므로
    등록 체커보다 보수적(더 많이 울린다) -- gap 표기.
  - fl_dead_store    (RDL-003 대응): RDL 조인(var_assign × assign_rhs)과
    드라이버의 보집합 교집합. 방언에 부정(negation)이 없어(남긴 gap)
    "var_live_out 에 없음" 판정만 드라이버가 수행한다.

결정론: 출력은 evaluate() 가 관계별 정렬 목록으로 반환한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from re_static.rdl.evaluator import EvalResult, evaluate
from re_static.rdl.grammar import parse_program

Row = tuple[Any, ...]

BUILTIN_RDL_PROGRAM = """
// 내장 흐름 룰 -- 팩트 관계 위의 Datalog 판정 (SA-05 facts + SA-08 flow)
.decl branch(symbol, symbol, number, number, number)
.decl branch_kind(symbol, number, symbol)
.decl const_value(symbol, symbol, number, symbol)
.decl var_assign(symbol, symbol, number, symbol)
.decl assign_rhs(symbol, symbol, number, symbol)
.decl expr_binop(symbol, symbol, symbol, symbol, number)
.decl ptr_deref(symbol, symbol, number)

.output fl_const_branch
.output fl_self_assign
.output fl_suspicious_cmp
.output fl_null_deref
.output fl_dead_store_cand

// RDL-002 대응: 상수 조건 분기의 죽은 가지 (do-while 제외)
fl_const_branch(f, l, "then") :- branch(f, "0", l, t, e),
    branch_kind(f, l, k), k != "do".
fl_const_branch(f, l, "then") :- branch(f, c, l, t, e),
    branch_kind(f, l, k), k != "do", const_value(f, c, l, "0").
fl_const_branch(f, l, "else") :- branch(f, "1", l, t, e),
    branch_kind(f, l, "if").
fl_const_branch(f, l, "else") :- branch(f, c, l, t, e),
    branch_kind(f, l, "if"), const_value(f, c, l, "1").

// RDL-004 대응: 자기 대입 x = x
fl_self_assign(f, v, l) :- var_assign(f, v, l, c),
    assign_rhs(f, v, l, r), r == v.

// RDL-005 대응: x == x / x != x (좌우 동일 결합)
fl_suspicious_cmp(f, l, "==", x) :- expr_binop(f, "==", x, x, l).
fl_suspicious_cmp(f, l, "!=", x) :- expr_binop(f, "!=", x, x, l).

// RDL-001 대응(흐름 코어): NULL 확정 후 역참조 (보수적 -- gap)
fl_null_deref(f, v, l) :- ptr_deref(f, v, l),
    const_value(f, v, l, "0").

// RDL-003 대응 후보: 값 저장(=, init) -- 최종 판정은 드라이버 보집합
fl_dead_store_cand(f, v, l) :- var_assign(f, v, l, c),
    assign_rhs(f, v, l, r).
"""

BUILTIN_PROGRAM = parse_program(BUILTIN_RDL_PROGRAM)


@dataclass
class BuiltinResult:
    rdl: EvalResult
    # 드라이버 보집합이 필요한 관계(부정 gap)
    fl_dead_store: list[Row] = field(default_factory=list)

    @property
    def outputs(self) -> dict[str, list[Row]]:
        out: dict[str, list[Row]] = dict(self.rdl.outputs)
        out["fl_dead_store"] = self.fl_dead_store
        return out


def evaluate_builtin_rules(facts: dict[str, list[Row]],
                           max_iterations: int = 100) -> BuiltinResult:
    """팩트 맵 -> 내장 룰 5종 판정. (부정 gap: dead store 보집합은 여기서)"""
    res = evaluate(BUILTIN_PROGRAM, facts, max_iterations=max_iterations)
    live: set[tuple[Any, Any, Any]] = {
        (f, v, l) for (f, v, l) in facts.get("var_live_out", [])}
    dead = sorted({(f, v, l) for (f, v, l) in res.outputs.get(
        "fl_dead_store_cand", []) if (f, v, l) not in live})
    return BuiltinResult(rdl=res, fl_dead_store=dead)
