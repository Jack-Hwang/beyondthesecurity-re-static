"""SA-04 IR 빌더: tree-sitter CST -> IR(Program/FunctionDecl/CFG).

v0 범위(정직): 함수·파라미터·지역 변수·제어문 구조·호출·초기화 추출.
M2(SA-05/08)에서 팩트·흐름 분석에 필요한 식 구조를 추가했다:
  - assignment_expression(=, += 등), subscript_expression, pointer_expression
    (*역참조/&주소), update_expression(++/__), unary_expression, field_expression,
    conditional_expression, initializer_list, null 노드
  - 선언문의 선언 타입 철자(spelling)와 선언자 목록(init 유무 포함)
  - for문 initializer/condition/update 필드 분리
  - 함수 정의의 소스 파일 귀속(FunctionDecl.file)
gap: 구조체 멤버 타입 해석, 전처리 조건부(#if) 병합, 캐스트 검증 -- 해당
노드는 opaque expr 로 기록하거나(판정 주장 없음) 투과 처리한다(캐스트).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator, Optional

from re_static import ir
from re_static.frontend_ts import ParsedFile, walk


def _pos(node: Any) -> ir.Position:
    return ir.Position(line=node.start_point[0] + 1,
                       column=node.start_point[1])


def _text(node: Any) -> str:
    return str(node.text.decode("utf-8", "replace"))


_DECL_TYPES = {"primitive_type", "sized_type_specifier", "type_identifier",
               "struct_specifier", "enum_specifier", "union_specifier"}


def _expr_of(node: Any) -> Optional[ir.Expr]:
    """CST 노드 -> Expr(kind). 미지원 노드는 kind='opaque'."""
    t = node.type
    if t == "number_literal":
        return ir.Expr(kind="literal", value=_text(node), pos=_pos(node))
    if t == "char_literal":
        return ir.Expr(kind="char", value=_text(node), pos=_pos(node))
    if t == "string_literal":
        return ir.Expr(kind="string", value=_text(node), pos=_pos(node))
    if t == "identifier":
        return ir.Expr(kind="var", name=_text(node), pos=_pos(node))
    if t == "null":
        return ir.Expr(kind="null", value="NULL", pos=_pos(node))
    if t == "call_expression":
        fn = node.child_by_field_name("function")
        args = node.child_by_field_name("arguments")
        kids = []
        if args is not None:
            kids = [_expr_of(a) for a in args.children
                    if a.type not in (",", "(", ")")]
        name = _text(fn) if fn is not None else "?"
        return ir.Expr(kind="call", name=name,
                       children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "binary_expression":
        op_node = node.child_by_field_name("operator")
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        op = _text(op_node) if op_node is not None else "?"
        kids = [_expr_of(c) for c in (left, right) if c is not None]
        return ir.Expr(kind="bin", op=op, children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "assignment_expression":
        op_node = node.child_by_field_name("operator")
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        op = _text(op_node) if op_node is not None else "="
        kids = [_expr_of(c) for c in (left, right) if c is not None]
        return ir.Expr(kind="assign", op=op,
                       children=[k for k in kids if k], pos=_pos(node))
    if t == "pointer_expression":
        op_node = node.child_by_field_name("operator")
        arg = node.child_by_field_name("argument")
        op = _text(op_node) if op_node is not None else "*"
        kind = {"*": "deref", "&": "addr"}.get(op, "un")
        kids = [_expr_of(arg)] if arg is not None else []
        return ir.Expr(kind=kind, op=op, children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "subscript_expression":
        base = node.child_by_field_name("argument")
        idx = node.child_by_field_name("index")
        kids = [_expr_of(c) for c in (base, idx) if c is not None]
        return ir.Expr(kind="index", children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "update_expression":
        op_node = node.child_by_field_name("operator")
        arg = node.child_by_field_name("argument")
        op = _text(op_node) if op_node is not None else "?"
        kids = [_expr_of(arg)] if arg is not None else []
        return ir.Expr(kind="update", op=op, children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "unary_expression":
        op_node = node.child_by_field_name("operator")
        arg = node.child_by_field_name("argument")
        op = _text(op_node) if op_node is not None else "?"
        kids = [_expr_of(arg)] if arg is not None else []
        return ir.Expr(kind="un", op=op, children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "field_expression":
        arg = node.child_by_field_name("argument")
        field = node.child_by_field_name("field")
        kids = [_expr_of(arg)] if arg is not None else []
        return ir.Expr(kind="field", name=_text(field) if field else "?",
                       children=[k for k in kids if k], pos=_pos(node))
    if t == "conditional_expression":
        kids = [_expr_of(c) for c in node.children
                if c.type not in ("?", ":")]
        return ir.Expr(kind="ternary", children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "initializer_list":
        kids = [_expr_of(c) for c in node.children
                if c.type not in ("{", "}", ",")]
        return ir.Expr(kind="init_list", children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "comma_expression":
        kids = [_expr_of(c) for c in node.children if c.type != ","]
        return ir.Expr(kind="comma", children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "cast_expression":
        # 캐스트는 검증 없이 투과(값 식만 통과) -- gap 표기: 캐스트 자체는
        # 타입 주장을 하지 않는다.
        val = node.child_by_field_name("value")
        if val is not None:
            return _expr_of(val)
        return ir.Expr(kind="opaque", pos=_pos(node))
    if t == "parenthesized_expression":
        inner = [c for c in node.children if c.type not in ("(", ")")]
        return _expr_of(inner[0]) if inner else None
    return ir.Expr(kind="opaque", pos=_pos(node))


def _declarator_name(decl_node: Any) -> str:
    """선언자(포인터/배열 래퍼 포함)에서 최초 identifier 이름."""
    if decl_node is None:
        return "?"
    if decl_node.type == "identifier":
        return _text(decl_node)
    for sub in walk(decl_node):
        if sub.type == "identifier":
            return _text(sub)
    return "?"


def _decl_spelling(type_node: Any, declarator_node: Any) -> str:
    """선언 타입 철자: 기본형 + 포인터 깊이 + 배열 크기 (결정적)."""
    base = _text(type_node) if type_node is not None else "?"
    n_ptr = 0
    size = ""
    if declarator_node is not None:
        for sub in walk(declarator_node):
            if sub.type == "pointer_declarator":
                n_ptr += 1
            elif sub.type == "array_declarator":
                sz = sub.child_by_field_name("size")
                size = f"[{_text(sz)}]" if sz is not None else "[]"
    out = base
    if n_ptr:
        out += " " + "*" * n_ptr
    out += size
    return out


def _stmt_of(node: Any) -> Optional[ir.Stmt]:
    t = node.type
    pos = _pos(node)
    if t in ("expression_statement",):
        s = ir.Stmt(kind="expr", pos=pos)
        for ch in node.children:
            if ch.type == ";":
                continue
            e = _expr_of(ch)
            if e:
                s.exprs.append(e)
        return s
    if t in ("declaration", "field_declaration"):
        s = ir.Stmt(kind="decl", pos=pos)
        type_node = node.child_by_field_name("type")
        vars_: list[tuple[str, Optional[ir.Expr], ir.Position]] = []
        for ch in node.children:
            if ch.type == "init_declarator":
                ident = ch.child_by_field_name("declarator")
                val = ch.child_by_field_name("value")
                spelling = _decl_spelling(type_node, ident)
                name = _declarator_name(ident)
                init_e = _expr_of(val) if val is not None else None
                vars_.append((name, init_e, _pos(ch)))
                if init_e is not None:
                    s.exprs.append(ir.Expr(kind="init", name=name,
                                           children=[init_e],
                                           pos=_pos(ch)))
            elif ch.type in ("identifier", "pointer_declarator",
                             "array_declarator", "function_declarator"):
                spelling = _decl_spelling(type_node, ch)
                vars_.append((_declarator_name(ch), None, _pos(ch)))
        s.extra["decl_type_map"] = {name: spelling
                                    for name, _, _ in vars_}
        s.extra["vars"] = vars_
        return s
    if t == "compound_statement":
        s = ir.Stmt(kind="compound", pos=pos)
        s.children = [st for st in (_stmt_of(c) for c in node.children)
                      if st]
        return s
    if t == "if_statement":
        s = ir.Stmt(kind="if", pos=pos)
        cond = node.child_by_field_name("condition")
        if cond is not None:
            for ch in cond.children:
                if ch.type not in ("(", ")"):
                    e = _expr_of(ch)
                    if e:
                        s.exprs.append(e)
        cons = node.child_by_field_name("consequence")
        alt = node.child_by_field_name("alternative")
        if cons is not None:
            cs = _stmt_of(cons)
            s.children.append(cs if cs else ir.Stmt(kind="compound", pos=pos))
        if alt is not None:
            astmt = _stmt_of(alt) if alt.type != "else_clause" else None
            if alt.type == "else_clause":
                for ch in alt.children:
                    if ch.type != "else":
                        astmt = _stmt_of(ch)
                        break
            s.children.append(astmp if (astmp := astmt) else
                              ir.Stmt(kind="compound", pos=pos))
        return s
    if t in ("while_statement", "do_statement"):
        s = ir.Stmt(kind={"while_statement": "while",
                          "do_statement": "do"}[t], pos=pos)
        cond = node.child_by_field_name("condition")
        if cond is not None:
            e = _expr_of(cond)
            if e:
                s.exprs.append(e)
        body = node.child_by_field_name("body")
        if body is not None:
            bs = _stmt_of(body)
            s.children.append(bs if bs else ir.Stmt(kind="compound", pos=pos))
        return s
    if t == "for_statement":
        s = ir.Stmt(kind="for", pos=pos)
        exprs: list[ir.Expr] = []
        init = node.child_by_field_name("initializer")
        if init is not None:
            if init.type == "declaration":
                ds = _stmt_of(init)
                if ds is not None:
                    s.extra["init_decl"] = ds
            elif init.type == "expression_statement":
                for ch in init.children:
                    if ch.type == ";":
                        continue
                    e = _expr_of(ch)
                    if e:
                        exprs.append(e)
            else:
                # 문법 버전에 따라 초기식이 assignment_expression 등
                #裸 식 노드로 직접 오는 경우를 처리한다.
                e = _expr_of(init)
                if e:
                    exprs.append(e)
        cond = node.child_by_field_name("condition")
        if cond is not None:
            e = _expr_of(cond)
            if e:
                s.extra["cond_index"] = len(exprs)
                exprs.append(e)
        update = node.child_by_field_name("update")
        if update is not None:
            e = _expr_of(update)
            if e:
                exprs.append(e)
        s.exprs = exprs
        body = node.child_by_field_name("body")
        if body is not None:
            bs = _stmt_of(body)
            s.children.append(bs if bs else ir.Stmt(kind="compound", pos=pos))
        return s
    if t == "return_statement":
        s = ir.Stmt(kind="return", pos=pos)
        for ch in node.children:
            if ch.type != ";":
                e = _expr_of(ch)
                if e:
                    s.exprs.append(e)
        return s
    if t == "break_statement":
        return ir.Stmt(kind="break", pos=pos)
    if t == "continue_statement":
        return ir.Stmt(kind="continue", pos=pos)
    if t == "goto_statement":
        s = ir.Stmt(kind="goto", pos=pos)
        for ch in node.children:
            if ch.type == "statement_identifier":
                s.label = _text(ch)
        return s
    if t == "labeled_statement":
        s = ir.Stmt(kind="label", pos=pos)
        for ch in node.children:
            if ch.type == "statement_identifier":
                s.label = _text(ch)
                break
        for ch in node.children:
            if ch.type != "statement_identifier" and ch.type != ":":
                inner = _stmt_of(ch)
                if inner:
                    s.children.append(inner)
        return s
    if t in ("switch_statement", "case_statement"):
        s = ir.Stmt(kind="default" if t == "case_statement" and
                    node.child_by_field_name("value") is None else
                    ("switch" if t == "switch_statement" else "case"),
                    pos=pos)
        val = node.child_by_field_name("value")
        if val is not None:
            e = _expr_of(val)
            if e:
                s.exprs.append(e)
        for ch in node.children:
            if ch.type in ("case_statement", "compound_statement",
                           "expression_statement", "declaration",
                           "break_statement", "if_statement"):
                inner = _stmt_of(ch)
                if inner:
                    s.children.append(inner)
        return s
    return None


class _CfgBuilder:
    """구조적 문 -> 기본 블록( docs/cfg.md 의 코드판 )."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.counter = 0
        self.blocks: dict[int, ir.BasicBlock] = {}
        self.cur: int | None = None
        self.labels: dict[str, int] = {}
        self.pending_jumps: list[tuple[Optional[int], str]] = []
        self.loop_stack: list[tuple[int, int]] = []   # (head, exit)

    def new_block(self, tag: str = "b") -> int:
        self.counter += 1
        bid = self.counter
        self.blocks[bid] = ir.BasicBlock(bid=bid)
        return bid

    def link(self, src: int, dst: int, kind: str = "flow") -> None:
        if src is None or dst is None:
            return
        self.cfg_add(src, dst, kind)

    def cfg_add(self, src: int, dst: int, kind: str = "flow") -> None:
        if dst not in self.blocks[src].succs:
            self.blocks[src].succs.append(dst)
        if src not in self.blocks[dst].preds:
            self.blocks[dst].preds.append(src)
        self.blocks[dst] = self.blocks[dst]

    def place(self, stmt: ir.Stmt) -> None:
        if self.cur is None:
            self.cur = self.new_block("dead")
        if stmt.kind == "label":
            bid = self.new_block(f"label_{stmt.label}")
            self.link(self.cur, bid)
            if stmt.label:
                self.labels[stmt.label] = bid
            self.cur = bid
            for ch in stmt.children:
                self.place(ch)
            return
        if stmt.kind == "goto":
            tgt = self.labels.get(stmt.label or "")
            if tgt is None:
                self.pending_jumps.append((self.cur, stmt.label or ""))
            else:
                self.link(self.cur, tgt)
            self.cur = None
            return
        if stmt.kind == "return":
            self.blocks[self.cur].stmts.append(stmt)
            self.cur = None
            return
        if stmt.kind == "break":
            if self.loop_stack:
                self.link(self.cur, self.loop_stack[-1][1])
            self.cur = None
            return
        if stmt.kind == "continue":
            if self.loop_stack:
                self.link(self.cur, self.loop_stack[-1][0])
            self.cur = None
            return
        if stmt.kind == "if":
            cond_bid = self.cur if self.cur is not None else \
                self.new_block("cond")
            self.blocks[cond_bid].stmts.append(stmt)
            then_bid = self.new_block("then")
            self.link(cond_bid, then_bid, "true")
            self.cur = then_bid
            for ch in stmt.children[:1]:
                self.place(ch)
            then_end = self.cur
            else_bid = self.new_block("else")
            self.link(cond_bid, else_bid, "false")
            self.cur = else_bid
            if len(stmt.children) > 1:
                self.place(stmt.children[1])
            else_end = self.cur if self.cur is not None else else_bid
            merge = self.new_block("merge")
            for end in {then_end, else_end}:
                if end is not None:
                    self.link(end, merge)
            self.cur = merge
            return
        if stmt.kind in ("while", "for"):
            head = self.new_block("head")
            exit_bid = self.new_block("exit")
            if self.cur is not None:
                self.link(self.cur, head)
            self.cur = head
            init_decl = stmt.extra.get("init_decl")
            if init_decl is not None:
                self.blocks[head].stmts.append(init_decl)
            self.blocks[head].stmts.append(stmt)
            self.loop_stack.append((head, exit_bid))
            body = self.new_block("body")
            self.link(head, body, "true")
            self.cur = body
            for ch in stmt.children:
                self.place(ch)
            if self.cur is not None:
                self.link(self.cur, head)
            self.link(head, exit_bid, "false")
            self.cur = exit_bid
            self.loop_stack.pop()
            return
        if stmt.kind == "do":
            # 근사(gap 표기): do-while 을 선조건 루프 형태로 정규화한다.
            # 본문 1회 무조건 실행 의미는 v0 CFG 에서 보존되지 않는다.
            head = self.new_block("head")
            exit_bid = self.new_block("exit")
            if self.cur is not None:
                self.link(self.cur, head)
            self.cur = head
            self.blocks[head].stmts.append(stmt)
            self.loop_stack.append((head, exit_bid))
            body = self.new_block("body")
            self.link(head, body, "true")
            self.cur = body
            for ch in stmt.children:
                self.place(ch)
            if self.cur is not None:
                self.link(self.cur, head)
            self.link(head, exit_bid, "false")
            self.cur = exit_bid
            self.loop_stack.pop()
            return
        if stmt.kind == "switch":
            exit_bid = self.new_block("exit")
            saved = self.loop_stack
            self.loop_stack.append((exit_bid, exit_bid))
            if self.cur is not None:
                self.blocks[self.cur].stmts.append(stmt)
            else:
                self.blocks[self.cur or 0] = self.blocks.get(
                    self.cur or 0, ir.BasicBlock(bid=0))
            for ch in stmt.children:
                self.place(ch)
            if self.cur is not None:
                self.link(self.cur, exit_bid)
            self.cur = exit_bid
            self.loop_stack = saved
            return
        if stmt.kind in ("compound",):
            for ch in stmt.children:
                self.place(ch)
            return
        # expr/decl
        self.blocks[self.cur].stmts.append(stmt)


