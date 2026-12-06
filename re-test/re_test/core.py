"""xUnit 코어 (R3_63 §3 DT-02): TestCase·TestSuite·TestRunner·수명주기 상태 기계.

수명주기: not_started -> running -> {passed, failed, incomplete, error,
skipped, blocked}. 허용 전이는 _TRANSITIONS 표 하나로 고정되며, 표 밖의
전이는 InvalidStateTransition 이다. 전이 표 전문은 docs/dynamic_m0.md 의
상태 전이 표와 1:1로 대응한다.

실행 규칙(결정론):
- 케이스는 등록 순서대로 실행된다. 같은 입력 -> 같은 결과·같은 XML.
- setup 성공 시에만 본문이 실행된다.
- 본문 판정(assume·assert·예외)은 즉시 상태로 반영된다.
- 정리 스택은 setup 시작 시점부터 역순(LIFO)으로 해제되며, TestCase.teardown
  은 가장 먼저 쌓여 마지막에 해제된다.
- 해제 단계에서 어떤 동사든 미충족이면 error로 격상한다
  (전이 표의 terminal --raise--> error). 이미 error인 경우 첫 메시지를
  유지하고 진단만 누적한다.
- fatal 미충족: 현재 케이스 error, 이후 모든 케이스 blocked, 실행 중단.
  blocked 케이스와 중단된 스위트에는 훅이 호출되지 않는다.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

from .verdict import (
    AssertionFailed,
    AssumptionUnmet,
    Constraint,
    Diagnostic,
    FatalAbort,
    InvalidStateTransition,
    TestFrameworkError,
    Verb,
    VerbEffect,
    constraint_diagnostic,
    decide,
    make_diagnostic,
)

if TYPE_CHECKING:
    from .plugins import Plugin

PhaseFn = Callable[["CaseContext"], None]
TestFn = PhaseFn


class CaseState(Enum):
    """케이스 수명주기 상태."""

    NOT_STARTED = "not_started"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    INCOMPLETE = "incomplete"
    ERROR = "error"
    SKIPPED = "skipped"
    BLOCKED = "blocked"


class CaseEvent(Enum):
    """상태 전이를 일으키는 사건."""

    START = "start"
    PASS = "pass"
    FAIL = "fail"
    END_INCOMPLETE = "end_incomplete"
    RAISE = "raise"
    SKIP = "skip"
    ABORT = "abort"


_TRANSITIONS: dict[tuple[CaseState, CaseEvent], CaseState] = {
    (CaseState.NOT_STARTED, CaseEvent.START): CaseState.RUNNING,
    (CaseState.NOT_STARTED, CaseEvent.SKIP): CaseState.SKIPPED,
    (CaseState.NOT_STARTED, CaseEvent.ABORT): CaseState.BLOCKED,
    (CaseState.RUNNING, CaseEvent.PASS): CaseState.PASSED,
    (CaseState.RUNNING, CaseEvent.FAIL): CaseState.FAILED,
    (CaseState.RUNNING, CaseEvent.END_INCOMPLETE): CaseState.INCOMPLETE,
    (CaseState.RUNNING, CaseEvent.RAISE): CaseState.ERROR,
    (CaseState.PASSED, CaseEvent.RAISE): CaseState.ERROR,
    (CaseState.FAILED, CaseEvent.RAISE): CaseState.ERROR,
    (CaseState.INCOMPLETE, CaseEvent.RAISE): CaseState.ERROR,
    (CaseState.ERROR, CaseEvent.RAISE): CaseState.ERROR,
}


def transition(state: CaseState, event: CaseEvent) -> CaseState:
    """상태 전이 표를 조회한다. 표 밖 전이는 InvalidStateTransition."""
    try:
        return _TRANSITIONS[(state, event)]
    except KeyError:
        raise InvalidStateTransition(
            f"illegal transition {state.value} --{event.value}--> ?"
        ) from None


class TestCase:
    """함수 단위 테스트 케이스. 등록 순서가 곧 실행·출력 순서다.

    state는 수명주기 상태 기계의 원본이다. TestRunner가 실행하면서 전이
    표대로 갱신하며, blocked 케이스는 실행되지 않았으므로 not_started에
    머문다.
    """

    # pytest 수집 대상이 아님을 표시(이 클래스는 도구 자체다).
    __test__ = False

    def __init__(
        self,
        name: str,
        fn: TestFn,
        *,
        skip_reason: str | None = None,
        setup: PhaseFn | None = None,
        teardown: PhaseFn | None = None,
        description: str = "",
    ) -> None:
        self.name = name
        self.fn = fn
        self.skip_reason = skip_reason
        self.setup = setup
        self.teardown = teardown
        self.description = description
        self.state = CaseState.NOT_STARTED

    def advance(self, event: CaseEvent) -> None:
        """상태 전이 표를 통해 이 케이스의 상태를 전이한다."""
        self.state = transition(self.state, event)

    def reset(self) -> None:
        """not_started로 되돌린다. 러너가 실행 시작 시 쓰는 초기화다.

        전이 표 밖의 유일한 직접 대입이다. 같은 TestCase를 여러 번
        실행해도 같은 결과를 얻게 한다(결정론).
        """
        self.state = CaseState.NOT_STARTED


class TestSuite:
    """케이스 모음. add() 등록 순서를 보존하고 이름 중복을 금지한다."""

    # pytest 수집 대상이 아님을 표시(이 클래스는 도구 자체다).
    __test__ = False

    def __init__(self, name: str) -> None:
        self.name = name
        self._cases: list[TestCase] = []

    def add(self, case: TestCase) -> TestCase:
        """케이스를 등록 순서 끝에 추가한다. 같은 스위트 내 이름 중복은 오류."""
        if any(existing.name == case.name for existing in self._cases):
            raise TestFrameworkError(
                f"duplicate case name in suite '{self.name}': {case.name}"
            )
        self._cases.append(case)
        return case

    def cases(self) -> tuple[TestCase, ...]:
        """등록 순서의 케이스 튜플."""
        return tuple(self._cases)


@dataclass
class CaseResult:
    """케이스 하나의 최종 기록."""

    name: str
    classname: str
    state: CaseState
    message: str
    diagnostics: list[Diagnostic] = field(default_factory=list)


@dataclass
class SuiteResult:
    """스위트 하나의 최종 기록(케이스 등록 순서 보존)."""

    name: str
    cases: list[CaseResult] = field(default_factory=list)


@dataclass
class SessionResult:
    """한 번의 실행 전체 기록. bus는 플러그인 간 데이터 버스다."""

    name: str
    suites: list[SuiteResult] = field(default_factory=list)
    bus: dict[str, object] = field(default_factory=dict)


_COUNT_ORDER: tuple[CaseState, ...] = (
    CaseState.PASSED,
    CaseState.FAILED,
    CaseState.INCOMPLETE,
    CaseState.ERROR,
    CaseState.SKIPPED,
    CaseState.BLOCKED,
)


def count_states(session: SessionResult) -> dict[CaseState, int]:
    """세션 전체의 종료 상태별 케이스 수(고정 키 순서, 결정론)."""
    counts: dict[CaseState, int] = {state: 0 for state in _COUNT_ORDER}
    for suite in session.suites:
        for case in suite.cases:
            counts[case.state] = counts.get(case.state, 0) + 1
    return counts


class CaseContext:
    """케이스 본문에 주입되는 판정 맥락.

    4개 판정 동사(verify·assume·assert_that·fatal), 제약 평가(expect),
    정리 스택(push_cleanup)을 제공한다. 진단은 케이스 결과에 순서대로
    쌓인다.
    """

    def __init__(
        self,
        diagnostics: list[Diagnostic],
        cleanups: list[PhaseFn],
    ) -> None:
        self._diagnostics = diagnostics
        self._cleanups = cleanups

    def _judge(
        self,
        verb: Verb,
        condition: bool,
        message: str,
        values: dict[str, object],
    ) -> tuple[VerbEffect, Diagnostic | None]:
        """공용 판정: decide()로 효과를 얻고, 미충족이면 진단을 남긴다."""
        effect = decide(verb, condition)
        diagnostic: Diagnostic | None = None
        if not condition:
            diagnostic = make_diagnostic(verb, message, values)
            self._diagnostics.append(diagnostic)
        return effect, diagnostic

    def verify(self, condition: bool, message: str = "", **values: object) -> None:
        """verify(cond, msg): 기록·계속. 미충족 진단을 남기고 실행은 계속된다."""
        self._judge(Verb.VERIFY, condition, message, values)

    def assume(self, condition: bool, message: str = "", **values: object) -> None:
        """assume(cond, msg): 미충족 시 케이스가 incomplete로 끝난다."""
        effect, diagnostic = self._judge(Verb.ASSUME, condition, message, values)
        if effect is VerbEffect.END_INCOMPLETE and diagnostic is not None:
            raise AssumptionUnmet(diagnostic.message)

    def assert_that(
        self, condition: bool, message: str = "", **values: object
    ) -> None:
        """assert 동사(예약어 회피 이름): 미충족 시 케이스가 failed로 끝난다."""
        effect, diagnostic = self._judge(Verb.ASSERT, condition, message, values)
        if effect is VerbEffect.END_FAILED and diagnostic is not None:
            raise AssertionFailed(diagnostic.message)

    def fatal(self, condition: bool, message: str = "", **values: object) -> None:
        """fatal(cond, msg): 미충족 시 실행 전체가 중단되고 이후 케이스는 blocked."""
        effect, diagnostic = self._judge(Verb.FATAL, condition, message, values)
        if effect is VerbEffect.ABORT_RUN and diagnostic is not None:
            raise FatalAbort(diagnostic.message)

    def expect(
        self,
        actual: object,
        constraint: Constraint,
        message: str = "",
        **values: object,
    ) -> None:
        """제약 객체 평가. verify와 같은 의미(기록·계속)다."""
        if constraint.check(actual).passed:
            return
        self._diagnostics.append(
            constraint_diagnostic(actual, constraint, message, values)
        )

    def push_cleanup(self, callback: PhaseFn) -> None:
        """정리 스택에 해제 동작을 쌓는다. 역순(LIFO)으로 해제된다."""
        self._cleanups.append(callback)

    def add_diagnostic(self, diagnostic: Diagnostic) -> None:
        """(런너 내부용) 진단을 직접 추가한다."""
        self._diagnostics.append(diagnostic)


class PhaseEffect(Enum):
    """실행 단계(setup/본문/해제)의 결과 효과."""

    END_INCOMPLETE = "end_incomplete"
    END_FAILED = "end_failed"
    ERROR = "error"
    ABORT_RUN = "abort_run"


@dataclass(frozen=True)
class PhaseOutcome:
    """단계 판정 결과: 효과와 결과 메시지."""

    effect: PhaseEffect
    message: str


_OUTCOME_EVENT: dict[PhaseEffect, CaseEvent] = {
    PhaseEffect.END_INCOMPLETE: CaseEvent.END_INCOMPLETE,
    PhaseEffect.END_FAILED: CaseEvent.FAIL,
    PhaseEffect.ERROR: CaseEvent.RAISE,
    PhaseEffect.ABORT_RUN: CaseEvent.RAISE,
}


class TestRunner:
    """스위트들을 등록 순서대로 실행하고 결과를 결정적으로 수집한다.

    훅 호출 순서: before_session -> (스위트별 before_suite -> 케이스별
    before_case/after_case -> after_suite) -> after_session. 모든 훅은
    플러그인 등록 순서대로 호출된다. blocked 케이스와 fatal로 진입하지
    못한 스위트에는 훅이 호출되지 않는다.
    """

    # pytest 수집 대상이 아님을 표시(이 클래스는 도구 자체다).
    __test__ = False

    def __init__(self, plugins: Sequence[Plugin] | None = None) -> None:
        self._plugins: tuple[Plugin, ...] = (
            tuple(plugins) if plugins is not None else ()
        )

    def run(self, suites: Sequence[TestSuite]) -> SessionResult:
        """스위트 전체를 실행한다. fatal 이후 케이스는 blocked로 기록된다."""
        session = SessionResult(name="session", suites=[], bus={})
        for plugin in self._plugins:
            plugin.before_session(session)
        fatal_case: str | None = None
        for suite in suites:
            suite_result = SuiteResult(name=suite.name, cases=[])
            entered = fatal_case is None
            if entered:
                for plugin in self._plugins:
                    plugin.before_suite(suite_result)
            for case in suite.cases():
                if fatal_case is not None:
                    suite_result.cases.append(
                        self._blocked_result(case, suite.name, fatal_case)
                    )
                    continue
                case_result, aborted = self._run_case(case, suite.name)
                suite_result.cases.append(case_result)
                if aborted:
                    fatal_case = case_result.name
            if entered:
                for plugin in self._plugins:
                    plugin.after_suite(suite_result)
            session.suites.append(suite_result)
        for plugin in self._plugins:
            plugin.after_session(session)
        return session

    def run_suite(self, suite: TestSuite) -> SessionResult:
        """스위트 하나만 실행하는 편의 메서드."""
        return self.run([suite])

    def _run_case(self, case: TestCase, classname: str) -> tuple[CaseResult, bool]:
        case.reset()
        result = CaseResult(
            name=case.name,
            classname=classname,
            state=case.state,
            message="",
        )

        def apply(event: CaseEvent) -> None:
            """TestCase.state가 원본이고 CaseResult가 이를 반영한다."""
            case.advance(event)
            result.state = case.state

        for plugin in self._plugins:
            plugin.before_case(result)
        if case.skip_reason is not None:
            apply(CaseEvent.SKIP)
            result.message = f"skipped: {case.skip_reason}"
            for plugin in self._plugins:
                plugin.after_case(result)
            return result, False
        apply(CaseEvent.START)
        cleanups: list[PhaseFn] = []
        if case.teardown is not None:
            # 제공된 teardown을 가장 먼저 쌓아 역순 해제 시 마지막에 실행된다.
            cleanups.append(case.teardown)
        ctx = CaseContext(result.diagnostics, cleanups)
        outcome: PhaseOutcome | None = None
        if case.setup is not None:
            outcome = self._phase_outcome(case.setup, ctx, "setup")
        if outcome is None:
            outcome = self._phase_outcome(case.fn, ctx, "body")
        aborted = False
        if outcome is not None:
            aborted = outcome.effect is PhaseEffect.ABORT_RUN
            apply(_OUTCOME_EVENT[outcome.effect])
            result.message = outcome.message
        for cleanup in reversed(cleanups):
            cleanup_outcome = self._phase_outcome(cleanup, ctx, "teardown")
            if cleanup_outcome is None:
                continue
            if cleanup_outcome.effect is PhaseEffect.ABORT_RUN:
                aborted = True
            if result.state is not CaseState.ERROR:
                # 해제 단계 미충족은 error로 격상한다. 이미 error면 첫 메시지를
                # 유지하고 진단만 누적된다.
                apply(CaseEvent.RAISE)
                result.message = cleanup_outcome.message
        if result.state is CaseState.RUNNING:
            apply(CaseEvent.PASS)
        for plugin in self._plugins:
            plugin.after_case(result)
        return result, aborted

    def _phase_outcome(
        self, fn: PhaseFn, ctx: CaseContext, phase: str
    ) -> PhaseOutcome | None:
        """단계 하나를 실행하고 미충족 결과를 PhaseOutcome으로 분류한다.

        동사 미충족의 진단은 동사 자체가 이미 남겼으므로 여기서는 예외
        (unexpected exception)만 진단으로 남긴다.
        """
        try:
            fn(ctx)
        except FatalAbort as exc:
            return PhaseOutcome(PhaseEffect.ABORT_RUN, f"fatal: {exc}")
        except AssumptionUnmet as exc:
            return PhaseOutcome(PhaseEffect.END_INCOMPLETE, f"assumption unmet: {exc}")
        except AssertionFailed as exc:
            return PhaseOutcome(PhaseEffect.END_FAILED, str(exc))
        except Exception as exc:
            message = f"{phase} raised {type(exc).__name__}: {exc}"
            ctx.add_diagnostic(Diagnostic(message, ""))
            return PhaseOutcome(PhaseEffect.ERROR, message)
        return None

    def _blocked_result(
        self, case: TestCase, classname: str, fatal_case: str
    ) -> CaseResult:
        result = CaseResult(
            name=case.name,
            classname=classname,
            state=CaseState.NOT_STARTED,
            message="",
        )
        result.state = transition(result.state, CaseEvent.ABORT)
        result.message = f"blocked: run aborted by fatal verdict in '{fatal_case}'"
        return result
