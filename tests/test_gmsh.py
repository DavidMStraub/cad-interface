"""gmsh as a consumer with its own OpenCASCADE build."""

import cadquery as cq
import pytest
from cadquery.func import box

import cad_interface as ci

gmsh = pytest.importorskip("gmsh")
pytest.importorskip("build123d")

from test_interface import bd_assembly, cq_assembly, world_volumes  # noqa: E402


def tilted_assembly():
    part = box(1, 2, 3).moved(x=5)
    return (
        cq.Assembly(name="root", loc=cq.Location((0, 0, 1), (0, 0, 1), 200))
        .add(part, name="p", loc=cq.Location((1, 2, 3), (1, 1, 0), 30))
        .add(part, name="q", loc=cq.Location((0, 0, 0), (1, 0, 0), 180))
    )


@pytest.fixture
def model():
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    yield
    gmsh.finalize()


@pytest.mark.parametrize("make", [cq_assembly, bd_assembly, tilted_assembly])
def test_gmsh_places_parts_like_ocp(model, make):
    obj = make()
    groups = ci.to_gmsh(obj)

    got = []
    for dim_tags in groups.values():
        for dim, t in dim_tags:
            c = gmsh.model.occ.getCenterOfMass(dim, t)
            got.append((tuple(round(x, 3) + 0.0 for x in c), round(gmsh.model.occ.getMass(dim, t), 3)))

    expected = [(tuple(x + 0.0 for x in c), v) for c, v in world_volumes(ci.get_interface(obj))]
    assert sorted(got) == expected


def test_gmsh_group_names(model):
    groups = ci.to_gmsh(cq_assembly())
    assert set(groups) == {"root/a", "root/sub", "root/sub/c"}
    names = {gmsh.model.getPhysicalName(dim, t) for dim, t in gmsh.model.getPhysicalGroups()}
    assert names == set(groups)


def test_gmsh_single_shape(model):
    groups = ci.to_gmsh(box(1, 2, 3), name="box")
    ((dim, tag),) = groups["box"]
    assert dim == 3 and gmsh.model.occ.getMass(3, tag) == pytest.approx(6)


def test_gmsh_shared_geometry_and_duplicate_names(model):
    import build123d as bd

    p = bd.Box(1, 2, 3)
    p.label = "part"
    q = bd.Pos(5) * p
    q.label = "part"
    groups = ci.to_gmsh(bd.Compound(children=[p, q], label="root"))
    assert set(groups) == {"root/part", "root/part_1"}
    assert len(gmsh.model.getEntities(3)) == 2  # template removed after copying


def test_gmsh_faces(model):
    import build123d as bd

    groups = ci.to_gmsh(bd.Rectangle(2, 3), name="sheet")
    ((dim, tag),) = groups["sheet"]
    assert dim == 2 and gmsh.model.occ.getMass(2, tag) == pytest.approx(6)
