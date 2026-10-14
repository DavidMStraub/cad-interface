"""The ``__cad_interface__`` dict types from SPEC.md, for type checkers."""

from __future__ import annotations

import sys
from typing import Any, Literal, TypedDict, Union

if sys.version_info >= (3, 11):
    from typing import NotRequired
else:  # pragma: no cover
    from typing_extensions import NotRequired


class ShapeDict(TypedDict):
    version: Literal[1]
    type: Literal["shape"]
    format: str
    data: Any
    brep_version: NotRequired[int]


class Node(TypedDict):
    name: str | None
    location: list[list[float]]
    color: tuple[float, float, float, float] | None
    shape: int | None
    children: list[Node]


class AssemblyDict(TypedDict):
    version: Literal[1]
    type: Literal["assembly"]
    shapes: list[ShapeDict]
    root: Node


InterfaceDict = Union[ShapeDict, AssemblyDict]
