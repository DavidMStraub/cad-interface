"""``__cad_interface__`` for CadQuery, written as it would be inside CadQuery.

It uses CadQuery's own exporters, importers and ``Assembly`` machinery; see
docs/native-cadquery.md for where each part would go. :func:`install` attaches
it to CadQuery's classes at runtime, standing in for native support:

- ``cq.Shape`` and ``cq.Assembly`` get ``__cad_interface__`` (producer);
- ``cq.Shape.fromInterface(obj)`` converts any object that has
  ``__cad_interface__`` explicitly; an assembly becomes one compound;
- ``cq.Assembly(obj)`` and ``cq.Assembly.add(obj)`` accept such objects and
  keep their tree.
"""

from __future__ import annotations

import inspect
import os
import tempfile
import uuid
from collections.abc import Sequence
from io import BytesIO
from typing import Any, Literal

import cadquery as cq
from OCP.BinTools import BinTools, BinTools_FormatVersion
from OCP.BRepTools import BRepTools
from OCP.gp import gp_Trsf
from OCP.Message import Message_ProgressRange
from OCP.TopoDS import TopoDS_Shape
from OCP.TopTools import TopTools_FormatVersion

from .types import AssemblyDict, InterfaceDict, Node, ShapeDict

VERSION: Literal[1] = 1
FORMATS = ("ocp", "brep_binary", "brep_text", "step")


# ---- producer: Shape.__cad_interface__, Assembly.__cad_interface__ ----


def shape_interface(self: cq.Shape, *, accept: Sequence[str] | None = None) -> ShapeDict:
    if isinstance(accept, str):
        raise TypeError(f"accept must be a sequence of format names, not a str: [{accept!r}]")
    for fmt in FORMATS if accept is None else accept:
        if fmt == "ocp":
            return _shape_dict("ocp", self.wrapped)
        if fmt in ("brep_text", "brep_binary"):
            buf = BytesIO()
            _export_brep(self, buf, binary=fmt == "brep_binary")
            return _shape_dict(fmt, buf.getvalue(), brep_version=1)
        if fmt == "step":
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "shape.step")
                self.exportStep(path)
                with open(path, "rb") as f:
                    return _shape_dict("step", f.read())
    raise ValueError(f"None of the accepted formats {list(accept or ())} is supported")


def assembly_interface(self: cq.Assembly, *, accept: Sequence[str] | None = None) -> AssemblyDict:
    if isinstance(accept, str):
        raise TypeError(f"accept must be a sequence of format names, not a str: [{accept!r}]")
    shapes: list[ShapeDict] = []
    index: dict[int, list[tuple[cq.Shape, int]]] = {}  # each geometry once

    def add(shape: cq.Shape) -> int:
        bucket = index.setdefault(hash(shape.wrapped), [])
        for other, i in bucket:
            if other.wrapped.IsEqual(shape.wrapped):
                return i
        bucket.append((shape, len(shapes)))
        shapes.append(shape_interface(shape, accept=accept))
        return len(shapes) - 1

    def node(a: cq.Assembly) -> Node:
        return {
            "name": _user_name(a.name),
            "location": _matrix(a.loc),
            "color": a.color.toTuple() if a.color else None,
            "shape": None if a.obj is None else add(_as_shape(a.obj)),
            "children": [node(c) for c in a.children],
        }

    root = node(self)
    return {"version": VERSION, "type": "assembly", "shapes": shapes, "root": root}


def _user_name(name: str) -> str | None:
    """None for the UUIDs that Assembly generates for unnamed nodes. (Natively,
    Assembly would remember whether a name was generated.)"""
    try:
        generated = str(uuid.UUID(name)) == name
    except ValueError:
        generated = False
    return None if generated else name


def _shape_dict(fmt: str, data: Any, brep_version: int | None = None) -> ShapeDict:
    d: ShapeDict = {"version": VERSION, "type": "shape", "format": fmt, "data": data}
    if brep_version is not None:
        d["brep_version"] = brep_version
    return d


def _export_brep(shape: cq.Shape, f: BytesIO, binary: bool) -> None:
    """What ``Shape.exportBrep(f)`` / ``exportBin(f)`` would do with two new
    optional arguments: format version 1 and no triangulation."""
    args = (False, False)  # no triangulation, no normals
    if binary:
        version = BinTools_FormatVersion.BinTools_FormatVersion_VERSION_1
        BinTools.Write_s(shape.wrapped, f, *args, version, Message_ProgressRange())
    else:
        version = TopTools_FormatVersion.TopTools_FormatVersion_VERSION_1
        BRepTools.Write_s(shape.wrapped, f, *args, version, Message_ProgressRange())


def _as_shape(obj: Any) -> cq.Shape:
    """Assembly nodes may hold a Shape, a Workplane or a Sketch."""
    if isinstance(obj, cq.Shape):
        return obj
    if isinstance(obj, cq.Sketch):
        return obj._faces
    if isinstance(obj, cq.Workplane):
        shapes: list[cq.Shape] = [
            _as_shape(v) for v in obj.vals() if isinstance(v, (cq.Shape, cq.Sketch))
        ]
        if not shapes:
            raise ValueError("Workplane contains no shapes")
        return shapes[0] if len(shapes) == 1 else cq.Compound.makeCompound(shapes)
    raise TypeError(f"Unsupported CadQuery object {type(obj).__name__}")


# ---- consumer: Shape.fromInterface, Assembly(obj) ----


