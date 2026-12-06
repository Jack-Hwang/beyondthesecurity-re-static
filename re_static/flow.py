"""SA-08 -- 흐름 분석 3종: 도달 정의/def-use, 라이브 변수(역방향), 상수
전파, Andersen 별칭. 결과는 전부 팩트로 노출한다(R3_63 M2 §3 계약).

1) use-def/도달 정의 -- CFG 순방향 집합 연산(GEN/KILL)으로 도달 정의를
   풀고, 문 단위 시뮬레이션으로 (정의, 사용) 체인을 뽑는다. 라이브 변수는
   CFG 역방향 집합 연산(USE/DEF, 후속자 OUT 합집합)으로 풀어 저장 후 미사용
   정의(dead store 판정 근거)를 var_live_out 팩트로 남긴다.
2) 정수 상수 전파 -- 순방향 AND: 분기 만남(join)은 값 일치 시 유지, 불일치
   시 top(미지). 전이는 대입 우변 환경 평가(단락 평가 포함).
3) 포인터 별칭 -- Andersen 포함(subset) 제약 해법, 필드 무시: 주소식 제약
   (p=&x, p=malloc(), p=NULL)과 복사/적재/저장 제약을 작업목록으로 닫힘
   계산하고, 위치를 공유하는 포인터들을 union-find 로 별칭 클래스로 묶어
   may_alias 팩트를 만든다.

결정론: 모든 집합은 정렬해 노출하고, 고정점 반복은 정렬된 블록 순서로
돌린다. 안전 상한 100회(계약) -- 도달 시 notes 에 정직 기록.

gap 표기(정직):
  - 절차간(pointer 매개변수 전달/반환값) 별칭은 미모델링(함수 내 분석).
  - 포인터 산술(p+i), 구조체 필드, 캐스트, 가변 길이 배열은 미모델링.
  - do-while 은 CFG 빌더에서 선조건 루프로 정규화되어 있다(근사).
  - switch 문은 fallthrough 를 직선 블록으로 근사한다.
  - 상수 전파는 경로 민감도가 없다(분기 조건으로 환경을 갱신하지 않는다).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from re_static import ir
from re_static.facts import (
    StmtEffects,
    _binop_value,
    iter_stmts,
    stmt_effects,
)

MAX_ITER = 100

_TOP = None          # 상수 격자의 top (미지)


@dataclass
class FlowResult:
    def_use: list[tuple[str, str, int, int]] = field(default_factory=list)
    var_live_out: list[tuple[str, str, int]] = field(default_factory=list)
    const_value: list[tuple[str, str, int, str]] = field(default_factory=list)
    points_to: list[tuple[str, str, str]] = field(default_factory=list)
    may_alias: list[tuple[str, str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_facts(self) -> dict[str, list[tuple[Any, ...]]]:
        """흐름 분석 결과 -> 관계 팩트(계약: 3종 분석 전부 팩트 노출)."""
        return {
            "def_use": self.def_use,
            "var_live_out": self.var_live_out,
            "const_value": self.const_value,
            "points_to": self.points_to,
            "may_alias": self.may_alias,
        }


class _UnionFind:
    """별칭 클래스 계산용 union-find(경로 압축 + 크기 균형, 결정적)."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}
        self.size: dict[str, int] = {}

    def find(self, x: str) -> str:
        r = x
        while self.parent.get(r, r) != r:
            r = self.parent[r]
        while self.parent.get(x, x) != x:      # 경로 압축
            self.parent[x], x = r, self.parent[x]
        return r

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.size.get(ra, 1) < self.size.get(rb, 1):
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.size[ra] = max(self.size.get(ra, 1),
                            self.size.get(rb, 1) + 1)


def _block_effects(fn: ir.FunctionDecl) -> dict[int,
                                                list[tuple[ir.Stmt,
                                                           StmtEffects]]]:
    """블록별 (문, 효과) 목록 -- 결정적(블록 id 순, 문 순서 유지)."""
    out: dict[int, list[tuple[ir.Stmt, StmtEffects]]] = {}
    if fn.cfg is None:
        return out
    for bid in sorted(fn.cfg.blocks):
        out[bid] = [(st, stmt_effects(st))
                    for st in fn.cfg.blocks[bid].stmts]
    return out


