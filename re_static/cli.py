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
    from re_static.checkers import get_registry
    registry = get_registry()
    if not registry:
        print("gap: rule catalog is empty (rules module not loaded)")
        return EXIT_OK
    print(f"{'id':<10} {'title':<50} severity")
    print("-" * 72)
    for c in registry:
        print(f"{c['rule_id']:<10} {c['title']:<50} {c['severity']}")
    print(f"\n{len(registry)} rules registered")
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
    p_rules = sub.add_parser("rules", help="list rule catalog")
    p_rules.add_argument("--state", help="filter by status")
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
