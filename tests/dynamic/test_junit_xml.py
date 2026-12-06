"""JUnit XML 인수시험: 골든 일치·결정론·스키마·이스케이프.

golden/dynamic/m0/test_examples.py 의 10케이스를 실행해
golden/dynamic/m0/expected_junit.xml 과 정확히 일치함을 검증하고,
같은 입력 -> 같은 출력(결정론)을 두 번 실행으로 확인한다.
"""
from __future__ import annotations

import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import cast

from re_test import (
    CaseContext,
    JunitXmlPlugin,
    SessionResult,
    TestCase,
    TestRunner,
    TestSuite,
)
from re_test.junit import render_junit_xml

_WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
_GOLDEN_DIR = _WORKSPACE_ROOT / "golden" / "dynamic" / "m0"


def load_golden_module() -> object:
    """golden/dynamic/m0/test_examples.py 를 모듈로 적재한다."""
    spec = importlib.util.spec_from_file_location(
        "golden_dynamic_m0_examples", _GOLDEN_DIR / "test_examples.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("golden test_examples.py must be loadable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_golden_session() -> SessionResult:
    """골든 스위트를 JUnit 플러그인과 함께 실행한다."""
    module = load_golden_module()
    builder = getattr(module, "build_example_suite")
    suite = cast("TestSuite", builder())
    return TestRunner([JunitXmlPlugin()]).run([suite])


def golden_xml() -> str:
    return cast("str", run_golden_session().bus["junit_xml"])


def expected_xml() -> str:
    return (_GOLDEN_DIR / "expected_junit.xml").read_text(encoding="utf-8")


# --- 골든 일치 --------------------------------------------------------------


def test_golden_xml_matches_expected_file() -> None:
    """10케이스 실행 결과가 기대 XML 파일과 정확히 일치한다."""
    assert golden_xml() == expected_xml()


def test_golden_states_match_document_table() -> None:
    """골든 케이스의 상태가 문서 상태 전이 표의 예와 일치한다."""
    session = run_golden_session()
    cases = session.suites[0].cases
    assert [(case.name, case.state.value) for case in cases] == [
        ("verify_passes_and_lifecycle", "passed"),
        ("verify_records_and_continues", "passed"),
        ("assume_precondition_unmet", "incomplete"),
        ("assert_condition_fails", "failed"),
        ("constraint_mismatch_is_recorded", "passed"),
        ("close_to_tolerances", "passed"),
        ("throws_and_has_length", "passed"),
        ("skipped_by_request", "skipped"),
        ("fatal_stops_run", "error"),
        ("never_runs_after_fatal", "blocked"),
    ]


# --- 결정론 -----------------------------------------------------------------


def test_render_twice_is_identical() -> None:
    session = run_golden_session()
    first = render_junit_xml(session)
    second = render_junit_xml(session)
    assert first == second


def test_two_fresh_runs_are_identical() -> None:
    assert golden_xml() == golden_xml()


def test_no_timestamps_or_random_values() -> None:
    xml = golden_xml()
    assert "timestamp" not in xml
    assert "time=" not in xml
    assert "hostname" not in xml


# --- 스키마 -----------------------------------------------------------------


def test_schema_testsuites_testsuite_testcase() -> None:
    root = ET.fromstring(golden_xml())
    assert root.tag == "testsuites"
    assert root.attrib == {
        "tests": "10",
        "failures": "1",
        "errors": "1",
        "skipped": "3",
    }
    suites = root.findall("testsuite")
    assert len(suites) == 1
    suite = suites[0]
    assert suite.attrib["name"] == "m0_examples"
    assert suite.attrib == {
        "name": "m0_examples",
        "tests": "10",
        "failures": "1",
        "errors": "1",
        "skipped": "3",
    }
    testcases = suite.findall("testcase")
    assert len(testcases) == 10
    assert all(case.attrib["classname"] == "m0_examples" for case in testcases)


def test_schema_failure_error_skipped_elements() -> None:
    root = ET.fromstring(golden_xml())
    failures = root.findall(".//failure")
    errors = root.findall(".//error")
    skipped = root.findall(".//skipped")
    assert len(failures) == 1
    assert len(errors) == 1
    assert len(skipped) == 3
    assert failures[0].attrib["message"] == "2 + 2 must equal 5"
    assert failures[0].text == "2 + 2 must equal 5\nactual = 4"
    assert errors[0].attrib["message"] == "fatal: environment collapsed"
    assert errors[0].text == "environment collapsed\nerrno = 7"
    assert [element.attrib["message"] for element in skipped] == [
        "assumption unmet: optional backend unavailable",
        "skipped: reserved for platform-specific matrix",
        "blocked: run aborted by fatal verdict in 'fatal_stops_run'",
    ]


def test_failed_case_bodies_are_absent_for_passed_cases() -> None:
    root = ET.fromstring(golden_xml())
    for case in root.findall(".//testcase"):
        name = case.attrib["name"]
        if name in (
            "verify_passes_and_lifecycle",
            "verify_records_and_continues",
            "constraint_mismatch_is_recorded",
            "close_to_tolerances",
            "throws_and_has_length",
        ):
            assert len(case) == 0, f"passed case {name} must have no child element"


# --- 이스케이프 -------------------------------------------------------------


def test_xml_escaping_round_trip() -> None:
    """이름에 XML 특수문자가 있어도 이스케이프 후 파싱으로 원문이 복원된다."""
    tricky_suite = TestSuite('odd <&" suite')
    tricky_suite.add(TestCase('case <&"\' name', lambda ctx: ctx.verify(True, "ok")))
    xml = render_junit_xml(TestRunner().run([tricky_suite]))
    root = ET.fromstring(xml)
    assert root.find("testsuite").attrib["name"] == 'odd <&" suite'  # type: ignore[union-attr]
    assert root.find(".//testcase").attrib["name"] == "case <&\"' name"  # type: ignore[union-attr]


def test_message_with_newlines_stays_in_attribute() -> None:
    """메시지의 개행은 속성에서 수치 참조로 이스케이프되고 파싱 시 복원된다."""

    def body(ctx: CaseContext) -> None:
        ctx.assert_that(False, "line one\nline two")

    suite = TestSuite("nl_suite")
    suite.add(TestCase("nl_case", body))
    xml = render_junit_xml(TestRunner().run([suite]))
    root = ET.fromstring(xml)
    failure = root.find(".//failure")
    assert failure is not None
    assert failure.attrib["message"] == "line one\nline two"
    assert "&#10;" in xml


def test_junit_plugin_file_content_matches_bus(tmp_path: Path) -> None:
    target = tmp_path / "report.xml"
    module = load_golden_module()
    builder = getattr(module, "build_example_suite")
    suite = cast("TestSuite", builder())
    session = TestRunner([JunitXmlPlugin(str(target))]).run([suite])
    written = target.read_text(encoding="utf-8")
    assert written == cast("str", session.bus["junit_xml"])
    assert "\r" not in written
    assert written.endswith("</testsuites>\n")
