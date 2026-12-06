"""M2 성능 계약 -- 팩트 10만 건 + 규칙 10개를 10초 내 평가(측정 기록).

작업 형태(정직 기록, docs/m2.md 와 동일):
  - a(symbol, number) 40,000 행 / b(symbol, symbol) 40,000 행 /
    c(symbol, symbol) 18,000 행 / e(symbol, symbol) 2,000 행(사슬 100개 x
    길이 20) = 합계 100,000 팩트
  - 규칙 10개: 단일 관계 유도 1, 이중 조인 2, 비교 필터 4, 3원 조인 1,
    문자열 필터 1, 도달 가능성 재귀 2(사슬 깊이 20 -> 고정점 20회 내)
측정은 evaluate() 본체만(팩트 생성은 계측에서 제외, 문서에 별도 기록).
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def _benchmark_facts() -> dict[str, list]:
    a = [("a%d" % i, i % 1000) for i in range(40_000)]
    b = [("b%d" % i, "a%d" % (i % 40_000)) for i in range(40_000)]
    c = [("c%d" % i, "tag%d" % (i % 50)) for i in range(18_000)]
    e = []
    for chain in range(100):
        base = chain * 100
        for step in range(20):
            e.append((f"n{base + step}", f"n{base + step + 1}"))
    return {"a": a, "b": b, "c": c, "e": e}


def _benchmark_program():
    from re_static.rdl import parse_program
    return parse_program("""
        .decl a(symbol, number)
        .decl b(symbol, symbol)
        .decl c(symbol, symbol)
        .decl e(symbol, symbol)

        .decl r_a(symbol, number)
        .decl r_ab(symbol, symbol, number)
        .decl r_big(number)
        .decl r_eq42(symbol)
        .decl r_pair(symbol, symbol, number)
        .decl r_tag(symbol)
        .decl r_pair2(symbol, symbol, number)
        .decl r_str(symbol, symbol)
        .decl path(symbol, symbol)

        .output r_a
        .output r_ab
        .output r_big
        .output r_eq42
        .output r_pair
        .output r_tag
        .output r_pair2
        .output r_str
        .output path

        r_a(x, n) :- a(x, n).
        r_ab(x, y, n) :- b(x, y), a(y, n).
        r_big(n) :- a(x, n), n > 500.
        r_eq42(x) :- a(x, n), n == 42.
        r_pair(x, y, n) :- b(x, y), a(x, n).
        r_tag(x) :- c(x, t), t == "tag7".
        r_pair2(x, y, n) :- b(x, y), a(x, n), n != 0.
        r_str(x, y) :- b(x, y), y != "a0".
        path(x, y) :- e(x, y).
        path(x, z) :- path(x, y), e(y, z).
    """)


def test_100k_facts_10_rules_within_10_seconds():
    from re_static.rdl import evaluate

    facts = _benchmark_facts()
    total = sum(len(v) for v in facts.values())
    assert total == 100_000, f"benchmark facts must be 100k: {total}"
    prog = _benchmark_program()
    assert len(prog.rules) == 10

    t0 = time.perf_counter()
    res = evaluate(prog, facts)
    elapsed = time.perf_counter() - t0

    assert res.converged, "benchmark recursion must converge (chains of 20)"
    assert res.iterations <= 100
    # 결과 규모 점검(유도가 실제 일어났음을 보증)
    assert len(res.outputs["r_a"]) == 40_000
    assert len(res.outputs["r_ab"]) == 40_000
    assert len(res.outputs["path"]) >= 2_000
    print(f"\n[perf] 100k facts / 10 rules: evaluate={elapsed:.2f}s "
          f"iterations={res.iterations} "
          f"derived={sum(len(v) for v in res.outputs.values())}")
    assert elapsed < 10.0, \
        f"perf contract violated: {elapsed:.2f}s >= 10s"
