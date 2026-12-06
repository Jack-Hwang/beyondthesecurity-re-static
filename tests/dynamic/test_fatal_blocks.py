"""fatal -> blocked 계약 고정 시험 (R3_63 §3 인수시험).

fatal 동사 미충족: 현재 케이스는 error, 이후 모든 케이스는 blocked로 남고
실행이 중단된다. 이 파일은 그 계약을 상태·메시지·훅·XML 네 각도에서 고정한다.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import cast

from re_test import (
    CaseContext,
    CaseResult,
    CaseState,
    DiagnosticsPlugin,
    JunitXmlPlugin,
    Plugin,
    SessionResult,
    SuiteResult,
    TestCase,
    TestRunner,
    TestSuite,
)
from re_test.junit import render_junit_xml


def must_not_run(ctx: CaseContext) -> None:
    ctx.assert_that(False, "blocked case body must not execute")


def make_pass(name: str) -> TestCase:
    def body(ctx: CaseContext) -> None:
        ctx.verify(True, "passes")

    return TestCase(name, body)


def test_fatal_marks_case_error_and_rest_blocked() -> None:
    def fatal_body(ctx: CaseContext) -> None:
        ctx.fatal(False, "environment collapsed", errno=7)

    suite = TestSuite("fatal_suite")
    suite.add(make_pass("before_fatal"))
    suite.add(TestCase("the_fatal", fatal_body))
    suite.add(TestCase("after_one", must_not_run))
    suite.add(TestCase("after_two", must_not_run))
    session = TestRunner().run([suite])
    cases = session.suites[0].cases
    assert [case.state for case in cases] == [
        CaseState.PASSED,
        CaseState.ERROR,
        CaseState.BLOCKED,
        CaseState.BLOCKED,
    ]
    fatal_result = cases[1]
    assert fatal_result.state is CaseState.ERROR
    assert fatal_result.message == "fatal: environment collapsed"
    assert fatal_result.diagnostics[0].detail == "errno = 7"
    for blocked in (cases[2], cases[3]):
        assert blocked.state is CaseState.BLOCKED
        assert blocked.message == (
            "blocked: run aborted by fatal verdict in 'the_fatal'"
        )
        assert blocked.diagnostics == []


def test_fatal_stops_executing_later_bodies() -> None:
    executed: list[str] = []

    def tracker(name: str) -> TestCase:
        def body(ctx: CaseContext) -> None:
            executed.append(name)

        return TestCase(name, body)

    def fatal_body(ctx: CaseContext) -> None:
        executed.append("fatal")
        ctx.fatal(False, "stop the line")

    suite = TestSuite("side_effect_suite")
    suite.add(tracker("first"))
    suite.add(TestCase("the_fatal", fatal_body))
    suite.add(tracker("never_a"))
    suite.add(tracker("never_b"))
    TestRunner().run([suite])
    assert executed == ["first", "fatal"]


def test_fatal_in_setup_blocks_rest() -> None:
    def fatal_setup(ctx: CaseContext) -> None:
        ctx.fatal(False, "fixture unavailable")

    suite = TestSuite("setup_fatal_suite")
    suite.add(TestCase("the_fatal", must_not_run, setup=fatal_setup))
    suite.add(make_pass("after_one"))
    session = TestRunner().run([suite])
    cases = session.suites[0].cases
    assert cases[0].state is CaseState.ERROR
    assert cases[0].message == "fatal: fixture unavailable"
    assert cases[1].state is CaseState.BLOCKED


def test_fatal_in_teardown_blocks_rest() -> None:
    def fatal_cleanup(ctx: CaseContext) -> None:
        ctx.fatal(False, "release exploded")

    def body(ctx: CaseContext) -> None:
        ctx.verify(True, "body passes before teardown")

    suite = TestSuite("teardown_fatal_suite")
    suite.add(TestCase("the_fatal", body, teardown=fatal_cleanup))
    suite.add(make_pass("after_one"))
    session = TestRunner().run([suite])
    cases = session.suites[0].cases
    assert cases[0].state is CaseState.ERROR
    assert cases[0].message == "fatal: release exploded"
    assert cases[1].state is CaseState.BLOCKED


def test_fatal_blocks_all_later_suites() -> None:
    fired: list[str] = []

    class SuiteWatchPlugin(Plugin):
        def before_suite(self, suite: SuiteResult) -> None:
            fired.append(f"before:{suite.name}")

        def after_suite(self, suite: SuiteResult) -> None:
            fired.append(f"after:{suite.name}")

    def fatal_body(ctx: CaseContext) -> None:
        ctx.fatal(False, "halt everything")

    first = TestSuite("first_suite")
    first.add(make_pass("first_ok"))
    first.add(TestCase("the_fatal", fatal_body))
    second = TestSuite("second_suite")
    second.add(make_pass("second_never"))
    third = TestSuite("third_suite")
    third.add(make_pass("third_never"))

    session = TestRunner([SuiteWatchPlugin()]).run([first, second, third])
    assert fired == [
        "before:first_suite",
        "after:first_suite",
    ]
    assert [suite.name for suite in session.suites] == [
        "first_suite",
        "second_suite",
        "third_suite",
    ]
    assert session.suites[0].cases[0].state is CaseState.PASSED
    assert session.suites[0].cases[1].state is CaseState.ERROR
    for suite_index in (1, 2):
        blocked = session.suites[suite_index].cases[0]
        assert blocked.state is CaseState.BLOCKED
        assert blocked.message == (
            "blocked: run aborted by fatal verdict in 'the_fatal'"
        )


def test_fatal_true_continues_the_run() -> None:
    def conditional_fatal(ctx: CaseContext) -> None:
        ctx.fatal(True, "condition holds, continue")

    suite = TestSuite("fatal_ok_suite")
    suite.add(make_pass("before"))
    suite.add(TestCase("the_fatal", conditional_fatal))
    suite.add(make_pass("after"))
    session = TestRunner().run([suite])
    assert [case.state for case in session.suites[0].cases] == [
        CaseState.PASSED,
        CaseState.PASSED,
        CaseState.PASSED,
    ]


def test_after_session_hook_always_fires_after_fatal() -> None:
    class SessionWatchPlugin(Plugin):
        def __init__(self) -> None:
            self.seen: list[str] = []

        def before_session(self, session: SessionResult) -> None:
            self.seen.append("before_session")

        def after_session(self, session: SessionResult) -> None:
            self.seen.append("after_session")

    def fatal_body(ctx: CaseContext) -> None:
        ctx.fatal(False, "halt")

    watch = SessionWatchPlugin()
    suite = TestSuite("watch_suite")
    suite.add(TestCase("the_fatal", fatal_body))
    TestRunner([watch]).run([suite])
    assert watch.seen == ["before_session", "after_session"]


def test_blocked_cases_render_as_skipped_in_junit_xml() -> None:
    def fatal_body(ctx: CaseContext) -> None:
        ctx.fatal(False, "halt the run")

    suite = TestSuite("xml_fatal_suite")
    suite.add(TestCase("the_fatal", fatal_body))
    suite.add(make_pass("blocked_a"))
    suite.add(TestCase("blocked_b", must_not_run))
    session = TestRunner([DiagnosticsPlugin()]).run([suite])
    xml = render_junit_xml(session)
    root = ET.fromstring(xml)
    assert root.tag == "testsuites"
    assert root.attrib == {
        "tests": "3",
        "failures": "0",
        "errors": "1",
        "skipped": "2",
    }
    error_elements = root.findall(".//error")
    assert len(error_elements) == 1
    assert error_elements[0].attrib["message"] == "fatal: halt the run"
    skipped_elements = root.findall(".//skipped")
    assert len(skipped_elements) == 2
    assert [element.attrib["message"] for element in skipped_elements] == [
        "blocked: run aborted by fatal verdict in 'the_fatal'",
        "blocked: run aborted by fatal verdict in 'the_fatal'",
    ]


def test_diagnostics_plugin_records_fatal_case_detail() -> None:
    def fatal_body(ctx: CaseContext) -> None:
        ctx.fatal(False, "halt the run", errno=7)

    suite = TestSuite("diag_fatal_suite")
    suite.add(TestCase("the_fatal", fatal_body))
    session = TestRunner([DiagnosticsPlugin()]).run([suite])
    collected = cast("list[str]", session.bus["diagnostics"])
    assert collected == [
        "[error] diag_fatal_suite.the_fatal: fatal: halt the run\n"
        "halt the run\nerrno = 7"
    ]


def test_case_objects_left_blocked_not_started_issue_is_absent() -> None:
    """TestCase.state(라이프사이클 원본)와 CaseResult 상태가 일치한다."""
    def fatal_body(ctx: CaseContext) -> None:
        ctx.fatal(False, "halt")

    suite = TestSuite("state_suite")
    suite.add(make_pass("before"))
    fatal_case = TestCase("the_fatal", fatal_body)
    suite.add(fatal_case)
    blocked_case = make_pass("blocked")
    suite.add(blocked_case)
    session = TestRunner().run([suite])
    # 실행된 케이스: TestCase.state가 최종 상태를 반영한다
    assert fatal_case.state is CaseState.ERROR
    # blocked 케이스는 실행되지 않았으므로 TestCase.state는 not_started에 머문다
    assert blocked_case.state is CaseState.NOT_STARTED
    blocked_result = cast(CaseResult, session.suites[0].cases[2])
    assert blocked_result.state is CaseState.BLOCKED
