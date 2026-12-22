"""Helpers for tools that read or write ``__cad_interface__`` dicts with plain OCP.

These are for tools that aren't a CAD library, such as a viewer or an analysis
script (see examples/third_party_consumer.ipynb). CadQuery and build123d use
their own exporters and importers instead (``_cadquery.py``, ``_build123d.py``).
"""

from __future__ import annotations

import io
import os
import tempfile
from collections.abc import Iterator, Sequence
from typing import Any

import OCP
from OCP.BinTools import BinTools, BinTools_FormatVersion
from OCP.BRep import BRep_Builder
from OCP.BRepTools import BRepTools
from OCP.IFSelect import IFSelect_ReturnStatus
from OCP.Message import Message_ProgressRange
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader, STEPControl_Writer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Shape
from OCP.TopTools import TopTools_FormatVersion
from OCP.gp import gp_Trsf

VERSION = 1
SHAPE_FORMATS = ("ocp", "brep_binary", "brep_text", "step")

# Oldest BREP format version: readable by every OCCT version. Without
# triangulation it holds the same geometry as the newer versions.
BREP_VERSION = 1

Matrix = list[list[float]]
Node = dict[str, Any]


# ---- producing ----


def encode_shape(
    shape: TopoDS_Shape, accept: Sequence[str] | None = None
) -> dict[str, Any]:
    """Encode a TopoDS_Shape as a shape dict in the first acceptable format."""

    if isinstance(accept, str):
        raise TypeError(f"accept must be a sequence of format names, not a str: [{accept!r}]")
    for fmt in SHAPE_FORMATS if accept is None else accept:
        if fmt == "ocp":
            return _shape_dict("ocp", shape, ocp_version=OCP.__version__)
        if fmt == "brep_text":
            return _shape_dict("brep_text", _to_brep_text(shape), brep_version=BREP_VERSION)
        if fmt == "brep_binary":
            return _shape_dict("brep_binary", _to_brep_binary(shape), brep_version=BREP_VERSION)
        if fmt == "step":
            return _shape_dict("step", _to_step(shape))

    raise ValueError(f"None of the accepted formats {list(accept)} is supported")


def _shape_dict(fmt: str, data: Any, **extra: Any) -> dict[str, Any]:
    return {"version": VERSION, "type": "shape", "format": fmt, "data": data, **extra}


def _to_brep_text(shape: TopoDS_Shape) -> bytes:
    buf = io.BytesIO()
    BRepTools.Write_s(
        shape,
        buf,
        False,  # no triangulation
        False,  # no normals
        TopTools_FormatVersion.TopTools_FormatVersion_VERSION_1,
        Message_ProgressRange(),
    )
    return buf.getvalue()


def _to_brep_binary(shape: TopoDS_Shape) -> bytes:
    buf = io.BytesIO()
    BinTools.Write_s(
        shape,
        buf,
        False,  # no triangulation
        False,  # no normals
        BinTools_FormatVersion.BinTools_FormatVersion_VERSION_1,
        Message_ProgressRange(),
    )
    return buf.getvalue()


def _to_step(shape: TopoDS_Shape) -> bytes:
    writer = STEPControl_Writer()
    writer.Transfer(shape, STEPControl_AsIs)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "shape.step")
        if writer.Write(path) != IFSelect_ReturnStatus.IFSelect_RetDone:
            raise RuntimeError("STEP export failed")
        with open(path, "rb") as f:
            return f.read()


# ---- consuming ----


def decode_shape(d: dict[str, Any]) -> TopoDS_Shape:
    """Decode a shape dict into a TopoDS_Shape owned by the caller."""

    check_version(d)
    fmt, data = d["format"], d["data"]

    if fmt == "ocp":
        if not isinstance(data, TopoDS_Shape):
            raise ValueError(
                f"'ocp' payload is a {type(data).__name__}, not this process's "
                "OCP.TopoDS.TopoDS_Shape"
            )
        # New handle on the same geometry, so in-place changes like
        # Location(...) don't leak back to the producer.
        return data.Located(data.Location())
    if fmt == "brep_text":
        shape = TopoDS_Shape()
        BRepTools.Read_s(shape, io.BytesIO(data), BRep_Builder())
        return shape
    if fmt == "brep_binary":
        shape = TopoDS_Shape()
        BinTools.Read_s(shape, io.BytesIO(data))
        return shape
    if fmt == "step":
        return _from_step(data)

    raise ValueError(f"Cannot convert format {fmt!r} to a B-rep shape")


def walk(d: dict[str, Any]) -> Iterator[tuple[Node, Matrix, list[str | None]]]:
    """Yield ``(node, world matrix, path of names)`` for every node of an assembly dict."""

    check_version(d)

    def visit(node, parent, path):
        world = _matmul(parent, node["location"])
        path = [*path, node["name"]]
        yield node, world, path
        for child in node["children"]:
            yield from visit(child, world, path)

    yield from visit(d["root"], identity(), [])


def iter_shapes(d: dict[str, Any]) -> Iterator[tuple[dict[str, Any], Matrix]]:
    """Yield ``(shape dict, world matrix)`` for every placed shape in an interface dict."""

    check_version(d)
    if d["type"] == "shape":
        yield d, identity()
        return
    for node, world, _ in walk(d):
        if node["shape"] is not None:
            yield d["shapes"][node["shape"]], world


def _from_step(data: bytes) -> TopoDS_Shape:
    reader = STEPControl_Reader()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "shape.step")
        with open(path, "wb") as f:
            f.write(data)
        if reader.ReadFile(path) != IFSelect_ReturnStatus.IFSelect_RetDone:
            raise ValueError("STEP import failed")
    reader.TransferRoots()
    return reader.OneShape()


def check_version(d: dict[str, Any]) -> None:
    if d.get("version") != VERSION:
        raise ValueError(f"Unsupported __cad_interface__ version {d.get('version')!r}")


# ---- locations ----


def trsf_to_matrix(trsf: gp_Trsf) -> Matrix:
    rows = [[trsf.Value(i, j) for j in range(1, 5)] for i in range(1, 4)]
    return rows + [[0.0, 0.0, 0.0, 1.0]]


def matrix_to_location(m: Matrix) -> TopLoc_Location:
    trsf = gp_Trsf()
    trsf.SetValues(*m[0], *m[1], *m[2])
    return TopLoc_Location(trsf)


def identity() -> Matrix:
    return trsf_to_matrix(gp_Trsf())


def _matmul(a: Matrix, b: Matrix) -> Matrix:
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]
