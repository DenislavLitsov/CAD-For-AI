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

## Put the part in front of a face

An operation that works on one part takes its faces with or without the part in front. With `model=pin@v1`, the texts
`cylinder.top`, `pin::cylinder.top` and `pin@v1::cylinder.top` mean the same face. A name without a version means the
version in the call. The face of another part or of another version is refused with `E_PARAM_CONFLICT`, because the faces
of a part are counted and the same number is another face there. To use the plane, the axis or a point of another part,
say so: `part.mirror` accepts `plane=lid::plane(lid.top)`.

```sh
cadforai mesh.hollow model=pin@v1 wall_mm=1 open_faces=pin::cylinder.top save_as=cup
```

In an assembly, name the part and then its face, `lid/lid.top`, or `hinge::lid/lid.top` with the assembly in front.
[model.tag](../ops/model.tag.md) and [model.intent](../ops/model.intent.md) store the face without the name of the part,
so that they stay valid when the part gets another name.

## What a tag means after the next step

A tag means the faces, edges or bodies it was put on, and so does a target of a requirement
([model.intent](../ops/model.intent.md)). It stays on them through cuts, fillets, moves, mirrors
and conversions, and in an assembly.

- The stored selector is kept while it still picks exactly these faces. Else it is written anew.
  `faces(normal=+z)` becomes `plate.top` when the part is turned over. `primitive1.wall` becomes
  `primitive1.wall~2` when a second hole of that name is drilled to the left of the first. A tag
  on many holes, `faces(type=cyl)`, becomes `faces(type=cyl)-extra.wall` when one more is drilled.
- `all` and `faces(all)` name no faces in particular. They mean whatever the model has.
- A pick by a point (`near=`) or by an index is stored by name at once. It means the face found
  there, not the place. On a sketch it stays a place, because `e1` is another line after the next
  fillet. A sketch operation takes the tag along to the line it was on.
- In an assembly, `box::lid/mount` is the tag `mount` of the part `lid`. It is the same face as on
  the part, however the part stands there and at every pose of a joint. So is the target of a
  requirement. A direction or a place that you write after the part yourself, such as
  `box::lid/faces(normal=+z)`, is read in the coordinates of the assembly. In a requirement on the
  assembly it means what it picks while the joints are at home.
- A filter in a requirement can match faces that a later step adds. `faces(type=cyl)` in a
  `min_wall` is a rule: a bore that is drilled later belongs to it, and so does a bore of the other
  part when two parts are united. The same holds for the other kinds that look at every face of a
  region (`no_seam`, `draft`, `min_radius`, `clearance`, `keep_out`, `solid_zone`,
  `max_deflection`), and in an `assert` for a `region` or a `select`, for example to count the
  bores. A load, a support, a fit or a dimension stays on its faces, and so does an `assert` about
  one face, such as the `entity` of `measure.radius`. `W_INTENT_PARTIAL` names the new faces that
  match but do not belong to it. A filter by a direction or a place becomes names when the part is
  turned, and takes in nothing more after that. A tag never takes in new faces.
- Directions in a requirement turn with the part: a force, a pull direction, a plane of symmetry.
- A requirement of kind `assert` holds the call of another operation. The selectors, directions
  and points in its `with` stay with the part in the same way. Write them without a model in
  front, also for operations that need one there, such as [measure.radius](../ops/measure.radius.md):
  `{"entity": "bore.wall"}`. The model that is checked is meant. For these operations a single word
  means the model of that name. When there is none, it means a tag, a line such as `e1`, or a part
  of the assembly. To compare with an earlier version, pin that one: `{"a": "lid", "b": "lid@v3"}`.
  A direction that you leave out is the default of the operation, mostly `+z`, as the part stands
  when it is checked. Write it down when it belongs to the part.
- When its faces are gone, the tag is dropped, and `W_TAG_LOST` names it. The same happens when its
  face was merged with another one and goes on under the name of that one. When some of its faces
  are left, the tag stays on these and the warning gives the count. `W_INTENT_LOST` says the same
  about requirements. A distance needs both of its faces, so it goes when one of them does.
- The name of a lost tag stays free. When the tool of a boolean has a tag of the same name, that
  one is called `lid_2`.
- A step can make several models, such as the halves of [part.split](../ops/part.split.md). A tag
  that belongs to one of them is not lost. The warning is marked as resolved and says which model
  has it. A distance between the two halves is lost, since no model has both faces. A drawing of
  the part has no tags, but the part keeps its own.
- A tool that only cuts leaves nothing but its faces. What it asks about them is about these faces
  alone, and what is about all of the tool, such as its largest mass, stays with the tool.
- A warning about "tag lid of b" speaks of the second operand. It is marked as resolved when `b`
  only cut something away and the part has a tag `lid` of its own.
- Corners of a mesh and loose bodies have no names. A tag on them keeps their places, at most 200.
  It is lost with a warning when there are more and its filter does not pick just these any more,
  as after a turn or a cut that adds corners.

A name with a number, such as `top~2`, is different. It belongs to one revision, because a cut that
adds or removes a piece numbers all pieces of that name again.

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
