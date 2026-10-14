# Native support in build123d

[`cad_interface/_build123d.py`](../cad_interface/_build123d.py) is written as
the code would be inside build123d: it uses build123d's own exporters and
importers. Only `install()` at the end is specific to the demo; natively, the
functions would become methods.

## Where it would go

| Demo function | In build123d | Code lines |
|---|---|---|
| `shape_interface`, `_assembly_interface` | `Shape.__cad_interface__` (a `Compound` with children produces an assembly, with the shape table) | ~35 |
| `builder_interface` | `Builder.__cad_interface__` | ~2 |
| `_encode`, `_export_brep` | private helpers around `export_brep` / `export_step` | ~15 |
| `from_interface`, `from_dict`, `_node`, `_leaf` | new `Compound.from_interface(obj)` | ~30 |
| `_decode`, location and colour helpers | private helpers around `import_brep` / `import_step` | ~30 |
| `_accept_interface` | `insert()` (formerly `add()`) accepting protocol objects | ~10 |

About 115 lines in total, plus these changes to existing functions:

- `export_brep` gets optional arguments for binary output, the format version
  (version 1 is readable by every OCCT version) and whether to include
  triangulation. The demo's `_export_brep` shows what they would do.
- `import_brep` gets binary input, and `import_brep` and `import_step` accept
  `BytesIO` like the exporters, so the demo's temporary files go away.

## Mapping

A child's location in build123d is already relative to its parent, so the
tree maps onto the protocol directly. Copies of one part, such as
`Pos(5) * part`, share their geometry, and the shape table transfers it once.
When build123d receives an assembly, nodes that use the same table entry share
geometry too.

## Decisions for the maintainers

1. **Name.** `Compound.from_interface`, or a module-level function?
2. **Assembly nodes with their own geometry.** A CadQuery assembly node can
   have a shape *and* children; a build123d `Compound` with children has no
   geometry of its own. The demo adds the node's shape as an unnamed first
   child. Is there a better mapping?
3. **Joints.** Version 1 of the protocol has no joints or constraints. Should a
   later version carry build123d joints, or are they out of scope?
