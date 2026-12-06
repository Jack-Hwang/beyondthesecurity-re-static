# dynamic M0 -- re-test xUnit 코어 (R3_63 §3)

이 문서는 re-test M0의 상태 전이 표·판정 동사 의미표·플러그인 훅 표와
JUnit XML 규격을 정의한다. 코드와 문서가 1:1로 대응하며, tests/dynamic 이
양쪽의 일치를 고정한다.

## 1. 범위와 구성

| 모듈 | 내용 | 계약 |
|---|---|---|
| `re-test/re_test/core.py` | TestCase·TestSuite·TestRunner·수명주기 상태 기계 | DT-02 |
| `re-test/re_test/verdict.py` | 4개 판정 동사·제약 객체·진단 객체 | DT-04 |
| `re-test/re_test/plugins.py` | 플러그인 프로토콜·데이터 버스·표준 플러그인 | DT-05 |
| `re-test/re_test/junit.py` | 결정적 JUnit XML 생성 | §3 JUnit XML |

- 디렉터는 `re-test`(대시), 임포트 이름은 `re_test` 다.
- mypy 2.4.1은 `__init__.py`가 든 대시 디렉터를 구조적으로 거부하므로
  (mypy `find_sources.py`의 InvalidSourceList, 플래그로 회피 불가),
  임포트용 서브패키지 `re_test/`(`__init__.py` 포함)를 `re-test/` 안에
  배치했다. 이 때문에 `python -m mypy re-test --strict` 도 정상 동작한다.
- 표준 라이브러리만 의존한다(외부 의존 금지). `re_common` 오류 계층은
  임포트하지 않고 자체 오류 루트 `TestFrameworkError`를 둔다(§7 gap).

## 2. 수명주기 상태 전이 표

시작 상태 `not_started`, 진행 상태 `running`, 종료 상태 6개:
`passed·failed·incomplete·error·skipped·blocked`.

| 현재 상태 | 사건(event) | 다음 상태 |
|---|---|---|
| not_started | start | running |
| not_started | skip | skipped |
| not_started | abort | blocked |
| running | pass | passed |
| running | fail | failed |
| running | end_incomplete | incomplete |
| running | raise | error |
| passed | raise | error |
| failed | raise | error |
| incomplete | raise | error |
| error | raise | error |

표 밖의 모든 조합은 `InvalidStateTransition` 이다.

사건의 출처:

| 사건 | 발생 지점 |
|---|---|
| start | 러너가 케이스 실행 시작(skip 아님) |
| skip | `TestCase(skip_reason=...)` 케이스는 본문 없이 skipped |
| abort | fatal 미충족 후 실행되지 못한 케이스는 blocked로 기록 |
| pass | 본문·setup이 아무 미충족 없이 끝남 |
| fail | assert 미충족 |
| end_incomplete | assume 미충족 |
| raise | 미처리 예외 또는 fatal 미충족(현재 케이스는 error) |

규칙:

1. setup 성공 시에만 본문이 실행된다. setup의 미충족도 같은 동사 의미를
   따른다(assert -> failed, assume -> incomplete, 예외 -> error).
2. 정리(cleanups)는 setup 시작 시점부터 쌓이며 역순(LIFO)으로 해제된다.
   `TestCase.teardown` 은 가장 먼저 쌓여 마지막에 해제된다.
3. 본문이 끝난 뒤에도 정리는 항상 실행된다(fatal 포함 전 경로).
4. 정리 단계 미충족(동사 종류 무관)은 `raise` 사건으로 error 격상이다.
   이미 error인 경우 첫 메시지를 유지하고 진단만 누적한다.
5. fatal 미충족: 현재 케이스 error -> 이후 모든 케이스 blocked -> 실행
   중단. blocked 케이스의 `TestCase.state` 는 not_started에 머문다
   (실행되지 않았기 때문). 같은 TestCase를 다시 실행하면 러너가
   `reset()` 으로 not_started부터 시작한다(결정론).

## 3. 판정 동사 의미표 (DT-04)

의미의 유일한 구현 지점은 `verdict.decide(verb, condition_met)` 다.

