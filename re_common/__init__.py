"""re-common -- 공용 패키지: 설정·로깅·저장소·오류 계약.

계약(R3_63 §1): re-static·re-test 두 패키지가 주고받는 것은 이 패키지의
오류 계층과 결과 교환 스키마(SARIF 2.1.0 / JUnit XML / JSON)뿐이다.
"""
from re_common.errors import ConfigError, FrontendError, StaticToolError

__all__ = ["StaticToolError", "ConfigError", "FrontendError"]
