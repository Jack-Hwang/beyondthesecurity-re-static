"""tests/dynamic 임포트 등록: re-test(대시 디렉터)를 re_test 이름으로 노출.

re-test/re_test 패키지를 임포트하려면 re-test 디렉터가 임포트 경로에
있어야 한다. 이 conftest가 테스트 수집 전에 경로를 보장한다.
"""
from __future__ import annotations

import sys
from pathlib import Path

_RE_TEST_DIR = Path(__file__).resolve().parents[2] / "re-test"
if str(_RE_TEST_DIR) not in sys.path:
    sys.path.insert(0, str(_RE_TEST_DIR))