def build_cfg(body: list[ir.Stmt], fn_name: str) -> ir.CFG:
    builder = _CfgBuilder(fn_name)
    entry = builder.new_block("entry")
    builder.cur = entry
    for st in body:
        builder.place(st)
    exit_bid = builder.new_block("exit")
    if builder.cur is not None:
        builder.link(builder.cur, exit_bid)
    else:
        builder.link(entry, exit_bid)
    for from_bid, tgt in builder.pending_jumps:
        real = builder.labels.get(tgt)
        if real is not None and from_bid is not None:
            builder.link(from_bid, real)
    cfg = ir.CFG(entry=entry, exit=exit_bid, blocks=builder.blocks)
    return cfg


def _param_entity(sub: Any) -> ir.Entity:
    ident = None
    for s2 in walk(sub):
        if s2.type == "identifier":
            ident = s2
            break
    pname = _text(ident) if ident is not None else "?"
    type_node = sub.child_by_field_name("type")
    declr = sub.child_by_field_name("declarator")
    spelling = _decl_spelling(type_node, declr)
    return ir.Entity(kind="param", name=pname,
                     pos=_pos(ident) if ident is not None else _pos(sub),
                     type_ref=ir.TypeRef(spelling=spelling))


def _globals_of(root: Any, file_path: str) -> list[ir.Entity]:
    """translation_unit 최상위 변수 선언 (함수 원형 제외)."""
    out: list[ir.Entity] = []
    for node in root.children:
        if node.type != "declaration":
            continue
        type_node = node.child_by_field_name("type")
        for ch in node.children:
            if ch.type in ("init_declarator", "identifier",
                           "pointer_declarator", "array_declarator"):
                declr = (ch.child_by_field_name("declarator")
                         if ch.type == "init_declarator" else ch)
                # 함수 원형(prototype)은 전역 변수가 아니다
                if declr is not None and any(
                        s.type == "function_declarator" for s in walk(declr)):
                    continue
                spelling = _decl_spelling(type_node, declr)
                ent = ir.Entity(kind="global",
                                name=_declarator_name(declr),
                                pos=_pos(ch),
                                type_ref=ir.TypeRef(spelling=spelling))
                ent.extra["file"] = file_path
                out.append(ent)
    return out


