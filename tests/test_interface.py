import cadquery as cq
import pytest
from cadquery.func import box, cylinder, fillet, sphere

bd = pytest.importorskip("build123d")

import cad_interface as ci  # noqa: E402
from cad_interface import _build123d, _cadquery, formats  # noqa: E402

SERIALISED = ["brep_text", "brep_binary", "step"]
ALL_FORMATS = ["ocp", *SERIALISED]


def cq_box():
    return box(10, 20, 30)


def bd_box():
    return bd.Box(10, 20, 30)


def cq_assembly():
    return (
        cq.Assembly(name="root", loc=cq.Location((0, 0, 5)))
        .add(box(1, 1, 1), name="a", color=cq.Color(1, 0, 0, 1))
        .add(
            cq.Assembly(sphere(2), name="sub", loc=cq.Location((10, 0, 0))).add(
                cylinder(2, 2),
                name="c",
                loc=cq.Location((0, 5, 0), (0, 0, 1), 90),
                color=cq.Color(0, 0, 1, 0.5),
            )
        )
    )


def bd_assembly():
    a = bd.Box(1, 1, 1)
    a.label, a.color = "a", bd.Color(1, 0, 0)
    c = bd.Pos(0, 5, 0) * bd.Rot(0, 0, 90) * bd.Cylinder(1, 2)
    c.label, c.color = "c", bd.Color(0, 0, 1, 0.5)
    sub = bd.Compound(children=[c], label="sub")
    sub.location = bd.Location((10, 0, 0))
    root = bd.Compound(children=[a, sub], label="root")
    root.location = bd.Location((0, 0, 5))
    return root


def cases(makes, *, consumers=None):
    """(make, [consume,] fmt) for every format that producer and consumer share.

    CadQuery reads and writes every format. build123d wraps OCCT with nanocct,
    not OCP, so it offers and reads only the serialised ones (SPEC §3).
    """
    out = []
    for make in makes:
        for consume in consumers or [None]:
            ocp = make.__name__.startswith("cq_") and consume in (None, _cadquery.assembly_from_dict)
            for fmt in ALL_FORMATS if ocp else SERIALISED:
                out.append((make, fmt) if consume is None else (make, consume, fmt))
    return out


def world_volumes(d):
    """(world centre, volume) of each B-rep in an interface dict, for comparison."""
    out = []
    for s, m in ci.iter_shapes(d):
        shape = cq.Shape.cast(formats.decode_shape(s).Moved(formats.matrix_to_location(m)))
        out.append((tuple(round(x, 3) for x in shape.Center().toTuple()), round(shape.Volume(), 3)))
    return sorted(out)


# ---- formats ----


@pytest.mark.parametrize("make, fmt", cases([cq_box, bd_box]))
def test_shape_formats(make, fmt):
    d = make().__cad_interface__(accept=[fmt])
    assert d["type"] == "shape" and d["format"] == fmt
    assert cq.Shape.cast(formats.decode_shape(d)).Volume() == pytest.approx(6000)


@pytest.mark.parametrize(
    "fmt, header",
    [("brep_text", b"CASCADE Topology V1"), ("brep_binary", b"Open CASCADE Topology V1")],
)
def test_brep_is_oldest_version_without_triangulation(fmt, header):
    b = box(10, 10, 10)
    shape = fillet(b, b.edges("|Z"), 2)
    plain = shape.__cad_interface__(accept=[fmt])
    shape.tessellate(0.01)  # e.g. after being shown in a viewer
    meshed = shape.__cad_interface__(accept=[fmt])

    assert plain["data"].lstrip().startswith(header)
    assert plain["brep_version"] == 1
    assert meshed["data"] == plain["data"]


def test_ocp_is_zero_copy():
    b = cq_box()
    assert b.__cad_interface__(accept=["ocp"])["data"] is b.wrapped


def test_default_prefers_ocp():
    assert cq_box().__cad_interface__()["format"] == "ocp"


def test_build123d_never_offers_ocp():
    """build123d's shapes are nanocct's, not OCP's (SPEC §3)."""
    with pytest.raises(ValueError):
        bd_box().__cad_interface__(accept=["ocp"])
    assert bd_box().__cad_interface__(accept=["ocp", "step"])["format"] == "step"
    assert bd_box().__cad_interface__()["format"] == "brep_binary"


def test_build123d_rejects_ocp_payload():
    with pytest.raises(ValueError, match="ocp"):
        _build123d.from_dict(cq_box().__cad_interface__(accept=["ocp"]))


def test_no_acceptable_format():
    with pytest.raises(ValueError):
        cq_box().__cad_interface__(accept=["parasolid"])


