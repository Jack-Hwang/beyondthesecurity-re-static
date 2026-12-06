"""re_test.core 단위 인수시험: 상태 기계·판정 동사·제약·정리 스택·플러그인."""
from __future__ import annotations

import io
from typing import cast

from re_test import (
    CaseContext,
    CaseEvent,
    CaseResult,
    CaseState,
    DiagnosticsPlugin,
    Plugin,
    ProgressPlugin,
    SessionResult,
    SuiteResult,
    TapPlugin,
    TestCase,
    TestRunner,
    TestSuite,
    close_to,
    count_states,
    equal_to,
    has_length,
    throws,
)
from re_test.core import _TRANSITIONS, PhaseFn, transition
from re_test.verdict import (
    TestFrameworkError,
    Verb,
    VerbEffect,
    decide,
)


def run_single(
    case: TestCase, plugins: list[Plugin] | None = None
) -> tuple[SessionResult, CaseResult]:
    """케이스 하나를 스위트에 담아 실행하고 세션과 결과를 돌려준다."""
    suite = TestSuite("core_suite")
    suite.add(case)
    session = TestRunner(plugins).run([suite])
    only_case = session.suites[0].cases[0]
    return session, only_case


def pass_case(name: str = "pass_case") -> TestCase:
    def body(ctx: CaseContext) -> None:
        ctx.verify(True, "always true")

    return TestCase(name, body)


def fail_case(name: str = "fail_case") -> TestCase:
    def body(ctx: CaseContext) -> None:
        ctx.assert_that(False, "boom", actual=5)

    return TestCase(name, body)


def must_not_run(ctx: CaseContext) -> None:
    ctx.assert_that(False, "this body must not execute")


# --- 상태 기계 -------------------------------------------------------------


def test_transition_table_all_rows() -> None:
    """전이 표의 모든 행과 표 밖 모든 조합을 검증한다."""
    checked_legal = 0
    for state in CaseState:
        for event in CaseEvent:
            expected = _TRANSITIONS.get((state, event))
            if expected is None:
                try:
                    transition(state, event)
                except TestFrameworkError as exc:
                    assert state.value in str(exc)
                    assert event.value in str(exc)
                else:
                    raise AssertionError(
                        f"transition {state.value}--{event.value} must be illegal"
                    )
            else:
                assert transition(state, event) is expected
                checked_legal += 1
    assert checked_legal == len(_TRANSITIONS)


def test_transition_table_contents() -> None:
    """상태 전이 문서(docs/dynamic_m0.md)의 표와 동일한지 고정한다."""
    assert transition(CaseState.NOT_STARTED, CaseEvent.START) is CaseState.RUNNING
    assert transition(CaseState.NOT_STARTED, CaseEvent.SKIP) is CaseState.SKIPPED
    assert transition(CaseState.NOT_STARTED, CaseEvent.ABORT) is CaseState.BLOCKED
    assert transition(CaseState.RUNNING, CaseEvent.PASS) is CaseState.PASSED
    assert transition(CaseState.RUNNING, CaseEvent.FAIL) is CaseState.FAILED
    assert (
        transition(CaseState.RUNNING, CaseEvent.END_INCOMPLETE)
        is CaseState.INCOMPLETE
    )
    assert transition(CaseState.RUNNING, CaseEvent.RAISE) is CaseState.ERROR
    assert transition(CaseState.PASSED, CaseEvent.RAISE) is CaseState.ERROR
    assert transition(CaseState.FAILED, CaseEvent.RAISE) is CaseState.ERROR
    assert transition(CaseState.INCOMPLETE, CaseEvent.RAISE) is CaseState.ERROR
    assert transition(CaseState.ERROR, CaseEvent.RAISE) is CaseState.ERROR


def test_case_starts_not_started_and_advances() -> None:
    case = pass_case()
    assert case.state is CaseState.NOT_STARTED
    case.advance(CaseEvent.START)
    assert case.state is CaseState.RUNNING
    case.advance(CaseEvent.PASS)
    assert case.state is CaseState.PASSED


def test_duplicate_case_name_rejected() -> None:
    suite = TestSuite("dup")
    suite.add(pass_case("same"))
    try:
        suite.add(pass_case("same"))
    except TestFrameworkError as exc:
        assert "duplicate case name" in str(exc)
    else:
        raise AssertionError("duplicate name must be rejected")
    assert len(suite.cases()) == 1


# --- 판정 동사 -------------------------------------------------------------


