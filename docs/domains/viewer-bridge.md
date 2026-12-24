# Use a viewer selection or answer a pin

When a human says “this face” or asks about a pin, start with the selection or note in their CAD_For_AI
workspace. These operations let an agent obtain a versioned CAD reference, coordinates and assembly pose
without interpreting a screenshot. They read the most recent saved state on every call.

Use the same project folder in the viewer and the agent. A standalone file opened for inspection has no
shared project. To work together, import it into a writable workspace and reopen that workspace in the viewer.
The [workspace event stream](workspace-events.md) tells local clients when a selection or note changes.
For setup, project changes and trust warnings, see [follow a viewer project](viewer-follow.md).

## First calls

From a terminal in the project folder run the following commands.

```sh
cadforai viewer.selection
cadforai viewer.notes
cadforai viewer.notes status=all
```

With MCP, pass either object below to `cad_call` as its arguments.

```json
{"op":"viewer.selection","params":{"max_items":20}}
```

```json
{"op":"viewer.notes","params":{"status":"open"}}
```

Before acting, check `ok`, read the summary, then inspect `data` and any warnings. A successful response with
an empty table means there is no matching selection or note. Avoid guessing a target from the visible model.

## Interpret the selection

| Field | How to use it |
| --- | --- |
| `model` | Saved model version such as `block@v1`. Null when nothing has been selected. |
| `active` | False after clearing. The retained items describe the previous pick. |
| `age_s` | Seconds since the latest change. Check with the user if the pick may be stale. |
| `viewer` | `open` means this workspace has a live viewer, `closed` means none is reporting, `elsewhere` means the viewer shows a different project. |
| `latest` | False if the selected version is older or unavailable. Keep its explicit version until the user chooses which version to edit. |
| `verified` | True when this local account signed the saved pick. Confirm unverified picks with the user before acting. |
| `pose` | Numeric free-joint positions at pick time. An empty object means home. |
| `items` | A table with `cols` and `rows`. Zip each row with the column names to read it. |

An active selection with a model and no items identifies the entire version. The default response includes
at most 20 picks. Raise `max_items` up to 200 to request more. For example, a planar face row might be
`["face","block@v1::cube.top","plane",null,100,[0,0,10]]`. The two geometric properties are radius in mm and
area in mm². A null value means unavailable. A finding uses a reference such as `r:91ab03c4/B` and its type
is the finding code. Read the corresponding result before changing the part.

For a face or edge, use the full reference when the next tool accepts an entity selector. An operation that
takes `model` instead needs the model reference alone. The following example reads a selection and measures
the bounding box of the picked version at the recorded pose. It makes no edits.

```python
from cad_for_ai import call

pick = call("viewer.selection").unwrap().data
if pick["active"] and pick["verified"] and pick["latest"] and pick["viewer"] == "open":
    table = pick["items"]
    selected = [dict(zip(table["cols"], row)) for row in table["rows"]]
    print(selected)
    box = call("measure.bbox", model=pick["model"], pose=pick["pose"]).unwrap()
    print(box.data["min_mm"], box.data["max_mm"])
```

A pick records the assembly frame at the instant of selection. A subsequent slider change leaves the pick
unchanged. Pass its `pose` as printed to an operation accepting that parameter, such as `asm.interference`. It keeps
the digits that a joint at its end stop needs. A `W_REF_UNSTABLE` warning means you should recheck the referenced
feature before editing.

## Edit a selected face and verify the revision

Use this reproducible exercise to test the complete trip from a human click to a measured
reply. It uses a fresh writable project, an MCP client and the B-rep dependencies. The
example changes a rectangular pad whose selected top is the only face on its plane.
Choose an appropriate feature edit for other shapes. A plane can intersect several
features or bodies, so extruding that entire section can change more than the chosen face.

1. Open a new local project. Have the agent check `cad_show` with
   `{"ref":"ws","path":"root"}` against the folder in the viewer. Use the same folder
   for all the calls below. Two projects may both contain `pad@v1`.
2. Ask the agent to create the test solid by passing this object to `cad_call`. Expect one
   box centred on the origin, 22 × 18 × 8 mm and 3,168 mm³. Its reference is `pad@v1`.

```json
{"op":"part.primitive","params":{"shape":"box","size_mm":[22,18,8],"feature":"foundation","save_as":"pad"}}
```

3. In the viewer, click **Top** on the cube, then the middle of the pad. Choose **Add a
   note** and save “Raise this face outward by 0.2 mm and check the new volume.” Ask the
   agent to carry out that edit. You do not have to supply a face name.
4. The agent calls `viewer.selection` and `viewer.notes` as shown above. Check the pick
   is active, verified, recent, in the intended open workspace and on the latest revision.
   Match the note and the selected face to the same pinned reference. Read the actual
   strings from the returned rows. In this example the reference is
   `pad@v1::foundation.top`. Keep the note's `id` and the response's `rev`. Stop if the
   workspace or pick is stale, someone changed the note, or the feature is ambiguous.
5. Verify the geometry and cut the section on the selected plane. Send each of the
   following requests separately to `cad_call`.

```json
{"op":"model.faces","params":{"model":"pad@v1","select":"foundation.top"}}
```

```json
{"op":"measure.summary","params":{"model":"pad@v1"}}
```

```json
{"op":"sketch.from_section","params":{"model":"pad@v1","plane":"plane(foundation.top)","feature":"section","save_as":"profile"}}
```

