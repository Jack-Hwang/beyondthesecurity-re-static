"""SQLite 헬퍼 -- 마이그레이션 없이 스키마 버전 테이블만 (M0 계약).

결정론 규칙(R3_63 철칙 3): 저장소에 타임스탬프·임의 경로를 쓰지 않는다.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Optional


class Store:
    """단일 연결 sqlite 래퍼. 스키마 버전 테이블을 보장한다."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_version ("
            " version INTEGER NOT NULL, applied_order INTEGER NOT NULL)")
        self.conn.commit()

    def version(self) -> Optional[int]:
        row = self.conn.execute(
            "SELECT MAX(version) FROM schema_version").fetchone()
        return row[0] if row and row[0] is not None else None

    def set_version(self, version: int, order: int = 0) -> None:
        self.conn.execute(
            "INSERT INTO schema_version (version, applied_order) VALUES (?, ?)",
            (version, order))
        self.conn.commit()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self.conn.execute(sql, params)
        self.conn.commit()

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        return list(self.conn.execute(sql, params).fetchall())

    def close(self) -> None:
        self.conn.close()
