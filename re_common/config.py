"""설정 로더 -- 스키마 v0 (R3_63 M0 계약).

pydantic 대신 dataclass + 수동 검증(외부 의존 최소 원칙). 스키마 외 키는
ConfigError(오타입 방지), 누락 필수 키도 ConfigError -- 사람이 읽을 수
있는 메시지를 반드시 붙인다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from re_common.errors import ConfigError

LEVELS = ("L0", "L1", "L2", "L3", "L4")
_SCHEMA_KEYS = {"project": None, "analysis": None, "output": None}
_PROJECT_KEYS = {"name", "root", "sources", "compile_db", "target"}
_ANALYSIS_KEYS = {"level", "rules", "max_memory_mb", "jobs"}
_RULES_KEYS = {"select", "deselect"}
_OUTPUT_KEYS = {"sarif", "sqlite", "html", "format_version"}


@dataclass
class Target:
    arch: str = "x86_64"
    int_width: int = 32
    char_signed: bool = True


@dataclass
class Rules:
    select: list[str] = field(default_factory=list)
    deselect: list[str] = field(default_factory=list)


@dataclass
class Analysis:
    level: str = "L1"
    rules: Rules = field(default_factory=Rules)
    max_memory_mb: int = 2048
    jobs: int = 1


@dataclass
class Output:
    sarif: str = "out.sarif.json"
    sqlite: str = "results.db"
    html: str | None = None
    format_version: str = "2.1.0"


@dataclass
class Project:
    name: str = "untitled"
    root: str = "."
    sources: list[str] = field(default_factory=list)
    compile_db: str | None = None
    target: Target = field(default_factory=Target)


@dataclass
class Config:
    project: Project = field(default_factory=Project)
    analysis: Analysis = field(default_factory=Analysis)
    output: Output = field(default_factory=Output)


def _err(msg: str) -> ConfigError:
    return ConfigError(f"설정 오류: {msg}")


def _check_keys(section: str, got: set[str], allowed: set[str]) -> None:
    unknown = sorted(got - allowed)
    if unknown:
        raise _err(f"{section} 섹션에 알 수 없는 키: {', '.join(unknown)}"
                   f" (허용: {', '.join(sorted(allowed))})")


def _load_section(doc: dict[str, Any], key: str) -> dict[str, Any]:
    v = doc.get(key, {})
    if not isinstance(v, dict):
        raise _err(f"{key} 섹션은 매핑이어야 한다")
    return v


def load_config(path: str | Path) -> Config:
    """YAML 설정 파일 -> Config. 실패는 ConfigError(종료 코드 2)."""
    p = Path(path)
    if not p.is_file():
        raise _err(f"설정 파일이 없다: {p}")
    try:
        doc = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise _err(f"YAML 파싱 실패: {exc}") from None
    if not isinstance(doc, dict):
        raise _err("루트는 매핑이어야 한다")
    _check_keys("루트", set(doc.keys()), set(_SCHEMA_KEYS))

    cfg = Config()

    proj = _load_section(doc, "project")
    _check_keys("project", set(proj.keys()), _PROJECT_KEYS)
    cfg.project.name = str(proj.get("name", cfg.project.name))
    cfg.project.root = str(proj.get("root", cfg.project.root))
    sources = proj.get("sources")
    if sources is not None:
        if not isinstance(sources, list) or \
                not all(isinstance(s, str) for s in sources):
            raise _err("project.sources는 문자열 목록이어야 한다")
        if not sources:
            raise _err("project.sources가 비었다 -- 최소 1개 glob 필요")
        cfg.project.sources = list(sources)
    if proj.get("compile_db") is not None:
        cfg.project.compile_db = str(proj["compile_db"])
    tgt = _load_section(proj, "target")
    _check_keys("project.target", set(tgt.keys()),
                {"arch", "int_width", "char_signed"})
    if tgt:
        cfg.project.target = Target(
            arch=str(tgt.get("arch", "x86_64")),
            int_width=int(tgt.get("int_width", 32)),
            char_signed=bool(tgt.get("char_signed", True)))

    ana = _load_section(doc, "analysis")
    _check_keys("analysis", set(ana.keys()), _ANALYSIS_KEYS)
    level = str(ana.get("level", cfg.analysis.level))
    if level not in LEVELS:
        raise _err(f"analysis.level은 {', '.join(LEVELS)} 중 하나여야 한다"
                   f" (got: {level})")
    cfg.analysis.level = level
    rules = _load_section(ana, "rules")
    _check_keys("analysis.rules", set(rules.keys()), _RULES_KEYS)
    for k in ("select", "deselect"):
        v = rules.get(k)
        if v is not None and (not isinstance(v, list)
                              or not all(isinstance(s, str) for s in v)):
            raise _err(f"analysis.rules.{k}는 문자열 목록이어야 한다")
    cfg.analysis.rules = Rules(
        select=list(rules.get("select") or []),
        deselect=list(rules.get("deselect") or []))
    cfg.analysis.max_memory_mb = int(ana.get("max_memory_mb", 2048))
    cfg.analysis.jobs = int(ana.get("jobs", 1))

    out = _load_section(doc, "output")
    _check_keys("output", set(out.keys()), _OUTPUT_KEYS)
    cfg.output.sarif = str(out.get("sarif", cfg.output.sarif))
    cfg.output.sqlite = str(out.get("sqlite", cfg.output.sqlite))
    if out.get("html") is not None:
        cfg.output.html = str(out["html"])
    fmt = str(out.get("format_version", "2.1.0"))
    if fmt != "2.1.0":
        raise _err(f"output.format_version은 2.1.0만 지원 (got: {fmt})")
    cfg.output.format_version = fmt
    return cfg


def resolve_source_files(cfg: Config) -> list[Path]:
    """sources glob -> 결정적(정렬) 파일 목록. 루트는 설정 root 기준.

    glob이 아무 파일도 매칭하지 못하면 ConfigError(종료 2) -- 인수시험
    '존재하지 않는 소스 glob -> 종료 2' 계약.
    """
    root = Path(cfg.project.root)
    files: set[Path] = set()
    matched_any = False
    for pattern in cfg.project.sources:
        matches = sorted(root.glob(pattern))
        if matches:
            matched_any = True
        for m in matches:
            if m.is_file():
                files.add(m.resolve())
    if not matched_any:
        raise _err("sources glob이 매칭하지 못했다: "
                   + ", ".join(cfg.project.sources)
                   + f" (root={root})")
    if not files:
        raise _err("glob 매칭 결과에 실제 파일이 없다")
    return sorted(files)
