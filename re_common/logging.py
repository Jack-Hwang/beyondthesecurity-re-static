"""구조화 로거 (결정론: 로그에는 임의 값·타임스탬프를 넣지 않는다 --
R3_63 철칙 3. 결과 산출물(SARIF·JUnit)에는 타임스탬프 자체를 두지 않는다).
"""
from __future__ import annotations

import json
import logging
from typing import Any

_LOGGER_NAME = "re"


def get_logger() -> logging.Logger:
    return logging.getLogger(_LOGGER_NAME)


def configure(verbose: bool = False) -> None:
    logger = get_logger()
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        logger.addHandler(handler)


def event(logger: logging.Logger, kind: str, **fields: Any) -> None:
    """구조화 이벤트 1행(JSON) -- 결정적 필드만."""
    logger.info("%s", json.dumps({"kind": kind, **fields},
                                 ensure_ascii=False, sort_keys=True))
