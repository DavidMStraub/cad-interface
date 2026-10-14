"""CadQuery as a consumer of a minimal producer, without build123d.

The producer is the whole protocol in a few lines: a hand-written dict, with
geometry made by plain OCP.
"""

import math
from io import BytesIO

import cadquery as cq
import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
from OCP.BRepTools import BRepTools
from OCP.Message import Message_ProgressRange
from OCP.TopTools import TopTools_FormatVersion

import cad_interface as ci


def brep_box(dx, dy, dz) -> bytes:
    buf = BytesIO()
    shape = BRepPrimAPI_MakeBox(dx, dy, dz).Shape()
    version = TopTools_FormatVersion.TopTools_FormatVersion_VERSION_1
    BRepTools.Write_s(shape, buf, False, False, version, Message_ProgressRange())
    return buf.getvalue()


def translation(x, y, z):
    return [[1.0, 0, 0, x], [0, 1.0, 0, y], [0, 0, 1.0, z], [0, 0, 0, 1.0]]


def rotation_z(degrees, x=0.0):
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return [[c, -s, 0, x], [s, c, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]


BOX = {"version": 1, "type": "shape", "format": "brep_text", "data": brep_box(1, 2, 3), "brep_version": 1}


class FakeShape:
    def __cad_interface__(self, *, accept=None):
        if accept is not None and "brep_text" not in accept:
            raise ValueError("can only produce brep_text")
        return BOX


class FakeAssembly:
    def __cad_interface__(self, *, accept=None):
        if accept is not None and "brep_text" not in accept:
            raise ValueError("can only produce brep_text")
        leaf = lambda name, loc, color=None: {
            "name": name, "location": loc, "color": color, "shape": 0, "children": []
        }
        return {
            "version": 1,
            "type": "assembly",
            "shapes": [BOX],  # one geometry, used by two nodes
            "root": {
                "name": "root",
                "location": translation(0, 0, 10),
                "color": (0.0, 0.0, 1.0, 1.0),
                "shape": None,
                "children": [
                    leaf("a", translation(5, 0, 0), (1.0, 0.0, 0.0, 1.0)),
                    leaf(None, rotation_z(90, x=-5)),
                ],
            },
        }


def test_shape():
    shape = cq.Shape.fromInterface(FakeShape())
    assert isinstance(shape, cq.Solid)
    assert shape.Volume() == pytest.approx(6)


def test_assembly():
    assy = cq.Assembly(FakeAssembly())
    assert assy.name == "root"
    assert assy.loc.toTuple()[0] == pytest.approx((0, 0, 10))
    assert assy.color.toTuple() == pytest.approx((0, 0, 1, 1))

    a, unnamed = assy.children
    assert a.name == "a" and a.color.toTuple() == pytest.approx((1, 0, 0, 1))
    assert unnamed.color is None  # inherits the root's colour
    assert a.obj is unnamed.obj  # one table entry, one shape

    centres = sorted(s.Center().toTuple() for s in assy.toCompound().Solids())
    assert centres[0] == pytest.approx((-6, 0.5, 11.5))  # rotated 90° about Z
    assert centres[1] == pytest.approx((5.5, 1, 11.5))


def test_add_with_explicit_arguments():
    top = cq.Assembly(name="top").add(FakeAssembly(), name="fake", loc=cq.Location((1, 2, 3)))
    fake = top.objects["fake"]
    assert fake.loc.toTuple()[0] == pytest.approx((1, 2, 3))
    assert len(fake.children) == 2


def test_assembly_as_one_compound():
    shape = cq.Shape.fromInterface(FakeAssembly())
    assert isinstance(shape, cq.Compound) and len(shape.Solids()) == 2
    assert shape.Volume() == pytest.approx(12)


def test_producer_errors_reach_the_caller():
    class StepOnly:
        def __cad_interface__(self, *, accept=None):
            raise ValueError("can only produce step")

    with pytest.raises(ValueError, match="only produce step"):
        cq.Shape.fromInterface(StepOnly())


def test_cadquery_names_unnamed_nodes_none():
    from cadquery.func import box

    d = cq.Assembly().add(box(1, 1, 1)).add(box(1, 1, 1), name="named").__cad_interface__()
    assert d["root"]["name"] is None
    assert [c["name"] for c in d["root"]["children"]] == [None, "named"]


def test_to_gmsh():
    gmsh = pytest.importorskip("gmsh")
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    try:
        groups = ci.to_gmsh(FakeAssembly())
        assert set(groups) == {"root/a", "root/unnamed"}
    finally:
        gmsh.finalize()