def supports_interface(obj: Any) -> bool:
    """An object CadQuery doesn't know, but which supports the protocol."""
    return not isinstance(
        obj, (TopoDS_Shape, cq.Shape, cq.Assembly, cq.Workplane, cq.Sketch, type(None))
    ) and hasattr(obj, "__cad_interface__")


def from_interface(cls: type[cq.Shape], obj: Any) -> cq.Shape:
    """``Shape.fromInterface(obj)``: an assembly becomes one compound, with every
    part at its world location."""
    d = obj.__cad_interface__(accept=FORMATS)
    if d["type"] == "shape":
        return _import(d)
    return assembly_from_dict(d).toCompound()


def assembly_from_dict(d: AssemblyDict, **explicit: Any) -> cq.Assembly:
    """Build a cq.Assembly from an assembly dict. Arguments given explicitly
    (loc, name, color, material, metadata) take precedence over the dict's."""
    assy = cq.Assembly.__new__(cq.Assembly)
    _init_from_dict(assy, d, explicit)
    return assy


def _init_from_dict(assy: cq.Assembly, d: AssemblyDict, explicit: dict[str, Any]) -> None:
    _check_version(d)
    shapes = [_import(s) for s in d["shapes"]]  # shared by every node that uses them
    root = d["root"]

    def init(a: cq.Assembly, node: Node, given: dict[str, Any]) -> None:
        _assembly_init(
            a,
            None if node["shape"] is None else shapes[node["shape"]],
            loc=given.get("loc") or _location(node["location"]),
            name=given.get("name") or node["name"],
            color=given.get("color") or _color(node["color"]),
            material=given.get("material"),
            metadata=given.get("metadata"),
        )
        used = {a.name}
        for child in node["children"]:
            sub = cq.Assembly.__new__(cq.Assembly)
            init(sub, child, {"name": _unique_name(child["name"], used)})
            a.add(sub)

    init(assy, root, explicit)


def _import(d: ShapeDict) -> cq.Shape:
    _check_version(d)
    fmt, data = d["format"], d["data"]
    if fmt == "ocp":
        if not isinstance(data, TopoDS_Shape):
            raise ValueError(
                f"'ocp' payload is a {type(data).__name__}, not this process's "
                "OCP.TopoDS.TopoDS_Shape"
            )
        # A new handle on the same geometry, so moving it doesn't move the producer's.
        return cq.Shape.cast(data.Located(data.Location()))
    if fmt == "brep_text":
        return cq.Shape.importBrep(BytesIO(data))
    if fmt == "brep_binary":
        return cq.Shape.importBin(BytesIO(data))
    if fmt == "step":
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "shape.step")
            with open(path, "wb") as f:
                f.write(data)
            # A Shape-level importStep would avoid the Workplane here.
            vals = cq.importers.importStep(path).vals()
        shapes = [v for v in vals if isinstance(v, cq.Shape)]
        return shapes[0] if len(shapes) == 1 else cq.Compound.makeCompound(shapes)
    raise ValueError(f"Unsupported format {fmt!r}")


def _check_version(d: InterfaceDict) -> None:
    if d.get("version") != VERSION:
        raise ValueError(f"Unsupported __cad_interface__ version {d.get('version')!r}")


def _matrix(loc: cq.Location) -> list[list[float]]:
    t = loc.wrapped.Transformation()
    return [[t.Value(i, j) for j in range(1, 5)] for i in range(1, 4)] + [[0.0, 0.0, 0.0, 1.0]]


def _location(m: list[list[float]]) -> cq.Location:
    t = gp_Trsf()
    t.SetValues(*m[0], *m[1], *m[2])
    return cq.Location(t)


def _color(c: Sequence[float] | None) -> cq.Color | None:
    return cq.Color(*c) if c else None


def _unique_name(name: str | None, used: set[str]) -> str | None:
    """CadQuery requires names unique among siblings; the protocol doesn't."""
    if not name:
        return None
    candidate, n = name, 1
    while candidate in used:
        candidate, n = f"{name}_{n}", n + 1
    used.add(candidate)
    return candidate


# ---- runtime stand-in for native support ----

_assembly_init = cq.Assembly.__init__


def install() -> None:
    if getattr(cq.Shape, "_cad_interface_installed", False):
        return
    # Attributes added at runtime are invisible to type checkers; natively
    # they would be ordinary methods.
    cq.Shape._cad_interface_installed = True  # type: ignore[attr-defined]

    cq.Shape.__cad_interface__ = shape_interface  # type: ignore[attr-defined]
    cq.Assembly.__cad_interface__ = assembly_interface  # type: ignore[attr-defined]
    cq.Shape.fromInterface = classmethod(from_interface)  # type: ignore[attr-defined]

    # cq.Assembly(obj), and through it cq.Assembly.add(obj)
    signature = inspect.signature(_assembly_init)

    def init_assembly(self, *args, **kwargs):
        bound = signature.bind(self, *args, **kwargs)
        arguments = dict(bound.arguments)
        obj = arguments.pop("obj", None)
        arguments.pop("self")
        if not supports_interface(obj):
            return _assembly_init(*bound.args, **bound.kwargs)

        d = obj.__cad_interface__(accept=FORMATS)
        if d["type"] == "shape":
            return _assembly_init(self, _import(d), **arguments)
        _init_from_dict(self, d, arguments)

    cq.Assembly.__init__ = init_assembly  # type: ignore[method-assign]
