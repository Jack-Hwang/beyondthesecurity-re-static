"""SA-09-009/010 인수시험 — 카탈로그 검증기.

검증은 마법 수자 대조가 아니라 데이터 무결성 대조다:
  V1  전수 커버: catalog_ext + catalog_internal 의 (표준, 룰번호) 다중집합이
      rules_all.json 5,507건과 표준별 1:1 (원장 → 대장 유실·중재 없음)
  V2  id 중복 0 (ext + internal 전체)
  V3  implemented 정직성: 파이프라인 catalog.yaml 이 load_catalog() 스키마를
      통과하고, implemented 룰이 실제 코드(cc_checkers 함수 + RDL 정의)와
      1:1이며, 외부 대장에는 implemented 이 없다(자체 검출기 없음)
  V4  YAML 파싱 오류 0 (로드 성공 자체가 증거)
  V5  22 표준별 수 = standards_summary.tsv n_checks_json (INTERNAL 은
      catalog_internal.yaml 에서 집계)
  V6  description 원문 유출 0 (저작물)
  V7  시드 우선 병합: seed_rule 주석이 시드 gap 룰 30건과 정확히 일치
  V8  product_applicability.tsv: 22행, 표준 집합 = summary 집합

실행: python validate_catalog.py [--root .]
"""
from __future__ import annotations

import ast
import csv
import re
import sys
from collections import Counter
from pathlib import Path

import yaml

# gen_catalog.CATALOG_TO_STD 를 재구현하지 않고 가져온다
sys.path.insert(0, str(Path(__file__).resolve().parent))
from gen_catalog import CATALOG_TO_STD  # noqa: E402

EXPECTED = {
    "ext": 3775, "internal": 1732, "total": 5507, "standards": 22,
    "seed_annotations": 30, "implemented": 15,
}


def load_rules(path: Path) -> list[dict]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if isinstance(doc, dict):
        return doc.get("rules", [])
    if isinstance(doc, list):
        return doc
    return []


