# Native support in CadQuery

[`cad_interface/_cadquery.py`](../cad_interface/_cadquery.py) is written as
the code would be inside CadQuery: it uses CadQuery's own exporters, importers
and `Assembly`. Only `install()` at the end is specific to the demo; natively,
the functions would become methods.

The demo targets the released CadQuery 2.8 (OCP 7.9). Native support would go
into master, which becomes CadQuery 2.9 (OCP 8); the code is not tested
against master.

## Where it would go

| Demo function | In CadQuery | Code lines |
|---|---|---|
| `shape_interface` | `Shape.__cad_interface__` | ~20 |
| `assembly_interface` | `Assembly.__cad_interface__` (with the shape table) | ~25 |
| `from_interface` | new `Shape.fromInterface(obj)` | ~5 |
| `assembly_from_dict`, `_init_from_dict` | `Assembly.__init__` accepting protocol objects; `Assembly.add` then works unchanged | ~30 |
| `_import`, location and colour helpers | private helpers | ~50 |

About 130 lines in total, plus these changes to existing functions:

- `Shape.exportBrep` and `Shape.exportBin` get two optional arguments: the
  format version (version 1 is readable by every OCCT version) and whether to
  include triangulation. The demo's `_export_brep` shows what they would do.
- A `Shape`-level STEP import, so that `_import` doesn't need
  `importers.importStep`, which returns a `Workplane`.

## What doesn't change

- `Shape.cast`, `Shape.__init__` and other hot paths. Conversion is explicit,
  through `Shape.fromInterface`, or happens where objects are added to an
  assembly.
- `Workplane`, the exporters' existing behaviour, and the importers.

## Decisions for the maintainers

1. **Names.** `Shape.fromInterface`, or a function in `cadquery.func`?
2. **Duplicate sibling names.** The protocol allows them, CadQuery doesn't.
   Rename (`finger`, `finger_1`) as the demo does, or raise an error?
3. **Assemblies passed to `Shape.fromInterface`.** Combine them into one
   compound, as the demo does with `Assembly.toCompound()`, or raise an error?
4. **`Workplane`.** Should `Workplane.add(obj)` accept protocol objects too?