@pytest.mark.parametrize(
    "make",
    [cq_box, bd_box, cq_assembly, lambda: formats_producer(cq_box().wrapped)],
    ids=["cadquery", "build123d", "cq-assembly", "formats"],
)
def test_accept_str_is_rejected(make):
    with pytest.raises(TypeError):
        make().__cad_interface__(accept="step")


class formats_producer:
    def __init__(self, shape):
        self.shape = shape

    def __cad_interface__(self, *, accept=None):
        return formats.encode_shape(self.shape, accept)


def test_unsupported_object():
    with pytest.raises(TypeError):
        ci.get_interface(42)


def test_bad_version():
    d = cq_box().__cad_interface__()
    d["version"] = 99
    with pytest.raises(ValueError):
        formats.decode_shape(d)


@pytest.mark.parametrize(
    "make, consume, fmt",
    cases(
        [cq_assembly, bd_assembly],
        consumers=[_cadquery.assembly_from_dict, _build123d.from_dict],
    ),
)
def test_assembly_roundtrip_all_formats(make, consume, fmt):
    """Geometry ends up in the same world position, whichever way and format it travels."""
    src = make()
    out = consume(ci.get_interface(src, accept=[fmt]))
    assert world_volumes(out.__cad_interface__()) == world_volumes(src.__cad_interface__())


# ---- producers ----


def test_cadquery_assembly_dict():
    d = cq_assembly().__cad_interface__()
    root = d["root"]
    assert d["type"] == "assembly" and root["name"] == "root"
    assert root["location"][2][3] == pytest.approx(5)
    assert [c["name"] for c in root["children"]] == ["a", "sub"]
    assert root["children"][0]["color"] == pytest.approx((1, 0, 0, 1))
    assert root["children"][1]["shape"] is not None  # node with shape and children
    assert len(d["shapes"]) == 3


def test_build123d_assembly_dict():
    d = bd_assembly().__cad_interface__()
    root = d["root"]
    assert d["type"] == "assembly" and root["name"] == "root"
    assert root["location"][2][3] == pytest.approx(5)
    assert [c["name"] for c in root["children"]] == ["a", "sub"]
    assert root["children"][0]["color"] == pytest.approx((1, 0, 0, 1))
    assert root["children"][1]["location"][0][3] == pytest.approx(10)


def test_locations_are_rigid():
    for make in (cq_assembly, bd_assembly):
        for _, m, _ in ci.walk(make().__cad_interface__()):
            r = [row[:3] for row in m[:3]]
            for i in range(3):
                for j in range(3):
                    dot = sum(r[k][i] * r[k][j] for k in range(3))
                    assert dot == pytest.approx(float(i == j), abs=1e-9)
            assert m[3] == [0.0, 0.0, 0.0, 1.0]


# ---- shared geometry ----


def cq_twice():
    part = box(1, 2, 3)
    return (
        cq.Assembly(name="root")
        .add(part, name="p")
        .add(part, name="q", loc=cq.Location((5, 0, 0)))
    )


def bd_twice():
    p = bd.Box(1, 2, 3)
    p.label = "p"
    q = bd.Pos(5) * p
    q.label = "q"
    return bd.Compound(children=[p, q], label="root")


@pytest.mark.parametrize("make, fmt", cases([cq_twice, bd_twice]))
def test_shared_geometry_is_encoded_once(make, fmt):
    d = make().__cad_interface__(accept=[fmt])
    assert len(d["shapes"]) == 1
    assert [c["shape"] for c in d["root"]["children"]] == [0, 0]


@pytest.mark.parametrize("make", [cq_twice, bd_twice])
@pytest.mark.parametrize("fmt", SERIALISED)  # both consumers read it
def test_shared_geometry_stays_shared(make, fmt):
    d = make().__cad_interface__(accept=[fmt])

    cq_out = _cadquery.assembly_from_dict(d)
    assert cq_out.objects["p"].obj is cq_out.objects["q"].obj

    p, q = _build123d.from_dict(d).children
    assert p.wrapped.IsPartner(q.wrapped)
    assert q.center().X == pytest.approx(p.center().X + 5)


def test_shared_geometry_through_constructors():
    cq_out = cq.Assembly(bd_twice())
    assert cq_out.objects["p"].obj is cq_out.objects["q"].obj
    p, q = bd.Compound.from_interface(cq_twice()).children
    assert p.wrapped.IsPartner(q.wrapped)


def test_build123d_builder():
    with bd.BuildPart() as p:
        bd.Box(1, 1, 1)
    assert p.__cad_interface__()["type"] == "shape"


# ---- CadQuery as consumer ----


