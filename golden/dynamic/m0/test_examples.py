"""M0 골든 예제: re-test 도구 자신의 TestCase 10개 (R3_63 §3 인수시험).

각 판정 동사(verify·assume·assert·fatal)와 각 종료 상태(passed·failed·
incomplete·error·skipped·blocked)를 최소 1건씩 보여준다. 상태 전이·동사
의미는 docs/dynamic_m0.md 의 표와 1:1로 대응하며, 실행 결과는
expected_junit.xml 과 정확히 일치해야 한다.

임포트하려면 re-test 디렉터가 임포트 경로에 있어야 한다
(tests/dynamic/conftest.py 가 처리한다).

build_example_suite()는 호출할 때마다 동일한 구성의 새 스위트를 만들므로,
같은 입력 -> 같은 결과(결정론)를 반복 실행으로 검증할 수 있다.
"""
from __future__ import annotations

from re_test.core import CaseContext, TestCase, TestSuite
from re_test.verdict import close_to, equal_to, has_length, throws

SUITE_NAME = "m0_examples"


def _divide_by_zero() -> int:
    return 1 // 0


def _lookup_missing() -> int:
    mapping = {"present": 1}
    return mapping["absent"]


def build_example_suite() -> TestSuite:
    """10개 케이스를 등록 순서대로 담은 스위트를 만든다(호출마다 동일 구성)."""
    lifecycle_log: list[str] = []
    suite = TestSuite(SUITE_NAME)

    def setup_first_case(ctx: CaseContext) -> None:
        lifecycle_log.append("setup")
        ctx.push_cleanup(lambda owner: lifecycle_log.append("cleanup-a"))
        ctx.push_cleanup(lambda owner: lifecycle_log.append("cleanup-b"))

    def teardown_first_case(ctx: CaseContext) -> None:
        lifecycle_log.append("teardown")

    def case_verify_passes_and_lifecycle(ctx: CaseContext) -> None:
        ctx.verify(
            lifecycle_log == ["setup"],
            "setup ran before body",
            observed=lifecycle_log,
        )
        ctx.verify(2 + 2 == 4, "arithmetic holds")
        ctx.expect(4, equal_to(4), "equal_to constraint passes")

    def case_verify_records_and_continues(ctx: CaseContext) -> None:
        # 1번 케이스의 정리 스택: cleanup-b -> cleanup-a -> teardown (역순 해제)
        ctx.verify(
            lifecycle_log == ["setup", "cleanup-b", "cleanup-a", "teardown"],
            "setup stack released in reverse order, teardown last",
            observed=lifecycle_log,
        )
        ctx.verify(False, "recorded diagnostic, execution continues")
        ctx.verify(True, "still continues after a failed verify")

    def case_assume_precondition_unmet(ctx: CaseContext) -> None:
        ctx.assume(False, "optional backend unavailable", backend="none")
        ctx.verify(False, "not reached after an unmet assumption")

    def case_assert_condition_fails(ctx: CaseContext) -> None:
        ctx.verify(True, "starts normally")
        ctx.assert_that(2 + 2 == 5, "2 + 2 must equal 5", actual=2 + 2)
        ctx.verify(False, "not reached after a failed assertion")

    def case_constraint_mismatch_is_recorded(ctx: CaseContext) -> None:
        ctx.expect("abc", has_length(3), "has_length passes")
        ctx.expect(10, equal_to(4), "mismatch recorded, case continues")

    def case_close_to_tolerances(ctx: CaseContext) -> None:
        ctx.expect(3.14159, close_to(3.14, abs_tol=0.01), "absolute tolerance")
        ctx.expect(100.0, close_to(105.0, rel_tol=0.1), "relative tolerance")
        ctx.expect(1.0, close_to(2.0, abs_tol=0.5), "outside tolerance recorded")

    def case_throws_and_has_length(ctx: CaseContext) -> None:
        ctx.expect(_divide_by_zero, throws(ZeroDivisionError), "expected exception")
        ctx.expect(_lookup_missing, throws(KeyError), "expected exception")
        ctx.expect({"a": 1, "b": 2}, has_length(2), "has_length on dict")

    def case_skipped_by_request(ctx: CaseContext) -> None:
        ctx.assert_that(False, "skipped case body must not execute")

    def case_fatal_stops_run(ctx: CaseContext) -> None:
        ctx.verify(True, "pre-abort check")
        ctx.fatal(False, "environment collapsed", errno=7)
        ctx.verify(False, "not reached after a fatal verdict")

    def case_never_runs_after_fatal(ctx: CaseContext) -> None:
        ctx.assert_that(False, "blocked case body must not execute")

    suite.add(TestCase("verify_passes_and_lifecycle", case_verify_passes_and_lifecycle, setup=setup_first_case, teardown=teardown_first_case, description="verify 통과 + setup/정리 스택 역순 해제"))
    suite.add(TestCase("verify_records_and_continues", case_verify_records_and_continues, description="verify 미충족 진단 기록 후 계속"))
    suite.add(TestCase("assume_precondition_unmet", case_assume_precondition_unmet, description="assume 미충족 -> incomplete"))
    suite.add(TestCase("assert_condition_fails", case_assert_condition_fails, description="assert 미충족 -> failed"))
    suite.add(TestCase("constraint_mismatch_is_recorded", case_constraint_mismatch_is_recorded, description="제약 불일치는 기록되고 케이스는 계속"))
    suite.add(TestCase("close_to_tolerances", case_close_to_tolerances, description="close_to abs/rel 허용 오차"))
    suite.add(TestCase("throws_and_has_length", case_throws_and_has_length, description="throws·has_length 제약"))
    suite.add(TestCase("skipped_by_request", case_skipped_by_request, skip_reason="reserved for platform-specific matrix", description="skip 사유 -> skipped"))
    suite.add(TestCase("fatal_stops_run", case_fatal_stops_run, description="fatal 미충족 -> error + 실행 중단"))
    suite.add(TestCase("never_runs_after_fatal", case_never_runs_after_fatal, description="fatal 이후 -> blocked, 본문 미실행"))
    return suite