def test_decide_table_is_the_single_semantic_source() -> None:
    """4 동사 의미표: docs/dynamic_m0.md 의 동사 표와 동일하다."""
    assert decide(Verb.VERIFY, True) is VerbEffect.CONTINUE
    assert decide(Verb.VERIFY, False) is VerbEffect.CONTINUE
    assert decide(Verb.ASSUME, True) is VerbEffect.CONTINUE
    assert decide(Verb.ASSUME, False) is VerbEffect.END_INCOMPLETE
    assert decide(Verb.ASSERT, True) is VerbEffect.CONTINUE
    assert decide(Verb.ASSERT, False) is VerbEffect.END_FAILED
    assert decide(Verb.FATAL, True) is VerbEffect.CONTINUE
    assert decide(Verb.FATAL, False) is VerbEffect.ABORT_RUN


def test_verify_records_and_continues() -> None:
    seen: list[str] = []

    def body(ctx: CaseContext) -> None:
        ctx.verify(False, "first problem", observed="bad")
        seen.append("reached-after-verify")
        ctx.verify(True, "second check passes")

    _, result = run_single(TestCase("verify_case", body))
    assert seen == ["reached-after-verify"]
    assert result.state is CaseState.PASSED
    assert len(result.diagnostics) == 1
    assert result.diagnostics[0].message == "first problem"
    assert result.diagnostics[0].detail == "observed = 'bad'"
    assert result.diagnostics[0].render() == "first problem\nobserved = 'bad'"


def test_verify_without_message_uses_default() -> None:
    def body(ctx: CaseContext) -> None:
        ctx.verify(False)

    _, result = run_single(TestCase("verify_default", body))
    assert result.diagnostics[0].message == "verify condition was false"


def test_assume_ends_incomplete_and_stops_body() -> None:
    seen: list[str] = []

    def body(ctx: CaseContext) -> None:
        ctx.assume(False, "precondition missing")
        seen.append("unreachable")

    def cleanup(ctx: CaseContext) -> None:
        seen.append("cleanup-ran")

    _, result = run_single(TestCase("assume_case", body, teardown=cleanup))
    assert seen == ["cleanup-ran"]
    assert result.state is CaseState.INCOMPLETE
    assert result.message == "assumption unmet: precondition missing"
    assert len(result.diagnostics) == 1


def test_assert_ends_failed() -> None:
    _, result = run_single(fail_case())
    assert result.state is CaseState.FAILED
    assert result.message == "boom"
    assert result.diagnostics[0].detail == "actual = 5"


def test_unexpected_exception_marks_error() -> None:
    def body(ctx: CaseContext) -> None:
        raise ValueError("exploded")

    _, result = run_single(TestCase("error_case", body))
    assert result.state is CaseState.ERROR
    assert result.message == "body raised ValueError: exploded"
    assert len(result.diagnostics) == 1
    assert result.diagnostics[0].message == "body raised ValueError: exploded"


def test_setup_failure_prevents_body() -> None:
    seen: list[str] = []

    def body(ctx: CaseContext) -> None:
        seen.append("body-ran")

    def setup_assert(ctx: CaseContext) -> None:
        ctx.assert_that(False, "setup check failed")

    _, result = run_single(
        TestCase("setup_assert_case", body, setup=setup_assert)
    )
    assert seen == []
    assert result.state is CaseState.FAILED
    assert result.message == "setup check failed"

    def setup_raises(ctx: CaseContext) -> None:
        raise KeyError("missing")

    _, result = run_single(TestCase("setup_raise_case", body, setup=setup_raises))
    assert seen == []
    assert result.state is CaseState.ERROR
    assert result.message == "setup raised KeyError: 'missing'"


def test_setup_assume_ends_incomplete() -> None:
    def setup_assume(ctx: CaseContext) -> None:
        ctx.assume(False, "env not ready")

    _, result = run_single(
        TestCase("setup_assume_case", must_not_run, setup=setup_assume)
    )
    assert result.state is CaseState.INCOMPLETE


# --- setup/teardown 스택 ---------------------------------------------------


def test_teardown_stack_released_in_reverse_order() -> None:
    log: list[str] = []

    def cleanup_a(ctx: CaseContext) -> None:
        log.append("a")

    def cleanup_b(ctx: CaseContext) -> None:
        log.append("b")

    def provided_teardown(ctx: CaseContext) -> None:
        log.append("teardown")

    def body(ctx: CaseContext) -> None:
        ctx.push_cleanup(cleanup_a)
        ctx.push_cleanup(cleanup_b)

    _, result = run_single(
        TestCase("stack_case", body, teardown=provided_teardown)
    )
    assert log == ["b", "a", "teardown"]
    assert result.state is CaseState.PASSED


