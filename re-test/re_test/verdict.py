"""판정 동사·제약 객체·진단 객체 (R3_63 §3 DT-04).

4개 판정 동사의 의미는 이 모듈의 decide() 하나로 고정한다:

    동사     조건 미충족 시 효과                 조건 충족 시
    verify   CONTINUE (진단 기록 후 계속)        계속
    assume   END_INCOMPLETE (케이스 incomplete)  계속
    assert   END_FAILED (케이스 failed)          계속
    fatal    ABORT_RUN (실행 전체 중단)          계속

파이썬 예약어 때문에 assert 동사의 메서드 이름은 assert_that을 쓴다.
의미 대응은 CaseContext.assert_that 문서와 docs/dynamic_m0.md 를 본다.

이 패키지는 표준 라이브러리만 의존한다(외부 의존 금지 철칙).
"""
from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sized
from dataclasses import dataclass
from enum import Enum


class TestFrameworkError(Exception):
    """re-test 프레임워크 오류 루트.

    참고: 공용 오류 계층(re_common.StaticToolError)과 동일한 역할이지만,
    이 패키지는 대시 디렉터(re-test) 안의 임포트 패키지라서 런타임 임포트
    경로가 확정되기 전까지 re_common 에 의존하지 않는다(정직한 분리).
    """

    # pytest 수집 대상이 아님을 표시(이 클래스는 도구 자체다).
    __test__ = False


class InvalidStateTransition(TestFrameworkError):
    """수명주기 상태 기계가 허용하지 않는 전이를 시도했다."""


class AssumptionUnmet(TestFrameworkError):
    """assume 동사 미충족 -- 케이스를 incomplete로 끝내는 제어 흐름 예외."""


class AssertionFailed(TestFrameworkError):
    """assert 동사 미충족 -- 케이스를 failed로 끝내는 제어 흐름 예외."""


class FatalAbort(TestFrameworkError):
    """fatal 동사 미충족 -- 실행 전체를 중단하는 제어 흐름 예외."""


class Verb(Enum):
    """판정 동사 식별자."""

    VERIFY = "verify"
    ASSUME = "assume"
    ASSERT = "assert"
    FATAL = "fatal"


class VerbEffect(Enum):
    """동사가 미충족일 때 실행에 주는 효과."""

    CONTINUE = "continue"
    END_INCOMPLETE = "end_incomplete"
    END_FAILED = "end_failed"
    ABORT_RUN = "abort_run"


_VERB_EFFECT_ON_UNMET: dict[Verb, VerbEffect] = {
    Verb.VERIFY: VerbEffect.CONTINUE,
    Verb.ASSUME: VerbEffect.END_INCOMPLETE,
    Verb.ASSERT: VerbEffect.END_FAILED,
    Verb.FATAL: VerbEffect.ABORT_RUN,
}

_DEFAULT_MESSAGES: dict[Verb, str] = {
    Verb.VERIFY: "verify condition was false",
    Verb.ASSUME: "assumption not met",
    Verb.ASSERT: "assertion failed",
    Verb.FATAL: "fatal condition not met",
}


def decide(verb: Verb, condition_met: bool) -> VerbEffect:
    """동사·조건 충족 여부에 대한 효과를 반환한다. 동사 의미의 유일한 지점."""
    if condition_met:
        return VerbEffect.CONTINUE
    return _VERB_EFFECT_ON_UNMET[verb]


@dataclass(frozen=True)
class Diagnostic:
    """진단 객체: 사용자 메시지 + 값 덤프."""

    message: str
    detail: str

    def render(self) -> str:
        """사람이 읽는 한 덩어리 텍스트(메시지, 그 아래 값 덤프 줄들)."""
        if self.detail:
            return f"{self.message}\n{self.detail}"
        return self.message


def format_values(values: Mapping[str, object]) -> str:
    """값 덤프를 '이름 = repr' 줄들로 만든다. 삽입 순서를 보존한다(결정론)."""
    return "\n".join(f"{name} = {value!r}" for name, value in values.items())


def make_diagnostic(verb: Verb, message: str, values: Mapping[str, object]) -> Diagnostic:
    """동사 미충족 진단을 만든다. 빈 메시지는 동사별 기본 문구로 대체한다."""
    resolved = message if message else _DEFAULT_MESSAGES[verb]
    return Diagnostic(resolved, format_values(values))


@dataclass(frozen=True)
class ConstraintCheck:
    """제약 평가 결과. 미통과일 때 detail에 불일치 원인을 담는다."""

    passed: bool
    detail: str


class Constraint(ABC):
    """제약 객체. CaseContext.expect(actual, constraint)로 평가한다."""

    @abstractmethod
    def describe(self) -> str:
        """사람이 읽는 제약 표현(예: equal_to(4))."""

    @abstractmethod
    def check(self, actual: object) -> ConstraintCheck:
        """실제값을 평가한다. 통과 시 detail은 빈 문자열이다."""


