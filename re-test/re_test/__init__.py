"""re_test -- xUnit 계열 동적 분석 테스트 도구 (R3_63 §3 M0).

디렉터 이름은 re-test(대시), 임포트 이름은 re_test 다. 구성:
    re_test.core     TestCase·TestSuite·TestRunner·수명주기 상태 기계 (DT-02)
    re_test.verdict  4개 판정 동사·제약 객체·진단 객체 (DT-04)
    re_test.plugins  플러그인 프로토콜·데이터 버스·표준 플러그인 (DT-05)
    re_test.junit    결정적 JUnit XML 생성

이 패키지는 표준 라이브러리만 의존한다(외부 의존 금지 철칙).
"""
from .core import (
    CaseContext,
    CaseEvent,
    CaseResult,
    CaseState,
    PhaseEffect,
    PhaseOutcome,
    SessionResult,
    SuiteResult,
    TestCase,
    TestRunner,
    TestSuite,
    count_states,
    transition,
)
from .junit import Counts, render_junit_xml, session_counts, suite_counts
from .plugins import (
    DiagnosticsPlugin,
    JunitXmlPlugin,
    Plugin,
    ProgressPlugin,
    TapPlugin,
)
from .verdict import (
    AssertionFailed,
    AssumptionUnmet,
    CloseTo,
    Constraint,
    ConstraintCheck,
    Diagnostic,
    EqualTo,
    FatalAbort,
    HasLength,
    InvalidStateTransition,
    TestFrameworkError,
    Throws,
    Verb,
    VerbEffect,
    close_to,
    decide,
    equal_to,
    format_values,
    has_length,
    make_diagnostic,
    throws,
)

__all__ = [
    "AssertionFailed",
    "AssumptionUnmet",
    "CaseContext",
    "CaseEvent",
    "CaseResult",
    "CaseState",
    "CloseTo",
    "Counts",
    "Constraint",
    "ConstraintCheck",
    "DiagnosticsPlugin",
    "Diagnostic",
    "EqualTo",
    "FatalAbort",
    "HasLength",
    "InvalidStateTransition",
    "JunitXmlPlugin",
    "PhaseEffect",
    "PhaseOutcome",
    "Plugin",
    "ProgressPlugin",
    "SessionResult",
    "SuiteResult",
    "TapPlugin",
    "TestCase",
    "TestFrameworkError",
    "TestRunner",
    "TestSuite",
    "Throws",
    "Verb",
    "VerbEffect",
    "close_to",
    "count_states",
    "decide",
    "equal_to",
    "format_values",
    "has_length",
    "make_diagnostic",
    "render_junit_xml",
    "session_counts",
    "suite_counts",
    "throws",
    "transition",
]