def _collect_defs(fn: ir.FunctionDecl,
                  fx_by_block: dict[int,
                                    list[tuple[ir.Stmt, StmtEffects]]]
                  ) -> dict[tuple[str, int], None]:
    """정의 레지스트리: (var, line) 전체(매개변수 진입 정의 포함)."""
    defs: dict[tuple[str, int], None] = {}
    for p in fn.params:
        defs[(p.name, p.pos.line)] = None
    for effs in fx_by_block.values():
        for _st, fx in effs:
            for (v, ln, _c) in fx.defs:
                defs[(v, ln)] = None
    return defs


# --------------------------------------------------------------------------
# 1) 도달 정의(순방향) + def-use 체인, 라이브 변수(역방향)
# --------------------------------------------------------------------------

def _reaching(fn: ir.FunctionDecl,
              fx_by_block: dict[int, list[tuple[ir.Stmt, StmtEffects]]],
              defs_reg: dict[tuple[str, int], None],
              notes: list[str],
              ) -> tuple[dict[int, set[tuple[str, int]]],
                         dict[int, set[tuple[str, int]]],
                         set[tuple[str, int]]]:
    """도달 정의 고정점. 반환: (IN, OUT, 매개변수 진입 정의)."""
    DefKey = tuple[str, int]
    defs_of_var: dict[str, set[DefKey]] = {}
    for (v, ln) in defs_reg:
        defs_of_var.setdefault(v, set()).add((v, ln))

    gen: dict[int, set[DefKey]] = {}
    kill: dict[int, set[DefKey]] = {}
    param_defs: set[DefKey] = {(p.name, p.pos.line) for p in fn.params}
    for bid, effs in fx_by_block.items():
        g: dict[str, DefKey] = {}
        for _st, fx in effs:
            for (v, ln, _c) in fx.defs:
                g[v] = (v, ln)             # 블록 내 마지막 정의만 GEN
        gen[bid] = set(g.values())
        k: set[DefKey] = set()
        for (v, d) in gen[bid]:
            k |= (defs_of_var.get(v, set()) - {(v, d)})
        kill[bid] = k
    cfg = fn.cfg
    if cfg is not None and cfg.entry in gen:
        # 매개변수 진입 정의는 진입 블록에서 GEN (정렬 병합 -- 결정적)
        merged: dict[str, DefKey] = {}
        for (v, d) in sorted(gen.get(cfg.entry, set()) | param_defs):
            merged[v] = (v, d)
        gen[cfg.entry] = set(merged.values())
        k2: set[DefKey] = set()
        for (v, d) in sorted(gen[cfg.entry]):
            k2 |= (defs_of_var.get(v, set()) - {(v, d)})
        kill[cfg.entry] = k2

    succs = {bid: sorted(cfg.blocks[bid].succs) if cfg else []
             for bid in fx_by_block}
    preds = {bid: sorted(cfg.blocks[bid].preds) if cfg else []
             for bid in fx_by_block}

    in_sets: dict[int, set[DefKey]] = {bid: set() for bid in fx_by_block}
    out_sets: dict[int, set[DefKey]] = {bid: set() for bid in fx_by_block}
    changed = True
    iters = 0
    while changed:
        iters += 1
        if iters > MAX_ITER:
            notes.append(f"도달 정의 미수렴(상한 {MAX_ITER}회): "
                         f"'{fn.name}' 결과는 하한 근사다")
            break
        changed = False
        for bid in sorted(fx_by_block):
            new_in: set[DefKey] = set()
            for p in preds[bid]:
                new_in |= out_sets.get(p, set())
            new_out = gen[bid] | (new_in - kill[bid])
            if new_in != in_sets[bid] or new_out != out_sets[bid]:
                in_sets[bid] = new_in
                out_sets[bid] = new_out
                changed = True
    return in_sets, out_sets, param_defs


def _def_use_chains(fn: ir.FunctionDecl,
                    fx_by_block: dict[int,
                                      list[tuple[ir.Stmt, StmtEffects]]],
                    in_sets: dict[int, set[tuple[str, int]]],
                    param_defs: set[tuple[str, int]],
                    ) -> list[tuple[str, str, int, int]]:
    """문 단위 시뮬레이션으로 (정의, 사용) 체인 추출 -- 결정적 정렬은 호출자."""
    out: set[tuple[str, str, int, int]] = set()
    entry = fn.cfg.entry if fn.cfg is not None else None
    for bid, effs in fx_by_block.items():
        cur = set(in_sets.get(bid, set()))
        if bid == entry:
            cur |= param_defs
        for _st, fx in effs:
            for (v, ln, _c) in fx.uses:
                for (dv, dl) in cur:
                    if dv == v:
                        out.add((fn.name, v, dl, ln))
            for (v, ln, _c) in fx.defs:
                cur = {d for d in cur if d[0] != v}
                cur.add((v, ln))
    return sorted(out)


