"""SA-09-009/010 — 외부 룰 전수 확장 생성기.

입력(REA 작업 디렉터리, 읽기 전용):
  rule_signatures.tsv     3,775행 × 29열  외부 룰 표준별 시그니처
  standards_summary.tsv   22행            표준별 룰 수(n_checks_json)
  rules_all.json          5,507건         전체 체크 원장(내부 1,732 포함)
  rules_split.tsv         help page 전수 조사 결과

출력 3종(data/rules/, 모두 결정적 — 같은 입력이면 바이트 동일):
  catalog_ext.yaml           외부 3,775 룰 대장(리저). 시드 카탈로그와
                             ext 키(표준|룰번호)가 겹치는 30행은 시드
                             사유를 seed_rule 주석으로 우선 반영(시드 우선).
  catalog_internal.yaml      INTERNAL 체커 1,732 대장(standard: INTERNAL).
  product_applicability.tsv  22 표준 × BF/CP 지원 · 근거.

주의 — catalog.yaml 은 생성 대상이 아니다. re_static.catalog.load_catalog()가
런타임에 읽는 파이프라인 진실 원본(45룰·스키마 검증)이라 생성기가 덮어쓰면
파이프라인 전체가 CatalogError 로 떨어진다. 구현 룰 15건(CC-001~010,
RDL-001~005)의 유일한 카탈로그 등재처는 catalog.yaml 이고, 본 생성기는
그 내용을 읽어 외부 대장에 시드 주석으로 반영만 한다.

description·메시지 원문 흡수 금지(저작물) — title 은 빈 문자열로 남겨
사람이 재서술해야 한다.

실행: python gen_catalog.py [--root .]
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
from pathlib import Path

# rules_all.json catalog 키 → TSV/summary standard_id 매핑(22종)
CATALOG_TO_STD = {
    "autosar_cpp14_catalog": "AUTOSAR-CPP14",
    "cert_catalog": "CERT-C",
    "cert_cpp_catalog": "CERT-CPP",
    "code_metrics_catalog": "CODE-METRIC",
    "cpp_core_guidelines_catalog": "CPP-CORE-GUIDELINES",
    "custom_rules_catalog": "Custom",
    "cwe_native_catalog": "CWE",
    "defects_catalog": "DEFECT",
    "global_variables_catalog": "VARIABLE",
    "guidelines_catalog": "GUIDELINE",
    "internal_checkers_catalog": "INTERNAL",
    "iso-17961_catalog": "ISO-17961",
    "jsf_av_rules_catalog": "JSF",
    "misra_ac_agc_catalog": "MISRA-AC-AGC",
    "misra_c_2004_catalog": "MISRA-C",
    "misra_c_2012_catalog": "MISRA-C3",
    "misra_c_2023_catalog": "MISRA-C-2023",
    "misra_c_2025_catalog": "MISRA-C-2025",
    "misra_cpp_2008_catalog": "MISRA-CPP",
    "misra_cpp_2023_catalog": "MISRA-CPP-2023",
    "rte_catalog": "RTE",
    "specification_catalog": "SPECIFICATION",
}

# 시드 카탈로그 standard 표기 → TSV standard_id (ext 키 정규화용)
SEED_STD_TO_TSV = {
    "MISRA-C-2004": "MISRA-C",
    "MISRA-C-2012": "MISRA-C3",
    "MISRA-CPP-2008": "MISRA-CPP",
    "CERT-C": "CERT-C",
    "CERT-CPP": "CERT-CPP",
}

# product 적용: CP(class API) 지원 표준 — standards_summary id 기준 14종
CP_SUPPORTED = {
    "MISRA-C", "MISRA-C3", "MISRA-CPP", "MISRA-AC-AGC", "JSF",
    "ISO-17961", "CERT-C", "CERT-CPP", "AUTOSAR-CPP14", "CWE",
    "GUIDELINE", "RTE", "VARIABLE", "SPECIFICATION",
}

_LANG_C_ONLY = {"CERT-C", "ISO-17961", "MISRA-C", "MISRA-C3",
                "MISRA-C-2023", "MISRA-C-2025"}
_LANG_CPP_ONLY = {"AUTOSAR-CPP14", "CERT-CPP", "CPP-CORE-GUIDELINES",
                  "JSF", "MISRA-CPP", "MISRA-CPP-2023"}


def read_tsv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def read_json(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    return doc.get("checks", []) if isinstance(doc, dict) else doc


def _lang_for(std: str) -> str:
    if std in _LANG_C_ONLY:
        return "C"
    if std in _LANG_CPP_ONLY:
        return "C++"
    return "C C++"


def _severity_from_category(category: str) -> str:
    cat = category.lower()
    if "mandatory" in cat or "critical" in cat:
        return "error"
    if "required" in cat or "high" in cat:
        return "warning"
    return "info"


def load_seed_annotations(catalog_yaml: Path) -> dict[tuple[str, str], dict]:
    """catalog.yaml(파이프라인 시드)의 gap 룰 → {(tsv표준, 룰번호): 시드행}.

    시드 id는 MISRA-C-2012-1.3 / CERT-ARR30-C 형태이므로 standard 접두를
    벗겨 룰 번호를 복원한다.
    """
    import yaml

    doc = yaml.safe_load(catalog_yaml.read_text(encoding="utf-8"))
    out: dict[tuple[str, str], dict] = {}
    for rule in doc.get("rules", []):
        if rule.get("status", {}).get("state") != "gap":
            continue
        std = rule.get("standard") or ""
        tsv_std = SEED_STD_TO_TSV.get(std)
        if not tsv_std:
            continue
        m = re.match(re.escape(std) + r"-(.+)$", rule["id"])
        if m:
            native = m.group(1)
        elif std.startswith("CERT") and rule["id"].startswith("CERT-"):
            # CERT id 관례: CERT-ARR30-C → 표준 CERT-C, 룰번호 ARR30-C
            native = rule["id"][len("CERT-"):]
        else:
            native = rule["id"]
        out[(tsv_std, native)] = rule
    return out


def gen_external(rows: list[dict[str, str]],
                 help_split: list[dict[str, str]],
                 seed_ann: dict[tuple[str, str], dict]) -> list[dict]:
    """rule_signatures.tsv → 외부 룰 대장(시드 주석 병합 포함)."""
    help_map: dict[tuple[str, str], tuple[str, str]] = {}
    for r in help_split:
        help_map[(r.get("catalog", ""), r.get("id", ""))] = (
            r.get("state", "no-page-possible"), r.get("help_page", ""))

    entries = []
    for seq, row in enumerate(rows, 1):
        std = row["standard_id"]
        rule_id = row["rule_id"]
        n_internal = int(row.get("n_internal", "0") or "0")
        catalog_key = row.get("catalog", "")

        # status: 자체 검출기가 없는 외부 룰이므로 implemented 은 없다.
        # n_internal >= 1 이면 upstream 에 검출 지식이 존재(gap),
        # 0 이면 검출 경로 자체를 모른다(no_detector).
        if n_internal == 0:
            state, reason = "no_detector", ""
        else:
            state = "gap"
            reason = (f"{n_internal} upstream internal checker(s) mapped; "
                      "no own detector yet")

        # 시드 우선: 시드 카탈로그가 이미 수동 검수한 사유로 대체
        seed_rule = seed_ann.get((std, rule_id))
        if seed_rule is not None:
            state = "gap"
            reason = seed_rule["status"].get("reason", reason)

        help_state, help_page = help_map.get(
            (catalog_key, rule_id), ("no-page-possible", ""))

        entry: dict = {
            "id": f"EX-{seq:04d}",
            "native_id": rule_id,
            "standard": std,
            "language": _lang_for(std),
            "title": "",  # 원문 복사 금지 — 사람이 재서술
            "severity": _severity_from_category(row.get("category", "")),
            "product": "BF+CP" if std in CP_SUPPORTED else "BF",
            "ext": {
                "standard": std,
                "id": rule_id,
                "section": row.get("section", ""),
                "catalog": catalog_key,
            },
            "help": {"state": help_state, "page": help_page},
            "messages": {
                "templates": int(row.get("n_msg_templates", "0") or "0"),
                "keys_sample": row.get("msg_keys_sample", "")[:80],
            },
            "status": {"state": state,
                       **({"reason": reason} if reason else {})},
            "notes": {
                "internal_ids": row.get("internal_ids", "")[:120],
                "n_internal": n_internal,
                "phases": row.get("phases", "")[:60],
                "findings_BF_C": int(row.get("findings_BF_C", "0") or "0"),
                "findings_BF_CPP": int(row.get("findings_BF_CPP", "0") or "0"),
                "findings_total": int(row.get("findings_total", "0") or "0"),
            },
        }
        if seed_rule is not None:
            entry["seed_rule"] = seed_rule["id"]

        entries.append(entry)
    return entries


def gen_internal(rules_all: list[dict]) -> list[dict]:
    """rules_all.json → INTERNAL 체커 대장(1,732건)."""
    internal = []
    for r in rules_all:
        if "internal" not in r.get("catalog", "").lower():
            continue
        mappings = r.get("mappings") or []
        internal.append({
            "id": f"INT-{r.get('id', '')}",
            "native_id": r.get("id", ""),
            "standard": "INTERNAL",
            "catalog": r.get("catalog", ""),
            "phase": r.get("internal_phase", ""),
            "mapped_ext": len(mappings),  # upstream 외부 룰 매핑 수
            "title": "",  # 원문 복사 금지
            "status": {"state": "no_detector",
                       "reason": "upstream-internal checker; no own detector"},
        })
    return internal


def gen_product_applicability(standards: list[dict[str, str]]) -> str:
    """22 표준 × {BF, CP, 근거} → TSV (standards_summary id 기준)."""
    lines = ["standard_id\tname\tBF\tCP\tevidence_cp\tevidence_db\t"
             "evidence_doc"]
    for s in standards:
        sid = s["id"]
        cp = "O" if sid in CP_SUPPORTED else "-"
        ev_cp = "polyspace.codingrulesoptions class" if cp == "O" else ""
        ev_db = ("CP sample DB Standard={9,11}"
                 if sid in ("MISRA-C3", "CERT-C") else "")
        ev_doc = "CP ref lacks rule page" if cp == "-" else ""
        lines.append("\t".join([sid, s.get("name", ""), "O", cp,
                                ev_cp, ev_db, ev_doc]))
    return "\n".join(lines) + "\n"


def _scalar(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def to_yaml(entries: list[dict]) -> str:
    """수동 YAML 직렬화 — 결정론(같은 입력 → 같은 바이트) 보장.

    항목 키는 1회 정의된 _KEY_ORDER 순서, 중첩 매핑은 키 알파벳순.
    """
    buf = io.StringIO()
    buf.write("rules:\n")
    for e in entries:
        buf.write("  - ")
        first = True
        for k, v in e.items():
            pad = "    " if not first else ""
            first = False
            if isinstance(v, dict):
                buf.write(f"{pad}{k}:\n")
                for lk in sorted(v):
                    lv = v[lk]
                    if isinstance(lv, dict):
                        buf.write(f"      {lk}:\n")
                        for k2 in sorted(lv):
                            buf.write(f"        {k2}: {_scalar(lv[k2])}\n")
                    else:
                        buf.write(f"      {lk}: {_scalar(lv)}\n")
            else:
                buf.write(f"{pad}{k}: {_scalar(v)}\n")
    return buf.getvalue()


def main(root: Path) -> None:
    base = Path(r"F:\REA projects\matlab26\_work")
    sig_path = base / "r2_D" / "rule_signatures.tsv"
    std_path = base / "r2_D" / "standards_summary.tsv"
    all_path = base / "rules_all.json"
    split_path = base / "r2_D2" / "rules_split.tsv"
    seed_path = root / "data" / "rules" / "catalog.yaml"
    out_dir = root / "data" / "rules"
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = read_tsv(sig_path)
    standards = read_tsv(std_path)
    rules_all = read_json(all_path)
    help_split = read_tsv(split_path)
    seed_ann = load_seed_annotations(seed_path)

    print(f"입력: rule_signatures {len(rows)}행, standards {len(standards)}행, "
          f"rules_all {len(rules_all)}건, help_split {len(help_split)}행, "
          f"시드 gap 주석 {len(seed_ann)}건")

    external = gen_external(rows, help_split, seed_ann)
    ids = [e["id"] for e in external]
    assert len(ids) == len(set(ids)), "중복 EX id"
    n_seed = sum(1 for e in external if "seed_rule" in e)

    internal = gen_internal(rules_all)
    int_ids = [e["id"] for e in internal]
    assert len(int_ids) == len(set(int_ids)), "중복 INT id"
    assert not set(ids) & set(int_ids), "EX/INT id 교차 충돌"

    (out_dir / "catalog_ext.yaml").write_text(to_yaml(external),
                                              encoding="utf-8")
    (out_dir / "catalog_internal.yaml").write_text(to_yaml(internal),
                                                   encoding="utf-8")
    (out_dir / "product_applicability.tsv").write_text(
        gen_product_applicability(standards), encoding="utf-8")

    dist: dict[str, int] = {}
    for e in external + internal:
        s = e["status"]["state"]
        dist[s] = dist.get(s, 0) + 1

    print(f"출력: catalog_ext.yaml {len(external)}건(시드 주석 {n_seed}), "
          f"catalog_internal.yaml {len(internal)}건, "
          f"product_applicability.tsv {len(standards)}행")
    print(f"status 분포: {dist}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".",
                        help="re-static 루트 디렉터리")
    args = parser.parse_args()
    main(Path(args.root))
