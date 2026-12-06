"""proto plugins."""
from __future__ import annotations
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .core_proto import go

class Plugin:
    name: str = "x"
