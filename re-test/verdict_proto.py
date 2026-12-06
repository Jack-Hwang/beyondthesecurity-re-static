"""proto v."""
from __future__ import annotations
from dataclasses import dataclass

@dataclass(frozen=True)
class Diagnostic:
    message: str
    detail: str
