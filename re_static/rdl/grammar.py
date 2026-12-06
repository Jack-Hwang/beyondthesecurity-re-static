"""SA-07 -- RDL(re-Datalog) 문법(EBNF) + 재귀 하강 파서.

자체 Datalog 방언. MathWorks/상용 도구 원문과 무관한 clean-room 구현.

문법 (EBNF):

    program     = { directive } ;
    directive   = decl | output | rule ;
    decl        = ".decl" IDENT "(" [ typed_arg { "," typed_arg } ] ")" ;
    typed_arg   = type ;
    type        = "symbol" | "number" ;
    output      = ".output" IDENT ;
    rule        = atom ":-" body "." ;
    body        = goal { "," goal } ;
    goal        = atom | comparison ;
    atom        = IDENT "(" [ arg { "," arg } ] ")" ;
    arg         = IDENT | NUMBER | STRING | "_" ;
    comparison  = operand cmp_op operand ;
    cmp_op      = "==" | "!=" | "<" | "<=" | ">" | ">=" ;
    operand     = IDENT | NUMBER | STRING ;
    NUMBER      = [ "-" ] digit { digit } ;
    STRING      = '"' { 문자 | '\\"' | "\\\\" } '"' ;
    IDENT       = ( letter | "_" ) { letter | digit | "_" } ;
    comment     = ( "//" | "#" ) { 줄 끝 제외 모든 문자 } ;

의미 규칙:
  - 콤마(,) = AND. 부정(negation)은 문법에 없다(gap 표기: M3+ 과제).
  - "_" 는 익명 변수(헤드와 비교식에는 사용 금지).
  - 재귀 규칙 허용(평가는 semi-naive 고정점 -- evaluator 참조).
  - 비교식은 필터이며, var == 상수 는 변수 바인딩으로도 동작한다.

파서 오류는 RdlSyntaxError 로 줄(line, 1-based)·열(column, 1-based)을
사람이 읽을 수 있는 형태로 보고한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Union


class RdlSyntaxError(Exception):
    """문법 오류 -- 줄·열 포함 사람이 읽을 수 있는 메시지."""

    def __init__(self, msg: str, line: int, col: int) -> None:
        super().__init__(f"line {line}, column {col}: {msg}")
        self.line = line
        self.col = col
        self.detail = msg


# --------------------------------------------------------------------------
# 토큰
# --------------------------------------------------------------------------

_KIND_KEYWORD = "keyword"     # .decl .output symbol number
_KIND_IDENT = "ident"
_KIND_NUMBER = "number"
_KIND_STRING = "string"
_KIND_OP = "op"               # == != < <= > >= :- . , ( )
_KIND_EOF = "eof"


@dataclass
class Token:
    kind: str
    value: str
    line: int
    col: int


_IDENT_START = set("abcdefghijklmnopqrstuvwxyz"
                   "ABCDEFGHIJKLMNOPQRSTUVWXYZ_")
_IDENT_CHARS = _IDENT_START | set("0123456789")
_DIGITS = set("0123456789")


def tokenize(text: str) -> list[Token]:
    """원문 -> 토큰 목록. 주석(//, #)과 공백은 건너뛴다."""
    toks: list[Token] = []
    i = 0
    line = 1
    col = 1
    n = len(text)

    def advance(k: int = 1) -> None:
        nonlocal i, line, col
        for _ in range(k):
            if i < n and text[i] == "\n":
                line += 1
                col = 1
            else:
                col += 1
            i += 1

    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            advance()
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                advance()
            continue
        if ch == "#":
            while i < n and text[i] != "\n":
                advance()
            continue
        start_line, start_col = line, col
        if ch == '"':
            advance()
            buf = []
            closed = False
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    buf.append({"n": "\n", "t": "\t", '"': '"',
                                "\\": "\\"}.get(nxt, nxt))
                    advance(2)
                    continue
                if c == '"':
                    advance()
                    closed = True
                    break
                buf.append(c)
                advance()
            if not closed:
                raise RdlSyntaxError("문자열이 닫히지 않았다", start_line,
                                     start_col)
            toks.append(Token(_KIND_STRING, "".join(buf), start_line,
                              start_col))
            continue
        if ch in _DIGITS or (ch == "-" and i + 1 < n
                             and text[i + 1] in _DIGITS):
            j = i
            if ch == "-":
                advance()
            while i < n and text[i] in _DIGITS:
                advance()
            toks.append(Token(_KIND_NUMBER, text[j:i], start_line, start_col))
            continue
        if ch in _IDENT_START:
            j = i
            while i < n and text[i] in _IDENT_CHARS:
                advance()
            val = text[j:i]
            kind = _KIND_KEYWORD if val in (".decl", ".output", "symbol",
                                            "number") else _KIND_IDENT
            # .decl/.output 은 '.' 뒤에 붙는 형태라 별도 처리 필요:
            # 여기서는 ident 로 읽힌 "decl" 을 아래에서 조합한다.
            toks.append(Token(kind, val, start_line, start_col))
            continue
        if ch == "." and i + 1 < n and _IDENT_START & {text[i + 1]}:
            # 지시어 접두 (.decl / .output)
            j = i
            advance()
            while i < n and text[i] in _IDENT_CHARS:
                advance()
            val = text[j:i]           # 예: ".decl"
            toks.append(Token(_KIND_KEYWORD, val, start_line, start_col))
            continue
        if ch in "==!<>":
            two = text[i:i + 2]
            if two in ("==", "!=", "<=", ">="):
                toks.append(Token(_KIND_OP, two, line, col))
                advance(2)
                continue
            if ch in "<>":
                toks.append(Token(_KIND_OP, ch, line, col))
                advance()
                continue
            raise RdlSyntaxError(
                f"예상치 못한 문자 '{ch}' (단독 '{ch}' 는 연산자가 아니다)",
                line, col)
        if ch in (",", "(", ")", "."):
            toks.append(Token(_KIND_OP, ch, line, col))
            advance()
            continue
        if ch == ":" and i + 1 < n and text[i + 1] == "-":
            toks.append(Token(_KIND_OP, ":-", line, col))
            advance(2)
            continue
        raise RdlSyntaxError(f"알 수 없는 문자 '{ch}'", line, col)
    toks.append(Token(_KIND_EOF, "", line, col))
    return toks


# --------------------------------------------------------------------------
# AST
# --------------------------------------------------------------------------

@dataclass
class Var:
    name: str
    line: int = 0
    col: int = 0


@dataclass
class Const:
    value: Union[str, int]
    line: int = 0
    col: int = 0


Operand = Union[Var, Const]


@dataclass
class Atom:
    rel: str
    args: tuple[Operand, ...]
    line: int = 0
    col: int = 0


@dataclass
class Cmp:
    left: Operand
    op: str
    right: Operand
    line: int = 0
    col: int = 0


Goal = Union[Atom, Cmp]


@dataclass
class Decl:
    rel: str
    types: tuple[str, ...]
    line: int = 0
    col: int = 0


@dataclass
class Output:
    rel: str
    line: int = 0
    col: int = 0


@dataclass
class Rule:
    head: Atom
    body: list[Goal] = field(default_factory=list)
    line: int = 0
    col: int = 0


@dataclass
class Program:
    decls: list[Decl] = field(default_factory=list)
    outputs: list[Output] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)


