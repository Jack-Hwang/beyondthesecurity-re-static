"""오류 계층 (R3_63 M0 계약).

StaticToolError     모든 도구 오류의 루트
  ConfigError       설정 스키마 위반·파일 부재 -- CLI 종료 코드 2
  FrontendError     파싱 실패(매크로 과다 등) -- CLI 종료 코드 3
내부 오류는 잡히지 않은 예외로 통과 -- CLI 종료 코드 4
"""
from __future__ import annotations


class StaticToolError(Exception):
    """도구 오류 루트."""


class ConfigError(StaticToolError):
    """설정 오류 -- 종료 코드 2."""


class FrontendError(StaticToolError):
    """프런트엔드(파싱) 오류 -- 종료 코드 3.

    files_not_checked: 파싱에 실패해 not_checked 처리된 파일 목록
    (SARIF run.properties 로 정직 노출된다).
    """

    def __init__(self, message: str,
                 files_not_checked: list[str] | None = None) -> None:
        super().__init__(message)
        self.files_not_checked = list(files_not_checked or [])
