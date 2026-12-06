"""CC-001~CC-010 compile checkers."""
from re_static.checkers import CheckerContext, checker
from re_static import sarif
from re_static.frontend_ts import walk


def _functions(ctx):
    return [n for n in ctx.walk() if n.type == "function_definition"]

def _fn_name(node):
    decl = node.child_by_field_name("declarator")
    if decl:
        for sub in decl.children:
            if sub.type == "function_declarator":
                d2 = sub.child_by_field_name("declarator")
                if d2:
                    return d2.text.decode("utf-8", "replace")
        return decl.text.decode("utf-8", "replace")[:40]
    return "?"

def _return_type(node):
    t = node.child_by_field_name("type")
    return t.text.decode("utf-8", "replace") if t else "int"

def _body(node):
    return node.child_by_field_name("body")

def _params(node):
    decl = node.child_by_field_name("declarator")
    if decl:
        for sub in decl.children:
            if sub.type == "function_declarator":
                p = sub.child_by_field_name("parameters")
                if p:
                    return p
    return None

def _deep_all(node, target):
    results = []
    for ch in node.children:
        if ch.type == target:
            results.append(ch)
        results.extend(_deep_all(ch, target))
    return results

def _text(n):
    return n.text.decode("utf-8", "replace")

def _mk(rule_id, ctx, node, msg, severity="warning"):
    return sarif.Finding(rule_id=rule_id, file=ctx.rel_path,
        start_line=node.start_point[0]+1, start_column=node.start_point[1],
        message=msg, severity=severity)

@checker("CC-001", "non-void function lacks return")
def cc_001(ctx):
    for fn in _functions(ctx):
        rt = _return_type(fn)
        if rt == "void": continue
        body = _body(fn)
        if body is None or body.named_child_count == 0: continue
        rets = _deep_all(body, "return_statement")
        if not rets:
            yield _mk("CC-001", ctx, fn, f"non-void '{_fn_name(fn)}' lacks return")

@checker("CC-002", "unreachable statement")
def cc_002(ctx):
    for fn in _functions(ctx):
        body = _body(fn)
        if body is None: continue
        def _scan_block(block):
            term = False
            for stmt in block.children:
                if stmt.type in ("return_statement","break_statement","continue_statement","goto_statement"):
                    term = True
                elif term and stmt.type not in ("}", "comment"):
                    yield _mk("CC-002", ctx, stmt, "unreachable statement after terminator")
                elif stmt.type == "compound_statement":
                    yield from _scan_block(stmt)
                elif stmt.type in ("if_statement", "while_statement", "for_statement", "do_statement"):
                    for sub in _deep_all(stmt, "compound_statement"):
                        yield from _scan_block(sub)
        yield from _scan_block(body)

@checker("CC-003", "unused local variable")
def cc_003(ctx):
    for fn in _functions(ctx):
        body = _body(fn)
        if body is None: continue
        ids = [_text(n) for n in _deep_all(body, "identifier")]
        seen = set()
        for init in _deep_all(body, "init_declarator"):
            decl = init.child_by_field_name("declarator")
            if not decl: continue
            if decl.type == "identifier":
                name = _text(decl)
            else:
                name = ""
                for d2 in _deep_all(decl, "identifier"):
                    name = _text(d2); break
            if not name or name in ("main",) or name in seen: continue
            seen.add(name)
            if ids.count(name) <= 1:
                yield _mk("CC-003", ctx, init, f"unused variable '{name}'")

@checker("CC-004", "unused parameter")
def cc_004(ctx):
    for fn in _functions(ctx):
        body = _body(fn)
        if body is None: continue
        decl = fn.child_by_field_name("declarator")
        pn = None
        if decl is not None:
            if decl.type == "function_declarator":
                pn = decl.child_by_field_name("parameters")
            else:
                for sub in decl.children:
                    if sub.type == "function_declarator":
                        pn = sub.child_by_field_name("parameters")
                        break
        if pn is None: continue
        bt = _text(body)
        for pid in _deep_all(pn, "identifier"):
            nm = _text(pid)
            if nm == "void" or nm not in bt:
                yield _mk("CC-004", ctx, pid, f"unused parameter '{nm}'")

@checker("CC-005", "empty body non-void")
def cc_005(ctx):
    for fn in _functions(ctx):
        rt = _return_type(fn)
        if rt == "void": continue
        body = _body(fn)
        if body is not None and body.named_child_count == 0:
            yield _mk("CC-005", ctx, fn, f"empty body '{_fn_name(fn)}'")

@checker("CC-006", "switch without default")
def cc_006(ctx):
    for sw in _deep_all(ctx.parsed.tree.root_node, "switch_statement"):
        body = _body(sw)
        if body is None: continue
        cases = _deep_all(body, "case_statement")
        if not any(c.child_by_field_name("value") is None for c in cases):
            yield _mk("CC-006", ctx, sw, "switch without default")

@checker("CC-007", "implicit bool conversion")
def cc_007(ctx):
    from re_static.frontend_ts import walk
    ops = {"+","-","*","/","%","<<",">>","&","|","^"}
    for node in walk(ctx.parsed.tree.root_node):
        if node.type not in ("if_statement","while_statement"): continue
        cond = node.child_by_field_name("condition")
        if cond is None: continue
        for ch in cond.children:
            if ch.type == "binary_expression":
                for c2 in ch.children:
                    if _text(c2) in ops:
                        yield _mk("CC-007", ctx, ch, f"implicit bool: op '{_text(c2)}' in condition")
                        break

@checker("CC-008", "array without size")
def cc_008(ctx):
    for init in _deep_all(ctx.parsed.tree.root_node, "init_declarator"):
        decl = init.child_by_field_name("declarator")
        if decl is None: continue
        for sub in _deep_all(decl, "array_declarator"):
            has_size = any(c.type not in ("[","]","identifier") for c in sub.children)
            has_init = init.child_by_field_name("value") is not None
            if not has_size and not has_init and sub.named_child_count == 0:
                yield _mk("CC-008", ctx, init, "array without size or init")

@checker("CC-009", "declaration after statements", severity="info")
def cc_009(ctx):
    for fn in _functions(ctx):
        body = _body(fn)
        if body is None: continue
        seen = False
        for stmt in body.children:
            if stmt.type == "declaration":
                if seen:
                    yield _mk("CC-009", ctx, stmt, "declaration after statements", severity="info")
            elif stmt.type in ("expression_statement","if_statement","while_statement","for_statement","return_statement","switch_statement","do_statement"):
                seen = True

@checker("CC-010", "goto usage")
def cc_010(ctx):
    for goto in _deep_all(ctx.parsed.tree.root_node, "goto_statement"):
        yield _mk("CC-010", ctx, goto, "goto statement used")