def test_teardown_runs_after_failed_body() -> None:
    log: list[str] = []

    def cleanup(ctx: CaseContext) -> None:
        log.append("cleanup-ran")

    def body(ctx: CaseContext) -> None:
        ctx.assert_that(False, "body fails")

    _, result = run_single(TestCase("teardown_after_fail", body, teardown=cleanup))
    assert log == ["cleanup-ran"]
    assert result.state is CaseState.FAILED


def test_teardown_failure_upgrades_passed_to_error() -> None:
    def cleanup(ctx: CaseContext) -> None:
        raise RuntimeError("release failed")

    def body(ctx: CaseContext) -> None:
        ctx.verify(True, "body is fine")

    _, result = run_single(TestCase("upgrade_case", body, teardown=cleanup))
    assert result.state is CaseState.ERROR
    assert result.message == "teardown raised RuntimeError: release failed"


def test_teardown_failure_upgrades_failed_to_error() -> None:
    def cleanup(ctx: CaseContext) -> None:
        ctx.assert_that(False, "cleanup check failed")

    def body(ctx: CaseContext) -> None:
        ctx.assert_that(False, "body boom")

    _, result = run_single(TestCase("fail_upgrade_case", body, teardown=cleanup))
    assert result.state is CaseState.ERROR
    assert result.message == "cleanup check failed"
    # 본문 진단과 해제 진단이 모두 남는다
    assert [d.message for d in result.diagnostics] == [
        "body boom",
        "cleanup check failed",
    ]


def test_second_teardown_failure_keeps_first_error_message() -> None:
    def cleanup_one(ctx: CaseContext) -> None:
        raise ValueError("first failure")

    def cleanup_two(ctx: CaseContext) -> None:
        raise TypeError("second failure")

    def body(ctx: CaseContext) -> None:
        ctx.push_cleanup(cleanup_two)
        ctx.push_cleanup(cleanup_one)  # 역순 해제: cleanup_one이 먼저 실행된다

    _, result = run_single(TestCase("double_broken_case", body))
    assert result.state is CaseState.ERROR
    assert result.message == "teardown raised ValueError: first failure"
    assert [d.message for d in result.diagnostics][-1] == (
        "teardown raised TypeError: second failure"
    )


# --- 제약 객체 -------------------------------------------------------------


def test_constraint_equal_to() -> None:
    ok = equal_to(4)
    assert ok.describe() == "equal_to(4)"
    assert ok.check(4).passed is True
    assert ok.check(4).detail == ""
    bad = ok.check(5)
    assert bad.passed is False
    assert bad.detail == "expected 4, got 5"


def test_constraint_close_to_abs_and_rel() -> None:
    abs_ok = close_to(3.14, abs_tol=0.01)
    assert abs_ok.check(3.14159).passed is True
    assert abs_ok.check(3.2).passed is False

    rel_ok = close_to(105.0, rel_tol=0.1)
    assert rel_ok.check(100.0).passed is True
    assert rel_ok.check(80.0).passed is False

    no_tolerance = close_to(1.0)
    assert no_tolerance.check(1.0).passed is True
    assert no_tolerance.check(1.00001).passed is False

    non_number = close_to(1.0, abs_tol=10.0).check("not a number")
    assert non_number.passed is False
    assert "requires a number" in non_number.detail


def test_constraint_has_length() -> None:
    ok = has_length(3)
    assert ok.describe() == "has_length(3)"
    assert ok.check([1, 2, 3]).passed is True
    assert ok.check((1, 2, 3)).passed is True
    wrong = ok.check([1])
    assert wrong.passed is False
    assert wrong.detail == "expected length 3, got 1 from [1]"
    non_sized = ok.check(3)
    assert non_sized.passed is False
    assert "requires a sized value" in non_sized.detail


def test_constraint_throws() -> None:
    def raises_value_error() -> int:
        raise ValueError("bad input")

    def raises_key_error() -> int:
        raise KeyError("missing")

    def returns_two() -> int:
        return 2

    constraint = throws(ValueError)
    assert constraint.describe() == "throws(ValueError)"
    assert constraint.check(raises_value_error).passed is True
    wrong_type = constraint.check(raises_key_error)
    assert wrong_type.passed is False
    assert "raised KeyError: 'missing'" in wrong_type.detail
    no_raise = constraint.check(returns_two)
    assert no_raise.passed is False
    assert "no exception raised" in no_raise.detail
    non_callable = constraint.check(42)
    assert non_callable.passed is False
    assert "expects a callable" in non_callable.detail

    either = throws((ValueError, KeyError))
    assert either.describe() == "throws(ValueError, KeyError)"
    assert either.check(raises_key_error).passed is True


