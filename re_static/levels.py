"""검증 레벨 정의 (R3_63 M0 계약, docs/levels.md 의 코드 상수판).

L0 = 파싱 + 컴파일 체커
L1 = + 구문·타입 룰
L2 = + 흐름 룰(RDL)
L3 = + RTE 추상 해석
L4 = + 경로 민감도·재귀 요약

레벨 상향은 하위 기능을 꺼지 않게 한다(단조).
"""
from __future__ import annotations

_LEVEL_ORDER = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4}


def level_rank(level: str) -> int:
    if level not in _LEVEL_ORDER:
        raise ValueError(f"알 수 없는 레벨: {level}")
    return _LEVEL_ORDER[level]


def enabled(level: str, need: str) -> bool:
    """need 레벨 기능이 level 에서 켜지는가(단조 -- 상향만 추가)."""
    return level_rank(level) >= level_rank(need)


def active_features(level: str) -> dict[str, bool]:
    """레벨별 활성 기능 맵(문서·리포트 공용)."""
    return {
        "compile_checkers": enabled(level, "L0"),
        "syntax_rules": enabled(level, "L1"),
        "flow_rdl": enabled(level, "L2"),
        "rte_abstract": enabled(level, "L3"),
        "path_sensitivity": enabled(level, "L4"),
    }
