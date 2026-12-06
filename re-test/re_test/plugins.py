"""플러그인 프로토콜 (R3_63 §3 DT-05): 3단계 훅 + 데이터 버스 + 표준 플러그인.

훅은 세션/스위트/케이스 3단계에 before/after로 호출되고, 호출 순서는
플러그인 등록 순서를 따른다(모든 훅 동일). 플러그인 간 데이터 교환은
SessionResult.bus(dict)로 한다. 표준 버스 키:
    "junit_xml"    str    -- JUnitXmlPlugin이 after_session에서 적재
    "diagnostics"  list[str] -- DiagnosticsPlugin이 실패 상세를 누적

표준 플러그인: progress(콘솔), junit_xml, tap, diagnostics.
모든 표준 플러그인 출력은 결정적이다(시간·임의 값 없음).
"""
from __future__ import annotations

import sys
from abc import ABC
from typing import TextIO

from .core import CaseResult, CaseState, SessionResult, SuiteResult, count_states
from .junit import render_junit_xml


class Plugin(ABC):
    """플러그인 프로토콜. 기본 구현은 모두 no-op이며 필요한 훅만 재정의한다.

    blocked 케이스와 fatal로 진입하지 못한 스위트에는 훅이 호출되지
    않는다(실행된 대상에만 훅이 발화한다).
    """

    def before_session(self, session: SessionResult) -> None:
        """세션 실행 직전."""

    def after_session(self, session: SessionResult) -> None:
        """세션 실행 직후(abort 여부와 무관하게 항상 호출된다)."""

    def before_suite(self, suite: SuiteResult) -> None:
        """스위트 시작 직전."""

    def after_suite(self, suite: SuiteResult) -> None:
        """스위트 종료 직후."""

    def before_case(self, case: CaseResult) -> None:
        """케이스 시작 직전(state는 not_started 또는 skipped 예정)."""

    def after_case(self, case: CaseResult) -> None:
        """케이스 종료 직후(state는 종료 상태)."""


class ProgressPlugin(Plugin):
    """콘솔 진행 플러그인. 스위트 시작·케이스 종료·세션 요약 줄을 출력한다.

    출력 예:
        SUITE m0_examples
          PASSED verify_passes
        SUMMARY passed=1 failed=0 incomplete=0 error=0 skipped=0 blocked=0
    """

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream if stream is not None else sys.stdout

    def before_suite(self, suite: SuiteResult) -> None:
        print(f"SUITE {suite.name}", file=self._stream)

    def after_case(self, case: CaseResult) -> None:
        print(f"  {case.state.value.upper()} {case.name}", file=self._stream)

    def after_session(self, session: SessionResult) -> None:
        counts = count_states(session)
        summary = " ".join(
            f"{state.value}={counts[state]}"
            for state in (
                CaseState.PASSED,
                CaseState.FAILED,
                CaseState.INCOMPLETE,
                CaseState.ERROR,
                CaseState.SKIPPED,
                CaseState.BLOCKED,
            )
        )
        print(f"SUMMARY {summary}", file=self._stream)


class JunitXmlPlugin(Plugin):
    """JUnit XML 플러그인. after_session에서 렌더링해 버스와(선택) 파일에 기록.

    파일 기록은 newline="\\n"로 강제해 OS 줄바꿈 차이를 제거한다(결정론).
    """

    def __init__(self, path: str | None = None) -> None:
        self._path = path

    def after_session(self, session: SessionResult) -> None:
        xml = render_junit_xml(session)
        session.bus["junit_xml"] = xml
        if self._path is not None:
            with open(self._path, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(xml)


class TapPlugin(Plugin):
    """TAP(Test Anything Protocol) version 13 플러그인.

    after_session에서 전체 문서를 한 번에 출력한다(blocked 케이스도
    포함하기 위함). 상태 매핑:
        passed     -> ok
        skipped    -> ok  # SKIP <사유>
        incomplete -> ok  # SKIP <전제 미충족 메시지>
        blocked    -> ok  # SKIP <blocked 메시지>
        failed     -> not ok
        error      -> not ok
    """

    _OK_STATES = (
        CaseState.PASSED,
        CaseState.SKIPPED,
        CaseState.INCOMPLETE,
        CaseState.BLOCKED,
    )

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream if stream is not None else sys.stdout

    def after_session(self, session: SessionResult) -> None:
        print("TAP version 13", file=self._stream)
        number = 0
        for suite in session.suites:
            print(f"# suite: {suite.name}", file=self._stream)
            for case in suite.cases:
                number += 1
                if case.state in self._OK_STATES:
                    print(f"ok {number} - {case.name}{self._directive(case)}", file=self._stream)
                else:
                    print(f"not ok {number} - {case.name}", file=self._stream)
        print(f"1..{number}", file=self._stream)

    def _directive(self, case: CaseResult) -> str:
        if case.state is CaseState.PASSED:
            return ""
        if case.state is CaseState.SKIPPED:
            return f" # SKIP {case.message.removeprefix('skipped: ')}"
        return f" # SKIP {case.message}"


class DiagnosticsPlugin(Plugin):
    """실패 상세 수집 플러그인. failed·error 케이스의 상세를 버스에 누적한다.

    버스 키 "diagnostics"의 값은 list[str]이며 케이스 종료 순서대로 쌓인다.
    """

    def __init__(self) -> None:
        self._collected: list[str] | None = None

    def before_session(self, session: SessionResult) -> None:
        existing = session.bus.get("diagnostics")
        if isinstance(existing, list):
            self._collected = existing
            return
        self._collected = []
        session.bus["diagnostics"] = self._collected

    def after_case(self, case: CaseResult) -> None:
        if case.state not in (CaseState.FAILED, CaseState.ERROR):
            return
        if self._collected is None:
            return
        lines = [f"[{case.state.value}] {case.classname}.{case.name}: {case.message}"]
        lines.extend(diagnostic.render() for diagnostic in case.diagnostics)
        self._collected.append("\n".join(lines))
