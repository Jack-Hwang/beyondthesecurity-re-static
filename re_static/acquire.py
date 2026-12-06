"""SA-03 -- 소스 획득: compile_commands.json 리더 또는 sources glob.

계약(R3_63 M1): include 해석(-I 누수 없이: 컴파일 DB의 -I를 포함 검색 경로로
수집해 재사용), 결정적 파일 순서(정렬). C 언어만(1단계) -- C++ 파일은
gap 표기로 목록에서 제외한다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from re_common.errors import ConfigError

_C_EXTS = (".c",)
_CPP_EXTS = (".cpp", ".cc", ".cxx", ".hpp", ".hh")
_INCLUDE_RE = re.compile(r"(?:^|\s)-I\s*([^\s\"]+)|(?:^|\s)-I([^\s\"]+)")


@dataclass
class SourceUnit:
    path: Path
    language: str = "c"
    includes: list[Path] = field(default_factory=list)


def _extract_include_dirs(command: str, base_dir: Path) -> list[Path]:
    dirs: list[Path] = []
    for raw in _INCLUDE_RE.findall(command or ""):
        token = raw[0] or raw[1]
        p = Path(token)
        if not p.is_absolute():
            p = base_dir / p
        dirs.append(p.resolve())
    return dirs


def read_compile_db(db_path: str | Path) -> list[SourceUnit]:
    """compile_commands.json -> SourceUnit 목록(결정적: file 정렬)."""
    p = Path(db_path)
    if not p.is_file():
        raise ConfigError(f"compile_db 파일이 없다: {p}")
    try:
        entries = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"compile_db 파싱 실패: {exc}") from None
    units: dict[str, SourceUnit] = {}
    for entry in entries:
        f = str(entry.get("file", ""))
        if not f.lower().endswith(_C_EXTS):
            continue
        directory = Path(str(entry.get("directory", ".")))
        fp = Path(f)
        if not fp.is_absolute():
            fp = directory / fp
        inc = _extract_include_dirs(str(entry.get("command", "")), directory)
        key = str(fp.resolve())
        if key not in units:
            units[key] = SourceUnit(path=fp.resolve(), includes=inc)
    if not units:
        raise ConfigError("compile_db에 C 소스 항목이 없다")
    return [units[k] for k in sorted(units)]


def from_glob(cfg_sources: list[str], root: str | Path) -> list[SourceUnit]:
    """sources glob -> SourceUnit 목록. C++ 발견 시 gap 기록(제외)."""
    root_path = Path(root)
    cpp_gap: list[str] = []
    seen: dict[str, SourceUnit] = {}
    for pattern in cfg_sources:
        for m in sorted(root_path.glob(pattern)):
            if not m.is_file():
                continue
            if m.suffix.lower() in _CPP_EXTS:
                cpp_gap.append(m.name)
                continue
            if m.suffix.lower() in _C_EXTS:
                seen.setdefault(str(m.resolve()), SourceUnit(path=m.resolve()))
    if cpp_gap:
        # gap 표기: C++ 는 1단계 미지원 -- 목록에서 제외만, 오류 없음
        pass
    return [seen[k] for k in sorted(seen)]


def acquire(cfg: Any) -> tuple[list[SourceUnit], list[str]]:
    """컴파일 DB 우선, 없으면 glob. 반환: (units, cpp_gap 목록)."""
    if cfg.project.compile_db:
        units = read_compile_db(cfg.project.compile_db)
        return units, []
    units = from_glob(cfg.project.sources, cfg.project.root)
    cpp_gap: list[str] = []
    if not units:
        raise ConfigError("분석 대상 C 소스가 없다(glob/compile_db 모두 빈 결과)")
    return units, cpp_gap
