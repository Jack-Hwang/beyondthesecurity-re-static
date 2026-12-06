"""M3 인수시험 -- SA-10 메트릭.

계약:
  - 골든 3파일(metric_basic/branch/calls.c) 수기 계산 기대값과 정확 일치
  - 결정론: 2회 계산 결과 동일
  - 관계 테이블 metric_func(name, file, metric, value) 적재 확인
"""
import sqlite3
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

M3 = ROOT / "golden" / "static" / "m3"
GOLDEN_FILES = ("metric_basic.c", "metric_branch.c", "metric_calls.c")


def _compute():
    from re_static.frontend_ts import parse_file
    from re_static.metrics import compute_metrics
    parsed = [parse_file(M3 / name) for name in GOLDEN_FILES]
    return compute_metrics(parsed)


def test_golden_three_files_match_expected():
    from re_static.metrics import METRIC_ORDER
    expected = yaml.safe_load(
        (M3 / "expected_metrics.yaml").read_text("utf-8"))["files"]
    result = _compute()
    assert {fm.file for fm in result.files} == set(GOLDEN_FILES)
    assert len(result.funcs) == 8
    for fm in result.files:
        exp = expected[fm.file]
        assert fm.functions == exp["functions"], fm.file
        assert fm.globals == exp["globals"], fm.file
    by_key = {(f.file, f.name): f for f in result.funcs}
    for fname, exp in expected.items():
        for fn_name, em in exp["funcs"].items():
            f = by_key[(fname, fn_name)]
            for metric in METRIC_ORDER:
                assert f.value(metric) == em[metric], \
                    f"{fname}/{fn_name}.{metric}: got {f.value(metric)}, " \
                    f"expected {em[metric]}"


def test_expected_yaml_covers_every_function():
    result = _compute()
    expected = yaml.safe_load(
        (M3 / "expected_metrics.yaml").read_text("utf-8"))["files"]
    for f in result.funcs:
        assert f.name in expected[f.file]["funcs"], \
            f"golden expectation missing: {f.file}/{f.name}"


def test_metrics_deterministic_two_runs():
    a, b = _compute(), _compute()
    assert a.funcs == b.funcs
    assert a.files == b.files


def test_metric_func_table_rows(tmp_path):
    from re_static.cli import main
    from re_static.metrics import write_metric_tables
    db = tmp_path / "m3.db"
    result = _compute()
    write_metric_tables(db, result)
    conn = sqlite3.connect(str(db))
    try:
        cols = [r[1] for r in
                conn.execute("PRAGMA table_info(metric_func)").fetchall()]
        assert cols == ["name", "file", "metric", "value"]
        rows = conn.execute("SELECT name, file, metric, value "
                            "FROM metric_func").fetchall()
        assert len(rows) == len(result.funcs) * 5          # 8 x 5 = 40
        classify = {m: v for n, f, m, v in rows
                    if n == "classify" and f == "metric_branch.c"}
        assert classify == {"cc": 5, "calls": 0, "callees": 0,
                            "loc": 9, "params": 1}
        file_rows = conn.execute("SELECT file, metric, value "
                                 "FROM metric_file").fetchall()
        assert len(file_rows) == 6                          # 3 x 2
    finally:
        conn.close()


def test_metrics_cli_writes_tables_and_prints(tmp_path, capsys):
    from re_static.cli import main
    proj = tmp_path / "m3.proj.yaml"
    db = tmp_path / "out.db"
    proj.write_text(
        "project:\n"
        "  name: m3-metrics\n"
        f"  root: {ROOT.as_posix()}\n"
        "  sources: [\"golden/static/m3/*.c\"]\n"
        "output:\n"
        f"  sqlite: {db.as_posix()}\n", encoding="utf-8")
    rc = main(["metrics", "--project", str(proj)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "metric_branch.c" in out
    assert "classify" in out
    conn = sqlite3.connect(str(db))
    try:
        n = conn.execute("SELECT COUNT(*) FROM metric_func").fetchone()[0]
        assert n == 40
    finally:
        conn.close()


def test_cli_check_still_works_with_m3(tmp_path):
    """M3 추가물(checkers gap 경고 포함)이 기존 check 경로를 깨지 않는다."""
    from re_static.cli import main
    proj = tmp_path / "m1.proj.yaml"
    sarif = tmp_path / "out.sarif.json"
    proj.write_text(
        "project:\n"
        "  name: m1-regression\n"
        f"  root: {ROOT.as_posix()}\n"
        "  sources: [\"golden/static/m1/*.c\"]\n"
        "output:\n"
        f"  sarif: {sarif.as_posix()}\n", encoding="utf-8")
    assert main(["check", "--project", str(proj)]) == 0
    assert sarif.is_file()
