"""억제 계약 (R3_63 M0 계약).

주석:  // re-static: ignore <rule-id> [이유]
프라그마: #pragma re-static suppress <rule-id> [next|line|function]

억제는 삭제가 아니라 SARIF suppressions 로 남긴다. 스코프:
  next     -- 다음 줄 1건
  line     -- 이 줄 1건(기본)
  function -- 이 주석이 속한 함수 전체(함수 몸통 안에서 선언 시)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_IGNORE_RE = re.compile(
    r"re-static:\s*ignore\s+([A-Za-z][\w-]*)\s*(\[[^\]]*\])?")
_PRAGMA_RE = re.compile(
    r"#pragma\s+re-static\s+suppress\s+([A-Za-z][\w-]*)\s*(next|line|function)?")
_LINE_DIRECTIVE_RE = re.compile(
    r"^\s*//\s*re-static:\s*ignore\s+([A-Za-z][\w-]*)")


@dataclass
class Suppression:
    rule_id: str
    line: int          # 주석/프라그마가 있는 줄
    scope: str         # "line" | "next" | "function"
    reason: str
    kind: str          # "comment" | "pragma"

    def matches(self, rule_id: str, line: int,
                function_range: tuple[int, int] | None = None) -> bool:
        if self.rule_id != rule_id:
            return False
        if self.scope == "line":
            return line == self.line
        if self.scope == "next":
            return line == self.line + 1
        if self.scope == "function" and function_range:
            lo, hi = function_range
            return lo <= line <= hi
        return False


def parse_suppressions(file_path: str | Path) -> list[Suppression]:
    """소스 파일에서 억제 선언을 수집한다(결정적: 줄 순)."""
    p = Path(file_path)
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out: list[Suppression] = []
    for idx, line in enumerate(lines, start=1):
        m = _IGNORE_RE.search(line)
        if m:
            out.append(Suppression(
                rule_id=m.group(1), line=idx,
                scope="next", reason=(m.group(2) or "").strip("[]"),
                kind="comment"))
            continue
        mp = _PRAGMA_RE.search(line)
        if mp:
            out.append(Suppression(
                rule_id=mp.group(1), line=idx,
                scope=mp.group(2) or "line", reason="", kind="pragma"))
    return out
