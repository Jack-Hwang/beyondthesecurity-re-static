"""proto core."""
from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .plugins_proto import Plugin

def go(p: Plugin) -> str:
    return p.name