def test_throws_rejects_non_exception_argument() -> None:
    try:
        throws(42)  # type: ignore[arg-type]
    except TestFrameworkError as exc:
        assert "exception type" in str(exc)
    else:
        raise AssertionError("throws must reject a non-exception type")
    try:
        throws((ValueError, 42))  # type: ignore[arg-type]
    except TestFrameworkError:
        pass
    else:
        raise AssertionError("throws must reject a tuple with a non-exception")


def test_expect_records_constraint_mismatch_and_continues() -> None:
    def body(ctx: CaseContext) -> None:
        ctx.expect(10, equal_to(4), "mismatch recorded", source="calc")
        ctx.verify(True, "continues after constraint mismatch")

    _, result = run_single(TestCase("expect_case", body))
    assert result.state is CaseState.PASSED
    assert len(result.diagnostics) == 1
    diagnostic = result.diagnostics[0]
    assert diagnostic.message == "mismatch recorded"
    assert diagnostic.detail == (
        "equal_to(4)\nactual = 10\nexpected 4, got 10\nsource = 'calc'"
    )


def test_expect_default_message_uses_constraint_description() -> None:
    def body(ctx: CaseContext) -> None:
        ctx.expect(10, equal_to(4))

    _, result = run_single(TestCase("expect_default_case", body))
    assert result.diagnostics[0].message == "constraint mismatch: equal_to(4)"


# --- fatal(간단 요약; 상세는 test_fatal_blocks.py) --------------------------


def test_fatal_case_error_and_rest_blocked() -> None:
    def fatal_body(ctx: CaseContext) -> None:
        ctx.fatal(False, "environment collapsed")

    suite = TestSuite("fatal_suite")
    suite.add(pass_case("before_fatal"))
    suite.add(TestCase("the_fatal", fatal_body))
    suite.add(TestCase("after_fatal", must_not_run))
    session = TestRunner().run([suite])
    states = [case.state for case in session.suites[0].cases]
    assert states == [CaseState.PASSED, CaseState.ERROR, CaseState.BLOCKED]


# --- 플러그인 프로토콜 ------------------------------------------------------