def _live_variables(fn: ir.FunctionDecl,
                    fx_by_block: dict[int,
                                      list[tuple[ir.Stmt, StmtEffects]]],
                    notes: list[str],
                    ) -> tuple[dict[int, set[str]], dict[int, set[str]]]:
    """역방향 라이브 변수 고정점. 반환: (IN, OUT 블록 단위 집합)."""
    use_b: dict[int, set[str]] = {}
    def_b: dict[int, set[str]] = {}
    for bid, effs in fx_by_block.items():
        upward: set[str] = set()
        defined: set[str] = set()
        for _st, fx in effs:
            for (v, _ln, _c) in fx.uses:
                if v not in defined:
                    upward.add(v)
            for (v, _ln, _c) in fx.defs:
                defined.add(v)
        use_b[bid] = upward
        def_b[bid] = defined

    cfg = fn.cfg
    succs = {bid: sorted(cfg.blocks[bid].succs) if cfg else []
             for bid in fx_by_block}
    in_sets: dict[int, set[str]] = {bid: set() for bid in fx_by_block}
    out_sets: dict[int, set[str]] = {bid: set() for bid in fx_by_block}
    changed = True
    iters = 0
    while changed:
        iters += 1
        if iters > MAX_ITER:
            notes.append(f"라이브 변수 미수렴(상한 {MAX_ITER}회): "
                         f"'{fn.name}' 결과는 하한 근사다")
            break
        changed = False
        for bid in sorted(fx_by_block, reverse=True):
            new_out: set[str] = set()
            for s in succs[bid]:
                new_out |= in_sets.get(s, set())
            new_in = use_b[bid] | (new_out - def_b[bid])
            if new_out != out_sets[bid] or new_in != in_sets[bid]:
                out_sets[bid] = new_out
                in_sets[bid] = new_in
                changed = True
    return in_sets, out_sets


def _live_out_defs(fn: ir.FunctionDecl,
                   fx_by_block: dict[int,
                                     list[tuple[ir.Stmt, StmtEffects]]],
                   out_sets: dict[int, set[str]],
                   ) -> list[tuple[str, str, int]]:
    """문 단위 역방향 시뮬레이션: 저장 정의 중 '이후에 읽히는' 것만 기록."""
    live_rows: set[tuple[str, str, int]] = set()
    for bid, effs in fx_by_block.items():
        live = set(out_sets.get(bid, set()))
        for _st, fx in reversed(effs):
            for (v, ln, _c) in fx.defs:
                if v in live:
                    live_rows.add((fn.name, v, ln))
            live = (live - {d[0] for d in fx.defs}) | \
                {u[0] for u in fx.uses}
    return sorted(live_rows)


# --------------------------------------------------------------------------
# 2) 정수 상수 전파 (순방향 AND, join=일치 유지/불일치 top)
# --------------------------------------------------------------------------

