"""Build the local viewer's public OpenAPI contract. Run with --check to detect drift."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "viewer/schemas/viewer-api-1.json"
STR = {"type": "string"}
BOOL = {"type": "boolean"}
FLOAT = {"type": "number"}
COUNT = {"type": "integer", "minimum": 0}
VERSION = {"type": "integer", "minimum": 1}
ID = {"type": "string", "pattern": "^[a-z][a-z0-9_-]{0,63}$"}
HASH = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
TOKEN = {"type": "string", "pattern": "^[a-f0-9]{32}$"}
RESULT = {"type": "string", "pattern": "^r:[a-f0-9]{8,64}$"}
VIEW = {"type": "string", "pattern": "^view:[a-f0-9]{16}$"}
RATIO = {"type": "number", "minimum": 0, "maximum": 1}
MAP = {"type": "object"}
VERDICT = {"enum": [None, "pass", "fail", "warn", "incomplete"]}
BINARY = {"type": "string", "format": "binary"}
SESSION = {"type": "string", "pattern": "^[A-Za-z0-9_-]{43}$", "description": "Private, local and short-lived."}


def ref(name):
    return {"$ref": "#/components/schemas/" + name}


def either(*items):
    return {"oneOf": list(items)}


def maybe(schema):
    return {"anyOf": [schema, {"type": "null"}]}


def obj(required="", *, closed=False, **fields):
    result = {"type": "object", "properties": fields}
    if required:
        result["required"] = required.split()
    if closed:
        result["additionalProperties"] = False
    return result


def exact(**fields):
    return obj(" ".join(fields), closed=True, **fields)


def array(items, lo=0, hi=None):
    data = {"type": "array", "items": items, "minItems": lo}
    if hi is not None:
        data["maxItems"] = hi
    return data


def const(value):
    return {"const": value}


def choice(*values):
    return {"enum": list(values)}


def keyed(items):
    return {"type": "object", "additionalProperties": items}


def source(required="", *, pin=False, file_hash=False, **extra):
    """Offer exactly one of a saved revision and a selected project file or temporary preview."""
    shared = {"expected": HASH} if pin else {}
    if pin:
        required += " expected"
    return either(
        obj("model v " + required, closed=True, model=ID, v=VERSION, **shared, **extra),
        obj("file " + required + (" expected" if file_hash else ""), closed=True, file=STR, **shared, **extra),
    )


XYZ = array(FLOAT, 3, 3)
POSE = keyed(FLOAT)
BASE = {"base_rev": COUNT}
IDENTITY = {"model": ID, "v": VERSION, "hash": HASH}
LOCATION = {"ref": maybe(STR), "at_mm": maybe(XYZ), "normal": maybe(XYZ)}
CAMERA = {"eye_mm": XYZ, "target_mm": XYZ, "up": XYZ, "ortho": BOOL, "fov_deg": FLOAT, "zoom": FLOAT}
FLAGS = dict.fromkeys(("edges", "xray", "grid", "flip", "section"), BOOL)
FLAGS.update(axis=choice("x", "y", "z"), level=RATIO)
APPEARANCE = exact(
    mode=choice("cad", "studio", "zebra"),
    angle={"type": "integer", "minimum": -180, "maximum": 180},
    stripes={"type": "integer", "minimum": 3, "maximum": 24},
    ambient=BOOL,
)
VIEW_FIELDS = {
    **IDENTITY,
    "label": {"type": "string", "minLength": 1, "maxLength": 80},
    "pose": POSE,
    "camera": exact(
        **{
            **CAMERA,
            "up": const([0, 0, 1]),
            "fov_deg": const(30),
            "zoom": {"type": "number", "exclusiveMinimum": 1e-10, "exclusiveMaximum": 1e10},
        }
    ),
    "flags": obj(" ".join(FLAGS), closed=True, **FLAGS, box=array(RATIO, 6, 6)),
    "hidden": array(STR),
    "explode": RATIO,
}
MACHINE = {
    "id": {"type": "string", "pattern": "^bed_[a-z][a-z0-9_]{0,40}$"},
    "bed_mm": array({"type": "number", "minimum": 1, "maximum": 10000}, 3, 3),
    "nozzle_mm": choice(0.4, 0.6),
}
ITEMS = {"items": array(ref("PlateItem"), 1, 128), "bed_mm": XYZ, "gap_mm": FLOAT, "edge_mm": FLOAT, "rotate": BOOL}
NOTE_ID = {"type": "string", "pattern": "^n:[0-9a-f]{8}$"}
NOTE_TEXT = {"type": "string", "minLength": 1, "maxLength": 2000}
CTX = {**IDENTITY, "pose": POSE, "camera": obj(**CAMERA)}
FILE_ACTION = {"name": ID, "v": VERSION, "expected": HASH}
PIN = exact(model=ID, v=VERSION, expected=HASH)
SLICER = choice("orca", "prusa")
BACKUP = {"type": "string", "pattern": "^[a-z-]+-[0-9]{8}T[0-9]{6}-[a-f0-9]{12}[.](json|toml)$"}
COMMON = {"pose": POSE, "part": STR}


def schemas():
    return {
        "Error": obj("error", error=obj("code msg", code=STR, msg=STR, fix=STR)),
        "Session": obj("secret protocol engine", secret=SESSION, protocol=const(1), engine=STR),
        "Hello": obj(
            "cadforai_view protocol engine app ui test",
            cadforai_view=const(1),
            protocol=const(1),
            engine=STR,
            app=STR,
            ui=BOOL,
            test=BOOL,
        ),
        "Preferences": obj(
            "theme shortcuts",
            theme=choice("system", "dark", "light"),
            shortcuts=BOOL,
            mouse=choice("orbit", "pan", "middle"),
        ),
        "Version": obj(
            "v hash kind",
            v=VERSION,
            hash=HASH,
            kind=STR,
            time=FLOAT,
            op=maybe(STR),
            parent_v=maybe(VERSION),
            intermediate=BOOL,
            result=maybe(STR),
        ),
        "Saved": obj(
            "model v hash",
            **IDENTITY,
            warnings=array(STR),
            trashed=BOOL,
            part=STR,
            removedJoints=array(STR),
            removedCouplings=COUNT,
        ),
        "Project": either(
            exact(new=STR),
            exact(path=STR),
            exact(recent=TOKEN),
            exact(file=STR),
            exact(newSample=const(True)),
            exact(sample=const(True)),
            exact(copy=STR, new=STR, expected=HASH),
        ),
        "Activity": obj(
            "name here following folder",
            name=STR,
            here=BOOL,
            following=BOOL,
            folder=STR,
            scripts=BOOL,
            plugins=BOOL,
            engine=STR,
        ),
        "Clients": obj(
            "active sessions busy", active=BOOL, sessions=array(ref("Activity")), busy=array(ref("Activity"))
        ),
        "BackgroundJob": exact(
            id={"type": "string", "pattern": "^j:[a-f0-9]{8,64}$"},
            op=STR,
            state=choice("queued", "running", "done", "failed", "cancelled"),
            updated=FLOAT,
            result=maybe(RESULT),
            error=maybe(STR),
            progress=maybe({"type": "number", "minimum": 0, "maximum": 1}),
            stale=BOOL,
        ),
        "State": obj(
            "inst seq engine home folder ai models trash files results selection notes canCopy projectsEnabled",
            inst={"type": "string", "pattern": "^[a-f0-9]{16}$"},
            seq=COUNT,
            home=BOOL,
            problem=maybe(STR),
            engine=obj("version protocol pid app", version=STR, protocol=const(1), pid=VERSION, app=STR),
            folder=obj(
                "name root writable",
                root=STR,
                name=STR,
                writable=BOOL,
                file=maybe(STR),
                trusted=BOOL,
                restricted=array(STR),
                syncHint=BOOL,
            ),
            ai=ref("Clients"),
            models=array(obj("name kind versions", name=ID, kind=STR, versions=array(ref("Version"), 1))),
            trash=array(obj("name kind v hash", name=ID, kind=STR, v=VERSION, hash=HASH)),
            files=array(obj("path bytes generation", path=STR, bytes=COUNT, generation=STR)),
            results=array(obj("op id", op=STR, id=RESULT, verdict=VERDICT, inputs=MAP, findings=COUNT)),
            background=array(ref("BackgroundJob"), 0, 16),
            selection=ref("Selection"),
            notes=ref("Notes"),
            focus=maybe(MAP),
            projectsEnabled=BOOL,
            canCopy=BOOL,
        ),
        "Event": obj(
            "ev",
            ev={"type": "string", "minLength": 1},
            call=STR,
            op=STR,
            name=STR,
            v=VERSION,
            by=MAP,
            race=BOOL,
            ok=BOOL,
            error=maybe(STR),
            ms=FLOAT,
        ),
        "Ready": obj(
            "status hash q glb index preview kind tris",
            status=const("ready"),
            hash=HASH,
            q={"type": "string", "pattern": "^[a-f0-9]{8}$"},
            glb={"type": "string", "pattern": "^/api/v1/blob/[a-f0-9]{64}-[a-f0-9]{8}[.]glb$"},
            index={"type": "string", "pattern": "^/api/v1/blob/[a-f0-9]{64}-[a-f0-9]{8}[.]json$"},
            preview=BOOL,
            kind=STR,
            tris=COUNT,
        ),
        "Pick": obj(
            "kind",
            kind=choice("face", "edge", "vertex", "part", "point", "finding"),
            model=ID,
            v=VERSION,
            **LOCATION,
            code=STR,
            result=RESULT,
            letter=STR,
        ),
        "Selection": obj(
            "rev active items", rev=COUNT, active=BOOL, verified=BOOL, **CTX, items=array(ref("Pick"), 0, 200)
        ),
        "PickChange": either(
            exact(**BASE, active=const(False)),
            obj("base_rev model items", **BASE, active=const(True), **CTX, items=array(ref("Pick"), 0, 200)),
        ),
        "NoteMessage": exact(
            role=choice("user", "agent"),
            by=STR,
            text=NOTE_TEXT,
            status=maybe(choice("open", "answered", "done")),
            t=maybe(FLOAT),
        ),
        "Note": obj(
            "id no model v text status",
            id=NOTE_ID,
            no=VERSION,
            **CTX,
            **LOCATION,
            text=NOTE_TEXT,
            status=STR,
            reply=maybe(STR),
            thread=array(ref("NoteMessage")),
            verified=BOOL,
        ),
        "Notes": obj(
            "rev notes",
            rev=COUNT,
            notes=array(ref("Note")),
            undo=obj("token no expires", token=STR, no=VERSION, expires=FLOAT),
        ),
        "NoteChange": either(
            obj(
                "base_rev action model text",
                closed=True,
                **BASE,
                action=const("add"),
                **CTX,
                **LOCATION,
                text=NOTE_TEXT,
            ),
            exact(**BASE, action=choice("edit", "comment"), id=NOTE_ID, text=NOTE_TEXT),
            exact(**BASE, action=choice("delete", "done", "reopen", "adopt"), id=NOTE_ID),
            exact(**BASE, action=const("undo-delete"), token=STR),
        ),
        "Bookmark": obj(
            "id label model v hash pose camera flags hidden explode available",
            id=VIEW,
            **VIEW_FIELDS,
            appearance=APPEARANCE,
            available=BOOL,
        ),
        "Views": obj("rev views ignored", rev=COUNT, views=array(ref("Bookmark")), ignored=COUNT),
        "ViewChange": either(
            obj(
                "base_rev action " + " ".join(VIEW_FIELDS),
                closed=True,
                **BASE,
                action=const("save"),
                **VIEW_FIELDS,
                appearance=APPEARANCE,
            ),
            exact(**BASE, action=const("delete"), id=VIEW),
        ),
        "PlateItem": obj(
            "id source",
            closed=True,
            id={"type": "string", "pattern": "^[a-z][a-z0-9_]{0,63}$"},
            source=PIN,
            part=STR,
            at_mm=array(FLOAT, 2, 2),
            rotate_deg=XYZ,
            face=STR,
        ),
        "Layout": obj(
            "ready hash items issues bed_mm edge_mm gap_mm min_edge_mm min_gap_mm",
            ready=BOOL,
            hash=HASH,
            items=keyed(
                obj(
                    "at_mm size_mm min_mm max_mm",
                    at_mm=array(FLOAT, 2, 2),
                    size_mm=XYZ,
                    min_mm=XYZ,
                    max_mm=XYZ,
                    rotate_deg=XYZ,
                    matrix=array(array(FLOAT, 4, 4), 4, 4),
                )
            ),
            issues=array(obj("kind message", kind=STR, message=STR, parts=array(STR), shortfall_mm=FLOAT)),
            bed_mm=XYZ,
            edge_mm=FLOAT,
            gap_mm=FLOAT,
            min_edge_mm=FLOAT,
            min_gap_mm=maybe(FLOAT),
        ),
        "ExportReport": obj(
            "hash format units bytes tris warnings",
            hash=HASH,
            format=choice("stl", "3mf"),
            units=const("mm"),
            bytes=VERSION,
            tris=COUNT,
            entities=COUNT,
            warnings=array(STR),
        ),
        "SliceReport": obj(
            "slicer profile config_hash layers warnings",
            slicer=SLICER,
            version=maybe(STR),
            profile=MAP,
            config_hash=maybe(STR),
            layers=maybe(FLOAT),
            time_s=maybe(FLOAT),
            filament_g=maybe(FLOAT),
            warnings=array(STR),
            review=TOKEN,
            plate_parts=VERSION,
        ),
        "ConnectionChange": either(
            exact(action=choice("preview", "backups")),
            exact(action=const("plan"), change=choice("add", "remove")),
            exact(action=const("plan"), change=const("restore"), backup=BACKUP),
            exact(action=choice("add", "remove"), revision=HASH),
            exact(action=const("restore"), revision=HASH, backup=BACKUP),
        ),
        "ConnectionResult": either(
            exact(client=STR, settings=STR),
            exact(
                client=STR,
                backups=array(
                    exact(
                        backup=BACKUP,
                        action=choice("add", "remove", "restore", "restore-file"),
                        created_file=BOOL,
                        time=FLOAT,
                    ),
                    0,
                    10,
                ),
            ),
            obj(
                "client action change web_allowed revision",
                client=STR,
                action=STR,
                change=STR,
                web_allowed=BOOL,
                revision=maybe(HASH),
                backup=maybe(BACKUP),
                settings=STR,
            ),
            obj("client action changed restart", client=STR, action=STR, changed=BOOL, restart=STR, backup=BACKUP),
        ),
    }


def document():
    paths = {}

    def add(
        method,
        path,
        operation,
        summary,
        result,
        *,
        body=None,
        query=None,
        required=(),
        path_types=None,
        report=None,
        media=None,
        auth=True,
        description=None,
        upload=False,
    ):
        headers = {}
        if report:
            headers = {
                "X-CadForAI-Report": {"required": True, "content": {"application/json": {"schema": ref(report)}}},
                "Content-Disposition": {"required": True, "schema": const("attachment")},
                "Content-Length": {"required": True, "schema": VERSION},
            }
        responses = {
            "200": {
                "description": "Completed locally",
                "content": {
                    mime: {"schema": schema} for mime, schema in (media or {"application/json": result}).items()
                },
                **({"headers": headers} if headers else {}),
            },
            "default": {"$ref": "#/components/responses/Failure"},
        }
        definition = {"operationId": operation, "summary": summary, "responses": responses}
        if description:
            definition["description"] = description
        params = [{"name": k, "in": "path", "required": True, "schema": t} for k, t in (path_types or {}).items()]
        params.extend(
            {"name": k, "in": "query", "required": k in required, "schema": t} for k, t in (query or {}).items()
        )
        if method != "get":
            params.append({"$ref": "#/components/parameters/Origin"})
        if path == "events":
            params.append({"name": "Last-Event-ID", "in": "header", "schema": STR})
        if params:
            definition["parameters"] = params
        if not auth:
            definition["security"] = []
        if body is not None:
            mime = "application/octet-stream" if upload else "application/json"
            definition["requestBody"] = {"required": True, "content": {mime: {"schema": body}}}
        paths.setdefault("/" + path, {})[method] = definition

    ok = exact(ok=const(True))
    add(
        "post",
        "session",
        "exchangeSession",
        "Exchange the one-time launch code",
        ref("Session"),
        body=exact(code=SESSION),
        auth=False,
        description="Use a launch link from the local application. Remove its query immediately. Keep the session secret in this tab only.",
    )
    add("get", "hello", "getHello", "Inspect protocol and viewer build", ref("Hello"))
    add(
        "get",
        "schemas/{name}",
        "getSchema",
        "Read a bundled API or geometry schema",
        MAP,
        path_types={"name": choice("viewer-api-1.json", "viewer-index-1.json", "viewer-overlay-1.json")},
    )
    add("get", "state", "getState", "Read workspace state and the current event cursor", ref("State"))
    add(
        "get",
        "events",
        "streamEvents",
        "Subscribe to local workspace events",
        None,
        query={"after": STR},
        media={"text/event-stream": STR},
        description="Event data is JSON matching Event. IDs are inst:seq. Start from the state snapshot. Last-Event-ID overrides after. A reset requires a fresh snapshot. Ignore keepalive comments.",
    )
    paths["/events"]["get"]["x-event-schema"] = ref("Event")
    instance_id = {"type": "string", "pattern": "^[a-f0-9]{16}$"}
    instance = exact(
        id=instance_id,
        app=choice("browser", "desktop"),
        engine=STR,
        kind=choice("home", "file", "project"),
        name=STR,
        clients=COUNT,
        busy=BOOL,
        ai_folder=BOOL,
        idle_s=COUNT,
        idle_limit_s=maybe(COUNT),
    )
    add(
        "get",
        "instances",
        "listViewerInstances",
        "List live local viewers from Projects or a writable project",
        exact(viewers=array(instance), current=instance_id, idle_s=COUNT),
    )
    add(
        "post",
        "instances",
        "stopViewerInstances",
        "Request a graceful stop for the reviewed viewer IDs",
        exact(
            results=array(
                exact(id=instance_id, status=choice("stopping", "changed", "connected", "busy", "recent", "desktop"))
            )
        ),
        body=exact(ids={**array(instance_id, 1, 64), "uniqueItems": True}, idleOnly=BOOL),
        description="Review the exact IDs before requesting a stop. The current browser viewer can only be stopped alone. Desktop windows, other connected tabs and operations in progress are protected.",
    )
    for route, description in (
        ("alive", "Refresh the local session"),
        ("bye", "Acknowledge closing the tab"),
        ("focus", "Report local window focus"),
    ):
        add("post", route, route, description, ok, body=exact())
    add(
        "post",
        "focus/dismiss",
        "dismissFocus",
        "Dismiss only the identified agent callout",
        obj("dismissed", dismissed=BOOL),
        body=exact(id={"type": "string", "pattern": "^[a-f0-9]{24}$"}),
    )
    add(
        "post",
        "ai-folder",
        "activateFolder",
        "Choose the current project for following agents",
        ref("Clients"),
        body=exact(move=BOOL),
        description="If another folder is busy, ask the person before passing move=true.",
    )
    add(
        "get",
        "history",
        "modelHistory",
        "List saved revisions and parent links",
        array(ref("Version")),
        query={"model": ID},
        required=["model"],
    )
    add(
        "get",
        "overlay",
        "getOverlay",
        "Inspect the result, pose and display locations",
        {"$ref": "./viewer-overlay-1.json"},
        query={"result": RESULT},
        required=["result"],
    )
    add(
        "post",
        "project",
        "chooseProject",
        "Open a local project, file or sample",
        either(exact(secret=SESSION), ref("Saved")),
        body=ref("Project"),
        description="A project switch replaces the secret and invalidates earlier sessions and blob URLs. The sample action populates the current empty project without switching.",
    )
    recent = obj(
        "items prefs projectsDir",
        items=array(
            obj(
                "id name path available pinned time",
                id=TOKEN,
                name=STR,
                path=STR,
                available=BOOL,
                pinned=BOOL,
                time=FLOAT,
                thumbnail=maybe(STR),
            )
        ),
        prefs=ref("Preferences"),
        projectsDir=STR,
    )
    add("get", "recent", "recentProjects", "List recent browser projects", recent)
    add(
        "post",
        "recent",
        "changeRecent",
        "Pin or forget a recent project",
        recent,
        body=either(exact(id=TOKEN, pinned=BOOL), exact(remove=TOKEN)),
    )
    add(
        "delete",
        "recent/{id}",
        "forgetRecent",
        "Forget a recent project without deleting files",
        recent,
        path_types={"id": TOKEN},
    )
    folder_item = obj("name path", name=STR, path=STR, bytes=COUNT)
    add(
        "get",
        "fs",
        "listFolder",
        "Browse local folders when enabled",
        obj(
            "path parent folders files canOpen more",
            path=STR,
            parent=maybe(STR),
            folders=array(folder_item),
            files=array(folder_item),
            canOpen=BOOL,
            more=BOOL,
        ),
        query={"path": STR},
    )
    add("get", "prefs", "getPreferences", "Get display and mouse preferences", ref("Preferences"))
    add(
        "put",
        "prefs",
        "savePreferences",
        "Save supported viewer preferences",
        ref("Preferences"),
        body=obj(
            closed=True, theme=choice("system", "dark", "light"), shortcuts=BOOL, mouse=choice("orbit", "pan", "middle")
        ),
    )
    add(
        "put",
        "thumbnail",
        "saveThumbnail",
        "Save a 320 by 200 PNG thumbnail",
        ok,
        body=exact(image={"type": "string", "pattern": "^data:image/png;base64,"}),
    )
    add(
        "post",
        "upload",
        "previewFile",
        "Make a temporary preview from raw CAD file bytes",
        exact(file=STR, name=STR),
        body=BINARY,
        upload=True,
        query={"name": STR},
        required=["name"],
    )
    add(
        "post",
        "view",
        "getDisplay",
        "Prepare an indexed GLB for one file or saved version",
        ref("Ready"),
        body=source(progressive=BOOL),
        description="Preview geometry is for camera interaction only. Fetch both URLs with the same session and verify hash, quality and preview status before picking.",
    )
    add(
        "get",
        "blob/{name}",
        "getDisplayAsset",
        "Read a paired geometry buffer or its index",
        None,
        path_types={"name": {"type": "string", "pattern": "^[a-f0-9]{64}-[a-f0-9]{8}[.](json|glb)$"}},
        media={"application/json": {"$ref": "./viewer-index-1.json"}, "model/gltf-binary": BINARY},
    )
    add(
        "post",
        "import",
        "saveImport",
        "Save a verified file as a new model",
        ref("Saved"),
        body=exact(name=ID, file=STR, expected=HASH),
    )
    add(
        "post",
        "restore",
        "restoreRevision",
        "Make an earlier revision current as a new revision",
        ref("Saved"),
        body=exact(**FILE_ACTION, latest=VERSION),
    )
    add("post", "trash", "trashModel", "Move the reviewed model to Trash", ref("Saved"), body=exact(**FILE_ACTION))
    add(
        "post",
        "untrash",
        "restoreModel",
        "Restore the reviewed model from Trash",
        ref("Saved"),
        body=exact(**FILE_ACTION),
    )
    add(
        "post",
        "remove-part",
        "removePart",
        "Detach an assembly part on a new revision",
        ref("Saved"),
        body=exact(**FILE_ACTION, part=STR),
    )
    add(
        "put",
        "selection",
        "publishSelection",
        "Publish or clear a reviewed human pick",
        ref("Selection"),
        body=ref("PickChange"),
        description="Use the current base_rev. A point needs at_mm. A finding needs result, letter and code. Other items need a local ref. Clearing retains the last verified pick.",
    )
    add(
        "post",
        "notes",
        "changeNote",
        "Add, edit, complete, restore or remove a note",
        ref("Notes"),
        body=ref("NoteChange"),
        description="Supply the current notes revision. Undo tokens are short-lived and scoped to this viewer. Imported notes require review.",
    )
    add(
        "get",
        "views",
        "getBookmarks",
        "Read saved views or one pinned bookmark",
        either(ref("Views"), ref("Bookmark")),
        query={"id": VIEW},
    )
    add(
        "post",
        "views",
        "changeBookmark",
        "Save a camera and pose, or delete a bookmark",
        ref("Views"),
        body=ref("ViewChange"),
    )
    add(
        "post",
        "compare",
        "compareRevisions",
        "Compare a saved solid with an earlier revision",
        obj("earlier current data", earlier=HASH, current=HASH, data=MAP, method=maybe(STR), accuracy=maybe(MAP)),
        body=exact(model=ID, v=VERSION, against=VERSION),
    )
    nonnegative = {"type": "number", "minimum": 0}
    field_row = {
        "type": "array",
        "prefixItems": [COUNT, FLOAT, FLOAT, FLOAT, nonnegative, nonnegative],
        "minItems": 6,
        "maxItems": 6,
    }
    add(
        "post",
        "field",
        "inspectSolvedField",
        "Read bounded samples of stress and displacement on an exact saved model revision",
        exact(
            result=RESULT,
            model=STR,
            hash=HASH,
            mode=choice("model", "printed"),
            part=maybe(ID),
            nodes=VERSION,
            voxel_mm={"type": "number", "exclusiveMinimum": 0},
            cols=const(["node", "x_mm", "y_mm", "z_mm", "von_mises_mpa", "displacement_mm"]),
            rows=array(field_row, 1, 8192),
            grid=maybe(
                exact(
                    coarse_mm={"type": "number", "exclusiveMinimum": 0},
                    max_change_ratio=RATIO,
                    metric=choice("max_disp_mm", "max_von_mises_mpa", "strain_energy_nmm", "utilisation_ratio"),
                    limit_ratio=maybe(RATIO),
                )
            ),
            accuracy=obj(
                "rel stress_rel", closed=True, rel=nonnegative, stress_rel=nonnegative, stress_sensitivity=nonnegative
            ),
            verdict=choice("pass", "warn", "fail", "incomplete"),
            warnings=array(STR),
        ),
        body=exact(model=ID, v=VERSION, expected=HASH, result=RESULT),
    )
    pose_reply = obj(
        "parts placements matrices values",
        parts=array(STR),
        placements=MAP,
        matrices=array(array(FLOAT, 16, 16)),
        values=POSE,
    )
    motion_reply = obj(
        "joint unit parts frames values",
        joint=STR,
        unit=STR,
        parts=array(STR),
        frames=array(array(array(FLOAT, 16, 16))),
        values=array(FLOAT),
    )
    props_reply = obj("items", items=array(MAP))
    motion = {"joint": STR, "from": FLOAT, "to": FLOAT, "n": {"type": "integer", "minimum": 2, "maximum": 721}}
    for route, code, fields, result, summary in [
        ("pose", "Pose", {}, pose_reply, "Compute assembly placement matrices"),
        ("motion", "Motion", motion, motion_reply, "Sample joint motion with column-major matrices"),
        ("props", "Properties", {"refs": array(STR)}, props_reply, "Read selected feature properties"),
    ]:
        add(
            "post",
            route,
            "post" + code,
            summary,
            result,
            body=source(" ".join(fields), pose=POSE, expected=HASH, file_hash=route == "props", **fields),
        )
        q = {"model": STR, "pose": STR, **(motion if route == "motion" else {"refs": STR} if route == "props" else {})}
        add(
            "get",
            route,
            "get" + code,
            summary,
            result,
            query=q,
            required=["model", *fields],
            description="Use model=name@vN. Encode pose as JSON and refs as a comma-separated list.",
        )
    add(
        "post",
        "measure",
        "measureFeatures",
        "Measure one or two faces on the displayed source",
        obj(
            "items method accuracy distance_mm angle_deg",
            items=array(MAP, 1, 2),
            method=STR,
            accuracy=MAP,
            distance_mm=maybe(FLOAT),
            angle_deg=maybe(FLOAT),
            point_a_mm=maybe(XYZ),
            point_b_mm=maybe(XYZ),
        ),
        body=source("refs", refs=array(STR, 1, 2), pose=POSE, expected=HASH, file_hash=True),
    )
    add(
        "post",
        "section",
        "measureSection",
        "Measure a single axis-aligned section in world millimetres",
        obj(
            "area_mm2 perimeter_mm aggregation parts loops_mm",
            area_mm2=FLOAT,
            perimeter_mm=FLOAT,
            centroid_mm=maybe(XYZ),
            aggregation=choice("part_sum", "solid"),
            parts=array(MAP),
            loops_mm=array(array(XYZ)),
        ),
        body=source(
            "axis level_mm", axis=choice("x", "y", "z"), level_mm=FLOAT, pose=POSE, expected=HASH, file_hash=True
        ),
    )
    add(
        "post",
        "surface-map",
        "measureSurface",
        "Obtain wall samples, draft angle ranges or overhang triangles",
        obj(
            "hash mode data method warnings",
            hash=HASH,
            mode=choice("thickness", "overhang", "draft"),
            data=MAP,
            options=MAP,
            method=maybe(STR),
            accuracy=maybe(MAP),
            verdict=VERDICT,
            warnings=array(STR),
        ),
        body=either(
            source(
                "mode samples limit_mm",
                pin=True,
                mode=const("thickness"),
                samples=choice(2000, 10000, 30000),
                limit_mm={"type": "number", "exclusiveMinimum": 0, "maximum": 100000},
            ),
            source(
                "mode pull min_draft_deg",
                pin=True,
                mode=const("draft"),
                pull=choice("+x", "-x", "+y", "-y", "+z", "-z"),
                min_draft_deg={"type": "number", "exclusiveMinimum": 0, "maximum": 90},
            ),
            source(
                "mode overhang_deg nozzle_mm",
                pin=True,
                mode=const("overhang"),
                overhang_deg={"type": "number", "minimum": 0, "maximum": 90},
                nozzle_mm=choice(0.4, 0.6),
            ),
        ),
    )
    add("post", "plate/open", "openPlate", "Reopen saved print placements", ref("Layout"), body=PIN)
    add(
        "post",
        "plate/check",
        "checkPlate",
        "Check placement and clearance without saving",
        ref("Layout"),
        body=obj("items bed_mm edge_mm gap_mm", closed=True, **ITEMS),
    )
    add(
        "post",
        "plate/save",
        "savePlate",
        "Save the exact layout reviewed by the person",
        ref("Saved"),
        body=obj("items bed_mm edge_mm gap_mm name reviewed", closed=True, **ITEMS, name=ID, reviewed=HASH, base=PIN),
    )
    add(
        "post",
        "printers",
        "savePrinter",
        "Add a named rectangular printer in this project",
        obj("id bed_mm nozzle_mm printer_hash", **MACHINE, printer_hash=HASH),
        body=exact(**MACHINE),
    )
    add(
        "get",
        "slicers",
        "listSlicers",
        "List local engine choices",
        obj("slicers", slicers=array(obj("id name available", id=SLICER, name=STR, available=BOOL))),
    )
    add(
        "get",
        "slice-profiles",
        "listSliceProfiles",
        "List available printer, material and process choices",
        obj("printers", printers=array(MAP)),
    )
    add(
        "post",
        "export",
        "exportGeometry",
        "Download STL or 3MF in millimetres",
        None,
        body=source("format", pin=True, format=choice("stl", "3mf"), **COMMON),
        report="ExportReport",
        media={"model/stl": BINARY, "model/3mf": BINARY},
    )
    add(
        "post",
        "slice",
        "sliceModel",
        "Download local preview G-code without contacting a printer",
        None,
        body=source("slicer", pin=True, slicer=SLICER, profile=MAP, **COMMON),
        report="SliceReport",
        media={"application/octet-stream": BINARY},
        description="Use a profile from slice-profiles. Inspect the JSON report header. Missing estimates are null. A review identifier is available only when registration succeeds.",
    )
    add(
        "get",
        "slice-review/{id}",
        "reviewSlice",
        "Read a temporary toolpath review",
        obj(
            "layers bounds fill",
            layers=array(MAP),
            bounds=array(FLOAT),
            fill=MAP,
            saved=maybe(STR),
            alternatives=array(MAP),
        ),
        path_types={"id": TOKEN},
    )
    add(
        "get",
        "slice-review/{id}/{index}",
        "getLayer",
        "Read a toolpath layer as packed float32 data",
        None,
        description="Each move is 24 bytes. Read six little-endian float32 values in order as x0, y0, x1, y1, width in millimetres and feature index.",
        path_types={"id": TOKEN, "index": {"type": "integer", "minimum": 0, "maximum": 99999}},
        media={"application/octet-stream": BINARY},
    )
    add(
        "post",
        "slice-review/save",
        "saveSlice",
        "Keep a reviewed slice in the current project",
        exact(folder=STR),
        body=exact(id=TOKEN),
    )
    add(
        "get",
        "connect",
        "getConnections",
        "Inspect local connection status and available setup choices",
        obj("targets apps canManage", targets=array(MAP), apps=array(MAP), clients=array(MAP), canManage=BOOL),
    )
    add(
        "post",
        "connect/{client}",
        "manageConnection",
        "Review a managed client connection",
        ref("ConnectionResult"),
        path_types={"client": STR},
        body=ref("ConnectionChange"),
        description="Preview settings or request a plan. Apply only after a person reviews web_allowed=true. Pass the exact revision and, for restore, the reviewed backup ID.",
    )
    add(
        "get",
        "diagnostics",
        "getDiagnostics",
        "Read local version and service diagnostics",
        None,
        media={"text/plain": STR},
    )
    add(
        "get",
        "explain",
        "explainActivity",
        "Describe one operation, finding or error",
        obj("doc", doc=STR),
        query={"op": STR, "code": STR},
        description="Pass exactly one of op or code.",
    )
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "CAD_For_AI local viewer",
            "version": "1.0.0",
            "description": "Local viewer protocol 1. Use the same origin as the launch page. Do not send project data or session credentials to a remote service. Local operations can change project files. Use MCP or the CLI for normal CAD work.",
        },
        "servers": [{"url": "/api/v1"}],
        "security": [{"ViewerSession": []}],
        "components": {
            "securitySchemes": {"ViewerSession": {"type": "apiKey", "in": "header", "name": "X-CadForAI-Session"}},
            "parameters": {
                "Origin": {
                    "name": "Origin",
                    "in": "header",
                    "required": True,
                    "schema": STR,
                    "description": "Exact origin of the current local viewer tab.",
                }
            },
            "responses": {
                "Failure": {
                    "description": "Viewer error. Reopen expired sessions. Re-read state after conflicts and obtain a new review before retrying a change.",
                    "content": {"application/json": {"schema": ref("Error")}},
                }
            },
            "schemas": schemas(),
        },
        "paths": paths,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    doc = document()
    encoded = json.dumps(doc, ensure_ascii=True, indent=2) + "\n"
    if args.check:
        if not OUT.exists() or OUT.read_text("utf-8") != encoded:
            raise SystemExit("Viewer API contract is out of date. Run python tools/gen_viewer_api.py.")
    else:
        OUT.write_text(encoded, encoding="utf-8", newline="\n")
    print(f"Verified {sum(map(len, doc['paths'].values()))} local viewer operations.")


if __name__ == "__main__":
    main()