class RecordingPlugin(Plugin):
    """모든 훅 호출을 이름 순서대로 기록한다."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def before_session(self, session: SessionResult) -> None:
        self.calls.append("before_session")

    def after_session(self, session: SessionResult) -> None:
        self.calls.append("after_session")

    def before_suite(self, suite: SuiteResult) -> None:
        self.calls.append("before_suite")

    def after_suite(self, suite: SuiteResult) -> None:
        self.calls.append("after_suite")

    def before_case(self, case: CaseResult) -> None:
        self.calls.append(f"before_case:{case.name}")

    def after_case(self, case: CaseResult) -> None:
        self.calls.append(f"after_case:{case.name}:{case.state.value}")


def test_plugin_hook_order() -> None:
    recorder = RecordingPlugin()
    suite = TestSuite("hooks_suite")
    suite.add(pass_case("alpha"))
    suite.add(fail_case("beta"))
    TestRunner([recorder]).run([suite])
    assert recorder.calls == [
        "before_session",
        "before_suite",
        "before_case:alpha",
        "after_case:alpha:passed",
        "before_case:beta",
        "after_case:beta:failed",
        "after_suite",
        "after_session",
    ]


def test_plugins_run_in_registration_order() -> None:
    order: list[str] = []

    class OrderedPlugin(Plugin):
        def __init__(self, tag: str) -> None:
            self._tag = tag

        def before_session(self, session: SessionResult) -> None:
            order.append(self._tag)

    TestRunner([OrderedPlugin("first"), OrderedPlugin("second")]).run([])
    assert order == ["first", "second"]


def test_bus_shared_between_plugins() -> None:
    class WriterPlugin(Plugin):
        def before_session(self, session: SessionResult) -> None:
            session.bus["marker"] = "written-by-writer"

    class ReaderPlugin(Plugin):
        def __init__(self) -> None:
            self.observed: object = None

        def after_session(self, session: SessionResult) -> None:
            self.observed = session.bus.get("marker")

    reader = ReaderPlugin()
    session = TestRunner([WriterPlugin(), reader]).run([])
    assert reader.observed == "written-by-writer"
    assert session.bus["marker"] == "written-by-writer"


def test_blocked_cases_receive_no_hooks() -> None:
    def fatal_body(ctx: CaseContext) -> None:
        ctx.fatal(False, "stop everything")

    recorder = RecordingPlugin()
    suite = TestSuite("hook_fatal_suite")
    suite.add(TestCase("the_fatal", fatal_body))
    suite.add(pass_case("blocked_one"))
    TestRunner([recorder]).run([suite])
    assert "before_case:blocked_one" not in recorder.calls
    assert "after_case:blocked_one" not in recorder.calls
    assert recorder.calls[-1] == "after_session"


# --- 표준 플러그인 ----------------------------------------------------------


def test_standard_progress_output() -> None:
    stream = io.StringIO()
    suite = TestSuite("progress_suite")
    suite.add(pass_case("ok_case"))
    suite.add(fail_case("bad_case"))
    TestRunner([ProgressPlugin(stream)]).run([suite])
    assert stream.getvalue() == (
        "SUITE progress_suite\n"
        "  PASSED ok_case\n"
        "  FAILED bad_case\n"
        "SUMMARY passed=1 failed=1 incomplete=0 error=0 skipped=0 blocked=0\n"
    )


def test_standard_tap_output() -> None:
    stream = io.StringIO()
    suite = TestSuite("tap_suite")
    suite.add(pass_case("ok_case"))
    suite.add(TestCase("off_case", must_not_run, skip_reason="matrix off"))
    suite.add(fail_case("bad_case"))
    TestRunner([TapPlugin(stream)]).run([suite])
    assert stream.getvalue() == (
        "TAP version 13\n"
        "# suite: tap_suite\n"
        "ok 1 - ok_case\n"
        "ok 2 - off_case # SKIP matrix off\n"
        "not ok 3 - bad_case\n"
        "1..3\n"
    )


def test_standard_diagnostics_plugin_collects_failures_only() -> None:
    suite = TestSuite("diag_suite")
    suite.add(pass_case("ok_case"))
    suite.add(fail_case("bad_case"))
    session = TestRunner([DiagnosticsPlugin()]).run([suite])
    collected = cast("list[str]", session.bus["diagnostics"])
    assert collected == [
        "[failed] diag_suite.bad_case: boom\nboom\nactual = 5"
    ]


def test_standard_diagnostics_plugin_collects_errors() -> None:
    def broken_body(ctx: CaseContext) -> None:
        raise ZeroDivisionError("division by zero")

    suite = TestSuite("diag_error_suite")
    suite.add(TestCase("broken_case", broken_body))
    session = TestRunner([DiagnosticsPlugin()]).run([suite])
    collected = cast("list[str]", session.bus["diagnostics"])
    assert collected == [
        "[error] diag_error_suite.broken_case: body raised ZeroDivisionError: "
        "division by zero\n"
        "body raised ZeroDivisionError: division by zero"
    ]


# --- 계수 -------------------------------------------------------------------


def test_count_states_fixed_key_order() -> None:
    def fatal_body(ctx: CaseContext) -> None:
        ctx.fatal(False, "stop")

    def incomplete_body(ctx: CaseContext) -> None:
        ctx.assume(False, "unmet")

    suite = TestSuite("count_suite")
    suite.add(pass_case("a"))
    suite.add(fail_case("b"))
    suite.add(TestCase("c", incomplete_body))
    suite.add(TestCase("off", must_not_run, skip_reason="x"))
    suite.add(TestCase("d", fatal_body))
    suite.add(pass_case("blocked"))
    session = TestRunner().run([suite])
    counts = count_states(session)
    assert list(counts) == [
        CaseState.PASSED,
        CaseState.FAILED,
        CaseState.INCOMPLETE,
        CaseState.ERROR,
        CaseState.SKIPPED,
        CaseState.BLOCKED,
    ]
    assert counts == {
        CaseState.PASSED: 1,
        CaseState.FAILED: 1,
        CaseState.INCOMPLETE: 1,
        CaseState.ERROR: 1,
        CaseState.SKIPPED: 1,
        CaseState.BLOCKED: 1,
    }


def test_runner_runs_suites_in_registration_order() -> None:
    first = TestSuite("first_suite")
    first.add(pass_case("a1"))
    second = TestSuite("second_suite")
    second.add(pass_case("b1"))
    session = TestRunner().run([first, second])
    assert [suite.name for suite in session.suites] == ["first_suite", "second_suite"]
    assert session.suites[0].cases[0].classname == "first_suite"


# --- 임포트 표면 ------------------------------------------------------------


def test_phase_fn_alias_usable() -> None:
    fn: PhaseFn = lambda ctx: ctx.verify(True, "typed alias")
    assert callable(fn)
    fn(CaseContext([], []))
