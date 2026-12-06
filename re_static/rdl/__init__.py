"""SA-07 -- RDL(re-Datalog) 공개 API.

사용 예::

    from re_static.rdl import parse_program, evaluate

    prog = parse_program('''
        .decl edge(symbol, symbol)
        .output path
        path(x, y) :- edge(x, y).
        path(x, z) :- path(x, y), edge(y, z).
    ''')
    res = evaluate(prog, {"edge": [("a", "b"), ("b", "c")]})
    assert res.outputs["path"] == [("a", "b"), ("a", "c"), ("b", "c")]
    assert res.converged

문법/의미는 grammar.py 모듈 독스트링(EBNF)과 evaluator.py 전략 절을
참조한다. 부정(negation)은 미포함(gap 표기).
"""
from re_static.rdl.grammar import (
    Atom,
    Cmp,
    Const,
    Decl,
    Output,
    Program,
    RdlSyntaxError,
    Rule,
    Var,
    parse_program,
    tokenize,
)
from re_static.rdl.evaluator import (
    EvalResult,
    MAX_ITERATIONS,
    RdlError,
    evaluate,
    validate,
)

__all__ = [
    "Atom", "Cmp", "Const", "Decl", "Output", "Program",
    "RdlSyntaxError", "Rule", "Var", "parse_program", "tokenize",
    "EvalResult", "MAX_ITERATIONS", "RdlError", "evaluate", "validate",
]