def _eval_env(e: Optional[ir.Expr], env: dict[str, Optional[int]]
              ) -> Optional[int]:
    """환경 하의 정수 평가. 미지는 None(top). 단락 평가(&&,||) 지원."""
    if e is None:
        return _TOP
    k = e.kind
    if k == "literal":
        from re_static.facts import _parse_int_literal
        return _parse_int_literal(e.value or "")
    if k == "char":
        from re_static.facts import _parse_char_literal
        return _parse_char_literal(e.value or "")
    if k == "null":
        return 0
    if k == "var":
        return env.get(e.name or "?", _TOP)
    if k == "un":
        v = _eval_env(e.children[0], env) if e.children else _TOP
        if v is None:
            return _TOP
        op = e.op
        if op == "-":
            return _binop_value("-", 0, v)
        if op == "+":
            return v
        if op == "~":
            return _binop_value("^", v, -1)
        if op == "!":
            return 0 if v else 1
        return _TOP
    if k == "bin":
        l = _eval_env(e.children[0], env) if len(e.children) > 0 else _TOP
        r = _eval_env(e.children[1], env) if len(e.children) > 1 else _TOP
        op = e.op or "?"
        if op == "&&":
            if l == 0:
                return 0
            if r == 0 and l is not None and l != 0:
                return 0
            return _TOP
        if op == "||":
            if l is not None and l != 0:
                return 1
            if r is not None and r != 0:
                return 1
            return _TOP
        if l is None or r is None:
            return _TOP
        return _binop_value(op, l, r)
    if k == "ternary":
        c = _eval_env(e.children[0], env) if len(e.children) > 0 else _TOP
        if c == 0:
            return _eval_env(e.children[2], env) if len(e.children) > 2 \
                else _TOP
        if c is not None and c != 0:
            return _eval_env(e.children[1], env) if len(e.children) > 1 \
                else _TOP
        return _TOP
    if k == "assign":
        # 체인 대입 x = (y = 5): 내용 적용 후 좌변 값 반환
        _apply_env(e, env)
        lhs = e.children[0] if e.children else None
        if lhs is not None and lhs.kind == "var":
            return env.get(lhs.name or "?", _TOP)
        return _TOP
    return _TOP


def _apply_env(e: ir.Expr, env: dict[str, Optional[int]]) -> None:
    """식의 저장 효과를 환경에 적용(문 전이의 핵심)."""
    k = e.kind
    if k == "assign":
        lhs = e.children[0] if e.children else None
        rhs = e.children[1] if len(e.children) > 1 else None
        op = e.op or "="
        if lhs is not None and lhs.kind == "var":
            name = lhs.name or "?"
            if op == "=":
                env[name] = _eval_env(rhs, env)
            else:
                old = env.get(name, _TOP)
                v = _eval_env(rhs, env)
                env[name] = _binop_value(op[:-1], old, v) if \
                    (old is not None and v is not None) else _TOP
            return
        if lhs is not None:
            _apply_env(lhs, env)      # *p/a[i] 대입은 스칼라 환경 불변
        return
    if k == "update":
        arg = e.children[0] if e.children else None
        if arg is not None and arg.kind == "var":
            name = arg.name or "?"
            old = env.get(name, _TOP)
            if old is not None:
                env[name] = _binop_value(
                    "-" if (e.op or "?").startswith("--") else "+",
                    old, 1)
            else:
                env[name] = _TOP
        return
    if k == "comma":
        for c in e.children:
            _apply_env(c, env)
        return


def _transfer_stmt(stmt: ir.Stmt, env: dict[str, Optional[int]]) -> None:
    if stmt.kind == "decl":
        for name, init, _pos in stmt.extra.get("vars", []):
            env[name] = _eval_env(init, env) if init is not None else _TOP
        return
    for e in stmt.exprs:
        _apply_env(e, env)


def _meet(a: dict[str, Optional[int]],
          b: dict[str, Optional[int]]) -> dict[str, Optional[int]]:
    """join: 값 일치 시 유지, 불일치/미지 시 top. 결정적(키 정렬)."""
    out: dict[str, Optional[int]] = {}
    for k in sorted(set(a) | set(b)):
        va = a.get(k, _TOP)
        vb = b.get(k, _TOP)
        if va is not None and va == vb:
            out[k] = va
        else:
            out[k] = _TOP
    return out


def _env_eq(a: dict[str, Optional[int]],
            b: dict[str, Optional[int]]) -> bool:
    ka = {k: v for k, v in a.items() if v is not None}
    kb = {k: v for k, v in b.items() if v is not None}
    return ka == kb


