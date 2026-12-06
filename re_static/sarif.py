"""SARIF 2.1.0 출력 + 구조 자체 검증 (M0/M1 계약).

결정론 계약(R3_63 철칙 3): 타임스탬프·임의 값 0건. 같은 findings -> 같은
바이트. 결과 정렬은 (file, line, column, ruleId) 결정적 규칙.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
VERSION = "2.1.0"
TOOL_NAME = "re-static"
TOOL_VERSION = "0.1.0"


@dataclass
class Finding:
    rule_id: str
    file: str                 # 루트 상대 경로(POSIX 구분자로 정규화)
    start_line: int
    start_column: int         # 0-based (SARIF 규약)
    message: str
    severity: str = "warning"  # error | warning | note
    suppressions: list[dict[str, str]] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    kind: str | None = None   # RTE 색 계열(M4): red|orange|green|gray

    def sort_key(self) -> tuple[str, int, int, str]:
        return (self.file, self.start_line, self.start_column, self.rule_id)


def build_sarif(findings: list[Finding], rules: list[dict[str, Any]],
                not_checked_files: list[str] | None = None,
                frontend: str = "treesitter",
                analysis_level: str = "L1") -> dict[str, Any]:
    """findings -> SARIF 문서(결정론). rules 는 카탈로그 순서 그대로."""
    ordered = sorted(findings, key=lambda f: f.sort_key())
    results: list[dict[str, Any]] = []
    for f in ordered:
        res: dict[str, Any] = {
            "ruleId": f.rule_id,
            "level": f.severity,
            "message": {"text": f.message},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": f.file},
                    "region": {"startLine": f.start_line,
                               "startColumn": f.start_column},
                }
            }],
        }
        if f.kind:
            res["properties"] = {"color": f.kind}
        if f.evidence:
            res.setdefault("properties", {})["evidence"] = f.evidence
        if f.suppressions:
            res["suppressions"] = f.suppressions
        results.append(res)
    run: dict[str, Any] = {
        "tool": {"driver": {
            "name": TOOL_NAME,
            "version": TOOL_VERSION,
            "informationUri": "https://github.com/Jack-Hwang/"
                              "beyondthesecurity-re-static",
            "rules": rules,
        }},
        "results": results,
        "properties": {
            "frontend": frontend,
            "analysis_level": analysis_level,
            "not_checked_files": sorted(not_checked_files or []),
        },
    }
    return {"$schema": SCHEMA, "version": VERSION, "runs": [run]}


def dump_sarif(doc: dict[str, Any]) -> bytes:
    """결정적 직렬화(정렬 키·고정 들여쓰기·LF)."""
    return (json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n").encode("utf-8")


def validate_sarif(doc: dict[str, Any]) -> list[str]:
    """구조 자체 검증(외부 스키마 다운로드 없이 핵심 구조 검사)."""
    errs: list[str] = []
    if doc.get("version") != "2.1.0":
        errs.append("version must be '2.1.0'")
    if not isinstance(doc.get("runs"), list):
        errs.append("runs must be a list")
        return errs
    for run in doc["runs"]:
        tool = run.get("tool") or {}
        driver = tool.get("driver") or {}
        if not driver.get("name"):
            errs.append("run.tool.driver.name required")
        rule_ids = {r.get("id") for r in driver.get("rules", [])}
        for res in run.get("results", []):
            if not res.get("ruleId"):
                errs.append("result.ruleId required")
            elif rule_ids and res["ruleId"] not in rule_ids:
                errs.append(f"result.ruleId not declared: {res['ruleId']}")
            locs = res.get("locations") or []
            for loc in locs:
                region = (loc.get("physicalLocation") or {}).get("region")
                if not region or not region.get("startLine"):
                    errs.append("result location region.startLine required")
            for sup in res.get("suppressions", []):
                if sup.get("kind") not in ("inSource", "external"):
                    errs.append("suppression.kind must be inSource|external")
    return errs
