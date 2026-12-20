"""Link trusted baseline Rattle objects to a freestanding Windows x64 PE."""

from collections.abc import Iterable
from pathlib import Path

from ..rt_object import Object, read_object
from .image import Image, emit
from .resolve import LinkError, main_symbol, resolve

__all__ = ["Image", "LinkError", "link", "link_files", "main_symbol"]


def link(objects: Iterable[Object], main_crate: str) -> Image:
    """Link checked objects, in order. Windows services use an isolated MSVC link."""
    return emit(resolve(tuple(objects), main_crate))


def link_files(paths: Iterable[str | Path], main_crate: str, *,
               compiler: str | None = None, max_type_depth: int | None = None) -> Image:
    """Read full CLI objects, optionally pinning the intended toolchain."""
    return link((read_object(p, compiler=compiler, max_type_depth=max_type_depth)
                 for p in paths), main_crate)
