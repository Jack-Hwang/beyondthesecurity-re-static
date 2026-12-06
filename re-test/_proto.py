"""proto."""
from __future__ import annotations
from .verdict_proto import Diagnostic

def show(d: Diagnostic) -> str:
    return d.message
