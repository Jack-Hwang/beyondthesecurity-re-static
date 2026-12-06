"""M2 -- 5종 흐름 룰(RDL-001~005): CST(tree-sitter) 직접 순회.

RDL 엔진(facts/rdl/flow)에 의존하지 않고 독립 동작한다(계약). 등록은
checkers.checker 데코레이터를 쓰며 min_level="L2"(levels.py 의 flow_rdl
계약)로 흐름 룰 레벨 게이트를 건다.

결정론 계약: 순회는 children 순(깊이 우선), 발견 순서 = 소스 순서.
시간·난수·환경 의존 없음 -- 같은 입력은 같은 findings.

종료 보장 계약: 상승 루프(괄호 전개, declarator 사슬)는 전부 MAX_ITER(100)
반복 상한을 둔다. 트리 순회는 유한 CST 위의 단일 패스라 재귀 함수·자기
호출 그래프와 무관하게 항상 종료한다.

v0 정밀도 한계(정직 기록 -- 경로 민감도는 L4 기능):
  - RDL-001: 함수 내 역참조 위치보다 '앞선' NULL 비교(==, !=), 논리 부정
    (!), 진위 조건이 그 변수에 있으면 체크된 것으로 본다. 분기별 도달
    가능성은 검사하지 않는다.
  - RDL-003: 함수 몸통을 단일 스코프로 본다(블록 스코프/섀도잉 미반영).
    매개변수 초기값·전역 변수는 추적 대상이 아니다. 복합 대입(+=)과
    증감(++)은 읽기로만 본다. 자기 대입(x = x)은 RDL-004 가 전담한다.
  - RDL-004/005: 좌변·우변 정규화 텍스트가 같고 부작용(호출·증감·대입)
    이 없는 경우만 본다.
"""
from __future__ import annotations

from typing import Any, Iterator

from re_static import sarif
from re_static.checkers import CheckerContext, checker
from re_static.frontend_ts import walk

MAX_ITER = 100  # 반복 상한 -- 모든 상승 루프의 종료 보장(R3_63 M2 계약)

_WRITE_OPS = {"="}  # 순수 쓰기(읽기 없는 저장)
_READWRITE_OPS = {"+=", "-=", "*=", "/=", "%=", "<<=", ">>=", "&=", "|=", "^="}
_CMP_OPS = {"==", "!="}
_NULL_NODE_TYPES = {"null"}  # NULL 리터럴의 tree-sitter-c 노드 타입


def _text(node) -> str:
    return node.text.decode("utf-8", "replace")


def _norm(node) -> str:
    """식 정규화 텍스트(공백 제거) -- 좌변/우변 동일성 판정용."""
    return "".join(_text(node).split())


def _mk(rule_id: str, ctx: CheckerContext, node, msg: str,
        severity: str = "warning") -> sarif.Finding:
    return sarif.Finding(
        rule_id=rule_id, file=ctx.rel_path,
        start_line=node.start_point[0] + 1, start_column=node.start_point[1],
        message=msg, severity=severity)


def _functions(ctx: CheckerContext) -> list[Any]:
    return [n for n in ctx.walk() if n.type == "function_definition"]


def _body(fn):
    return fn.child_by_field_name("body")


def _unparen(node):
    """괄호 식을 벗긴다. 상한 MAX_ITER -- 이상 트리에서도 종료 보장."""
    for _ in range(MAX_ITER):
        if node is None or node.type != "parenthesized_expression":
            return node
        named = node.named_children
        if not named:
            return node
        node = named[0]
    return node


def _const_int(node) -> int | None:
    """number_literal -> 정수값. 판단 불가(접미사 등)면 None."""
    if node is None or node.type != "number_literal":
        return None
    try:
        return int(_text(node), 0)
    except ValueError:
        return None


def _const_truth(node) -> bool | None:
    """상수 조건의 진리값. 판단 불가면 None(동적 조건)."""
    node = _unparen(node)
    v = _const_int(node)
    if v is not None:
        return v != 0
    if node is not None and node.type == "unary_expression":
        op = node.child_by_field_name("operator")
        if op is not None and _text(op) == "!":
            inner = _const_truth(node.child_by_field_name("argument"))
            if inner is not None:
                return not inner
    return None


def _decl_base_name(declarator) -> str | None:
    """declarator 사슬(pointer/array)에서 최하위 변수 이름."""
    node = declarator
    for _ in range(MAX_ITER):
        if node is None:
            return None
        if node.type == "identifier":
            return _text(node)
        nxt = node.child_by_field_name("declarator")
        if nxt is None:
            for ch in node.children:
                if ch.type == "identifier":
                    return _text(ch)
            return None
        node = nxt
    return None


def _has_side_effect(node) -> bool:
    """호출·증감·대입 포함 여부 -- RDL-004/005 동일 텍스트 판정 가드."""
    for n in walk(node):
        if n.type in ("call_expression", "update_expression",
                      "assignment_expression"):
            return True
    return False