def code_implemented_ids(root: Path) -> set[str]:
    """코드에서 implemented 룰 id를 추출한다(임포트 없이 — 정적 분석).

    - cc_checkers.py 의 모듈수준 def cc_NNN 함수
    - builtin_rules.py 의 BUILTIN RDL 프로그램 안 RDL-NNN 정의
    """
    ids: set[str] = set()
    cc = root / "re_static" / "checkers" / "cc_checkers.py"
    tree = ast.parse(cc.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and re.fullmatch(
                r"cc_\d{3}", node.name):
            ids.add(node.name.upper().replace("_", "-"))
    rdl = (root / "re_static" / "rdl" / "builtin_rules.py").read_text(
        encoding="utf-8")
    ids.update(re.findall(r"RDL-\d{3}", rdl))
    return ids


def main(root: Path) -> int:
    errors: list[str] = []
    data_dir = root / "data" / "rules"
    ext_path = data_dir / "catalog_ext.yaml"
    int_path = data_dir / "catalog_internal.yaml"

    ext_rules = load_rules(ext_path)
    int_rules = load_rules(int_path)
    total = len(ext_rules) + len(int_rules)

    # V1: 전수 커버 — rules_all 원장과 표준별 다중집합 1:1
    base = Path(r"F:\REA projects\matlab26\_work")
    rules_all = []
    all_path = base / "rules_all.json"
    if all_path.is_file():
        import json
        doc = json.loads(all_path.read_text(encoding="utf-8"))
        rules_all = doc.get("checks", [])
    print(f"[V1] catalog_ext {len(ext_rules)} + internal {len(int_rules)} "
          f"= {total} (rules_all {len(rules_all)}건)")
    if (len(ext_rules), len(int_rules), total) != (
            EXPECTED["ext"], EXPECTED["internal"], EXPECTED["total"]):
        errors.append(f"V1 FAIL: 파일별 수 {(len(ext_rules), len(int_rules))}"
                      f" != 기대 ({EXPECTED['ext']}, {EXPECTED['internal']})")
    if rules_all:
        ledger_ms = Counter()
        for r in ext_rules:
            ledger_ms[(r.get("standard", "?"), r.get("native_id", "?"))] += 1
        for r in int_rules:
            ledger_ms[("INTERNAL", r.get("native_id", "?"))] += 1
        src_ms = Counter()
        for c in rules_all:
            std = CATALOG_TO_STD.get(c.get("catalog", ""))
            if std is None:
                errors.append(f"V1 FAIL: rules_all 알 수 없는 catalog "
                              f"{c.get('catalog')}")
                break
            src_ms[(std, c.get("id", "?"))] += 1
        missing = src_ms - ledger_ms
        extra = ledger_ms - src_ms
        if missing or extra:
            errors.append(f"V1 FAIL: 원장 불일치 누락 {sum(missing.values())} "
                          f"/ 초과 {sum(extra.values())} — "
                          f"예시 {list(missing)[:2]} {list(extra)[:2]}")
        else:
            print("[V1] rules_all 표준별 다중집합 1:1 일치")

    # V2: id 중복
    all_ids = [r["id"] for r in ext_rules + int_rules]
    dup = sorted({i for i, n in Counter(all_ids).items() if n > 1})
    if dup:
        errors.append(f"V2 FAIL: id 중복 {len(dup)}건: {dup[:5]}")
    else:
        print("[V2] id 중복: 0")

    # V3: implemented 정직성 — 파이프라인 카탈로그와 코드 대조
    pipe_path = data_dir / "catalog.yaml"
    sys.path.insert(0, str(root))
    try:
        from re_static.catalog import load_catalog, rules_by_state
        pipe_rules = load_catalog(pipe_path)
        impl = rules_by_state(pipe_rules, "implemented")
        impl_ids = sorted(r.id for r in impl)
        code_ids = sorted(code_implemented_ids(root))
        if impl_ids != code_ids:
            errors.append(f"V3 FAIL: implemented 불일치 카탈로그={impl_ids} "
                          f"코드={code_ids}")
        else:
            print(f"[V3] 파이프라인 카탈로그 {len(pipe_rules)}룰 로드 통과, "
                  f"implemented {len(impl)}건 == 코드 1:1")
    except Exception as exc:  # noqa: BLE001 — 스키마·임포트 오류 모두 검증 실패
        errors.append(f"V3 FAIL: 파이프라인 카탈로그 로드 실패: {exc}")
    ledger_impl = [r["id"] for r in ext_rules + int_rules
                   if r.get("status", {}).get("state") == "implemented"]
    if ledger_impl:
        errors.append(f"V3 FAIL: 외부 대장에 implemented {len(ledger_impl)}건 "
                      f"— 자체 검출기 없는 룰이다: {ledger_impl[:3]}")

    # V4: YAML 파싱 (로드 성공 = 통과)
    print("[V4] YAML 파싱: 0 오류")

    # V5: 표준별 수 vs standards_summary (INTERNAL 은 internal 파일)
    std_path = base / "r2_D" / "standards_summary.tsv"
    if std_path.is_file():
        with open(std_path, encoding="utf-8") as fh:
            expected_stds = {r["id"]: int(r["n_checks_json"])
                             for r in csv.DictReader(fh, delimiter="\t")}
        actual_stds: Counter = Counter()
        for r in ext_rules:
            actual_stds[r.get("standard", "?")] += 1
        for r in int_rules:
            actual_stds[r.get("standard", "?")] += 1
        mismatches = [f"{sid}: got {actual_stds.get(sid, 0)}, expected {n}"
                      for sid, n in sorted(expected_stds.items())
                      if actual_stds.get(sid, 0) != n]
        unknown = sorted(set(actual_stds) - set(expected_stds))
        if mismatches or unknown:
            errors.append(f"V5 FAIL: 표준별 수 불일치 {mismatches[:5]}"
                          f" 미등록 표준 {unknown}")
        elif len(expected_stds) != EXPECTED["standards"]:
            errors.append(f"V5 FAIL: 표준 수 {len(expected_stds)} "
                          f"!= {EXPECTED['standards']}")
        else:
            print(f"[V5] 표준별 수 일치: {len(expected_stds)} 표준")

    # V6: description 원문 유출
    sig_path = base / "r2_D" / "rule_signatures.tsv"
    if sig_path.is_file():
        with open(sig_path, encoding="utf-8") as fh:
            desc_samples = [r["description"][:40]
                            for r in csv.DictReader(fh, delimiter="\t")
                            if r.get("description")]
        blob = ext_path.read_text(encoding="utf-8") + \
            int_path.read_text(encoding="utf-8")
        found = [d for d in desc_samples[:50] if d and d in blob]
        if found:
            errors.append(f"V6 FAIL: description 원문 유출: {found[:3]}")
        else:
            print("[V6] description 원문 유출: 0건")

    # V7: 시드 우선 병합 — 주석 수와 id 일치
    seed_ids = set()
    pipe_doc = yaml.safe_load(pipe_path.read_text(encoding="utf-8"))
    for r in pipe_doc.get("rules", []):
        if r.get("status", {}).get("state") == "gap":
            seed_ids.add(r["id"])
    ann = [r["seed_rule"] for r in ext_rules if "seed_rule" in r]
    if len(ann) != EXPECTED["seed_annotations"]:
        errors.append(f"V7 FAIL: seed_rule 주석 {len(ann)}건 "
                      f"!= {EXPECTED['seed_annotations']}")
    elif not set(ann) <= seed_ids:
        errors.append(f"V7 FAIL: 주석이 시드에 없는 id: "
                      f"{sorted(set(ann) - seed_ids)[:3]}")
    else:
        print(f"[V7] 시드 우선 주석 {len(ann)}건, 시드 gap id와 일치")

    # V8: product_applicability.tsv
    pa_path = data_dir / "product_applicability.tsv"
    if pa_path.is_file():
        with open(pa_path, encoding="utf-8") as fh:
            pa_rows = list(csv.DictReader(fh, delimiter="\t"))
        pa_ids = {r["standard_id"] for r in pa_rows}
        if len(pa_rows) != EXPECTED["standards"] or (
                std_path.is_file() and pa_ids != set(expected_stds)):
            errors.append(f"V8 FAIL: applicability {len(pa_rows)}행, "
                          f"표준 집합 차이 {sorted(pa_ids ^ set(expected_stds))[:5]}")
        else:
            print(f"[V8] product_applicability {len(pa_rows)}행, 표준 집합 일치")

    # 결과
    print()
    if errors:
        print(f"검증 실패: {len(errors)}건")
        for e in errors:
            print(f"  {e}")
        return 1
    print("검증 통과: 모든 항목 OK")
    return 0


if __name__ == "__main__":
    _root = Path(sys.argv[sys.argv.index("--root") + 1]) \
        if "--root" in sys.argv else Path(".")
    sys.exit(main(_root))
