"""SA-04 -- IR: dataclass 세트 + CFG/CallGraph (R3_63 M1 계약).

SourceFile·Position·Entity(kind)·TypeRef·Expr(kind)·Stmt(kind)·
FunctionDecl·CFG(BasicBlock·Edge)·CallGraph·Program.

CFG 구성 알고리즘(docs/cfg.md 의 코드판):
  1) 구조적 문(if/else, while, for, do-while)은 진입·종료 블록을 만들어
     하위 문을 재귀 배치한다.
  2) short-circuit(&&, ||)는 조건 서브식마다 평가 블록 라벨을 나눈다(v0:
     라벨 기록만, 도메인 연결은 L2 흐름 분석에서 소비).
  3) break/continue는 현재 블록을 닫고 루프의 exit/head 블록으로 점프
     엣지를 남긴다(순방향 구성). goto/라벨은 라벨 블록을 선점록하고
     walk 종료 후 점프를 해소한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class Position:
    line: int      # 1-based (소스 좌표만 저장 -- R2_31a §10 규칙 이식)
    column: int    # 0-based


@dataclass
class SourceFile:
    path: str
    frontend: str = "treesitter"
    notes: list[str] = field(default_factory=list)


@dataclass
class Entity:
    kind: str          # function | param | var | global | label
    name: str
    pos: Position
    type_ref: "TypeRef | None" = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class TypeRef:
    spelling: str


@dataclass
class Expr:
    # kind: literal|char|string|var|null|call|bin|assign|un|deref|addr|
    #       index|update|field|ternary|init_list|init|opaque
    kind: str
    op: str | None = None
    children: list["Expr"] = field(default_factory=list)
    value: str | None = None
    name: str | None = None
    pos: Position | None = None


@dataclass
class Stmt:
    kind: str                      # expr|decl|if|while|for|do|return|break|continue|goto|label|switch|case|default|compound
    exprs: list[Expr] = field(default_factory=list)
    children: list["Stmt"] = field(default_factory=list)
    pos: Position | None = None
    label: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class FunctionDecl:
    name: str
    pos: Position
    return_type: TypeRef
    file: str = ""                 # 정의된 소스 파일 경로 (M2 팩트 귀속용)
    params: list[Entity] = field(default_factory=list)
    locals_: list[Entity] = field(default_factory=list)
    body: list[Stmt] = field(default_factory=list)
    cfg: "CFG | None" = None


@dataclass
class BasicBlock:
    bid: int
    stmts: list[Stmt] = field(default_factory=list)
    succs: list[int] = field(default_factory=list)
    preds: list[int] = field(default_factory=list)
    label: str | None = None       # short-circuit/라벨 라벨 기록


@dataclass
class Edge:
    src: int
    dst: int
    kind: str = "flow"             # flow|true|false|jump


@dataclass
class CFG:
    entry: int
    exit: int
    blocks: dict[int, BasicBlock] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)

    def add_edge(self, src: int, dst: int, kind: str = "flow") -> None:
        if dst not in self.blocks[src].succs:
            self.blocks[src].succs.append(dst)
        if src not in self.blocks[dst].preds:
            self.blocks[dst].preds.append(src)
        self.edges.append(Edge(src, dst, kind))


@dataclass
class CallGraph:
    calls: list[tuple[str, str, Position]] = field(default_factory=list)
    # (caller, callee, call site)


@dataclass
class Program:
    files: list[SourceFile] = field(default_factory=list)
    functions: list[FunctionDecl] = field(default_factory=list)
    globals: list[Entity] = field(default_factory=list)
    call_graph: CallGraph = field(default_factory=CallGraph)