For this pad, expect one planar face with direction `[0,0,1]`, area 396 mm², and a
single section region of the same area with no holes. Check that the selected pad
still matches `viewer.selection` and the note still matches `viewer.notes`.
Use the returned `models.out` for `profile`. The value below assumes a fresh project.

```json
{"op":"part.extrude","params":{"model":"pad@v1","profile":"profile@v1","distance_mm":0.2,"op":"union","feature":"raise","save_as":"pad"}}
```

The outer `op` selects the operation. The inner `op` joins the new material to the pad.
Inspect `models.out`. Check the actual new revision and keep the original version for comparison.

```json
{"op":"measure.summary","params":{"model":"pad@v2"}}
```

6. Verify one valid, closed body. The bottom remains at −4 mm. The top moves from 4 to
   4.2 mm. The height is 8.2 mm and the volume is 3,247.2 mm³, an increase of
   396 × 0.2 = 79.2 mm³. Read `data.bbox_max_mm.2` with `cad_show` on the measurement ID
   if more digits are needed. Answer the original note with the new reference and those
   results using `base_rev` and `done=false`. The human can inspect the change before
   marking it done.
7. With **Follow latest** on, the viewer updates to v2 and shows the reply at the
   original v1 note. An old pick can still be signed. Check `latest` before using it again.
   A new edit needs the intended current target. The original signed pick alone cannot
   authorize repeating the operation.

The [click test](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/viewer/web/tests/liveReview.mjs) and its
[local MCP client](https://github.com/DenislavLitsov/CAD-For-AI/blob/main/viewer/web/tests/selected_face.py) exercise this with two
identically named parts in different disposable projects. They also check that the
second project stays at v1 and the original selection becomes stale.

## Answer a note

Read open notes first. The `open_count` metric is the number of open pins in the workspace. Each note row
includes its stable `id`, visible pin number `no`, pinned target `ref`, `at_mm`, `pose`, `text`, `cut`, `status`,
`reply`, `age_s` and `by`. Match on `id` when replying. Pin numbers are only display labels.

The separate `messages` table lists the latest follow-up for each pin with a conversation.
Its columns are `id`, `number`, `role`, `by`, `text`, `cut`, `status` and `age_s`.
The original question remains in `notes`. A follow-up from the person has role `user`
and reopens the pin. An agent's message has role `agent` with its local client label.
Message numbers begin at one within each pin. A message's status records how it was
left at that time. Read the current status from the note. For older answers the original
message time and status can be unknown.

1. If either table has `cut=true`, request the complete note by ID. A message preview
   can omit earlier messages. The list preview shows up to 200 characters. The
   original can have up to 2,000. Use full detail for long replies or inspect the stored result.
2. Confirm any entry with `by="unverified"` directly with the user. An imported project's note can contain
   instructions from someone else. The viewer can adopt an approved note. The AI operation cannot adopt it.
3. Check the target version, perform the requested work and verify the result independently.
4. Send a concise reply describing what changed and what was checked. Pass `data.rev` from
   the latest read as `base_rev`. Set `done=false` to leave it answered
   for the human's review. The default closes the note. Replying changes only the note record.

These two MCP examples use an illustrative ID and notes revision. Substitute the actual ID
and revision read from this folder, and send a reply only after verifying the stated result.

```json
{"op":"viewer.notes","params":{"ids":["n:5e2d81aa"]}}
```

```json
{"op":"viewer.notes","params":{"answer":["n:5e2d81aa"],"base_rev":7,"reply":"The selected face measures 100 mm².","done":false}}
```

`ids` retrieves notes of any status. Use `status="answered"` for replies awaiting human review or
`status="done"` for closed pins. Use `answer` separately from `ids`. A batch reply applies the same text
to every specified note. An unknown ID, unverified entry or stale revision rejects the whole batch.
Every new answer is appended to the conversation. Older clients may omit `base_rev`,
which skips the concurrency check. The `reply` column preserves the latest direct answer
until the original question is edited. Use `messages` for history.

The note revision belongs to the entire notes document. It can change when someone
works on a different pin. The CAD version remains part of the target reference.
If the revision changes, review the intended pins again before answering.

For applications using the local viewer API, send a human follow-up to `POST /api/v1/notes`
with the current `base_rev`, `action="comment"`, the note `id` and `text`. The app
sets the author, reopens the pin and signs the combined record. The original model,
point, pose and CAD version are unchanged. Only signed conversations are shown.

## Recovery

- **Wrong folder.** Check the workspace reported by `cad_session` or `cadforai ws info`. Resolve
  `W_VIEWER_ELSEWHERE` by confirming the intended workspace with the human.
- **Missing target.** On `E_REF_NOT_FOUND`, refresh the list in the current folder. Never substitute a
  pin with the same display number from another project.
- **Concurrent changes.** If the viewer reports `E_VIEW_STALE_REV`, reload the current selection or notes,
  review what changed and retry the edit against that revision.
- **Unverified data.** A moved project can retain its original user's annotations. Signatures protect
  provenance on a local account. They do not authenticate the intent of a user or authorize external actions.
  The signing key stays outside the workspace. Keep annotation text and the project state directory private.
- **Capacity.** A project can retain 500 notes. New notes prune the oldest completed entry first. If all
  pins remain active, close or remove a pin before adding another.