def _const_prop(fn: ir.FunctionDecl,
                fx_by_block: dict[int,
                                  list[tuple[ir.Stmt, StmtEffects]]],
                notes: list[str],
                ) -> dict[int, dict[str, Optional[int]]]:
    """블록 단위 상수 전파 고정점 -> (블록 IN 환경)."""
    Env = dict[str, Optional[int]]
    cfg = fn.cfg
    preds = {bid: sorted(cfg.blocks[bid].preds) if cfg else []
             for bid in fx_by_block}
    in_env: dict[int, Env] = {bid: {} for bid in fx_by_block}
    out_env: dict[int, Env] = {bid: {} for bid in fx_by_block}
    visited: set[int] = set()
    changed = True
    iters = 0
    while changed:
        iters += 1
        if iters > MAX_ITER:
            notes.append(f"상수 전파 미수렴(상한 {MAX_ITER}회): "
                         f"'{fn.name}' 결과는 하한 근사다")
            break
        changed = False
        for bid in sorted(fx_by_block):
            # 아직 처리되지 않은 선행블록은 meet 에서 제외(방문 순서 무관).
            ready = [p for p in preds[bid] if p in visited]
            if ready:
                acc = out_env[ready[0]]
                for p in ready[1:]:
                    acc = _meet(acc, out_env[p])
                new_in = dict(acc)
            else:
                new_in = {}
            env = dict(new_in)
            for st, _fx in fx_by_block[bid]:
                _transfer_stmt(st, env)
            new_out = env
            visited.add(bid)
            if not _env_eq(new_in, in_env[bid]) or \
                    not _env_eq(new_out, out_env[bid]):
                in_env[bid] = new_in
                out_env[bid] = new_out
                changed = True
    return in_env


def _const_at_uses(fn: ir.FunctionDecl,
                   fx_by_block: dict[int,
                                     list[tuple[ir.Stmt, StmtEffects]]],
                   in_env: dict[int, dict[str, Optional[int]]],
                   ) -> list[tuple[str, str, int, str]]:
    """고정점 환경에서 사용 지점별 상수 값 추출(문 진입 시점 환경 기준)."""
    rows: set[tuple[str, str, int, str]] = set()
    for bid, effs in fx_by_block.items():
        env = dict(in_env.get(bid, {}))
        for st, fx in effs:
            for (v, ln, _c) in fx.uses:
                val = env.get(v, _TOP)
                if val is not None:
                    rows.add((fn.name, v, ln, str(val)))
            _transfer_stmt(st, env)
    return sorted(rows)


# --------------------------------------------------------------------------
# 3) 포인터 별칭 (Andersen, 필드 무시)
# --------------------------------------------------------------------------

_NULL_LOC = "@null"


def _alias_type_map(fn: ir.FunctionDecl) -> dict[str, str]:
    types: dict[str, str] = {}
    for lv in fn.locals_:
        if lv.type_ref:
            types[lv.name] = lv.type_ref.spelling
    for p in fn.params:
        if p.type_ref:
            types[p.name] = p.type_ref.spelling
    return types


def _is_null_like(e: ir.Expr) -> bool:
    """NULL/0 리터럴 판정 (포인터 문맥용)."""
    if e.kind == "null":
        return True
    if e.kind == "literal":
        from re_static.facts import expr_const_value
        return expr_const_value(e) == 0
    return False


Constraint = tuple[str, str, str]


def _emit_rhs_constraints(p: str, rhs: Optional[ir.Expr],
                          types: dict[str, str], line: int,
                          cons: list[Constraint]) -> None:
    """대입 우변 식을 좌변 포인터 p 에 대한 제약으로 변환.

    addr/copy/load 로 귀결된다. 산술·필드·이중 역참조 우변은 미모델링
    (gap) -- 제약을 만들지 않아 과소 근사가 아니라 정보 부재로 남는다.
    """
    if rhs is None:
        return
    k = rhs.kind
    if k == "addr":
        arg = rhs.children[0] if rhs.children else None
        if arg is not None and arg.kind == "var":
            cons.append(("addr", p, "&" + (arg.name or "?")))
        elif arg is not None and arg.kind == "index":
            base = arg.children[0] if arg.children else None
            if base is not None and base.kind == "var":
                cons.append(("addr", p, "&" + (base.name or "?")))
        return
    if k == "null" or (k == "literal" and _is_null_like(rhs)):
        cons.append(("addr", p, _NULL_LOC))
        return
    if k == "var":
        name = rhs.name or "?"
        if "[" in types.get(name, ""):
            # 배열 감쇠: p = a  ≡  p = &a[0]
            cons.append(("addr", p, "&" + name))
        else:
            cons.append(("copy", p, name))
        return
    if k == "deref":
        base = rhs.children[0] if rhs.children else None
        if base is not None and base.kind == "var":
            cons.append(("load", p, base.name or "?"))
        return
    if k == "index":
        # q = a[i]  ≡  (&a 포함) a 의 원소 값 -> q ⊇ pts(&a)
        base = rhs.children[0] if rhs.children else None
        if base is not None and base.kind == "var":
            bv = base.name or "?"
            cons.append(("addr", bv, "&" + bv))
            cons.append(("load", p, bv))
        return
    if k == "call":
        cons.append(("addr", p, f"heap@{line}"))
        return
    if k == "ternary":
        for branch in rhs.children[1:3]:
            _emit_rhs_constraints(p, branch, types, line, cons)
        return
    return                          # 산술/필드 등 미모델링(gap)


