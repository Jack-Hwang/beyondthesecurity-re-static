"""SA-09 -- 룰 카탈로그 로더·스키마 검증.

data/rules/catalog.yaml 을 유일한 진실 원본(source of truth)으로 읽는다.
정직 커버리지 계약:
- implemented 룰은 실제 체커(등록 id) 또는 RDL 정의 파일과 1:1이어야 하고
  detection.ref 가 비어 있으면 안 된다.
- gap 룰은 status.reason 이 필수이고 detection.ref 는 null 이어야 한다
  (검증 없는 규칙을 있는 것처럼 꾸미지 않는다).
스키마 위반은 CatalogError(ConfigError 계열, CLI 종료 코드 2).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from re_common.errors import ConfigError

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "rules" \
    / "catalog.yaml"

SEVERITIES = ("error", "warning", "note", "info",
              "mandatory", "required", "advisory")
CATEGORIES = ("compile", "syntax", "flow")
DETECTION_KINDS = ("pattern", "rdl")
STATES = ("implemented", "gap")

_STAGE = {"compile": "L0", "syntax": "L1", "flow": "L2"}


class CatalogError(ConfigError):
    """카탈로그 스키마 위반·파일 부재 -- 종료 코드 2(설정 오류 계열)."""


@dataclass(frozen=True)
class RuleDef:
    """카탈로그 1행(룰 1개)."""
    id: str
    prefix: str
    standard: str | None
    title: str
    severity: str
    category: str | None
    detection_kind: str
    detection_ref: str | None
    message: str | None
    state: str
    reason: str | None

    @property
    def stage(self) -> str:
        """검증 단계 표기(레벨). 카테고리 없는 gap 표준 샘플은 '-'."""
        return _STAGE.get(self.category or "", "-")


def _check_rule(r: dict[str, Any], where: str, errs: list[str]) -> None:
    allowed = {"id", "prefix", "standard", "title", "severity", "category",
               "detection", "message", "status"}
    unknown = sorted(set(r) - allowed)
    if unknown:
        errs.append(f"{where}: 알 수 없는 키 {unknown}")
    rid = r.get("id")
    if not isinstance(rid, str) or not rid:
        errs.append(f"{where}: id 문자열 필수")
        return
    for k in ("prefix", "title", "severity"):
        v = r.get(k)
        if not isinstance(v, str) or not v:
            errs.append(f"{where}({rid}): {k} 문자열 필수")
    sev = r.get("severity")
    if isinstance(sev, str) and sev not in SEVERITIES:
        errs.append(f"{where}({rid}): severity 허용값 외: {sev}"
                    f" (허용: {', '.join(SEVERITIES)})")
    cat = r.get("category")
    if cat is not None and cat not in CATEGORIES:
        errs.append(f"{where}({rid}): category 허용값 외: {cat}"
                    f" (허용: {', '.join(CATEGORIES)} 또는 생략)")
    for k in ("standard", "message"):
        v = r.get(k)
        if v is not None and not isinstance(v, str):
            errs.append(f"{where}({rid}): {k} 는 문자열 또는 null")

    status = r.get("status")
    state: str | None = None
    if not isinstance(status, dict):
        errs.append(f"{where}({rid}): status 매핑 필수")
    else:
        st = status.get("state")
        if st not in STATES:
            errs.append(f"{where}({rid}): status.state 허용값 외: {st}"
                        f" (허용: {', '.join(STATES)})")
        else:
            state = str(st)
            reason = status.get("reason")
            if state == "gap" and not (isinstance(reason, str) and reason):
                errs.append(f"{where}({rid}): gap 룰은 status.reason 필수"
                            f" (정직 커버리지)")
            if state == "implemented" and reason is not None:
                errs.append(f"{where}({rid}): implemented 룰은 reason 을"
                            f" 가질 수 없다")

    det = r.get("detection")
    if not isinstance(det, dict):
        errs.append(f"{where}({rid}): detection 매핑 필수")
    else:
        kind = det.get("kind")
        if kind not in DETECTION_KINDS:
            errs.append(f"{where}({rid}): detection.kind 허용값 외: {kind}"
                        f" (허용: {', '.join(DETECTION_KINDS)})")
        ref = det.get("ref")
        if ref is not None and not isinstance(ref, str):
            errs.append(f"{where}({rid}): detection.ref 는 문자열 또는 null")
        if state == "implemented" and not (isinstance(ref, str) and ref):
            errs.append(f"{where}({rid}): implemented 룰은 detection.ref 필수")
        if state == "gap" and ref is not None:
            errs.append(f"{where}({rid}): gap 룰의 detection.ref 는 null 이어야"
                        f" 한다")


def validate_catalog(doc: Any) -> list[str]:
    """카탈로그 문서 스키마 검증 -- 위반 문장 목록(빈 목록 = 통과)."""
    errs: list[str] = []
    if not isinstance(doc, dict):
        return ["루트는 매핑이어야 한다"]
    rules = doc.get("rules")
    if not isinstance(rules, list) or not rules:
        return ["rules 목록이 필요하고 비어 있으면 안 된다"]
    extra = sorted(set(doc) - {"rules"})
    if extra:
        errs.append(f"루트에 알 수 없는 키: {extra}")
    seen: set[str] = set()
    for i, r in enumerate(rules, 1):
        where = f"rules[{i}]"
        if not isinstance(r, dict):
            errs.append(f"{where}: 매핑이어야 한다")
            continue
        rid = r.get("id")
        if isinstance(rid, str):
            if rid in seen:
                errs.append(f"{where}: id 중복 {rid}")
            seen.add(rid)
        _check_rule(r, where, errs)
    return errs


def load_catalog(path: str | Path | None = None) -> list[RuleDef]:
    """카탈로그 YAML -> RuleDef 목록(파일 순서 그대로, 결정적)."""
    p = Path(path) if path else CATALOG_PATH
    if not p.is_file():
        raise CatalogError(f"카탈로그 파일이 없다: {p}")
    try:
        doc = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise CatalogError(f"카탈로그 YAML 파싱 실패: {exc}") from None
    errs = validate_catalog(doc)
    if errs:
        raise CatalogError("카탈로그 스키마 위반: " + "; ".join(errs))
    out: list[RuleDef] = []
    for r in doc["rules"]:
        status = r["status"]
        det = r["detection"]
        out.append(RuleDef(
            id=r["id"], prefix=r["prefix"], standard=r.get("standard"),
            title=r["title"], severity=r["severity"],
            category=r.get("category"),
            detection_kind=det["kind"], detection_ref=det.get("ref"),
            message=r.get("message"),
            state=status["state"], reason=status.get("reason")))
    return out


def rules_by_state(rules: list[RuleDef], state: str) -> list[RuleDef]:
    """상태 필터(implemented|gap)."""
    return [r for r in rules if r.state == state]
