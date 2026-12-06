"""SA-04 IR 빌더: tree-sitter CST -> IR(Program/FunctionDecl/CFG).

v0 범위(정직): 함수·파라미터·지역 변수·제어문 구조·호출·초기화 추출.
구조체/공용체 멤버 접근·전처리 조건부(#if) 분기 병합은 gap -- 해당 노드는
opaque expr 로 기록한다(판정 주장 없음).
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from re_static import ir
from re_static.frontend_ts import ParsedFile, walk


def _pos(node) -> ir.Position:
    return ir.Position(line=node.start_point[0] + 1,
                       column=node.start_point[1])


_DECL_TYPES = {"primitive_type", "sized_type_specifier", "type_identifier",
               "struct_specifier", "enum_specifier", "union_specifier"}


def _expr_of(node) -> Optional[ir.Expr]:
    """CST 노드 -> Expr(kind). 미지원 노드는 kind='opaque'."""
    t = node.type
    if t == "number_literal":
        return ir.Expr(kind="literal", value=node.text.decode("utf-8", "replace"),
                       pos=_pos(node))
    if t == "char_literal":
        return ir.Expr(kind="char", value=node.text.decode("utf-8", "replace"),
                       pos=_pos(node))
    if t == "string_literal":
        return ir.Expr(kind="literal", value=node.text.decode("utf-8", "replace"),
                       pos=_pos(node))
    if t == "identifier":
        return ir.Expr(kind="var", name=node.text.decode("utf-8", "replace"),
                       pos=_pos(node))
    if t == "call_expression":
        fn = node.child_by_field_name("function")
        args = node.child_by_field_name("arguments")
        kids = []
        if args is not None:
            kids = [_expr_of(a) for a in args.children
                    if a.type not in (",", "(", ")")]
        name = fn.text.decode("utf-8", "replace") if fn is not None else "?"
        return ir.Expr(kind="call", name=name,
                       children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "binary_expression":
        op_node = None
        for ch in node.children:
            if ch.type not in _DECL_TYPES and ch.type not in (
                    "identifier", "number_literal", "char_literal",
                    "string_literal", "call_expression", "field_expression",
                    "parenthesized_expression", "update_expression",
                    "pointer_expression", "cast_expression",
                    "subscript_expression", "assignment_expression"):
                if ch.type in ("|", "&", "^", "<<", ">>", "+", "-", "*", "/",
                               "%", "==", "!=", "<", "<=", ">", ">=", "&&",
                               "||"):
                    op_node = ch
                    break
        op = op_node.text.decode("utf-8", "replace") if op_node else "?"
        kids = [_expr_of(c) for c in node.children if c is not op_node]
        return ir.Expr(kind="bin", op=op, children=[k for k in kids if k],
                       pos=_pos(node))
    if t == "parenthesized_expression":
        inner = [c for c in node.children if c.type not in ("(", ")")]
        return _expr_of(inner[0]) if inner else None
    return ir.Expr(kind="opaque", pos=_pos(node))


def _stmt_of(node) -> Optional[ir.Stmt]:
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
        for ch in node.children:
            if ch.type == "init_declarator":
                ident = ch.child_by_field_name("declarator")
                val = ch.child_by_field_name("value")
                if ident is not None and val is not None:
                    name_node = ident
                    for sub in walk(ident):
                        if sub.type == "identifier":
                            name_node = sub
                            break
                    s.exprs.append(ir.Expr(
                        kind="init", name=name_node.text.decode(
                            "utf-8", "replace"),
                        children=[_expr_of(val)], pos=_pos(ch)))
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
    if t in ("while_statement", "do_statement", "for_statement"):
        s = ir.Stmt(kind={"while_statement": "while",
                          "do_statement": "do",
                          "for_statement": "for"}[t], pos=pos)
        for ch in node.children:
            if ch.type == "parenthesized_expression":
                for sub in ch.children:
                    if sub.type not in ("(", ")"):
                        e = _expr_of(sub)
                        if e:
                            s.exprs.append(e)
            elif ch.type == "update_expression":
                e = _expr_of(ch)
                if e:
                    s.exprs.append(e)
            elif ch.type == "declaration":
                d = _stmt_of(ch)
                if d:
                    s.exprs.append(ir.Expr(kind="opaque", pos=_pos(ch)))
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
                s.label = ch.text.decode("utf-8", "replace")
        return s
    if t == "labeled_statement":
        s = ir.Stmt(kind="label", pos=pos)
        for ch in node.children:
            if ch.type == "statement_identifier":
                s.label = ch.text.decode("utf-8", "replace")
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
            head = self.new_block("head")
            exit_bid = self.new_block("exit")
            if self.cur is not None:
                self.link(self.cur, head)
            self.cur = head
            self.loop_stack.append((head, exit_bid))
            body = self.new_block("body")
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


def build_program(parsed_files: list[ParsedFile]) -> ir.Program:
    prog = ir.Program()
    for pf in parsed_files:
        src_file = ir.SourceFile(path=str(pf.path),
                                 frontend="treesitter",
                                 notes=list(pf.notes))
        prog.files.append(src_file)
        root = pf.tree.root_node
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
                                    name = s2.text.decode("utf-8", "replace")
                                    break
                        params_node = sub.child_by_field_name("parameters")
                        break
            ret_type = ir.TypeRef(
                spelling=ret.text.decode("utf-8", "replace")
                if ret is not None else "int")
            fn = ir.FunctionDecl(name=name, pos=_pos(node),
                                 return_type=ret_type)
            if params_node is not None:
                for sub in walk(params_node):
                    if sub.type == "parameter_declaration":
                        ident = None
                        for s2 in walk(sub):
                            if s2.type == "identifier":
                                ident = s2
                                break
                        if ident is not None and sub != node:
                            pname = ident.text.decode("utf-8", "replace")
                            # 함수명 자체 identifier 오염 방지
                            if pname != name:
                                fn.params.append(ir.Entity(
                                    kind="param", name=pname,
                                    pos=_pos(ident)))
            body_node = node.child_by_field_name("body")
            if body_node is not None:
                bs = _stmt_of(body_node)
                fn.body = bs.children if bs and bs.kind == "compound" else \
                    ([bs] if bs else [])
                # 지역 변수 수집(선언문)
                for st in _iter_stmts(fn.body):
                    if st.kind == "decl":
                        for e in st.exprs:
                            if e.kind == "init" and e.name:
                                fn.locals_.append(ir.Entity(
                                    kind="var", name=e.name,
                                    pos=st.pos or _pos(node)))
                fn.cfg = build_cfg(fn.body, name)
            prog.functions.append(fn)
            # 호출 그래프
            for st in _iter_stmts(fn.body):
                for e in st.exprs:
                    _collect_calls(fn.name, e, prog.call_graph)
    return prog


def _iter_stmts(stmts):
    for st in stmts:
        yield st
        for ch in _iter_stmts(st.children):
            yield ch


def _collect_calls(caller: str, e: ir.Expr, cg: ir.CallGraph) -> None:
    if e.kind == "call" and e.name:
        cg.calls.append((caller, e.name, e.pos or ir.Position(0, 0)))
    for ch in e.children:
        _collect_calls(caller, ch, cg)