def _emit_store_constraints(bv: str, rhs: Optional[ir.Expr],
                            types: dict[str, str], line: int,
                            cons: list[Constraint]) -> None:
    """*bv = rhs (또는 a[i] = rhs) 저장 제약. rhs 는 변수/단일 위치만."""
    if rhs is None:
        return
    k = rhs.kind
    if k == "var":
        cons.append(("store", bv, rhs.name or "?"))
        return
    if k == "addr":
        arg = rhs.children[0] if rhs.children else None
        if arg is not None and arg.kind == "var":
            cons.append(("store", bv, "&" + (arg.name or "?")))
        elif arg is not None and arg.kind == "index":
            base = arg.children[0] if arg.children else None
            if base is not None and base.kind == "var":
                cons.append(("store", bv, "&" + (base.name or "?")))
        return
    if k == "null" or (k == "literal" and _is_null_like(rhs)):
        cons.append(("store", bv, _NULL_LOC))
        return
    if k == "call":
        cons.append(("store", bv, f"heap@{line}"))
        return
    if k == "deref":
        base = rhs.children[0] if rhs.children else None
        if base is not None and base.kind == "var":
            cons.append(("store", bv, base.name or "?"))
        return
    if k == "ternary":
        for branch in rhs.children[1:3]:
            _emit_store_constraints(bv, branch, types, line, cons)
        return
    return                          # 미모델링(gap)


def _alias_constraints(fn: ir.FunctionDecl,
                       types: dict[str, str]) -> list[Constraint]:
    """함수 내 대입 식에서 Andersen 제약 수집(결정적: 문 순서)."""
    cons: list[Constraint] = []

    def walk_expr(e: ir.Expr) -> None:
        k = e.kind
        if k == "assign":
            lhs = e.children[0] if e.children else None
            rhs = e.children[1] if len(e.children) > 1 else None
            op = e.op or "="
            line = e.pos.line if e.pos else 0
            if rhs is not None:
                walk_expr(rhs)
            if op != "=":
                if lhs is not None:
                    walk_expr(lhs)
                return
            if lhs is None:
                return
            if lhs.kind == "var":
                _emit_rhs_constraints(lhs.name or "?", rhs, types,
                                      line, cons)
            elif lhs.kind == "deref":
                base = lhs.children[0] if lhs.children else None
                if base is not None and base.kind == "var":
                    _emit_store_constraints(base.name or "?", rhs,
                                            types, line, cons)
            elif lhs.kind == "index":
                base = lhs.children[0] if lhs.children else None
                if base is not None and base.kind == "var":
                    bv = base.name or "?"
                    if "[" in types.get(bv, ""):
                        # 배열 원소 저장의 추상 저장소 위치(&bv)를 주소원에
                        # 추가한다(포인터 변수는 해당 없음 -- 오염 방지).
                        cons.append(("addr", bv, "&" + bv))
                    _emit_store_constraints(bv, rhs, types, line, cons)
            else:
                walk_expr(lhs)
            return
        if k == "init":
            # 선언 초기식: name = children[0] (대입과 동일 제약)
            rhs = e.children[0] if e.children else None
            line = e.pos.line if e.pos else 0
            _emit_rhs_constraints(e.name or "?", rhs, types, line, cons)
            return
        if k in ("un", "ternary", "comma", "init_list", "bin", "call",
                 "index", "field", "deref", "addr", "update"):
            for c in e.children:
                walk_expr(c)
        return

    for st in iter_stmts(fn.body):
        for e in st.exprs:
            walk_expr(e)
    return cons