| 동사 | 메서드 | 조건 미충족 시 | 조건 충족 시 |
|---|---|---|---|
| verify | `ctx.verify(cond, msg, **values)` | 진단 기록 후 계속 | 계속 |
| assume | `ctx.assume(cond, msg, **values)` | 케이스 incomplete 종료 | 계속 |
| assert | `ctx.assert_that(cond, msg, **values)` | 케이스 failed 종료 | 계속 |
| fatal | `ctx.fatal(cond, msg, **values)` | 실행 전체 중단(이후 blocked) | 계속 |

- `assert` 는 파이썬 예약어라서 메서드 이름은 `assert_that` 이고 의미는
  assert 행 그대로다.
- 동사는 setup·본문·teardown 어디서든 같은 의미로 동작한다.
- 제약 객체는 `ctx.expect(actual, constraint, msg, **values)` 로 평가하며
  verify와 같은 의미(기록·계속)다.

### 제약 객체

| 팩토리 | 의미 | 통과 조건 |
|---|---|---|
| `equal_to(e)` | 동등 | `actual == e` (파이썬 == 그대로) |
| `close_to(e, abs_tol, rel_tol)` | 수치 근사 | math.isclose 판정식: \|a-b\| <= max(rel_tol·max(\|a\|,\|b\|), abs_tol) |
| `has_length(n)` | 길이 | actual이 Sized이고 `len(actual) == n` |
| `throws(exc_or_tuple)` | 예외 | actual() 호출 시 선언된 예외형이 raise |

- `throws` 는 예외 없음·다른 예외형을 미통과로 기록하고, 어떤 예외도
  check 밖으로 새지 않는다(BaseException 포함).

### 진단 객체

`Diagnostic(message, detail)`: 사용자 메시지 + 값 덤프. 값 덤프는
`이름 = repr` 줄들(전달 순서 보존). 빈 메시지는 동사별 기본 문구로 대체:
"verify condition was false" / "assumption not met" / "assertion failed" /
"fatal condition not met".

## 4. 플러그인 훅 표 (DT-05)

`Plugin` 상속 후 필요한 훅만 재정의한다. 훅 호출 순서는 플러그인 등록
순서(모든 훅 동일), 대상 순서는 등록(실행) 순서다.

| 훅 | 시점 | 인자 |
|---|---|---|
| `before_session(session)` | 세션 실행 직전 | SessionResult |
| `after_session(session)` | 세션 실행 직후(fatal 여부 무관 항상) | SessionResult |
| `before_suite(suite)` | 스위트 시작 직전 | SuiteResult |
| `after_suite(suite)` | 스위트 종료 직후 | SuiteResult |
| `before_case(case)` | 케이스 시작 직전 | CaseResult (not_started) |
| `after_case(case)` | 케이스 종료 직후 | CaseResult (종료 상태) |

호출 규칙: blocked 케이스와 fatal로 진입하지 못한 스위트에는 훅이
발화하지 않는다. before/after_case 는 skipped 케이스에도 발화한다.

데이터 버스: `session.bus: dict[str, object]` -- 플러그인 간 공유 dict.
표준 키:

| 키 | 생산자 | 값 |
|---|---|---|
| `junit_xml` | JunitXmlPlugin (after_session) | str (렌더링된 XML) |
| `diagnostics` | DiagnosticsPlugin | list[str] (failed·error 상세, 종료 순) |

### 표준 플러그인

| 플러그인 | 출력 |
|---|---|
| `ProgressPlugin(stream=None)` | 콘솔 진행: `SUITE <name>`, `  <STATE> <case>`, `SUMMARY passed=.. failed=.. incomplete=.. error=.. skipped=.. blocked=..` |
| `JunitXmlPlugin(path=None)` | after_session에서 XML을 버스에 적재, path가 있으면 LF 줄바꿈으로 파일 기록 |
| `TapPlugin(stream=None)` | TAP version 13 전체 문서(after_session 일괄 출력) |
| `DiagnosticsPlugin()` | failed·error 케이스 상세를 버스 `diagnostics` 에 누적 |

TAP 상태 매핑: passed -> `ok`, skipped/incomplete/blocked -> `ok # SKIP <사유>`,
failed/error -> `not ok`. blocked 케이스도 after_session 일괄 출력에 포함된다.

## 5. JUnit XML 규격

