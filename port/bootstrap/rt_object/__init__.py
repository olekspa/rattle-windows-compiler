"""Read upstream Rattle compiled crates on native Windows with Python 3.12."""

from ._wire import ObjectError
from .model import (
    Block, Contents, Declaration, Definition, Field, Header, Marker, Object,
    Pointer, Relocation, Run, Runtime, Symbol, SymbolKind,
)
from .reader import parse_chunks, parse_object, read_object

__all__ = [
    "Block", "Contents", "Declaration", "Definition", "Field", "Header", "Marker",
    "Object", "ObjectError", "Pointer", "Relocation", "Run", "Runtime", "Symbol",
    "SymbolKind", "parse_chunks", "parse_object", "read_object",
]