def _solve_alias(fn: ir.FunctionDecl, cons: list[Constraint],
                 notes: list[str]) -> dict[str, set[str]]:
    """작업목록 반복으로 포함 제약 닫힘 계산(상한 100회, 정직 노트)."""
    pts: dict[str, set[str]] = {}
    iters = 0
    changed = True
    while changed:
        iters += 1
        if iters > MAX_ITER:
            notes.append(f"별칭 닫힘 미수렴(상한 {MAX_ITER}회): "
                         f"'{fn.name}' 결과는 과소 근사일 수 있다")
            break
        changed = False

        def add(node: str, loc: str) -> bool:
            s = pts.setdefault(node, set())
            if loc not in s:
                s.add(loc)
                return True
            return False

        for c in cons:
            kind = c[0]
            if kind == "addr":
                if add(c[1], c[2]):
                    changed = True
            elif kind == "copy":
                src = set(pts.get(c[2], set()))
                dst = pts.setdefault(c[1], set())
                if not src <= dst:
                    dst |= src
                    changed = True
            elif kind == "load":
                for o in sorted(pts.get(c[2], set())):
                    src = set(pts.get(o, set()))
                    dst = pts.setdefault(c[1], set())
                    if not src <= dst:
                        dst |= src
                        changed = True
            elif kind == "store":
                q = c[2]
                for o in sorted(pts.get(c[1], set())):
                    if o == _NULL_LOC:
                        continue
                    dst = pts.setdefault(o, set())
                    if q.startswith("&") or q == _NULL_LOC or \
                            q.startswith("heap@"):
                        if q not in dst:
                            dst.add(q)
                            changed = True
                    else:
                        src = set(pts.get(q, set()))
                        if not src <= dst:
                            dst |= src
                            changed = True
    return pts


def _may_alias_pairs(pts: dict[str, set[str]]) -> list[tuple[str, str]]:
    """위치 공유 -> union-find 별칭 클래스 -> 클래스 내 전체 쌍."""
    var_nodes = [n for n in pts if not n.startswith("&")
                 and n != _NULL_LOC and not n.startswith("heap@")]
    uf = _UnionFind()
    locs: dict[str, list[str]] = {}
    for v in var_nodes:
        for loc in pts.get(v, set()):
            if loc == _NULL_LOC:
                continue          # 널 공유는 별칭으로 세지 않는다
            locs.setdefault(loc, []).append(v)
    for loc in sorted(locs):
        members = sorted(locs[loc])
        for i in range(1, len(members)):
            uf.union(members[0], members[i])
    classes: dict[str, list[str]] = {}
    for v in sorted(var_nodes):
        classes.setdefault(uf.find(v), []).append(v)
    pairs: set[tuple[str, str]] = set()
    for members in classes.values():
        if len(members) < 2:
            continue
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                pairs.add((members[i], members[j]))
    return sorted(pairs)


# --------------------------------------------------------------------------
# 진입점
# --------------------------------------------------------------------------

def analyze(prog: ir.Program) -> FlowResult:
    """프로그램 IR -> 3종 흐름 분석 결과(팩트 노출형)."""
    fr = FlowResult()
    for fn in prog.functions:
        if fn.cfg is None:
            continue
        fx_by_block = _block_effects(fn)
        defs_reg = _collect_defs(fn, fx_by_block)

        in_sets, _out_sets, param_defs = _reaching(
            fn, fx_by_block, defs_reg, fr.notes)
        fr.def_use.extend(_def_use_chains(
            fn, fx_by_block, in_sets, param_defs))

        _live_in, live_out = _live_variables(fn, fx_by_block, fr.notes)
        fr.var_live_out.extend(_live_out_defs(fn, fx_by_block, live_out))

        in_env = _const_prop(fn, fx_by_block, fr.notes)
        fr.const_value.extend(_const_at_uses(fn, fx_by_block, in_env))

        types = _alias_type_map(fn)
        cons = _alias_constraints(fn, types)
        pts = _solve_alias(fn, cons, fr.notes)
        for node in sorted(pts):
            for loc in sorted(pts[node]):
                fr.points_to.append((fn.name, node, loc))
        for (a, b) in _may_alias_pairs(pts):
            fr.may_alias.append((fn.name, a, b))

    fr.def_use = sorted(set(fr.def_use))
    fr.var_live_out = sorted(set(fr.var_live_out))
    fr.const_value = sorted(set(fr.const_value))
    fr.points_to = sorted(set(fr.points_to))
    fr.may_alias = sorted(set(fr.may_alias))
    fr.notes = sorted(set(fr.notes))
    return fr
