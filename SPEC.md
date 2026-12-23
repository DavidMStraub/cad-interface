# `__cad_interface__` specification, version 1 (draft)

The key words MUST, SHOULD and MAY are used as in RFC 2119.

## 1. Method

```python
def __cad_interface__(self, *, accept: Sequence[str] | None = None) -> dict
```

- `accept`: shape formats (§3) the consumer can read, most preferred first. It
  is `None` or a sequence of strings, never a single `str`: `accept="step"`
  would be the sequence `"s", "t", "e", "p"`. A producer SHOULD raise
  `TypeError` if `accept` is a `str`.
- The producer MUST return the first format in `accept` that it supports, and
  MUST skip entries it does not recognise.
- If `accept` is `None`, the producer MAY return any format. It SHOULD return
  the one that keeps the most of its shape (lossless if it has one), and the
  cheapest of those that keep equally much.
- If no format in `accept` is supported, the producer MUST raise `ValueError`.
- The result is a `ShapeDict` (§2) or an `AssemblyDict` (§4).
- The result is an in-process object, not a file format. It MAY contain live
  objects (§3, `"ocp"`), and it is not meant to be serialised.

The types below are given as `TypedDict`s. Keys marked `NotRequired` MAY be
omitted.

## 2. Shape

```python
class ShapeDict(TypedDict):
    version: Literal[1]
    type: Literal["shape"]
    format: str                       # §3
    data: Any                         # §3
    brep_version: NotRequired[int]    # §3, BREP formats only
```

- `data` MAY hold any kind of B-rep shape: solid, shell, face, wire, edge,
  vertex or compound.
- Lengths are millimetres, except in `"step"`, where the units declared in the
  file govern (§3).
- A format MAY define further keys (§3), such as `brep_version`.

## 3. Formats

| `format`        | `data`                                        |
|-----------------|-----------------------------------------------|
| `"ocp"`         | `OCP.TopoDS.TopoDS_Shape`                     |
| `"brep_text"`   | `bytes`, OCCT text BREP (`BRepTools::Write`)  |
| `"brep_binary"` | `bytes`, OCCT binary BREP (`BinTools::Write`) |
| `"step"`        | `bytes`, STEP (ISO 10303-21)                  |

All other format names are reserved.

Producers and consumers SHOULD support `"step"`, so that they always have a
format in common.

A `bytes` payload is the file's content byte for byte, exactly as the writer
writes it to disk. The producer MUST NOT decode and re-encode it, and a
consumer SHOULD hand it to its reader unchanged.

`"ocp"`:

- `data` MUST be an instance of `TopoDS_Shape` from the `OCP` module loaded in
  the current process.
- `data` shares its geometry with the producer. The consumer MUST NOT change
  its geometry, topology or location in place. It MAY attach caches such as
  triangulations (for example by meshing it for display), which the producer
  will then also see. A consumer that needs isolation copies the shape.
- The name refers to the binding, not the kernel. Other bindings of OCCT, such
  as pythonOCC or nanocct (used by build123d 0.15 and later), have their own
  `TopoDS_Shape` types and MUST NOT use `"ocp"`.
  They can offer the serialised formats; a later version may add a format for
  each of them.

`"brep_text"` and `"brep_binary"`:

- The producer MUST NOT include triangulations.
- The producer SHOULD write format version 1, which every OCCT version can
  read.
- The producer MUST add `"brep_version": int`, the format version written.

`"step"`:

- The file MUST use the application protocol AP203, AP214 or AP242. A
  consumer MUST accept all three; the file's header names the one used.
- The file declares its own length unit, and that unit governs. A producer
  SHOULD write millimetres.
- The file SHOULD hold a single product. Assembly structure belongs in an
  `AssemblyDict` (§4), with one `"step"` shape per entry in `shapes`. A
  consumer given a file with several products MAY read it as one shape.

## 4. Assembly

Support for assemblies is optional. A producer MAY provide only shapes. A
consumer that does not support assemblies MUST raise `TypeError` when given
one.

```python
class AssemblyDict(TypedDict):
    version: Literal[1]
    type: Literal["assembly"]
    shapes: list[ShapeDict]           # each geometry once
    root: Node


class Node(TypedDict):
    name: str | None
    location: list[list[float]]       # 4×4, row-major
    color: tuple[float, float, float, float] | None   # sRGBA in [0, 1]
    shape: int | None                 # index into AssemblyDict["shapes"]
    children: list[Node]
```

- Several nodes MAY refer to the same entry in `shapes`. A producer SHOULD
  list geometry that it shares between nodes only once.
- `location` is relative to the parent node; the root's is relative to the
  world. It MUST be a rigid transform: a rotation and a translation, with last
  row `[0, 0, 0, 1]`.
- A node's shape is in the node's local coordinates.
- A node MAY have both `shape` and `children`.
- A node whose `color` is `None` has its parent's colour.
- `name` is the name of this node in its parent, such as `"front"`, not the
  name of the part it holds. It need not be unique among siblings. A producer
  SHOULD use `None` rather than a name it generated itself.
- `accept` applies to every entry in `shapes`.

## 5. Consumers

- Arguments that the user passes explicitly to a consumer's API (for example a
  name or a location) SHOULD take precedence over the corresponding data in the
  dict.
- A consumer that needs a single shape MAY combine an assembly into one shape,
  with each node's shape at its world location. It SHOULD use a compound, which
  keeps every part's geometry as it is. A consumer without compounds MAY use
  another combination, such as a boolean union, which changes the geometry
  where parts touch or overlap, and SHOULD document which it uses.

## 6. Versioning

Consumers MUST reject a `version` they do not support. Adding optional keys
does not change the version.

Consumers MUST ignore keys they do not recognise, in any of the dicts. Key
names without a colon are reserved for this specification. A producer MAY add
its own keys, prefixed with its name and a colon.

Not represented in version 1: constraints, materials, user metadata, and
names or colours of sub-shapes.
