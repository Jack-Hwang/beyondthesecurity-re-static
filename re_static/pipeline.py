"""re-static 파이프라인: acquire -> frontend -> checkers -> SARIF."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from re_common.config import Config
from re_static import sarif
from re_static.acquire import acquire
from re_static.checkers import run_all
from re_static.frontend_clang import frontend_label
from re_static.frontend_ts import parse_all
from re_static.ir_build import build_program
from re_static.levels import active_features


@dataclass
class PipelineResult:
    findings: list[sarif.Finding] = field(default_factory=list)
    not_checked: list[str] = field(default_factory=list)
    frontend: str = "treesitter"
    level: str = "L1"
    sarif_doc: dict[str, Any] = field(default_factory=dict)
    sarif_bytes: bytes = b""


def run_pipeline(cfg: Config) -> PipelineResult:
    units, _cpp = acquire(cfg)
    feats = active_features(cfg.analysis.level)
    paths = [u.path for u in units]
    parsed, not_checked = parse_all(paths)
    frontend = frontend_label()
    prog = build_program(parsed)
    findings: list[sarif.Finding] = []
    if feats["compile_checkers"]:
        findings = run_all(parsed, cfg.analysis.rules.select,
                           cfg.analysis.rules.deselect)
    from re_static.checkers import get_registry
    rules = [{"id": c["rule_id"], "name": c["rule_id"],
              "shortDescription": {"text": c["title"]}}
             for c in get_registry()]
    doc = sarif.build_sarif(
        findings, rules, not_checked_files=not_checked,
        frontend=frontend, analysis_level=cfg.analysis.level)
    return PipelineResult(
        findings=findings, not_checked=not_checked, frontend=frontend,
        level=cfg.analysis.level, sarif_doc=doc, sarif_bytes=sarif.dump_sarif(doc))


def write_outputs(cfg: Config, result: PipelineResult) -> None:
    sarif_path = Path(cfg.output.sarif)
    sarif_path.parent.mkdir(parents=True, exist_ok=True)
    sarif_path.write_bytes(result.sarif_bytes)
    from re_common.storage import Store
    store = Store(cfg.output.sqlite)
    if store.version() is None:
        store.set_version(1)
    store.execute(
        "CREATE TABLE IF NOT EXISTS finding ("
        " rule_id TEXT, file TEXT, line INTEGER, col INTEGER,"
        " severity TEXT, message TEXT)")
    store.execute("DELETE FROM finding")
    for f in result.findings:
        store.execute(
            "INSERT INTO finding VALUES (?,?,?,?,?,?)",
            (f.rule_id, f.file, f.start_line, f.start_column,
             f.severity, f.message))
    store.close()
