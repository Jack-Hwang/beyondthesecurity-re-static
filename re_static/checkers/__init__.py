"""SA-06 -- 컴파일 체커 프레임워크.

체커 등록(데코레이터), 진단 생성(단일 Finding 타입), 억제 적용,
선택 필터(설정 select/deselect).

체커 id 규칙: CC-<순번> (Compile 단계).
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from re_static import sarif
from re_static.frontend_ts import ParsedFile
from re_static.suppression import Suppression, parse_suppressions

_REGISTRY: list[dict[str, Any]] = []


@dataclass
class CheckerContext:
    """체커에 전달되는 컨텍스트 -- 결정적 순서 보장."""

    parsed: ParsedFile
    rel_path: str
    suppressions: list[Suppression] = field(default_factory=list)
    select: list[str] = field(default_factory=list)
    deselect: list[str] = field(default_factory=list)

    def text(self, node) -> str:
        return self.parsed.text(node)

    def walk(self):
        from re_static.frontend_ts import walk
        return walk(self.parsed.tree.root_node)


def checker(rule_id: str, title: str, severity: str = "warning",
            message: str = "") -> Callable:
    """체커 등록 데코레이터."""
    def deco(fn: Callable[[CheckerContext], list[sarif.Finding]]):
        _REGISTRY.append({
            "rule_id": rule_id,
            "title": title,
            "severity": severity,
            "message": message,
            "fn": fn,
        })
        return fn
    return deco


def get_registry() -> list[dict[str, Any]]:
    return sorted(_REGISTRY, key=lambda c: c["rule_id"])


def _selected(rule_id: str, select: list[str], deselect: list[str]) -> bool:
    """select/deselect 필터 -- glob 패턴."""
    for pat in deselect:
        if fnmatch.fnmatch(rule_id, pat):
            return False
    if not select:
        return True
    return any(fnmatch.fnmatch(rule_id, pat) for pat in select)


def run_checkers(ctx: CheckerContext) -> list[sarif.Finding]:
    """등록된 전체 체커 실행 -> 억제 적용 -> 필터 -> Finding 목록."""
    import logging
    findings: list[sarif.Finding] = []
    for checker_def in get_registry():
        rule_id = checker_def["rule_id"]
        if not _selected(rule_id, ctx.select, ctx.deselect):
            continue
        try:
            found = checker_def["fn"](ctx)
            findings.extend(list(found))
        except Exception as exc:
            logging.getLogger("re.checkers").warning(
                "checker %s internal error (gap): %s", rule_id, exc)
    final: list[sarif.Finding] = []
    for f in findings:
        suppressed = any(
            sup.matches(f.rule_id, f.start_line) for sup in ctx.suppressions)
        if suppressed:
            f.suppressions.append({"kind": "inSource",
                                   "justification": "re-static: ignore"})
        final.append(f)
    return final


def run_all(parsed_files: list[ParsedFile], select: list[str],
            deselect: list[str]) -> list[sarif.Finding]:
    """전체 파일 전체 체커 실행. cc_checkers 임포트로 등록 트리거."""
    import re_static.checkers.cc_checkers  # noqa: F401 -- 등록 트리거
    all_findings: list[sarif.Finding] = []
    for pf in parsed_files:
        rel = str(Path(pf.path).name)
        sups = parse_suppressions(pf.path)
        ctx = CheckerContext(parsed=pf, rel_path=rel, suppressions=sups,
                             select=select, deselect=deselect)
        all_findings.extend(run_checkers(ctx))
    return all_findings
