"""M2 단위시험 -- SA-05 팩트 생성기: 관계 스키마·내용·SQLite 저장·결정론.

계약:
  - 최소 12종 이상의 관계 정의(구현: 22종)
  - SQLite 테이블 저장(re_common.storage.Store), 결정적 정렬 보장
  - 같은 입력 -> 같은 출력(2회 생성 비교)
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

M2 = ROOT / "golden" / "static" / "m2"


def _program():
    from re_static.frontend_ts import parse_file
    from re_static.ir_build import build_program
    names = sorted(p.name for p in M2.glob("*.c"))
    return build_program([parse_file(M2 / n) for n in names])


# ---------------------------------------------------------------------------
# 관계 카탈로그
# ---------------------------------------------------------------------------

def test_at_least_12_contract_relations_defined():
    from re_static.facts import RELATION_SCHEMAS
    contract = {"func_def", "func_call", "var_decl", "var_assign",
                "var_use", "expr_binop", "branch", "param",
                "return_stmt", "label_def", "goto_stmt",
                "array_access", "ptr_deref"}
    assert contract <= set(RELATION_SCHEMAS)
    assert len(RELATION_SCHEMAS) >= 12


def test_flow_results_exposed_as_facts():
    from re_static.facts import RELATION_SCHEMAS
    flow_rels = {"def_use", "var_live_out", "const_value",
                 "points_to", "may_alias"}
    assert flow_rels <= set(RELATION_SCHEMAS)


# ---------------------------------------------------------------------------
# 팩트 내용 (golden 교차 검증)
# ---------------------------------------------------------------------------

def test_program_facts_covers_contract_relations():
    from re_static.facts import program_facts
    facts = program_facts(_program())
    nonempty = set(facts.keys())
    for rel in ("func_def", "var_decl", "var_assign", "var_use",
                "expr_binop", "branch", "branch_kind", "param",
                "return_stmt", "array_access", "ptr_deref", "site_col",
                "assign_rhs"):
        assert rel in nonempty, f"missing relation: {rel}"


def test_func_def_and_var_decl_content():
    from re_static.facts import program_facts
    facts = program_facts(_program())
    defs = dict((name, (file, line))
                for (name, file, line) in facts["func_def"])
    assert defs["fib"][1] == 7          # m2_combined.c
    assert defs["self_assign_bad"][1] == 4
    decls = {(f, v, t) for (f, v, t, _file, _l) in facts["var_decl"]}
    assert ("mixed", "acc", "int") in decls
    assert ("<global>", "depth", "int") in decls    # 전역은 <global>
    assert ("sum_to", "total", "int") in decls
    assert ("mixed", "out", "int *") in decls       # 포인터 매개변수 철자
    # 매개변수는 param 관계(위치)로도 기록된다
    assert ("mixed", "out", 18) in facts["param"]


def test_branch_facts_carry_true_false_block_ids():
    from re_static.facts import program_facts
    facts = program_facts(_program())
    by_line = {(f, l): (cond, tb, eb)
               for (f, cond, l, tb, eb) in facts["branch"]}
    cond, tb, eb = by_line[("checked_load", 25)]
    assert cond == "(p == 0)"
    assert tb != eb and all(isinstance(b, int) for b in (tb, eb))
    kinds = {(f, l): k for (f, l, k) in facts["branch_kind"]}
    assert kinds[("const_while_body", 26)] == "while"
    assert kinds[("const_one_else", 19)] == "if"


def test_assign_and_binop_facts():
    from re_static.facts import program_facts
    facts = program_facts(_program())
    assert ("self_assign_bad", "x", 5, "") in facts["var_assign"]
    assert ("self_assign_bad", "x", 5, "x") in facts["assign_rhs"]
    assert ("sum_to", "i", 18, "1") in facts["var_assign"]   # for 초기식
    assert ("eq_self_bad", "==", "x", "x", 5) in facts["expr_binop"]


def test_all_facts_includes_flow_relations():
    from re_static.facts import all_facts
    facts = all_facts(_program())
    for rel in ("def_use", "var_live_out", "const_value", "points_to",
                "may_alias"):
        assert rel in facts, f"flow relation missing: {rel}"
    # 상수 전파: 전역 depth=0 (m2_combined.c 5행) -- 사용 지점 상수
    assert any(v == "0" for (_f, _v, _l, v) in facts["const_value"])


# ---------------------------------------------------------------------------
# 결정론
# ---------------------------------------------------------------------------

def test_facts_deterministic_two_runs_identical():
    from re_static.facts import all_facts
    f1 = all_facts(_program())
    f2 = all_facts(_program())
    assert f1.keys() == f2.keys()
    for rel in f1:
        assert f1[rel] == f2[rel], f"{rel} differs between runs"
        assert f1[rel] == sorted(f1[rel]), f"{rel} not sorted"


# ---------------------------------------------------------------------------
# SQLite 저장 (Store 경유)
# ---------------------------------------------------------------------------

def test_write_and_read_facts_roundtrip(tmp_path):
    from re_common.storage import Store
    from re_static.facts import RELATION_SCHEMAS, all_facts, read_facts, \
        write_facts

    facts_src = all_facts(_program())
    store = Store(tmp_path / "facts.db")
    counts = write_facts(store, _program())
    assert set(counts) == set(RELATION_SCHEMAS)
    assert counts["var_assign"] == len(facts_src["var_assign"])
    loaded = read_facts(store)
    for rel in RELATION_SCHEMAS:
        assert loaded[rel] == facts_src.get(rel, []), \
            f"roundtrip mismatch: {rel}"
    store.close()


def test_write_facts_deterministic_same_db_bytes(tmp_path):
    """같은 입력 -> 같은 DB 내용(2회 재생성 후 행 집합 동일)."""
    from re_common.storage import Store
    from re_static.facts import read_facts, write_facts

    db1 = tmp_path / "a.db"
    s1 = Store(db1)
    write_facts(s1, _program())
    rows1 = read_facts(s1)
    s1.close()

    db2 = tmp_path / "b.db"
    s2 = Store(db2)
    write_facts(s2, _program())
    rows2 = read_facts(s2)
    s2.close()
    assert rows1 == rows2


def test_pipeline_writes_facts_tables(tmp_path):
    """파이프라인 write_outputs -> sqlite 에 관계 테이블 적재(SA-05 계약)."""
    import json

    from re_common.config import load_config
    from re_static.pipeline import run_pipeline, write_outputs

    proj = tmp_path / "proj.yaml"
    proj.write_text(
        "project:\n"
        f"  name: facts-db\n  root: \"{ROOT.as_posix()}\"\n"
        "  sources: [\"golden/static/m2/*.c\"]\n"
        "analysis:\n  level: L2\n  rules: {select: [], deselect: []}\n"
        "output:\n"
        f"  sarif: \"{(tmp_path / 'o.sarif.json').as_posix()}\"\n"
        f"  sqlite: \"{(tmp_path / 'o.db').as_posix()}\"\n",
        encoding="utf-8")
    cfg = load_config(proj)
    result = run_pipeline(cfg)
    write_outputs(cfg, result)
    from re_common.storage import Store
    from re_static.facts import RELATION_SCHEMAS, read_facts
    store = Store(tmp_path / "o.db")
    names = {r[0] for r in store.query(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(RELATION_SCHEMAS) <= names
    rows = read_facts(store)
    assert len(rows["func_def"]) > 0
    assert store.version() is not None and store.version() >= 2
    store.close()
    # SARIF 도 정상적으로 기록되었는지(기존 계약 무손상)
    doc = json.loads((tmp_path / "o.sarif.json").read_text("utf-8"))
    assert doc["version"] == "2.1.0"


def test_read_facts_from_empty_store_returns_empty_lists(tmp_path):
    from re_common.storage import Store
    from re_static.facts import read_facts
    store = Store(tmp_path / "empty.db")
    loaded = read_facts(store)
    assert loaded == {}
    store.close()
