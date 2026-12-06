"""SA-06 -- 컴파일 체커 프레임워크.

체커 등록(데코레이터), 진단 생성(단일 Finding 타입), 억제 적용,
선택 필터(설정 select/deselect).

체커 id 규칙: CC-<순번> (Compile 단계), RDL-<순번> (흐름 룰, min_level="L2").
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
    level: str = "L4"          # 검증 레벨 -- min_level 게이트에 사용

    def text(self, node) -> str:
        return self.parsed.text(node)

    def walk(self):
        from re_static.frontend_ts import walk
        return walk(self.parsed.tree.root_node)


def checker(rule_id: str, title: str, severity: str = "warning",
            message: str = "", min_level: str = "L0") -> Callable:
    """체커 등록 데코레이터. min_level -- 레벨 게이트(levels.py 단조 계약)."""
    def deco(fn: Callable[[CheckerContext], list[sarif.Finding]]):
        _REGISTRY.append({
            "rule_id": rule_id,
            "title": title,
            "severity": severity,
            "message": message,
            "min_level": min_level,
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


def warn_gap_selection(select: list[str]) -> None:
    """선택된 규칙 중 카탈로그 gap 항목을 경고로 공개(정직 커버리지, SA-09).

    gap 규칙은 체커가 없으므로 자연히 발견 0건이다 -- 여기서는 그 사실을
    경고 로그로 정직하게 알린다. 카탈로그 파일이 없으면 조용히 건너뛰고,
    카탈로그가 있지만 스키마 위반이면 CatalogError 를 그대로 올린다
    (종료 코드 2 계약).
    """
    if not select:
        return
    import logging

    from re_static.catalog import CatalogError, load_catalog
    try:
        rules = load_catalog()
    except FileNotFoundError:
        return
    except CatalogError:
        raise
    logger = logging.getLogger("re.checkers")
    matched: set[str] = set()
    for r in rules:
        if r.state != "gap":
            continue
        if any(fnmatch.fnmatch(r.id, pat) for pat in select):
            matched.add(r.id)
    for rid in sorted(matched):
        reason = next((r.reason or "no reason given") for r in rules
                      if r.id == rid)
        logger.warning("rule %s selected but not implemented (gap): %s",
                       rid, reason)


def run_checkers(ctx: CheckerContext) -> list[sarif.Finding]:
    """등록된 전체 체커 실행 -> 레벨 게이트 -> 억제 적용 -> 필터 -> Finding."""
    import logging

    from re_static.levels import enabled
    findings: list[sarif.Finding] = []
    for checker_def in get_registry():
        rule_id = checker_def["rule_id"]
        if not _selected(rule_id, ctx.select, ctx.deselect):
            continue
        if not enabled(ctx.level, checker_def.get("min_level", "L0")):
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
            deselect: list[str], level: str = "L4") -> list[sarif.Finding]:
    """전체 파일 전체 체커 실행. cc_checkers·rules_flow 임포트로 등록 트리거."""
    import re_static.checkers.cc_checkers  # noqa: F401 -- 등록 트리거
    import re_static.rules_flow  # noqa: F401 -- 등록 트리거(흐름 룰, L2 게이트)
    warn_gap_selection(select)
    all_findings: list[sarif.Finding] = []
    for pf in parsed_files:
        rel = str(Path(pf.path).name)
        sups = parse_suppressions(pf.path)
        ctx = CheckerContext(parsed=pf, rel_path=rel, suppressions=sups,
                             select=select, deselect=deselect, level=level)
        all_findings.extend(run_checkers(ctx))
    return all_findings