# ---------------------------------------------------------------------------
# RDL-001 -- null dereference without check
# ---------------------------------------------------------------------------

def _deref_sites(body) -> Iterator[tuple[Any, str]]:
    """역참조 위치 (*p, p->f, p[i]) -> (노드, 기저 변수 이름)."""
    seen: set[tuple[str, int]] = set()
    for node in walk(body):
        arg = None
        if node.type == "pointer_expression":
            op = node.child_by_field_name("operator")
            if op is not None and _text(op) == "*":
                arg = node.child_by_field_name("argument")
        elif node.type == "field_expression":
            op = node.child_by_field_name("operator")
            if op is not None and _text(op) == "->":
                arg = node.child_by_field_name("argument")
        elif node.type == "subscript_expression":
            arg = node.child_by_field_name("argument")
        # p->n->v 처럼 -> 사슬이면 기저 identifier 까지 내려간다(상한 보장)
        for _ in range(MAX_ITER):
            if arg is None or arg.type == "identifier":
                break
            nxt = arg.child_by_field_name("argument")
            if nxt is None:
                arg = None
                break
            arg = nxt
        if arg is None or arg.type != "identifier":
            continue
        key = (_text(arg), node.start_byte)
        if key not in seen:
            seen.add(key)
            yield node, key[0]


def _null_checks(body) -> list[tuple[int, str]]:
    """NULL 체크 위치 -> [(위치 바이트, 변수 이름)]. 결정적(순회 순)."""
    checks: list[tuple[int, str]] = []
    for node in walk(body):
        if node.type == "binary_expression":
            op = node.child_by_field_name("operator")
            if op is None or _text(op) not in _CMP_OPS:
                continue
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            for var_side, null_side in ((left, right), (right, left)):
                if var_side is None or null_side is None:
                    continue
                is_null = null_side.type in _NULL_NODE_TYPES or \
                    _const_int(null_side) == 0
                if is_null and var_side.type == "identifier":
                    checks.append((node.start_byte, _text(var_side)))
        elif node.type == "unary_expression":
            op = node.child_by_field_name("operator")
            if op is None or _text(op) != "!":
                continue
            arg = _unparen(node.child_by_field_name("argument"))
            if arg is not None and arg.type == "identifier":
                checks.append((node.start_byte, _text(arg)))
        elif node.type in ("if_statement", "while_statement",
                           "do_statement", "switch_statement"):
            cond = _unparen(node.child_by_field_name("condition"))
            if cond is not None and cond.type == "identifier":
                checks.append((node.start_byte, _text(cond)))
        elif node.type == "for_statement":
            cond = node.child_by_field_name("condition")
            if cond is not None and cond.type == "identifier":
                checks.append((node.start_byte, _text(cond)))
    return checks


@checker("RDL-001", "null dereference without check", min_level="L2")
def null_check_before_use(ctx: CheckerContext):
    for fn in _functions(ctx):
        body = _body(fn)
        if body is None:
            continue
        checks = _null_checks(body)
        for node, var in _deref_sites(body):
            covered = any(cvar == var and cpos < node.start_byte
                          for cpos, cvar in checks)
            if covered:
                continue
            yield _mk("RDL-001", ctx, node,
                      f"pointer '{var}' dereferenced without NULL check")


# ---------------------------------------------------------------------------
# RDL-002 -- const branch unreachable
# ---------------------------------------------------------------------------

@checker("RDL-002", "const branch unreachable", min_level="L2")
def const_branch_unreachable(ctx: CheckerContext):
    for fn in _functions(ctx):
        body = _body(fn)
        if body is None:
            continue
        for node in walk(body):
            if node.type == "if_statement":
                truth = _const_truth(node.child_by_field_name("condition"))
                consequence = node.child_by_field_name("consequence")
                alternative = node.child_by_field_name("alternative")
                if truth is False and consequence is not None:
                    yield _mk("RDL-002", ctx, consequence,
                              "unreachable branch: if condition is "
                              "constant 0 -- then-branch never runs")
                elif truth is True and alternative is not None:
                    yield _mk("RDL-002", ctx, alternative,
                              "unreachable branch: if condition is "
                              "constant non-zero -- else-branch never runs")
            elif node.type == "while_statement":
                truth = _const_truth(node.child_by_field_name("condition"))
                loop_body = node.child_by_field_name("body")
                if truth is False and loop_body is not None:
                    yield _mk("RDL-002", ctx, loop_body,
                              "unreachable loop body: while condition is "
                              "constant 0")


# ---------------------------------------------------------------------------
# RDL-003 -- dead store (assigned but never used)
# ---------------------------------------------------------------------------

