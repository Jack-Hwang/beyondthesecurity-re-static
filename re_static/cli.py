"""re-static CLI -- check·report·rules·explain. 종료코드 0/2/3/4."""
from __future__ import annotations

import argparse
import sys

from re_common.config import load_config
from re_common.errors import ConfigError, FrontendError
from re_common.logging import configure, event, get_logger
from re_static.pipeline import run_pipeline, write_outputs

logger = get_logger()
EXIT_OK, EXIT_CONFIG, EXIT_FRONTEND, EXIT_INTERNAL = 0, 2, 3, 4


def _cmd_check(args: argparse.Namespace) -> int:
    cfg = load_config(args.project)
    result = run_pipeline(cfg)
    write_outputs(cfg, result)
    event(logger, "check_done", findings=len(result.findings),
          not_checked=len(result.not_checked), sarif=cfg.output.sarif)
    return EXIT_OK


def _cmd_report(args: argparse.Namespace) -> int:
    print("gap: HTML report is not implemented yet (M5)")
    return EXIT_OK


def _cmd_rules(args: argparse.Namespace) -> int:
    """SA-09 카탈로그 전체 표(id·제목·단계·status). --state 필터."""
    from re_static.catalog import load_catalog, rules_by_state
    rules = load_catalog()
    if args.state:
        rules = rules_by_state(rules, args.state)
    print(f"{'id':<20} {'title':<44} {'stage':<5} {'status':<11} standard")
    print("-" * 90)
    for r in rules:
        title = r.title if len(r.title) <= 42 else r.title[:41] + "~"
        std = r.standard or "-"
        print(f"{r.id:<20} {title:<44} {r.stage:<5} {r.state:<11} {std}")
    shown = f"state={args.state}" if args.state else "state=all"
    print(f"\n{len(rules)} rules ({shown}; catalog: "
          f"data/rules/catalog.yaml)")
    return EXIT_OK


def _cmd_metrics(args: argparse.Namespace) -> int:
    """SA-10 메트릭 수집 -> metric_func 테이블 적재 + 요약 표 출력."""
    cfg = load_config(args.project)
    from re_static.acquire import acquire
    from re_static.frontend_ts import parse_all
    from re_static.metrics import compute_metrics, write_metric_tables
    units, _cpp = acquire(cfg)
    parsed, not_checked = parse_all([u.path for u in units])
    result = compute_metrics(parsed)
    write_metric_tables(cfg.output.sqlite, result)
    print(f"{'file':<24} {'functions':>9} {'globals':>8}")
    print("-" * 44)
    for fm in result.files:
        print(f"{fm.file:<24} {fm.functions:>9} {fm.globals:>8}")
    print(f"\n{'name':<24} {'loc':>5} {'params':>6} {'calls':>5} "
          f"{'callees':>7} {'cc':>4}")
    print("-" * 56)
    for f in result.funcs:
        print(f"{f.name:<24} {f.loc:>5} {f.params:>6} {f.calls:>5} "
              f"{f.callees:>7} {f.cc:>4}")
    event(logger, "metrics_done", functions=len(result.funcs),
          files=len(result.files), not_checked=len(not_checked),
          sqlite=cfg.output.sqlite)
    return EXIT_OK


def _cmd_explain(args: argparse.Namespace) -> int:
    print(f"gap: explain is not implemented yet (M5) -- finding: "
          f"{args.finding_id}")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="re-static")
    sub = parser.add_subparsers(dest="command", required=True)
    p_check = sub.add_parser("check", help="run analysis")
    p_check.add_argument("--project", required=True)
    p_check.add_argument("-v", "--verbose", action="store_true")
    p_report = sub.add_parser("report", help="generate HTML report")
    p_report.add_argument("--project", required=True)
    p_rules = sub.add_parser("rules", help="list rule catalog (SA-09)")
    p_rules.add_argument("--state", choices=["implemented", "gap"],
                         help="filter by status state")
    p_metrics = sub.add_parser("metrics", help="collect code metrics (SA-10)")
    p_metrics.add_argument("--project", required=True)
    p_metrics.add_argument("-v", "--verbose", action="store_true")
    p_explain = sub.add_parser("explain", help="explain a finding")
    p_explain.add_argument("finding_id")
    args = parser.parse_args(argv)
    configure(getattr(args, "verbose", False))
    try:
        if args.command == "check":
            return _cmd_check(args)
        elif args.command == "report":
            return _cmd_report(args)
        elif args.command == "rules":
            return _cmd_rules(args)
        elif args.command == "metrics":
            return _cmd_metrics(args)
        elif args.command == "explain":
            return _cmd_explain(args)
        return EXIT_INTERNAL
    except ConfigError as exc:
        logger.error("%s", exc)
        return EXIT_CONFIG
    except FrontendError as exc:
        logger.error("%s (not_checked: %s)", exc,
                     ", ".join(exc.files_not_checked))
        return EXIT_FRONTEND
    except Exception as exc:
        logger.exception("internal error: %s", exc)
        return EXIT_INTERNAL


if __name__ == "__main__":
    sys.exit(main())