def build_program(parsed_files: list[ParsedFile]) -> ir.Program:
    prog = ir.Program()
    for pf in parsed_files:
        src_file = ir.SourceFile(path=str(pf.path),
                                 frontend="treesitter",
                                 notes=list(pf.notes))
        prog.files.append(src_file)
        root = pf.tree.root_node
        prog.globals.extend(_globals_of(root, str(pf.path)))
        for node in walk(root):
            if node.type != "function_definition":
                continue
            decl = node.child_by_field_name("declarator")
            ret = node.child_by_field_name("type")
            name = "?"
            params_node = None
            if decl is not None:
                for sub in walk(decl):
                    if sub.type == "function_declarator":
                        fdecl = sub.child_by_field_name("declarator")
                        if fdecl is not None:
                            for s2 in walk(fdecl):
                                if s2.type == "identifier":
                                    name = _text(s2)
                                    break
                        params_node = sub.child_by_field_name("parameters")
                        break
            ret_type = ir.TypeRef(
                spelling=_text(ret) if ret is not None else "int")
            fn = ir.FunctionDecl(name=name, pos=_pos(node),
                                 return_type=ret_type,
                                 file=str(pf.path))
            if params_node is not None:
                for sub in walk(params_node):
                    if sub.type == "parameter_declaration":
                        ent = _param_entity(sub)
                        # 함수명 자체 identifier 오염 방지
                        if ent.name != name and ent.name != "?":
                            fn.params.append(ent)
            body_node = node.child_by_field_name("body")
            if body_node is not None:
                bs = _stmt_of(body_node)
                fn.body = bs.children if bs and bs.kind == "compound" else \
                    ([bs] if bs else [])
                # 지역 변수 수집(선언문 -- 초기식 유무 무관)
                for st in _iter_stmts(fn.body):
                    if st.kind == "decl":
                        for vname, _init, vpos in st.extra.get("vars", []):
                            spelling = st.extra.get("decl_type_map", {}).get(
                                vname, "?")
                            fn.locals_.append(ir.Entity(
                                kind="var", name=vname, pos=vpos,
                                type_ref=ir.TypeRef(spelling=spelling)))
                fn.cfg = build_cfg(fn.body, name)
            prog.functions.append(fn)
            # 호출 그래프
            for st in _iter_stmts(fn.body):
                for e in st.exprs:
                    _collect_calls(fn.name, e, prog.call_graph)
    return prog


def _iter_stmts(stmts: list[ir.Stmt]) -> Iterator[ir.Stmt]:
    for st in stmts:
        yield st
        init_decl = st.extra.get("init_decl")
        if init_decl is not None:
            yield init_decl
            for c in _iter_stmts(init_decl.children):
                yield c
        for ch in _iter_stmts(st.children):
            yield ch


def _collect_calls(caller: str, e: ir.Expr, cg: ir.CallGraph) -> None:
    if e.kind == "call" and e.name:
        cg.calls.append((caller, e.name, e.pos or ir.Position(0, 0)))
    for ch in e.children:
        _collect_calls(caller, ch, cg)
