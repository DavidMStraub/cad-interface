"""Demo of the ``__cad_interface__`` protocol (see SPEC.md).

:func:`install` stands in for native support in CadQuery and build123d. The
code it attaches is written as it would be inside each library
(``_cadquery.py``, ``_build123d.py``; see docs/)::

    import cad_interface
    cad_interface.install()

    cq.Assembly().add(build123d_part, name="part")
    bd.Compound.from_interface(cadquery_assembly)

:func:`to_gmsh` shows a consumer outside OCP, and :mod:`cad_interface.formats`
has helpers for tools that read the dict with plain OCP.
"""

from __future__ import annotations

import importlib
from collections.abc import Sequence
from typing import Any

from .formats import SHAPE_FORMATS, VERSION, iter_shapes, walk

__all__ = [
    "VERSION",
    "SHAPE_FORMATS",
    "get_interface",
    "iter_shapes",
    "walk",
    "install",
    "to_gmsh",
]

_ADAPTERS = {
    "cadquery": "cad_interface._cadquery",
    "build123d": "cad_interface._build123d",
}


def get_interface(obj: Any, accept: Sequence[str] | None = None) -> dict[str, Any]:
    """Return ``obj.__cad_interface__(accept=accept)``."""
    method = getattr(obj, "__cad_interface__", None)
    if method is None:
        raise TypeError(
            f"{type(obj).__name__} does not support __cad_interface__ "
            "(for CadQuery and build123d, call cad_interface.install() first)"
        )
    return method(accept=accept)


def install() -> None:
    """Add protocol support to CadQuery and build123d, as if it were native.

    - CadQuery: ``__cad_interface__`` on ``Shape`` and ``Assembly``;
      ``Shape.fromInterface(obj)``; ``Assembly(obj)`` and ``Assembly.add(obj)``
      accept protocol objects.
    - build123d: ``__cad_interface__`` on shapes and builders;
      ``Compound.from_interface(obj)``; builder-mode ``insert(obj)`` accepts
      protocol objects.
    """

    for package, module in _ADAPTERS.items():
        try:
            importlib.import_module(package)
        except ImportError:
            continue
        importlib.import_module(module).install()


def to_gmsh(obj: Any, name: str = "part") -> dict[str, list[tuple[int, int]]]:
    """Import any supporting object into the current gmsh model.

    This is what a gmsh-based meshing tool would do. Returns the (dim, tag)
    pairs of each physical group (one per assembly node).
    """
    from ._gmsh import ACCEPT, consume

    return consume(get_interface(obj, ACCEPT), name)