class EqualTo(Constraint):
    """동등 제약. 파이썬 == 판정을 그대로 쓴다(예: 1 == True 는 통과)."""

    def __init__(self, expected: object) -> None:
        self._expected = expected

    def describe(self) -> str:
        return f"equal_to({self._expected!r})"

    def check(self, actual: object) -> ConstraintCheck:
        if actual == self._expected:
            return ConstraintCheck(True, "")
        return ConstraintCheck(
            False, f"expected {self._expected!r}, got {actual!r}"
        )


class CloseTo(Constraint):
    """수치 근사 제약.

    판정식은 math.isclose 와 같다: |a-b| <= max(rel_tol*max(|a|,|b|), abs_tol).
    abs_tol(절대), rel_tol(상대) 중 하나 이상이 0보다 커야 의미가 있다.
    """

    def __init__(
        self,
        expected: float,
        abs_tol: float = 0.0,
        rel_tol: float = 1e-09,
    ) -> None:
        self._expected = float(expected)
        self._abs_tol = float(abs_tol)
        self._rel_tol = float(rel_tol)

    def describe(self) -> str:
        return (
            f"close_to({self._expected!r}, abs_tol={self._abs_tol!r}, "
            f"rel_tol={self._rel_tol!r})"
        )

    def check(self, actual: object) -> ConstraintCheck:
        if not isinstance(actual, (int, float)):
            return ConstraintCheck(
                False, f"close_to requires a number, got {actual!r}"
            )
        if math.isclose(
            float(actual), self._expected, rel_tol=self._rel_tol, abs_tol=self._abs_tol
        ):
            return ConstraintCheck(True, "")
        return ConstraintCheck(
            False, f"expected {self.describe()}, got {actual!r}"
        )


class HasLength(Constraint):
    """길이 제약. 길이를 잴 수 있는 값(Sized)만 평가한다."""

    def __init__(self, expected: int) -> None:
        self._expected = int(expected)

    def describe(self) -> str:
        return f"has_length({self._expected})"

    def check(self, actual: object) -> ConstraintCheck:
        if not isinstance(actual, Sized):
            return ConstraintCheck(
                False, f"has_length requires a sized value, got {actual!r}"
            )
        length = len(actual)
        if length == self._expected:
            return ConstraintCheck(True, "")
        return ConstraintCheck(
            False,
            f"expected length {self._expected}, got {length} from {actual!r}",
        )


class Throws(Constraint):
    """예외 제약. actual을 인자 없는 호출 가능한 것으로 보고 호출한다.

    선언된 예외형(또는 그 튜플)이raise되면 통과. 예외 없음·다른 예외형은
    미통과이며, 어떤 예외도 check 밖으로 새지 않는다(BaseException 포함).
    """

    def __init__(
        self,
        exception_type: type[BaseException] | tuple[type[BaseException], ...],
    ) -> None:
        if isinstance(exception_type, tuple):
            for entry in exception_type:
                if not (isinstance(entry, type) and issubclass(entry, BaseException)):
                    raise TestFrameworkError(
                        "throws expects exception types or a tuple of them"
                    )
            self._types: tuple[type[BaseException], ...] = tuple(exception_type)
        elif isinstance(exception_type, type) and issubclass(
            exception_type, BaseException
        ):
            self._types = (exception_type,)
        else:
            raise TestFrameworkError(
                "throws expects an exception type or a tuple of exception types"
            )

    def describe(self) -> str:
        names = ", ".join(entry.__name__ for entry in self._types)
        return f"throws({names})"

    def check(self, actual: object) -> ConstraintCheck:
        if not callable(actual):
            return ConstraintCheck(
                False, f"throws expects a callable, got {actual!r}"
            )
        try:
            outcome = actual()
        except self._types:
            return ConstraintCheck(True, "")
        except BaseException as exc:
            return ConstraintCheck(
                False,
                f"expected {self.describe()}, "
                f"raised {type(exc).__name__}: {exc}",
            )
        return ConstraintCheck(
            False,
            f"expected {self.describe()}, no exception raised (returned {outcome!r})",
        )


def equal_to(expected: object) -> EqualTo:
    """equal_to 제약 팩토리."""
    return EqualTo(expected)


def close_to(
    expected: float, abs_tol: float = 0.0, rel_tol: float = 1e-09
) -> CloseTo:
    """close_to 제약 팩토리(abs=절대, rel=상대 허용 오차)."""
    return CloseTo(expected, abs_tol=abs_tol, rel_tol=rel_tol)


def has_length(expected: int) -> HasLength:
    """has_length 제약 팩토리."""
    return HasLength(expected)


def throws(
    exception_type: type[BaseException] | tuple[type[BaseException], ...],
) -> Throws:
    """throws 제약 팩토리."""
    return Throws(exception_type)


def constraint_diagnostic(
    actual: object,
    constraint: Constraint,
    message: str,
    values: Mapping[str, object],
) -> Diagnostic:
    """제약 불일치 진단을 만든다. 빈 메시지는 제약 서술로 대체한다."""
    check = constraint.check(actual)
    resolved = message if message else f"constraint mismatch: {constraint.describe()}"
    detail_lines = [constraint.describe(), f"actual = {actual!r}"]
    if check.detail:
        detail_lines.append(check.detail)
    dumped = format_values(values)
    if dumped:
        detail_lines.append(dumped)
    return Diagnostic(resolved, "\n".join(detail_lines))