def test_cq_shape_from_build123d():
    assert cq.Shape.fromInterface(bd_box()).Volume() == pytest.approx(6000)
    assert isinstance(cq.Shape.fromInterface(bd.Solid.make_box(1, 1, 1)), cq.Solid)


def test_non_solid_shapes():
    face = cq.Shape.fromInterface(bd.Rectangle(2, 3))
    assert isinstance(face, (cq.Face, cq.Compound)) and face.Area() == pytest.approx(6)
    (edge,) = bd.Compound.from_interface(cq.Edge.makeLine((0, 0, 0), (4, 0, 0))).edges()
    assert edge.length == pytest.approx(4)


def test_cq_shape_from_assembly_is_placed_compound():
    shape = cq.Shape.fromInterface(bd_assembly())
    assert isinstance(shape, cq.Compound)
    assert shape.Volume() == pytest.approx(1 + 2 * 3.14159, rel=1e-3)
    solids = sorted(
        (tuple(round(x, 3) for x in s.Center().toTuple()), round(s.Volume(), 3))
        for s in shape.Solids()
    )
    assert solids == world_volumes(bd_assembly().__cad_interface__())


def test_cq_shape_does_not_mutate_producer():
    b = bd_box()
    cq.Shape.fromInterface(b).move(cq.Location((100, 0, 0)))
    assert b.center().X == pytest.approx(0)


def test_cq_assembly_from_build123d():
    out = cq.Assembly(bd_assembly())
    assert out.name == "root"
    assert set(out.objects) == {"root", "a", "sub", "sub/c"}  # CadQuery uses paths
    assert out.objects["sub/c"].color.toTuple() == pytest.approx((0, 0, 1, 0.5))
    assert out.toCompound().Volume() == pytest.approx(1 + 2 * 3.14159, rel=1e-3)


def test_cq_assembly_add_build123d_part():
    assy = cq.Assembly(name="top").add(
        bd_box(), name="box", loc=cq.Location((5, 0, 0)), color=cq.Color("red")
    )
    node = assy.objects["box"]
    assert node.obj.Volume() == pytest.approx(6000)
    assert node.loc.toTuple()[0] == pytest.approx((5, 0, 0))
    assert node.color.toTuple() == pytest.approx(cq.Color("red").toTuple())


def test_cq_assembly_add_overrides_name_and_location():
    assy = cq.Assembly().add(bd_assembly(), name="robot", loc=cq.Location((0, 0, 1)))
    robot = assy.objects["robot"]
    assert robot.loc.toTuple()[0] == pytest.approx((0, 0, 1))
    assert sorted(c.name for c in robot.children) == ["a", "sub"]


def test_duplicate_names_made_unique_for_cadquery():
    a, b = bd.Box(1, 1, 1), bd.Pos(5) * bd.Box(1, 1, 1)
    a.label = b.label = "part"
    out = cq.Assembly(bd.Compound(children=[a, b]))
    assert sorted(c.name for c in out.children) == ["part", "part_1"]


def test_invalid_ocp_payload_is_rejected():
    class Broken:
        def __cad_interface__(self, *, accept=None):
            return {"version": 1, "type": "shape", "format": "ocp", "data": object()}

    with pytest.raises(ValueError, match="TopoDS_Shape"):
        cq.Shape.fromInterface(Broken())


# ---- build123d as consumer ----


def test_bd_compound_from_cadquery_shape():
    assert bd.Compound.from_interface(cq_box()).volume == pytest.approx(6000)


def test_cast_is_unchanged():
    """Conversion is explicit: cast still only takes OCCT shapes."""
    with pytest.raises(Exception):
        cq.Shape.cast(bd_box())


def test_bd_compound_from_cadquery_assembly():
    out = bd.Compound.from_interface(cq_assembly())
    assert out.label == "root"
    a, sub = out.children[:2]
    assert a.label == "a" and tuple(a.color) == pytest.approx((1, 0, 0, 1))
    # "sub" has its own sphere plus child "c"
    assert sub.label == "sub" and len(sub.children) == 2
    c = sub.children[1]
    assert c.label == "c" and tuple(c.color) == pytest.approx((0, 0, 1, 0.5))
    assert c.location.position.Y == pytest.approx(5)
    assert world_volumes(out.__cad_interface__()) == world_volumes(cq_assembly().__cad_interface__())


def test_bd_builder_add_cadquery_shape():
    with bd.BuildPart() as p:
        bd.insert(box(2, 2, 2))
        bd.Box(1, 1, 10, mode=bd.Mode.SUBTRACT)
    assert p.part.volume == pytest.approx(8 - 2)


def test_install_is_idempotent():
    ci.install()
    assert cq.Shape.fromInterface(bd_box()).Volume() == pytest.approx(6000)
