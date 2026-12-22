"""``__cad_interface__`` for build123d, written as it would be inside build123d.

It uses build123d's own exporters and importers; see docs/native-build123d.md
for where each part would go. A build123d assembly is a ``Compound`` with
``children``, and each child's location is relative to its parent, as in the
protocol. :func:`install` attaches it to build123d's classes at runtime,
standing in for native support:

- shapes and builders get ``__cad_interface__`` (producer);
- ``Compound.from_interface(obj)`` converts any object that has
  ``__cad_interface__`` explicitly; assemblies become ``Compound`` trees;
- builder-mode ``insert(obj)`` (``add`` before build123d 0.12) accepts such
  objects.
"""

from __future__ import annotations

import functools
import os
import tempfile
from collections.abc import Iterable, Sequence
from io import BytesIO
from typing import Any, Literal

import build123d as bd
import build123d.operations_generic
from OCP.BinTools import BinTools, BinTools_FormatVersion
from OCP.BRepTools import BRepTools
from OCP.gp import gp_Trsf
from OCP.Message import Message_ProgressRange
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape
from OCP.TopTools import TopTools_FormatVersion

from .types import AssemblyDict, InterfaceDict, Node, ShapeDict

VERSION: Literal[1] = 1
FORMATS = ("ocp", "brep_binary", "brep_text", "step")


# ---- producer: Shape.__cad_interface__, Builder.__cad_interface__ ----


def shape_interface(self: bd.Shape, *, accept: Sequence[str] | None = None) -> InterfaceDict:
    if isinstance(accept, str):
        raise TypeError(f"accept must be a sequence of format names, not a str: [{accept!r}]")
    if self.wrapped is None:
        raise ValueError("Empty build123d shape")
    if isinstance(self, bd.Compound) and self.children:
        return _assembly_interface(self, accept)
    return _encode(self.wrapped, accept)


def builder_interface(self: bd.Builder, *, accept: Sequence[str] | None = None) -> InterfaceDict:
    if self._obj is None:
        raise ValueError("Empty build123d builder")
    return shape_interface(self._obj, accept=accept)


def _assembly_interface(root: bd.Compound, accept: Sequence[str] | None) -> AssemblyDict:
    shapes: list[ShapeDict] = []
    index: dict[int, list[tuple[TopoDS_Shape, int]]] = {}  # each geometry once

    def add(shape: TopoDS_Shape) -> int:
        bucket = index.setdefault(hash(shape), [])
        for other, i in bucket:
            if other.IsEqual(shape):
                return i
        bucket.append((shape, len(shapes)))
        shapes.append(_encode(shape, accept))
        return len(shapes) - 1

    def node(n: bd.Shape) -> Node:
        leaf = not (isinstance(n, bd.Compound) and n.children)
        return {
            "name": n.label or None,
            "location": _matrix(n.wrapped.Location()),
            "color": tuple(n.color) if n.color is not None else None,
            # The shape is in the node's local coordinates, so strip the
            # location. Copies of one part then share a table entry.
            "shape": add(n.wrapped.Located(TopLoc_Location())) if leaf else None,
            "children": [] if leaf else [node(c) for c in n.children],
        }

    return {"version": VERSION, "type": "assembly", "shapes": shapes, "root": node(root)}


def _encode(shape: TopoDS_Shape, accept: Sequence[str] | None) -> ShapeDict:
    for fmt in FORMATS if accept is None else accept:
        if fmt == "ocp":
            return _shape_dict("ocp", shape)
        if fmt in ("brep_text", "brep_binary"):
            buf = BytesIO()
            _export_brep(shape, buf, binary=fmt == "brep_binary")
            return _shape_dict(fmt, buf.getvalue(), brep_version=1)
        if fmt == "step":
            buf = BytesIO()
            bd.export_step(bd.Compound.cast(shape), buf)
            return _shape_dict("step", buf.getvalue())
    raise ValueError(f"None of the accepted formats {list(accept or ())} is supported")


def _shape_dict(fmt: str, data: Any, brep_version: int | None = None) -> ShapeDict:
    d: ShapeDict = {"version": VERSION, "type": "shape", "format": fmt, "data": data}
    if brep_version is not None:
        d["brep_version"] = brep_version
    return d


def _export_brep(shape: TopoDS_Shape, f: BytesIO, binary: bool) -> None:
    """What ``export_brep`` would do with new optional arguments: binary output,
    format version 1 and no triangulation."""
    args = (False, False)  # no triangulation, no normals
    if binary:
        version = BinTools_FormatVersion.BinTools_FormatVersion_VERSION_1
        BinTools.Write_s(shape, f, *args, version, Message_ProgressRange())
    else:
        version = TopTools_FormatVersion.TopTools_FormatVersion_VERSION_1
        BRepTools.Write_s(shape, f, *args, version, Message_ProgressRange())


