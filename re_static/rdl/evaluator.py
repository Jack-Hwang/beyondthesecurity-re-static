"""SA-07 -- RDL semi-naive 고정점 평가기 (부정 미포함).

평가 전략:
  - 라운드 0: 입력 팩트(EDB) 위에서 모든 규칙을 naive 로 한 번 평가한다.
  - 라운드 k: 직전 라운드에 새로 유도된 튜플(delta)을 정확히 한 원자에
    결합해 규칙을 재평가한다(delta-원자 1개 + 나머지는 전체 관계).
    관계별 증분 인덱스를 유지해 결합 후보를 등가 바인딩으로 좁힌다.
  - 새 튜플이 하나도 없으면 고정점 수렴.
  - 부정(negation)은 미포함(gap 표기) -- 단일 성층이므로 성층화 없이
    수렴한다.

안전 상한: 반복 상한 100회(계약). 상한 도달 시 converged=False 로 정직
보고하고 그까지의 결과(하한 근사)를 반환한다 -- 무한 루프 금지.

결정론: 관계는 집합으로 유지하고 출력은 정렬한다. 임의 순회가 관계 내용에
영향을 주지 않는다(단조성). 같은 입력 -> 같은 출력.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from re_static.rdl.grammar import (
    Atom,
    Cmp,
    Const,
    Program,
    Rule,
    Var,
)

MAX_ITERATIONS = 100

# 관계 튜플: number|int, symbol|str 혼합 -- Any 원소 튜플 별칭.
Row = tuple[Any, ...]
Relation = set[Row]


class RdlError(Exception):
    """의미 오류(미선언 관계·항수 불일치·타입 불일치 등)."""

    def __init__(self, msg: str, line: int = 0, col: int = 0) -> None:
        loc = f"line {line}, column {col}: " if line else ""
        super().__init__(f"{loc}{msg}")
        self.line = line
        self.col = col


@dataclass
class EvalResult:
    relations: dict[str, Relation] = field(default_factory=dict)
    outputs: dict[str, list[Row]] = field(default_factory=dict)
    iterations: int = 0
    converged: bool = True
    notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# 검증
# --------------------------------------------------------------------------

def _const_type(v: Any) -> str:
    return "number" if isinstance(v, int) else "symbol"


def validate(program: Program,
             edb: dict[str, Relation]) -> dict[str, tuple[str, ...]]:
    """선언/규칙 검증 -> 관계 타입 맵. 오류는 RdlError(위치 포함).

    .decl 이 없는 규칙 헤드(순수 유도 관계)는 헤드 원자의 인수 수로 항수를
    정한다. 같은 관계에 서로 다른 항수가 충돌하면 오류다.
    """
    decls: dict[str, tuple[str, ...]] = {}
    for d in program.decls:
        if d.rel in decls:
            raise RdlError(f"관계 '{d.rel}' 중복 선언", d.line, d.col)
        decls[d.rel] = d.types

    arity: dict[str, int] = {}
    for rel, types in decls.items():
        arity[rel] = len(types)
    for rel, rows in edb.items():
        if rows:
            a = len(next(iter(rows)))
            if rel in arity and arity[rel] != a:
                raise RdlError(
                    f"관계 '{rel}' 항수 충돌: 선언 {arity[rel]}, 팩트 {a}")
            arity.setdefault(rel, a)

    for r in program.rules:
        h = r.head
        if h.rel in arity and arity[h.rel] != len(h.args):
            raise RdlError(
                f"원자 '{h.rel}' 항수 불일치: 선언 {arity[h.rel]}, "
                f"헤드 {len(h.args)}", h.line, h.col)
        arity.setdefault(h.rel, len(h.args))

    for r in program.rules:
        for g in r.body:
            if isinstance(g, Atom):
                if g.rel not in arity:
                    if g.rel in edb and edb[g.rel]:
                        arity[g.rel] = len(next(iter(edb[g.rel])))
                    else:
                        raise RdlError(
                            f"알 수 없는 관계 '{g.rel}' (선언도 팩트도 "
                            "없다)", g.line, g.col)
                if len(g.args) != arity[g.rel]:
                    raise RdlError(
                        f"원자 '{g.rel}' 항수 불일치: 선언 {arity[g.rel]}, "
                        f"사용 {len(g.args)}", g.line, g.col)
                for pos, arg in enumerate(g.args):
                    if isinstance(arg, Const):
                        _check_const_type(g, arg, decls, pos, g.rel)
            else:
                for side in (g.left, g.right):
                    if isinstance(side, Const) and not isinstance(
                            side.value, (int, str)):
                        raise RdlError(
                            f"비교 상수 '{side.value}' 는 number|symbol "
                            "만 허용된다", g.line, g.col)

    for o in program.outputs:
        if o.rel not in arity:
            raise RdlError(
                f"알 수 없는 출력 관계 '{o.rel}' (선언도 규칙 헤드도 없다)",
                o.line, o.col)
    return decls


def _check_const_type(node: Any, c: Const,
                      decls: dict[str, tuple[str, ...]],
                      pos: int = -1, rel: str = "") -> None:
    types = decls.get(rel)
    if types and 0 <= pos < len(types):
        want = types[pos]
        got = _const_type(c.value)
        if want != got:
            raise RdlError(
                f"관계 '{rel}' {pos + 1}번째 인수 타입 불일치: 선언 "
                f"'{want}', 상수 '{c.value}' 는 '{got}'",
                node.line, node.col)


# --------------------------------------------------------------------------
# 관계 저장소 + 증분 인덱스
# --------------------------------------------------------------------------

class _DB:
    """EDB+IDB 관계 저장소. 삽입 시 위치별 인덱스를 증분 갱신한다."""

    def __init__(self, facts: dict[str, Relation]) -> None:
        self.full: dict[str, Relation] = dict(facts)
        self._index: dict[str, Optional[list[dict[Any, list[Row]]]]] = {
            rel: None for rel in self.full}

    def _build_index(self, rel: str) -> list[dict[Any, list[Row]]]:
        idx: list[dict[Any, list[Row]]] = []
        for t in self.full[rel]:
            while len(idx) < len(t):
                idx.append({})
            for pos, v in enumerate(t):
                idx[pos].setdefault(v, []).append(t)
        return idx

    def index_of(self, rel: str) -> list[dict[Any, list[Row]]]:
        idx = self._index.get(rel)
        if idx is None:
            idx = self._build_index(rel)
            self._index[rel] = idx
        return idx

    def rows(self, rel: str) -> Relation:
        return self.full.setdefault(rel, set())

    def add(self, rel: str, t: Row) -> None:
        self.full.setdefault(rel, set()).add(t)
        idx = self._index.get(rel)
        if idx is not None:
            while len(idx) < len(t):
                idx.append({})
            for pos, v in enumerate(t):
                idx[pos].setdefault(v, []).append(t)


# --------------------------------------------------------------------------
# 규칙 결합 평가
# --------------------------------------------------------------------------

def _bind_candidates(atom: Atom, source: Relation, env: dict[str, Any],
                     index: Optional[list[dict[Any, list[Row]]]]
                     ) -> Relation:
    """환경 바인딩(상수/등가 변수)으로 원자 후보를 좁힌다."""
    probes: list[tuple[int, Any]] = []
    for pos, a in enumerate(atom.args):
        if isinstance(a, Const):
            probes.append((pos, a.value))
        elif isinstance(a, Var) and a.name != "_" and a.name in env:
            probes.append((pos, env[a.name]))
    if not probes:
        return source
    if index is not None:
        best: Optional[list[Row]] = None
        best_len = 0
        for pos, val in probes:
            lst = index[pos].get(val, []) if pos < len(index) else []
            if best is None or len(lst) < best_len:
                best, best_len = lst, len(lst)
        if not best:
            return set()
        out: Relation = set()
        for t in best:
            if all(t[pos] == val for pos, val in probes):
                out.add(t)
        return out
    out2: Relation = set()
    for t in source:
        if all(t[pos] == val for pos, val in probes):
            out2.add(t)
    return out2


def eval_rule(rule: Rule, db: _DB, delta: Optional[dict[str, Relation]],
              delta_atom: Optional[int], out: Relation) -> None:
    """규칙 1회 결합 평가. delta 가 None 이면 모든 원자를 전체 관계로.

    out: 유도된 튜플 누적(이미 full 에 있으면 제외).
    """
    atoms = [g for g in rule.body if isinstance(g, Atom)]
    cmps = [g for g in rule.body if isinstance(g, Cmp)]
    if not atoms:
        return

    def rec(i: int, env: dict[str, Any]) -> None:
        if i == len(atoms):
            for c in cmps:
                if not _cmp_holds(c, env):
                    return
            head_vals: list[Any] = []
            for a in rule.head.args:
                if isinstance(a, Const):
                    head_vals.append(a.value)
                else:
                    head_vals.append(env[a.name])
            t: Row = tuple(head_vals)
            if t not in db.rows(rule.head.rel) and t not in out:
                out.add(t)
            return
        atom = atoms[i]
        if delta is not None and i == delta_atom:
            source: Relation = delta.get(atom.rel, set())
            index = None              # delta 는 소규모 -- 선형 필터
        else:
            source = db.rows(atom.rel)
            index = db.index_of(atom.rel)
        for t in _bind_candidates(atom, source, env, index):
            env2 = dict(env)
            ok = True
            for pos, a in enumerate(atom.args):
                if isinstance(a, Var) and a.name != "_":
                    if a.name in env2:
                        if env2[a.name] != t[pos]:
                            ok = False
                            break
                    else:
                        env2[a.name] = t[pos]
            if ok:
                rec(i + 1, env2)

    rec(0, {})


def _cmp_holds(c: Cmp, env: dict[str, Any]) -> bool:
    def val(o: Any) -> Any:
        if isinstance(o, Const):
            return o.value
        return env.get(o.name)

    l: Any = val(c.left)
    r: Any = val(c.right)
    if l is None or r is None:
        return False          # 바인딩 없는 변수 비교는 성립하지 않는다
    if isinstance(l, int) != isinstance(r, int):
        # 타입 불일치: ==/!= 는 불일치로, 순서 비교는 미성립으로 처리
        if c.op == "==":
            return False
        if c.op == "!=":
            return True
        return False
    if c.op == "==":
        return bool(l == r)
    if c.op == "!=":
        return bool(l != r)
    if c.op == "<":
        return bool(l < r)
    if c.op == "<=":
        return bool(l <= r)
    if c.op == ">":
        return bool(l > r)
    if c.op == ">=":
        return bool(l >= r)
    return False


# --------------------------------------------------------------------------
# 고정점 평가
# --------------------------------------------------------------------------

def evaluate(program: Program, facts: dict[str, list[Row]],
             max_iterations: int = MAX_ITERATIONS) -> EvalResult:
    """EDB 팩트 위에서 RDL 프로그램을 semi-naive 고정점까지 평가한다.

    facts: 관계명 -> 튜플 목록. 상한 도달 시 converged=False + notes 기록.
    """
    edb: dict[str, Relation] = {rel: {tuple(r) for r in rows}
                                for rel, rows in facts.items()}
    validate(program, edb)
    db = _DB(edb)
    outputs_wanted = [o.rel for o in program.outputs]
    rules = program.rules

    # 라운드 0: naive (delta 없음 -- 전체 관계만으로 평가)
    derived: dict[str, Relation] = {}
    for rule in rules:
        out: Relation = set()
        eval_rule(rule, db, None, None, out)
        new = out - db.rows(rule.head.rel)
        if new:
            derived.setdefault(rule.head.rel, set()).update(new)
    for rel, new in derived.items():
        for t in new:
            db.add(rel, t)
    delta: dict[str, Relation] = derived

    iterations = 0
    converged = True
    notes: list[str] = []
    while any(delta.values()):
        iterations += 1
        if iterations > max_iterations:
            converged = False
            notes.append(
                f"고정점 미수렴: 반복 상한 {max_iterations}회 도달 -- "
                "그까지의 결과(하한 근사)를 반환한다")
            break
        new_delta: dict[str, Relation] = {}
        for rule in rules:
            atoms = [g for g in rule.body if isinstance(g, Atom)]
            for ai in range(len(atoms)):
                d = delta.get(atoms[ai].rel)
                if not d:
                    continue
                delta_out: Relation = set()
                eval_rule(rule, db, {atoms[ai].rel: d}, ai, delta_out)
                new = delta_out - db.rows(rule.head.rel)
                if new:
                    for t in new:
                        db.add(rule.head.rel, t)
                    new_delta.setdefault(rule.head.rel, set()).update(new)
        delta = new_delta

    outputs: dict[str, list[Row]] = {rel: sorted(db.rows(rel))
                                     for rel in outputs_wanted}
    return EvalResult(relations=dict(db.full), outputs=outputs,
                      iterations=iterations, converged=converged,
                      notes=notes)
