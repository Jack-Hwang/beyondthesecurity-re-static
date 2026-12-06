"""SA-05 -- IR(Program/FunctionDecl/CFG) -> 관계(팩트) 변환 + SQLite 저장.

R3_63 M2 계약: 최소 12종 이상의 관계를 정의하고 SQLite 테이블로 저장한다.
계약 관계 13종(func_def .. ptr_deref)에 보조 관계(assign_rhs, branch_kind,
site_col, addr_taken)와 SA-08 흐름 분석 결과 관계(def_use, var_live_out,
const_value, points_to, may_alias)를 더해 총 21종을 노출한다.

결정론(R3_63 철칙 3): 모든 관계는 집합으로 수집 후 정렬해 반환·저장한다.
같은 입력 -> 같은 출력. 타임스탬프·임의 값은 쓰지 않는다.

gap 표기(정직성):
  - opaque 식(구조체 복사, sizeof 등)은 문자열 "?" 로 직렬화되어 판정에
    사용되지 않는다.
  - 함수 이름은 프로그램 전역에서 유일하다고 가정한다(static 중복 이름은
    파일 접두를 하지 않는다).
  - 전역 변수는 func="<global>" 행으로 기록한다.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Optional

from re_static import ir

GLOBAL_FUNC = "<global>"

# 관계 행: 컬럼별 str|int 혼합 -- 정밀 제네릭 대신 Any 원소 튜플 별칭.
Row = tuple[Any, ...]
Rows = list[Row]

# 관계 스키마: 관계명 -> 컬럼명 튜플 (순서가 곧 열 순서)
RELATION_SCHEMAS: dict[str, tuple[str, ...]] = {
    # ---- 계약 관계 (R3_63 M2 §1) ----
    "func_def":     ("name", "file", "line"),
    "func_call":    ("caller", "callee", "site_line"),
    "var_decl":     ("func", "var", "type", "file", "line"),
    "var_assign":   ("func", "var", "site_line", "expr_const"),
    "var_use":      ("func", "var", "site_line"),
    "expr_binop":   ("func", "op", "left", "right", "site_line"),
    "branch":       ("func", "cond", "site_line", "then_bb", "else_bb"),
    "param":        ("func", "param_name", "pos"),
    "return_stmt":  ("func", "site_line", "has_value"),
    "label_def":    ("func", "label", "site_line"),
    "goto_stmt":    ("func", "label", "site_line"),
    "array_access": ("func", "array", "index", "site_line"),
    "ptr_deref":    ("func", "ptr", "site_line"),
    # ---- 보조 관계 ----
    "assign_rhs":   ("func", "var", "site_line", "rhs"),
    "branch_kind":  ("func", "site_line", "kind"),
    "site_col":     ("func", "site_line", "col"),
    "addr_taken":   ("func", "var", "site_line"),
    # ---- SA-08 흐름 분석 결과 (팩트 노출 계약) ----
    "def_use":      ("func", "var", "def_line", "use_line"),
    "var_live_out": ("func", "var", "site_line"),
    "const_value":  ("func", "var", "site_line", "value"),
    "points_to":    ("func", "ptr", "target"),
    "may_alias":    ("func", "ptr_a", "ptr_b"),
}

_INTEGER_COLS = {"line", "site_line", "def_line", "use_line", "pos",
                 "then_bb", "else_bb", "has_value", "col"}


def sqlite_type(col: str) -> str:
    return "INTEGER" if col in _INTEGER_COLS else "TEXT"


# --------------------------------------------------------------------------
# 식 직렬화 / 상수 평가
# --------------------------------------------------------------------------

def expr_str(e: Optional[ir.Expr]) -> str:
    """식 -> 결정적 표준 문자열. opaque 은 "?" 로 판정 불가를 표기한다."""
    if e is None:
        return "?"
    k = e.kind
    if k == "literal" or k == "char" or k == "string":
        return e.value or "?"
    if k == "var":
        return e.name or "?"
    if k == "null":
        return "NULL"
    if k == "call":
        args = ", ".join(expr_str(c) for c in e.children)
        return f"{e.name or '?'}({args})"
    if k == "bin":
        l = expr_str(e.children[0]) if len(e.children) > 0 else "?"
        r = expr_str(e.children[1]) if len(e.children) > 1 else "?"
        return f"({l} {e.op or '?'} {r})"
    if k == "assign":
        l = expr_str(e.children[0]) if len(e.children) > 0 else "?"
        r = expr_str(e.children[1]) if len(e.children) > 1 else "?"
        return f"({l} {e.op or '='} {r})"
    if k == "un":
        x = expr_str(e.children[0]) if e.children else "?"
        return f"({e.op or '?'}{x})"
    if k == "deref":
        x = expr_str(e.children[0]) if e.children else "?"
        return f"(*{x})"
    if k == "addr":
        x = expr_str(e.children[0]) if e.children else "?"
        return f"(&{x})"
    if k == "index":
        b = expr_str(e.children[0]) if len(e.children) > 0 else "?"
        i = expr_str(e.children[1]) if len(e.children) > 1 else "?"
        return f"{b}[{i}]"
    if k == "update":
        x = expr_str(e.children[0]) if e.children else "?"
        return f"({x}{e.op or '?'})"
    if k == "field":
        x = expr_str(e.children[0]) if e.children else "?"
        return f"{x}.{e.name or '?'}"
    if k == "ternary":
        c = expr_str(e.children[0]) if len(e.children) > 0 else "?"
        t = expr_str(e.children[1]) if len(e.children) > 1 else "?"
        u = expr_str(e.children[2]) if len(e.children) > 2 else "?"
        return f"({c} ? {t} : {u})"
    if k == "init_list":
        return "{" + ", ".join(expr_str(c) for c in e.children) + "}"
    if k == "init":
        r = expr_str(e.children[0]) if e.children else "?"
        return f"{e.name or '?'} = {r}"
    if k == "comma":
        return ", ".join(expr_str(c) for c in e.children)
    return "?"


def _parse_int_literal(text: str) -> Optional[int]:
    s = text.strip()
    low = s.lower()
    for suf in ("ull", "llu", "ll", "ul", "lu", "u", "l"):
        if low.endswith(suf) and len(s) > len(suf):
            s = s[: -len(suf)]
            break
    try:
        if s.lower().startswith("0x") or s.lower().startswith("0b"):
            return int(s, 0)
        if len(s) > 1 and s.startswith("0") and s.isdigit():
            return int(s, 8)          # C 8진수 리터럴
        return int(s, 10)
    except ValueError:
        return None


_CHAR_ESCAPES = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, "'": 39,
                 '"': 34, "a": 7, "b": 8, "f": 12, "v": 11}


def _parse_char_literal(text: str) -> Optional[int]:
    s = text.strip()
    if len(s) >= 3 and s.startswith("'") and s.endswith("'"):
        body = s[1:-1]
        if body.startswith("\\") and len(body) >= 2:
            ch = body[1]
            if ch == "x":
                try:
                    return int(body[2:], 16)
                except ValueError:
                    return None
            return _CHAR_ESCAPES.get(ch)
        if len(body) == 1:
            return ord(body)
    return None


def _wrap32(v: int) -> int:
    return ((v + 2 ** 31) % 2 ** 32) - 2 ** 31


def expr_const_value(e: Optional[ir.Expr]) -> Optional[int]:
    """환경 없이 정적으로 평가 가능한 정수 상수 -> 값, 아니면 None.

    리터럴/char/null/단항/이항(리터럴만)까지. 변수 포함 식은 None(상수
    아님) -- 환경 포함 전파는 re_static.flow 가 담당한다.
    """
    if e is None:
        return None
    k = e.kind
    if k == "literal":
        return _parse_int_literal(e.value or "")
    if k == "char":
        return _parse_char_literal(e.value or "")
    if k == "null":
        return 0
    if k == "un":
        v = expr_const_value(e.children[0]) if e.children else None
        if v is None:
            return None
        op = e.op
        if op == "-":
            return _wrap32(-v)
        if op == "+":
            return v
        if op == "~":
            return _wrap32(~v)
        if op == "!":
            return 0 if v else 1
        return None
    if k == "bin":
        l = expr_const_value(e.children[0]) if len(e.children) > 0 else None
        r = expr_const_value(e.children[1]) if len(e.children) > 1 else None
        if l is None or r is None:
            return None
        return _binop_value(e.op or "?", l, r)
    return None


def _binop_value(op: str, l: int, r: int) -> Optional[int]:
    """C 반정수 의미(32bit wrap)의 이항 연산. 0 나눗셈은 None(판정 불가)."""
    if op == "+":
        return _wrap32(l + r)
    if op == "-":
        return _wrap32(l - r)
    if op == "*":
        return _wrap32(l * r)
    if op == "/":
        return _wrap32(l // r) if r != 0 else None
    if op == "%":
        return l % r if r != 0 else None
    if op == "&":
        return _wrap32(l & r)
    if op == "|":
        return _wrap32(l | r)
    if op == "^":
        return _wrap32(l ^ r)
    if op == "<<":
        return _wrap32(l << (r & 31))
    if op == ">>":
        return _wrap32(l >> (r & 31))
    if op == "==":
        return 1 if l == r else 0
    if op == "!=":
        return 1 if l != r else 0
    if op == "<":
        return 1 if l < r else 0
    if op == "<=":
        return 1 if l <= r else 0
    if op == ">":
        return 1 if l > r else 0
    if op == ">=":
        return 1 if l >= r else 0
    if op == "&&":
        return 1 if (l != 0 and r != 0) else 0
    if op == "||":
        return 1 if (l != 0 or r != 0) else 0
    return None


# --------------------------------------------------------------------------
# 문 효과 추출 (사용/정의/저장/주소참조) -- facts 와 flow 공용
# --------------------------------------------------------------------------

@dataclass
class StmtEffects:
    uses: list[tuple[str, int, int]] = field(default_factory=list)
    defs: list[tuple[str, int, int]] = field(default_factory=list)
    # stores: 값 저장소 정의 (var, line, col, expr_const, rhs_str, op)
    # op 는 "=", "+=" 등 복합 대입, 또는 "init"(선언 초기식) 이다.
    # x++ 형 update 는 사용+정의로만 기록하고 stores 에 넣지 않는다.
    stores: list[tuple[str, int, int, str, str, str]] = \
        field(default_factory=list)
    addr_taken: list[tuple[str, int, int]] = field(default_factory=list)
    # 이벤트: ("array_access", (arr, idx, line)) / ("ptr_deref", (ptr, line))
    #         / ("expr_binop", (op, left, right, line))
    events: list[tuple[str, Row]] = field(default_factory=list)


def _pos_of(e: ir.Expr) -> tuple[int, int]:
    if e.pos is not None:
        return (e.pos.line, e.pos.column)
    return (0, 0)


class _EffectWalker:
    """식 트리를 평가 순서로 순회하며 문 효과를 수집한다."""

    def __init__(self) -> None:
        self.fx = StmtEffects()

    def walk(self, e: ir.Expr, mode: str = "r") -> None:
        k = e.kind
        ln, col = _pos_of(e)
        if k == "var":
            name = e.name or "?"
            if mode == "r":
                self.fx.uses.append((name, ln, col))
            return
        if k == "assign":
            lhs = e.children[0] if e.children else None
            rhs = e.children[1] if len(e.children) > 1 else None
            op = e.op or "="
            compound = op != "="
            if rhs is not None:
                self.walk(rhs, "r")
            rhs_str = expr_str(rhs)
            if lhs is not None and lhs.kind == "var":
                name = lhs.name or "?"
                if compound:
                    self.fx.uses.append((name, *_pos_of(lhs)))
                    self.fx.defs.append((name, *_pos_of(lhs)))
                    self.fx.stores.append(
                        (name, *_pos_of(lhs), "", rhs_str, op))
                    self.fx.events.append(("expr_binop", (
                        op[:-1], expr_str(lhs), rhs_str, ln)))
                else:
                    self.fx.defs.append((name, *_pos_of(lhs)))
                    cv = expr_const_value(rhs)
                    self.fx.stores.append(
                        (name, *_pos_of(lhs),
                         str(cv) if cv is not None else "", rhs_str, "="))
            elif lhs is not None:
                self.walk(lhs, "r")
            return
        if k == "update":
            arg = e.children[0] if e.children else None
            if arg is not None:
                if arg.kind == "var":
                    name = arg.name or "?"
                    # x++ 는 사용+정의이며 값 저장소(var_assign)에서는
                    # 제외한다(FL-003/004 오탐 방지).
                    self.fx.uses.append((name, *_pos_of(arg)))
                    self.fx.defs.append((name, *_pos_of(arg)))
                else:
                    self.walk(arg, "r")
            return
        if k == "bin":
            l = e.children[0] if len(e.children) > 0 else None
            r = e.children[1] if len(e.children) > 1 else None
            self.fx.events.append(("expr_binop", (
                e.op or "?", expr_str(l), expr_str(r), ln)))
            for c in (l, r):
                if c is not None:
                    self.walk(c, "r")
            return
        if k == "un":
            for c in e.children:
                self.walk(c, "r")
            return
        if k == "deref":
            arg = e.children[0] if e.children else None
            self.fx.events.append(("ptr_deref", (expr_str(arg), ln)))
            if arg is not None:
                self.walk(arg, "r")
            return
        if k == "addr":
            arg = e.children[0] if e.children else None
            if arg is not None and arg.kind == "var":
                self.fx.addr_taken.append((arg.name or "?", *_pos_of(arg)))
            elif arg is not None:
                if arg.kind == "index":
                    self._array_event(arg)
                for c in arg.children:
                    self.walk(c, "r")
            return
        if k == "index":
            self._array_event(e)
            for c in e.children:
                self.walk(c, "r")
            return
        if k == "field":
            for c in e.children:
                self.walk(c, "r")
            return
        if k == "call":
            for c in e.children:
                self.walk(c, "r")
            return
        if k in ("ternary", "comma", "init_list"):
            for c in e.children:
                self.walk(c, "r")
            return
        # literal/char/string/null/init/opaque -- 값 사용 없음
        return

    def _array_event(self, e: ir.Expr) -> None:
        b = e.children[0] if len(e.children) > 0 else None
        i = e.children[1] if len(e.children) > 1 else None
        ln, _col = _pos_of(e)
        self.fx.events.append(("array_access", (expr_str(b), expr_str(i), ln)))


def stmt_effects(stmt: ir.Stmt) -> StmtEffects:
    """문 하나의 (사용, 정의, 저장, 주소참조, 이벤트)를 평가 순서로 추출.

    근사(gap): 구조적 문의 조건식 사용을 문 위치에 귀속한다. 복합 대입은
    사용+정의로 센다. decl 문은 초기식 유무와 무관하게 이름을 정의로 기록
    하되, 초기식 있는 저장만 stores 에 남긴다(dead-store 판정용).
    """
    w = _EffectWalker()
    if stmt.kind == "decl":
        for vname, init, _vpos in stmt.extra.get("vars", []):
            ln = stmt.pos.line if stmt.pos else 0
            col = stmt.pos.column if stmt.pos else 0
            w.fx.defs.append((vname, ln, col))
            if init is not None:
                iln, icol = _pos_of(init)
                cv = expr_const_value(init)
                w.fx.stores.append((vname, iln, icol,
                                    str(cv) if cv is not None else "",
                                    expr_str(init), "init"))
                w.walk(init, "r")
        return w.fx
    for e in stmt.exprs:
        w.walk(e, "r")
    return w.fx


def iter_stmts(stmts: Iterable[ir.Stmt]) -> Iterator[ir.Stmt]:
    """깊이 우선 문 순회 (for-초기식 선언 포함, 결정적)."""
    for st in stmts:
        yield st
        init_decl = st.extra.get("init_decl")
        if init_decl is not None:
            yield init_decl
            yield from iter_stmts(init_decl.children)
        yield from iter_stmts(st.children)


# --------------------------------------------------------------------------
# 팩트 생성
# --------------------------------------------------------------------------

def program_facts(prog: ir.Program) -> dict[str, Rows]:
    """IR -> 기본 관계 팩트. 각 관계는 정렬된 튜플 목록(집합 의미, 중복 없음)."""
    facts: dict[str, set[Row]] = defaultdict(set)
    site_col: dict[tuple[str, int], int] = {}

    for g in prog.globals:
        spelling = g.type_ref.spelling if g.type_ref else "?"
        gfile = g.extra.get("file", "?")
        facts["var_decl"].add((GLOBAL_FUNC, g.name, spelling, gfile,
                               g.pos.line))

    for fn in prog.functions:
        fname = fn.name
        facts["func_def"].add((fname, fn.file, fn.pos.line))
        for p in fn.params:
            facts["param"].add((fname, p.name, p.pos.line))
            ptype = p.type_ref.spelling if p.type_ref else "?"
            facts["var_decl"].add((fname, p.name, ptype, fn.file,
                                   p.pos.line))
        for lv in fn.locals_:
            spelling = lv.type_ref.spelling if lv.type_ref else "?"
            facts["var_decl"].add((fname, lv.name, spelling, fn.file,
                                   lv.pos.line))

        if fn.pos:
            site_col.setdefault((fname, fn.pos.line), fn.pos.column)

        for st in iter_stmts(fn.body):
            if st.pos:
                site_col.setdefault((fname, st.pos.line), st.pos.column)
            fx = stmt_effects(st)
            for (v, ln, col) in fx.uses:
                facts["var_use"].add((fname, v, ln))
                site_col.setdefault((fname, ln), col)
            for (v, ln, col) in fx.defs:
                site_col.setdefault((fname, ln), col)
            for (v, ln, col, ev, rhs, op) in fx.stores:
                facts["var_assign"].add((fname, v, ln, ev))
                if op in ("=", "init"):
                    # 복합 대입(+= 등)은 좌변을 읽으므로 RHS 단독 기록에서
                    # 제외한다(FL-004 자기 대입 오탐 방지).
                    facts["assign_rhs"].add((fname, v, ln, rhs))
                site_col.setdefault((fname, ln), col)
            for (v, ln, col) in fx.addr_taken:
                facts["addr_taken"].add((fname, v, ln))
            for (kind, payload) in fx.events:
                if kind == "array_access":
                    arr, idx, ln = payload
                    facts["array_access"].add((fname, arr, idx, ln))
                elif kind == "ptr_deref":
                    ptr, ln = payload
                    facts["ptr_deref"].add((fname, ptr, ln))
                elif kind == "expr_binop":
                    op, left, right, ln = payload
                    facts["expr_binop"].add((fname, op, left, right, ln))
            if st.pos is None:
                continue
            if st.kind == "label" and st.label:
                facts["label_def"].add((fname, st.label, st.pos.line))
            if st.kind == "goto" and st.label:
                facts["goto_stmt"].add((fname, st.label, st.pos.line))
            if st.kind == "return":
                facts["return_stmt"].add((fname, st.pos.line,
                                          1 if st.exprs else 0))

        # 분기 팩트: CFG 블록 선점록 기준 (succs[0]=true 분기, succs[1]=false)
        if fn.cfg is not None:
            for bid in sorted(fn.cfg.blocks):
                block = fn.cfg.blocks[bid]
                if len(block.succs) < 2:
                    continue
                for st in block.stmts:
                    if st.kind not in ("if", "while", "for", "do"):
                        continue
                    if st.pos is None:
                        continue
                    cond_expr = _branch_cond_expr(st)
                    facts["branch"].add((fname, expr_str(cond_expr),
                                         st.pos.line,
                                         block.succs[0], block.succs[1]))
                    facts["branch_kind"].add((fname, st.pos.line, st.kind))
                    site_col.setdefault((fname, st.pos.line), st.pos.column)

    for (caller, callee, pos) in prog.call_graph.calls:
        facts["func_call"].add((caller, callee, pos.line))

    out: dict[str, Rows] = {
        rel: sorted(rows) for rel, rows in facts.items()}
    out["site_col"] = sorted((f, ln, col)
                             for (f, ln), col in site_col.items())
    return out


def _branch_cond_expr(st: ir.Stmt) -> Optional[ir.Expr]:
    if st.kind == "for":
        ci = st.extra.get("cond_index")
        if ci is not None and int(ci) < len(st.exprs):
            return st.exprs[int(ci)]
        return None
    return st.exprs[0] if st.exprs else None


def all_facts(prog: ir.Program) -> dict[str, Rows]:
    """기본 팩트 + SA-08 흐름 분석 결과 팩트."""
    out: dict[str, Rows] = dict(program_facts(prog))
    from re_static import flow          # 지연 임포트 (facts -> flow 단방향)
    fr = flow.analyze(prog)
    for rel, rows in fr.as_facts().items():
        merged = set(out.get(rel, ())) | set(rows)
        out[rel] = sorted(merged)
    return out


# --------------------------------------------------------------------------
# SQLite 저장/적재 (re_common.storage.Store 사용)
# --------------------------------------------------------------------------

def write_facts(store: Any, prog: ir.Program) -> dict[str, int]:
    """팩트를 Store(SQLite)에 테이블로 저장. 반환: 관계별 행 수.

    결정론: 테이블명=관계명, 행은 정렬 후 적재. 재실행 시 DELETE 후 재삽입.
    store 는 re_common.storage.Store 로의 구조적 타이핑(execute/conn).
    """
    rows_map = all_facts(prog)
    counts: dict[str, int] = {}
    for rel, cols in RELATION_SCHEMAS.items():
        # 컬럼명은 따옴표로 감싼다(index 등 SQLite 예약어 방지).
        col_defs = ", ".join(f'"{c}" {sqlite_type(c)}' for c in cols)
        store.execute(f"CREATE TABLE IF NOT EXISTS {rel} ({col_defs})")
        store.execute(f"DELETE FROM {rel}")
        rows = rows_map.get(rel, [])
        if rows:
            ph = ", ".join("?" for _ in cols)
            store.conn.executemany(
                f"INSERT INTO {rel} VALUES ({ph})",
                [tuple(r) for r in rows])
        counts[rel] = len(rows)
    store.conn.commit()
    return counts


def read_facts(store: Any) -> dict[str, Rows]:
    """저장된 팩트 테이블을 관계별 정렬 목록으로 적재 (RDL 입력용)."""
    out: dict[str, Rows] = {}
    names = {r[0] for r in store.query(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    for rel in RELATION_SCHEMAS:
        if rel in names:
            out[rel] = sorted(store.query(f"SELECT * FROM {rel}"))
    return out


def fact_tables() -> list[str]:
    """관계명 목록 (스키마 정의 순, 결정적)."""
    return list(RELATION_SCHEMAS.keys())