def _events(root) -> Iterator[tuple[str, str, Any]]:
    """함수 몸통의 읽기/쓰기 이벤트를 소스 순으로 산출.

    kind: 'read' | 'write'. 대입은 '우변 읽기 -> 쓰기' 순서(C 의미론).
    """
    def rec(node):
        t = node.type
        if t == "init_declarator":
            value = node.child_by_field_name("value")
            if value is not None:
                yield from rec(value)
            decl = node.child_by_field_name("declarator")
            name = _decl_base_name(decl) if decl is not None else None
            if name:
                yield "write", name, node
            return
        if t == "declaration":
            for ch in node.children:
                if ch.type == "init_declarator":
                    yield from rec(ch)
            return
        if t == "assignment_expression":
            op = node.child_by_field_name("operator")
            op_text = _text(op) if op is not None else ""
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if op_text in _WRITE_OPS:
                if right is not None:
                    yield from rec(right)
                if left is not None and left.type == "identifier":
                    lname = _text(left)
                    rname = _text(right) if right is not None else ""
                    if lname == rname:
                        # 자기 대입(x = x)의 쓰기는 RDL-004 전담 -- 읽기만 기록
                        yield "read", lname, node
                    else:
                        yield "write", lname, node
                elif left is not None:
                    yield from rec(left)  # 첨자/멤버 좌변: 주소 계산 읽기만
            elif op_text in _READWRITE_OPS:
                if left is not None and left.type == "identifier":
                    yield "read", _text(left), node
                elif left is not None:
                    yield from rec(left)
                if right is not None:
                    yield from rec(right)
            else:
                for ch in node.children:
                    yield from rec(ch)
            return
        if t == "update_expression":
            arg = node.child_by_field_name("argument")
            if arg is not None:
                if arg.type == "identifier":
                    yield "read", _text(arg), node
                else:
                    yield from rec(arg)
            return
        if t == "call_expression":
            fn = node.child_by_field_name("function")
            if fn is not None and fn.type != "identifier":
                yield from rec(fn)  # 함수 포인터 식의 읽기
            args = node.child_by_field_name("arguments")
            if args is not None:
                for ch in args.children:
                    if ch.type not in ("(", ")", ","):
                        yield from rec(ch)
            return
        if t == "sizeof_expression":
            return  # sizeof 피연산자는 평가되지 않는다(C 표준) -- 읽기 아님
        if t == "identifier":
            yield "read", _text(node), node
            return
        for ch in node.children:
            if ch.type in (";", ",", "(", ")"):
                continue
            yield from rec(ch)

    yield from rec(root)


@checker("RDL-003", "dead store (assigned but never used)", min_level="L2")
def dead_store(ctx: CheckerContext):
    for fn in _functions(ctx):
        body = _body(fn)
        if body is None:
            continue
        pending: dict[str, tuple[int, str, Any]] = {}
        hits: list[tuple[int, str, Any]] = []
        for kind, var, node in _events(body):
            if kind == "read":
                pending.pop(var, None)
            else:
                if var in pending:
                    hits.append(pending[var])
                pending[var] = (node.start_byte, var, node)
        # 스코프 종료까지 읽힌 적 없는 마지막 쓰기(소스 순 정렬 -- 결정론)
        hits.extend(sorted(pending.values(), key=lambda t: t[0]))
        for _, var, node in hits:
            yield _mk("RDL-003", ctx, node,
                      f"dead store: '{var}' assigned but never used")


# ---------------------------------------------------------------------------
# RDL-004 -- self assignment (x = x)
# ---------------------------------------------------------------------------

@checker("RDL-004", "self assignment (x = x)", min_level="L2")
def self_assign(ctx: CheckerContext):
    for fn in _functions(ctx):
        body = _body(fn)
        if body is None:
            continue
        for node in walk(body):
            if node.type != "assignment_expression":
                continue
            op = node.child_by_field_name("operator")
            if op is None or _text(op) != "=":
                continue
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if left is None or right is None:
                continue
            norm = _norm(left)
            if not norm or norm != _norm(right):
                continue
            if _has_side_effect(left) or _has_side_effect(right):
                continue
            yield _mk("RDL-004", ctx, node,
                      f"self assignment: '{norm} = {norm}'")


# ---------------------------------------------------------------------------
# RDL-005 -- suspicious comparison (x == x, x != x)
# ---------------------------------------------------------------------------

@checker("RDL-005", "suspicious comparison (x == x, x != x)", min_level="L2")
def suspicious_comparison(ctx: CheckerContext):
    for fn in _functions(ctx):
        body = _body(fn)
        if body is None:
            continue
        for node in walk(body):
            if node.type != "binary_expression":
                continue
            op = node.child_by_field_name("operator")
            if op is None or _text(op) not in _CMP_OPS:
                continue
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if left is None or right is None:
                continue
            norm = _norm(left)
            if not norm or norm != _norm(right):
                continue
            if _has_side_effect(left) or _has_side_effect(right):
                continue
            verdict = "true" if _text(op) == "==" else "false"
            yield _mk("RDL-005", ctx, node,
                      f"suspicious comparison: '{norm} {_text(op)} {norm}' "
                      f"is always {verdict}")
