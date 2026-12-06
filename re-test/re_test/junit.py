"""JUnit XML 생성 (R3_63 §3).

스키마: testsuites > testsuite > testcase (+ failure|error|skipped).
결정적 출력: 스위트·케이스 등록 순서 그대로, 타임스탬프·임의 값 없음.
속성은 xml.sax.saxutils.quoteattr, 텍스트는 escape으로 직접 이스케이프한다.

상태 -> 요소 매핑(JUnit 스키마에는 incomplete·blocked가 없다):
    passed     -> 요소 없음
    failed     -> failure
    error      -> error
    incomplete -> skipped  (전제 미충족은 JUnit 관행상 skipped)
    skipped    -> skipped
    blocked    -> skipped  (실행되지 않음을 message로 정직하게 표시)

skipped 계수에는 skipped·incomplete·blocked가 모두 포함된다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape, quoteattr

if TYPE_CHECKING:
    from .core import CaseResult, SessionResult, SuiteResult

_STATE_TO_ELEMENT: dict[str, str | None] = {
    "passed": None,
    "failed": "failure",
    "error": "error",
    "incomplete": "skipped",
    "skipped": "skipped",
    "blocked": "skipped",
}


@dataclass(frozen=True)
class Counts:
    """JUnit 요약 계수. skipped에는 incomplete·blocked가 포함된다."""

    tests: int
    failures: int
    errors: int
    skipped: int


def case_counts(case: CaseResult) -> Counts:
    """케이스 하나의 계수(단일 케이스 기준)."""
    element = _STATE_TO_ELEMENT.get(case.state.value)
    failures = 1 if element == "failure" else 0
    errors = 1 if element == "error" else 0
    skipped = 1 if element == "skipped" else 0
    return Counts(tests=1, failures=failures, errors=errors, skipped=skipped)


def suite_counts(suite: SuiteResult) -> Counts:
    """스위트 계수. 케이스 등록 순서와 무관하게 합산한다."""
    tests = 0
    failures = 0
    errors = 0
    skipped = 0
    for case in suite.cases:
        counts = case_counts(case)
        tests += counts.tests
        failures += counts.failures
        errors += counts.errors
        skipped += counts.skipped
    return Counts(tests=tests, failures=failures, errors=errors, skipped=skipped)


def session_counts(session: SessionResult) -> Counts:
    """세션 계수(스위트 계수의 합)."""
    tests = 0
    failures = 0
    errors = 0
    skipped = 0
    for suite in session.suites:
        counts = suite_counts(suite)
        tests += counts.tests
        failures += counts.failures
        errors += counts.errors
        skipped += counts.skipped
    return Counts(tests=tests, failures=failures, errors=errors, skipped=skipped)


def _case_text(case: CaseResult) -> str:
    """failure/error/skipped 요소의 본문. 진단이 없으면 결과 메시지 하나."""
    if not case.diagnostics:
        return case.message
    return "\n".join(diagnostic.render() for diagnostic in case.diagnostics)


def _case_lines(case: CaseResult) -> list[str]:
    """testcase 요소 줄들(들여쓰기 포함)."""
    open_tag = (
        f"    <testcase name={quoteattr(case.name)} "
        f"classname={quoteattr(case.classname)}"
    )
    element = _STATE_TO_ELEMENT.get(case.state.value)
    if element is None:
        return [open_tag + " />"]
    lines = [open_tag + ">"]
    lines.append(
        f"      <{element} message={quoteattr(case.message)}>"
        f"{escape(_case_text(case))}</{element}>"
    )
    lines.append("    </testcase>")
    return lines


def _counts_attrs(counts: Counts) -> str:
    return (
        f"tests={quoteattr(str(counts.tests))} "
        f"failures={quoteattr(str(counts.failures))} "
        f"errors={quoteattr(str(counts.errors))} "
        f"skipped={quoteattr(str(counts.skipped))}"
    )


def render_junit_xml(session: SessionResult) -> str:
    """세션 전체를 결정적 JUnit XML 문자열로 렌더링한다(마지막 개행 포함)."""
    totals = session_counts(session)
    lines = [
        '<?xml version="1.0" encoding="utf-8"?>',
        f"<testsuites {_counts_attrs(totals)}>",
    ]
    for suite in session.suites:
        counts = suite_counts(suite)
        lines.append(
            f"  <testsuite name={quoteattr(suite.name)} {_counts_attrs(counts)}>"
        )
        for case in suite.cases:
            lines.extend(_case_lines(case))
        lines.append("  </testsuite>")
    lines.append("</testsuites>")
    return "\n".join(lines) + "\n"