스키마: `testsuites > testsuite > testcase (+ failure|error|skipped)`.
속성 이스케이프는 `xml.sax.saxutils.quoteattr`, 본문은 `escape` 로 직접
처리한다. 결정론: 스위트·케이스 등록 순서 그대로, 타임스탬프·임의 값
없음, LF 줄바꿈.

상태 -> 요소 매핑:

| 상태 | JUnit 요소 | message 속성 |
|---|---|---|
| passed | (요소 없음) | -- |
| failed | `<failure>` | 사용자 메시지 그대로 |
| error | `<error>` | `fatal: <메시지>` 또는 `<phase> raised <예외형>: <내용>` |
| incomplete | `<skipped>` | `assumption unmet: <메시지>` |
| skipped | `<skipped>` | `skipped: <사유>` |
| blocked | `<skipped>` | `blocked: run aborted by fatal verdict in '<케이스명>'` |

계수: `tests`=전체, `failures`=failed, `errors`=error,
`skipped`=skipped+incomplete+blocked (JUnit 스키마에 incomplete·blocked가
없으므로 skipped로 합산하고 message로 구별한다).

요소 본문: 진단 객체들의 render()를 개행으로 연결(진단 없으면 결과
메시지). passed 케이스의 verify 미충족 진단은 XML에 나타나지 않는다
(진단은 케이스 판정에 영향이 없고, 필요하면 DiagnosticsPlugin/버스로
확인한다 -- §7 정직 항목).

## 6. 실행 방법

```bash
python -m pytest tests/dynamic -q   # 동적 M0 인수시험 전부
python -m mypy re-test --strict     # 타입 검증(오류 0)
```

인수시험 대응:

| 요구 | 검증 테스트 |
|---|---|
| 골든 10케이스 -> JUnit XML 기대값 일치 | tests/dynamic/test_junit_xml.py::test_golden_xml_matches_expected_file |
| 상태 전이 표가 문서와 일치 | test_xunit_core.py::test_transition_table_contents (+ test_junit_xml.py::test_golden_states_match_document_table) |
| fatal 이후 blocked 고정 | tests/dynamic/test_fatal_blocks.py (9건) |
| 결정론(2회 동일) | test_junit_xml.py::test_render_twice_is_identical, test_two_fresh_runs_are_identical |
| 동사·제약·정리 스택·플러그인·버스 | tests/dynamic/test_xunit_core.py (나머지) |

골든 파일: `golden/dynamic/m0/test_examples.py` (10케이스 정의),
`golden/dynamic/m0/expected_junit.xml` (기대 XML -- 렌더러 출력과 바이트
일치).

## 7. 정직한 한계와 설계 결정 (gap 포함)

1. **assert -> `assert_that`**: 파이썬 예약어 충돌. 의미는 동일하고 문서
   표에 명시했다. (gap 아님, 설계 결정)
2. **incomplete/blocked -> `<skipped>` 매핑**: JUnit 스키마에 대응 요소가
   없다. 전제 미충족은 JUnit 생태계 관행(surefire)에 따라 skipped로
   기록하고 message로 정직하게 구별한다.
3. **passed 케이스의 verify 미충족 진단은 XML 미노출**: verify는 케이스를
   실패시키지 않으므로(failures 계수 왜곡 방지) JUnit 표준 요소로 표현할
   방법이 없다. 진단 객체로는 남고 DiagnosticsPlugin은 failed/error만
   수집한다. (표현 계층 한계, 문서화됨)
4. **re_common 미임포트 (gap)**: re-common 오류 계층과의 연결은 런타임
   임포트 경로가 확정된 뒤 통합 단계에서 `TestFrameworkError` 의 부모를
   바꾸는 방식으로 가능하다. 현재는 표준 라이브러리만으로 자체 계층을
   둔다(외부 의존 금지 철칙과도 일치).
5. **타이밍·타임스탬프 미수집**: 결정론 철칙(JUnit XML에 임의 값 금지)에
   따라 의도적으로 수집하지 않는다.
6. **BaseException 처리**: 케이스 본문에서 `Exception` 계열만 error로
   분류한다. KeyboardInterrupt 등은 프레임워크가 삼키지 않고 전파된다.
   `Throws.check` 안에서만 예외를 전부 분류한다.
