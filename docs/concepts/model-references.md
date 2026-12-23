# Select a model, part or feature by name

A model reference identifies a geometry revision. An entity selector identifies part of
that geometry. A result ID identifies one execution. Keeping them separate makes it
possible to show the human exactly what was measured.

| Form | Meaning | Where to use it |
| --- | --- | --- |
| `fixture:cylinder` | Built-in sample geometry | Test an operation without project files |
| `housing.step` | File of the project folder, else of the current directory | A read-only measurement or the input to `io.read` |
| `pin` | Most recent saved version under a name | Interactive work on the latest revision |
| `pin@v1` | An explicit version of that model | A repeatable check or comparison |
| `pin@v1::journal` | Named entity or tag on that version | A radius, area or distance measurement |
| `hinge::arm/pivot.wall` | Qualified entity on one assembly part | A question about placed geometry |
| `point(0,0,0)` | A geometric construction | A distance from a model-independent origin |
| `r:ID` | One stored response | `cadforai show` or MCP `cad_show` |
| `$block` | A pipeline step's main output model | Inside [design.run](../ops/design.run.md) |

[io.write](../ops/io.write.md) puts a relative file name into the project folder, and reading looks there first.
A program started in another directory that holds a file of the same name still reads the project's file. A path
that leads out of the project folder, such as `../part.stl`, starts at the current directory instead. When a name
means two files, the reply carries `W_FILE_SHADOWED` with the full path of the other one. Servers skip files outside
the workspace.

Use the exact names returned by the operation. For example, `models.section` is a flat
cross section. A call that creates several parts can return several named roles.
A file under `files` is a deliverable such as a drawing or an STL.

## Find a wall and remember its purpose

In a fresh workspace, list the cylindrical faces of a sample pin and measure the wall.

```sh
cadforai model.faces model=fixture:cylinder "select=faces(type=cyl)"
cadforai measure.radius entity=fixture:cylinder::cylinder.wall
```

The table has one row. Map cells to `cols` by position. The reference is `cylinder.wall`
and the radius is 5 mm. Store the engineering name `journal` on a new model.

```sh
cadforai model.tag model=fixture:cylinder select=cylinder.wall name=journal save_as=pin
cadforai measure.radius entity=pin@v1::journal
cadforai model.history model=pin
```

The second measurement should still give a 5 mm radius and a 10 mm diameter.
If a model named `pin` already existed, use the actual version in `models.out`.
The selector in [model.tag](../ops/model.tag.md) is relative to the supplied model.
The `entity` parameter in [measure.radius](../ops/measure.radius.md) needs the model prefix.

## Recover when selection fails

1. Check the [workspace and revision](workspace-and-cache.md). A raw reference with
   a hash suffix identifies geometry on one revision. A stale reference requires reselection.
2. Run [model.faces](../ops/model.faces.md) or [model.edges](../ops/model.edges.md) on that revision.
   Check the returned type, coordinates and dimensions. Increase `limit` if the list is incomplete.
3. When several entities match, choose by the user's geometric requirement. A round
   outside boss and a bore of the same radius can have very different purposes.
4. If the person is looking at the part, use [viewer.selection](../ops/viewer.selection.md)
   to identify the selected feature. Preserve the assembly pose and version.
5. Check `W_TAG_LOST` after a boolean or split. Resolve the intended feature before
   reusing a test built for the previous geometry.

See [measurement basics](../domains/measurement-basics.md) for operation signatures
and [the viewer guide](../domains/viewer-bridge.md) for shared selections and notes.
