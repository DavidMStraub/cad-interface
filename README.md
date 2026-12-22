# `__cad_interface__`

A proposed protocol for passing CAD shapes and assemblies from Python CAD
libraries to any tool that consumes them, independent of the library, the
binding and the kernel. It plays the role that
[`__geo_interface__`](https://gist.github.com/sgillies/2217756) plays for GIS
libraries.

**Status:** draft proposal, looking for feedback. The proposal is
[SPEC.md](SPEC.md). The `cad_interface` package in this repository is only a
demo: its `install()` patches CadQuery and build123d at runtime to stand in for
native support. It is not part of the proposal and not meant to be used as a
dependency. Please give feedback in the issues.

## The problem

A shape from a Python CAD library is an object of that library, wrapping an
object of one particular kernel binding. Tools that consume CAD geometry, such
as meshers, viewers and simulation tools, need glue for each library:

- Tools duck-type a library-specific attribute such as `.wrapped`. That
  assumes a particular kernel, a particular binding and a particular build.
- Consumers with their own build of the same kernel, such as gmsh, can't use
  those objects at all. They need a temporary file, and each tool writes that
  conversion itself.
- Consumers on a different kernel have no path except exporting and
  re-importing files by hand.
- Assemblies lose their structure, names and colours along the way.

## What it makes possible

A consumer accepts objects from any producer that implements the protocol,
without depending on it:

```python
part = ...                # from any CAD library that implements the protocol

mesh = mesher.mesh(part)  # a mesher on its own kernel build
viewer.show(part)         # a viewer
assy.add(part)            # an assembly in another CAD library
```

Each consumer gets the cheapest representation it can read: the in-memory
shape when it shares the producer's binding, otherwise a lossless OpenCASCADE
serialisation, or STEP, which any kernel can read. Assemblies keep their tree,
names, colours and locations. Libraries and kernels that appear later can join
by implementing one method.

## Why not just `.wrapped`?

`.wrapped` works only while both sides use the same binding of the same
kernel build. CadQuery and build123d used to share OCP, so
`cq.Shape.cast(part.wrapped)` passed a shape between them. build123d 0.15
moved to its own binding, nanocct, and that stopped working. With the
protocol, the two libraries still exchange shapes and assemblies: build123d
skips `"ocp"` and sends binary BREP instead. In general:

- Consumers on another OpenCASCADE build or binding, such as gmsh, FreeCAD,
  pythonOCC, or build123d and CadQuery for each other, can't use `.wrapped`.
- Consumers on other kernels can't either.
- `.wrapped` is one shape: an assembly's tree, names, colours and locations
  don't come with it.

## How it works

The producer has a method `__cad_interface__(accept=...)` that returns a plain
dict. The dict holds either a shape or an assembly tree (names, locations,
colours, children). Geometry that several nodes share is included once. The
dict is an in-process object, not a file format. Users never call the method
directly: the consuming library calls it and lists the formats it can read.
Version 1 defines three formats:

- `"ocp"`: the in-memory OpenCASCADE shape, passed without copying between
  libraries that share the same OCP binding.
- `"brep_text"` and `"brep_binary"`: lossless OpenCASCADE serialisation, for
  other OpenCASCADE builds and bindings. Some readers, such as gmsh, read only
  the text format.
- `"step"`: works with any kernel.

New formats can be added in later versions without breaking existing
producers and consumers. Neither side depends on the other or on any shared
package. The full rules are in [SPEC.md](SPEC.md).

**Why a method rather than a property like `__geo_interface__`?** A property
gives the same answer to every consumer. It would have to choose between a
zero-copy handle that only OCP libraries can use and STEP, which costs every
consumer the time to serialise. Protocols that may convert data use methods
for the same reason, e.g. NumPy's
[`__array__(dtype)`](https://numpy.org/doc/stable/user/basics.interoperability.html)
and [`__dlpack__(stream)`](https://dmlc.github.io/dlpack/latest/python_spec.html).

## Possible extensions

Version 1 deliberately covers only geometry and assembly structure. Optional
keys can be added later without breaking existing producers and consumers.
Two directions that simulation tools would benefit from, if there's interest:

- **Materials:** a name and a density per node, which is what STEP can store.
  Simulation tools assign material properties per group of elements.
- **Named sub-shapes:** names for faces or edges of a shape, so that, for
  example, boundary conditions can refer to them after the geometry has been
  serialised.

## Demo

The demo adds the protocol to CadQuery and build123d at runtime, using their
own exporters and importers, and shows two consumers.

**Versions:** the demo runs against the released **CadQuery 2.8** (OCP 7.9)
and **build123d 0.15** (nanocct, OpenCASCADE 8). Native support in CadQuery
would go into master, which becomes **CadQuery 2.9** and uses OCP 8. The demo
is not tested against master.

```python
import cad_interface
cad_interface.install()  # stands in for native support

cad_interface.to_gmsh(cq_assembly)        # gmsh, on its own OpenCASCADE build
cq.Assembly().add(bd_assembly)            # build123d assembly in CadQuery
bd.Compound.from_interface(cq_assembly)   # and back
```

- [examples/mesh_with_gmsh.ipynb](examples/mesh_with_gmsh.ipynb): meshes a
  CadQuery assembly and a build123d part with gmsh. Assembly node names become
  gmsh physical groups, and the axle used twice is imported once.
- [examples/third_party_consumer.ipynb](examples/third_party_consumer.ipynb): a
  tool that accepts objects from any producer without importing a CAD library.
- [examples/build123d_to_cadquery.ipynb](examples/build123d_to_cadquery.ipynb):
  an assembly modelled in build123d, exported to STEP with CadQuery's exporter.
- [examples/assembly_roundtrip.ipynb](examples/assembly_roundtrip.ipynb): a
  CadQuery assembly to build123d and back.

What native support would look like in each library, as code reviewers can
compare with the demo, is in [docs/native-cadquery.md](docs/native-cadquery.md)
and [docs/native-build123d.md](docs/native-build123d.md).

```sh
pip install -e ".[test]" && pytest
```

Known limitations: CadQuery and build123d use different bindings, so geometry
passed between them is copied, as binary BREP. build123d nodes with children
have no geometry of their own, so a CadQuery node with both a shape and children gains an unnamed child
in build123d. Constraints, joints, materials, user metadata and sub-shape names
or colours are not part of version 1.
