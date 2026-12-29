"""
Binary Stream Reader compatibility layer delegating to `tools.recorder.original_format`.
"""

from tools.recorder.original_format import _BinaryReader as BinaryReader

__all__ = ["BinaryReader"]
