# SA-09-009/010 — 룰 카탈로그 데이터 생성 결과

생성일: 2026-12-07 · 생성기: `gen_catalog.py` · 검증기: `validate_catalog.py`

## 산출물 (data/rules/)

| 파일 | 건수 | 내용 |
|---|---|---|
| `catalog.yaml` | 45 | **생성 대상 아님** — 파이프라인 런타임 진실 원본(`re_static.catalog.load_catalog`). implemented 15 · gap 30 |
| `catalog_ext.yaml` | 3,775 | 외부 룰 전수 대장(리저). 22 표준 · 시드 주석 30건 |
| `catalog_internal.yaml` | 1,732 | INTERNAL 체커 전수 대장 (`standard: INTERNAL`) |
| `product_applicability.tsv` | 22행 | 표준 × BF/CP 지원 · 근거 |

전수 커버: 3,775 + 1,732 = **5,507 = rules_all.json 전체**(표준별 다중집합 1:1, V1 실증).

## 외부 룰 상태 분포 (정직 커버리지)

- `gap` 3,228 — upstream internal checker 매핑이 존재하나 자체 검출기는 없음
- `no_detector` 547 — 검출 경로를 모르는 룰
- `implemented` 0 — 외부 룰 중 자체 검출기는 없다. 구현 룰 15건(CC-001~010,
  RDL-001~005)은 `catalog.yaml`에만 등재되고 코드와 1:1 검증된다(V3)

help page 상태: page 2,300 · catalog-only 203 · no-page-possible 1,272

## 시드 우선 병합

시드 카탈로그(`catalog.yaml`)의 gap 30건(20 MISRA-C-2012 + 10 CERT)은
`catalog_ext.yaml`의 해당 행에 `seed_rule` 주석으로 반영되며, `status.reason`
은 시드의 수동 검수 사유를 우선한다. ext 키 정규화: MISRA-C-2012→MISRA-C3,
MISRA-C-2004→MISRA-C, MISRA-CPP-2008→MISRA-CPP, CERT-xxx→CERT-C(룰번호 xxx).

## 표준별 룰 수 (외부 / gap)

| 표준 | 룰 | gap | | 표준 | 룰 | gap |
|---|---|---|---|---|---|---|
| AUTOSAR-CPP14 | 397 | 370 | | MISRA-AC-AGC | 142 | 130 |
| CERT-C | 318 | 271 | | MISRA-C(2004) | 142 | 132 |
| CERT-CPP | 166 | 166 | | MISRA-C3(2012) | 221 | 219 |
| CODE-METRIC | 39 | 0 | | MISRA-C-2023 | 221 | 219 |
| CPP-CORE-GUIDELINES | 439 | 164 | | MISRA-C-2025 | 223 | 217 |
| CWE | 227 | 226 | | MISRA-CPP(2008) | 228 | 214 |
| Custom | 44 | 44 | | MISRA-CPP-2023 | 179 | 179 |
| DEFECT | 440 | 409 | | RTE | 42 | 39 |
| GUIDELINE | 21 | 21 | | SPECIFICATION | 2 | 2 |
| ISO-17961 | 46 | 46 | | VARIABLE | 4 | 0 |
| JSF | 234 | 160 | | | | |

## 설계 결정

1. **`catalog.yaml`을 생성기가 덮지 않는다.** 최초 구현이 이 파일을 외부 대장으로
   덮어써 파이프라인 전체가 `CatalogError`로 떨어지는 회귀가 있었다
   (`load_catalog` 스키마는 `implemented|gap`만 허용 — `no_detector` 상태가
   없어 리저 스키마와 양립 불가). 외부 대장은 `catalog_ext.yaml`로 분리했다.
2. **검증은 마법 수자 대조가 아니라 원장 대조다.** 룰 수·표준별 분포를
   `rules_all.json` / `standards_summary.tsv`와 실시간 다중집합 대조하고,
   implemented는 코드(`cc_checkers.py` 함수 + `builtin_rules.py` RDL 정의)에서
   AST/정규식으로 추출해 1:1 대조한다(V1, V3, V5).
3. **원문 흡수 금지.** `title`은 빈 문자열(사람 재서술 대기), description·메시지
   원문은 40자 샘플 50건 기준 0회 등장 실증(V6).
4. **결정론.** 수 직렬화 YAML 라이터로 같은 입력 → 같은 바이트(재생성
   md5 일치 실증).
5. INTERNAL 체커의 `mappings` 필드는 rules_all.json 원장에서 공란(매핑 데이터
   미포함) — `mapped_ext: 0`으로 정직 기록했다.

## 재생성 · 검증

```bash
python gen_catalog.py --root .
python validate_catalog.py --root .
```

검증 항목 V1~V8: 전수 커버 / id 중복 / implemented 정직성 / YAML 파싱 /
22표준 수 / 원문 유출 / 시드 주석 / applicability 일치 — 전부 green.