# ---- consumer: Compound.from_interface, insert(obj) ----


def supports_interface(obj: Any) -> bool:
    """An object build123d doesn't know, but which supports the protocol."""
    return not isinstance(
        obj, (TopoDS_Shape, bd.Shape, bd.Builder, type(None))
    ) and hasattr(obj, "__cad_interface__")


def from_interface(cls: type[bd.Compound], obj: Any) -> bd.Shape:
    """``Compound.from_interface(obj)``"""
    return from_dict(obj.__cad_interface__(accept=FORMATS))


def from_dict(d: InterfaceDict) -> bd.Shape:
    _check_version(d)
    if d["type"] == "shape":
        return bd.Compound.cast(_decode(d))
    shapes = [_decode(s) for s in d["shapes"]]
    return _node(d["root"], shapes)


def _node(node: Node, shapes: list[TopoDS_Shape]) -> bd.Shape:
    label, color, loc = node["name"] or "", _color(node["color"]), _location(node["location"])

    if not node["children"]:
        shape = _leaf(node, shapes, loc)
        shape.label, shape.color = label, color
        return shape

    children = [_node(c, shapes) for c in node["children"]]
    if node["shape"] is not None:
        # build123d nodes with children carry no geometry of their own, so the
        # node's shape becomes an extra, unnamed first child.
        own = _leaf(node, shapes, TopLoc_Location())
        own.color = color
        children.insert(0, own)

    result = bd.Compound(children=children, label=label, color=color)
    result.wrapped = result.wrapped.Moved(loc)
    return result


def _leaf(node: Node, shapes: list[TopoDS_Shape], loc: TopLoc_Location) -> bd.Shape:
    if node["shape"] is None:
        return bd.Compound()  # empty node
    # Moved() gives every node its own handle on the shared geometry.
    return bd.Compound.cast(shapes[node["shape"]].Moved(loc))


def _decode(d: ShapeDict) -> TopoDS_Shape:
    _check_version(d)
    fmt, data = d["format"], d["data"]
    if fmt == "ocp":
        if not isinstance(data, TopoDS_Shape):
            raise ValueError(
                f"'ocp' payload is a {type(data).__name__}, not this process's "
                "OCP.TopoDS.TopoDS_Shape"
            )
        return data.Located(data.Location())
    if fmt == "brep_binary":
        # build123d has no binary BREP importer; import_brep would gain one.
        shape = TopoDS_Shape()
        BinTools.Read_s(shape, BytesIO(data))
        return shape
    if fmt in ("brep_text", "step"):
        importer, suffix = (bd.import_brep, ".brep") if fmt == "brep_text" else (bd.import_step, ".step")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, f"shape{suffix}")
            with open(path, "wb") as f:
                f.write(data)
            return importer(path).wrapped
    raise ValueError(f"Unsupported format {fmt!r}")


def _check_version(d: InterfaceDict) -> None:
    if d.get("version") != VERSION:
        raise ValueError(f"Unsupported __cad_interface__ version {d.get('version')!r}")


def _matrix(loc: TopLoc_Location) -> list[list[float]]:
    t = loc.Transformation()
    return [[t.Value(i, j) for j in range(1, 5)] for i in range(1, 4)] + [[0.0, 0.0, 0.0, 1.0]]


def _location(m: list[list[float]]) -> TopLoc_Location:
    t = gp_Trsf()
    t.SetValues(*m[0], *m[1], *m[2])
    return TopLoc_Location(t)


def _color(c: Sequence[float] | None) -> bd.Color | None:
    return bd.Color(*c) if c else None


# ---- runtime stand-in for native support ----


def install() -> None:
    if getattr(bd.Shape, "_cad_interface_installed", False):
        return
    # Attributes added at runtime are invisible to type checkers; natively
    # they would be ordinary methods.
    bd.Shape._cad_interface_installed = True  # type: ignore[attr-defined]

    bd.Shape.__cad_interface__ = shape_interface  # type: ignore[attr-defined]
    bd.Builder.__cad_interface__ = builder_interface  # type: ignore[attr-defined]
    bd.Compound.from_interface = classmethod(from_interface)  # type: ignore[attr-defined]

    # insert(obj) in builder mode (add() before build123d 0.12)
    for name in ("add", "insert"):
        op = getattr(build123d.operations_generic, name, None)
        if op is not None:
            patched = _accept_interface(op)
            setattr(build123d.operations_generic, name, patched)
            setattr(bd, name, patched)


def _accept_interface(op):
    def convert(obj):
        return bd.Compound.from_interface(obj) if supports_interface(obj) else obj

    @functools.wraps(op)
    def wrapper(objects, *args, **kwargs):
        if supports_interface(objects):
            objects = convert(objects)
        elif isinstance(objects, Iterable) and not isinstance(objects, bd.Shape):
            objects = [convert(o) for o in objects]
        return op(objects, *args, **kwargs)

    return wrapper