# --------------------------------------------------------------------------
# 재귀 하강 파서
# --------------------------------------------------------------------------

class Parser:
    def __init__(self, text: str) -> None:
        self.toks = tokenize(text)
        self.pos = 0

    def peek(self) -> Token:
        return self.toks[self.pos]

    def next(self) -> Token:
        t = self.toks[self.pos]
        if t.kind != _KIND_EOF:
            self.pos += 1
        return t

    def expect_op(self, val: str) -> Token:
        t = self.peek()
        if t.kind == _KIND_EOF:
            raise RdlSyntaxError(f"'{val}' 이 필요한데 입력이 끝났다",
                                 t.line, t.col)
        if t.kind != _KIND_OP or t.value != val:
            raise RdlSyntaxError(f"'{val}' 이 필요하지만 '{t.value or '입력 끝'}' "
                                 f"을 발견했다", t.line, t.col)
        return self.next()

    def error(self, msg: str, tok: Optional[Token] = None) -> RdlSyntaxError:
        t = tok or self.peek()
        shown = t.value if t.kind != _KIND_EOF else "입력 끝"
        return RdlSyntaxError(f"{msg} (발견: '{shown}')", t.line, t.col)

    # program = { directive }
    def parse_program(self) -> Program:
        prog = Program()
        while self.peek().kind != _KIND_EOF:
            t = self.peek()
            if t.kind == _KIND_KEYWORD and t.value == ".decl":
                prog.decls.append(self.parse_decl())
            elif t.kind == _KIND_KEYWORD and t.value == ".output":
                prog.outputs.append(self.parse_output())
            elif t.kind == _KIND_IDENT:
                prog.rules.append(self.parse_rule())
            else:
                raise self.error("지시어(.decl/.output)나 규칙이 필요하다")
        return prog

    # decl = ".decl" IDENT "(" [ typed_arg { "," typed_arg } ] ")"
    def parse_decl(self) -> Decl:
        kw = self.next()                       # .decl
        name = self.next()
        if name.kind != _KIND_IDENT:
            raise self.error(".decl 뒤에는 관계 이름이 필요하다", name)
        self.expect_op("(")
        types: list[str] = []
        if not (self.peek().kind == _KIND_OP and self.peek().value == ")"):
            while True:
                t = self.next()
                if t.kind == _KIND_KEYWORD and t.value in ("symbol", "number"):
                    types.append(t.value)
                elif t.kind == _KIND_EOF:
                    raise RdlSyntaxError(
                        "타입(symbol|number)이 필요한데 입력이 끝났다",
                        t.line, t.col)
                else:
                    raise self.error(
                        "타입은 symbol 또는 number 여야 한다", t)
                if self.peek().kind == _KIND_OP and self.peek().value == ",":
                    self.next()
                    continue
                break
        self.expect_op(")")
        return Decl(rel=name.value, types=tuple(types),
                    line=kw.line, col=kw.col)

    # output = ".output" IDENT
    def parse_output(self) -> Output:
        kw = self.next()
        name = self.next()
        if name.kind != _KIND_IDENT:
            raise self.error(".output 뒤에는 관계 이름이 필요하다", name)
        return Output(rel=name.value, line=kw.line, col=kw.col)

    # rule = atom ":-" body "."
    def parse_rule(self) -> Rule:
        head = self.parse_atom()
        self.expect_op(":-")
        body: list[Goal] = []
        while True:
            body.append(self.parse_goal())
            t = self.peek()
            if t.kind == _KIND_OP and t.value == ",":
                self.next()
                continue
            break
        self.expect_op(".")
        _check_rule_shape(head, body)
        return Rule(head=head, body=body, line=head.line, col=head.col)

    # goal = atom | comparison
    def parse_goal(self) -> Goal:
        t = self.peek()
        if t.kind != _KIND_IDENT:
            raise self.error("몸체 목표는 원자 또는 비교식이어야 한다")
        nxt = self.toks[self.pos + 1] if self.pos + 1 < len(self.toks) \
            else self.toks[-1]
        if nxt.kind == _KIND_OP and nxt.value == "(":
            return self.parse_atom()
        # comparison = operand cmp_op operand
        left = self.parse_operand()
        op = self.next()
        if op.kind == _KIND_EOF:
            raise RdlSyntaxError("비교 연산자가 필요한데 입력이 끝났다",
                                 op.line, op.col)
        if op.kind != _KIND_OP or op.value not in ("==", "!=", "<", "<=",
                                                   ">", ">="):
            raise self.error("비교 연산자(==, !=, <, <=, >, >=)가 필요하다",
                             op)
        right = self.parse_operand()
        for side in (left, right):
            if isinstance(side, Var) and side.name == "_":
                raise RdlSyntaxError("비교식에 '_' 는 쓸 수 없다",
                                     side.line, side.col)
        return Cmp(left=left, op=op.value, right=right,
                   line=op.line, col=op.col)

    def parse_operand(self) -> Operand:
        t = self.next()
        if t.kind == _KIND_IDENT:
            return Var(name=t.value, line=t.line, col=t.col)
        if t.kind == _KIND_NUMBER:
            return Const(value=int(t.value), line=t.line, col=t.col)
        if t.kind == _KIND_STRING:
            return Const(value=t.value, line=t.line, col=t.col)
        if t.kind == _KIND_EOF:
            raise RdlSyntaxError("피연산자가 필요한데 입력이 끝났다",
                                 t.line, t.col)
        raise self.error("피연산자(변수/숫자/문자열)가 필요하다", t)

    # atom = IDENT "(" [ arg { "," arg } ] ")"
    def parse_atom(self) -> Atom:
        t = self.next()
        if t.kind != _KIND_IDENT:
            raise self.error("관계 이름(식별자)이 필요하다", t)
        self.expect_op("(")
        args: list[Operand] = []
        if not (self.peek().kind == _KIND_OP and self.peek().value == ")"):
            while True:
                tok = self.peek()
                if tok.kind == _KIND_IDENT and tok.value == "_":
                    self.next()
                    args.append(Var(name="_", line=tok.line, col=tok.col))
                elif tok.kind in (_KIND_IDENT, _KIND_NUMBER, _KIND_STRING):
                    args.append(self.parse_operand())
                elif tok.kind == _KIND_EOF:
                    raise RdlSyntaxError(
                        f"원자 '{t.value}' 의 인수 뒤에 ')' 가 필요한데 "
                        "입력이 끝났다", tok.line, tok.col)
                else:
                    raise self.error(
                        f"원자 '{t.value}' 의 인수가 필요하다", tok)
                comma = self.peek()
                if comma.kind == _KIND_OP and comma.value == ",":
                    self.next()
                    continue
                break
        self.expect_op(")")
        return Atom(rel=t.value, args=tuple(args), line=t.line, col=t.col)


def _check_rule_shape(head: Atom, body: list[Goal]) -> None:
    """구조 검증: 헤드 변수 안전성(safety)과 '_' 사용 금지."""
    for a in head.args:
        if isinstance(a, Var) and a.name == "_":
            raise RdlSyntaxError("헤드에 '_' 는 쓸 수 없다", a.line, a.col)
    body_vars: set[str] = set()
    for g in body:
        if isinstance(g, Atom):
            for a in g.args:
                if isinstance(a, Var) and a.name != "_":
                    body_vars.add(a.name)
    for idx, a in enumerate(head.args):
        if isinstance(a, Var) and a.name not in body_vars:
            raise RdlSyntaxError(
                f"안전성 위반: 헤드 변수 '{a.name}' 이 몸체 원자에 없다 "
                f"(헤드 {idx}번째 인수)", a.line, a.col)


def parse_program(text: str) -> Program:
    """RDL 원문 -> Program AST. 문법 오류는 RdlSyntaxError(줄·열)."""
    return Parser(text).parse_program()
