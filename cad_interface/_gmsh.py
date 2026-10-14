"""gmsh adapter: import ``__cad_interface__`` dicts into a gmsh model.

gmsh bundles its own OpenCASCADE build, so it can't use the in-memory shapes of
OCP-based libraries, even in the same process. It asks for text BREP or STEP
instead. This module needs only gmsh, not OCP.

Assembly node names become gmsh physical groups, e.g. "cart/front/left".
Geometry shared between nodes is imported once and copied.
"""

from __future__ import annotations

import math
import os
import tempfile

import gmsh

ACCEPT = ("brep_text", "step")  # gmsh reads text BREP only
SUFFIX = {"brep_text": ".brep", "step": ".step"}
IDENTITY = [[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]

DimTags = list[tuple[int, int]]


def consume(d: dict, name: str = "part") -> dict[str, DimTags]:
    """Import an interface dict into the current gmsh model.

    Returns the gmsh entities of each physical group that was created: one
    group per assembly node with a shape, and per dimension.
    """

    _check_version(d)
    groups: dict[str, DimTags] = {}

    with tempfile.TemporaryDirectory() as tmp:
        if d["type"] == "shape":
            groups[name] = _import(d, tmp)
        else:
            # Import each entry of the shape table once, and copy it for
            # every node that uses it.
            templates: dict[int, DimTags] = {}
            for node, world, path in _walk(d):
                index = node["shape"]
                if index is None:
                    continue
                if index not in templates:
                    templates[index] = _import(d["shapes"][index], tmp)
                dim_tags = gmsh.model.occ.copy(templates[index])
                _place(dim_tags, world)
                groups[_unique(_group_name(path), groups)] = dim_tags
            gmsh.model.occ.remove([dt for t in templates.values() for dt in t], recursive=True)

    gmsh.model.occ.synchronize()
    for group, dim_tags in groups.items():
        for dim in sorted({dim for dim, _ in dim_tags}):
            gmsh.model.addPhysicalGroup(dim, [t for dd, t in dim_tags if dd == dim], name=group)
    return groups


def _walk(d):
    """Yield (node, world matrix, path of names) for every node, like formats.walk."""

    def visit(node, parent, path):
        world = _matmul(parent, node["location"])
        path = [*path, node["name"]]
        yield node, world, path
        for child in node["children"]:
            yield from visit(child, world, path)

    yield from visit(d["root"], IDENTITY, [])


def _group_name(path) -> str:
    return "/".join(name or "unnamed" for name in path)


def _unique(name: str, used) -> str:
    candidate, n = name, 1
    while candidate in used:
        candidate, n = f"{name}_{n}", n + 1
    return candidate


def _import(shape: dict, tmp: str) -> DimTags:
    _check_version(shape)
    path = os.path.join(tmp, f"{len(os.listdir(tmp))}{SUFFIX[shape['format']]}")
    with open(path, "wb") as f:
        f.write(shape["data"])
    return gmsh.model.occ.importShapes(path)


def _place(dim_tags, m) -> None:
    """Apply a location matrix.

    gmsh's affineTransform approximates the geometry with B-splines, so rigid
    placements use the exact rotate and translate instead.
    """

    r = [row[:3] for row in m[:3]]
    rigid = all(
        abs(sum(r[k][i] * r[k][j] for k in range(3)) - (i == j)) < 1e-9
        for i in range(3)
        for j in range(3)
    )
    if not rigid:
        gmsh.model.occ.affineTransform(dim_tags, [x for row in m for x in row])
        return

    axis, angle = _axis_angle(r)
    if angle > 1e-12:
        gmsh.model.occ.rotate(dim_tags, 0, 0, 0, *axis, angle)
    if any(m[i][3] for i in range(3)):
        gmsh.model.occ.translate(dim_tags, m[0][3], m[1][3], m[2][3])


def _axis_angle(r):
    """Rotation matrix -> (axis, angle), via a quaternion."""
    t = r[0][0] + r[1][1] + r[2][2]
    if t > 0:
        s = 2 * math.sqrt(1 + t)
        w, x, y, z = s / 4, (r[2][1] - r[1][2]) / s, (r[0][2] - r[2][0]) / s, (r[1][0] - r[0][1]) / s
    elif r[0][0] > r[1][1] and r[0][0] > r[2][2]:
        s = 2 * math.sqrt(1 + r[0][0] - r[1][1] - r[2][2])
        w, x, y, z = (r[2][1] - r[1][2]) / s, s / 4, (r[0][1] + r[1][0]) / s, (r[0][2] + r[2][0]) / s
    elif r[1][1] > r[2][2]:
        s = 2 * math.sqrt(1 + r[1][1] - r[0][0] - r[2][2])
        w, x, y, z = (r[0][2] - r[2][0]) / s, (r[0][1] + r[1][0]) / s, s / 4, (r[1][2] + r[2][1]) / s
    else:
        s = 2 * math.sqrt(1 + r[2][2] - r[0][0] - r[1][1])
        w, x, y, z = (r[1][0] - r[0][1]) / s, (r[0][2] + r[2][0]) / s, (r[1][2] + r[2][1]) / s, s / 4

    n = math.sqrt(x * x + y * y + z * z)
    if n < 1e-12:
        return (0.0, 0.0, 1.0), 0.0
    return (x / n, y / n, z / n), 2 * math.atan2(n, w)


def _check_version(d: dict) -> None:
    if d["version"] != 1:
        raise ValueError(f"Unsupported __cad_interface__ version {d['version']}")


def _matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]

