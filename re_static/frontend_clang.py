"""SA-03 프런트엔드 2단계 -- Clang AST JSON 래퍼 (별도 프로세스).

계약(R3_63 M1): clang 부재 시 1단계(tree-sitter)로 강등하고 결과에
"frontend: treesitter" 표기. 본 래퍼는 clang 존재 검출 + AST 덤프 파싱만
담당하며, M1 분석은 tree-sitter CST 위에서 수행된다(정직 표기).
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any


def clang_available() -> bool:
    return shutil.which("clang") is not None


def ast_dump(file_path: str | Path, timeout: float = 60.0) -> dict[str, Any] | None:
    """clang -Xclang -ast-dump=json -- 성공 시 dict, 실패/부재 시 None.

    clang의 JSON 앞머리(빌드 노이즈)를 제거해 파싱한다.
    """
    clang = shutil.which("clang")
    if not clang:
        return None
    try:
        proc = subprocess.run(
            [clang, "-Xclang", "-ast-dump=json", "-fsyntax-only",
             "-fno-color-diagnostics", str(file_path)],
            capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = proc.stdout.decode("utf-8", errors="replace")
    start = out.find("{")
    if start < 0:
        return None
    try:
        return json.loads(out[start:])
    except ValueError:
        return None


def frontend_label() -> str:
    """정직 라벨 -- 실제 분석 파서는 tree-sitter, clang은 문법 검증층."""
    return "treesitter" if not clang_available() else "clang+treesitter"
