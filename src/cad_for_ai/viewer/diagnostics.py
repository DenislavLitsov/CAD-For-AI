"""Local command utilities. The running engine credential lives outside every project."""

from __future__ import annotations

import contextlib
import http.client
import json
import re
import tempfile
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from cad_for_ai.core.errors import CadError


def fresh_link(target: Path | None, port: int = 0) -> dict:
    from cad_for_ai.core import link
    from cad_for_ai.core.paths import state_dir
    from cad_for_ai.serve.keyfile import owner_only

    active = link.viewer_active()
    rows = sorted(link.viewers(), key=lambda row: row["inst"] == getattr(active, "inst", None), reverse=True)
    for row in rows:
        number = row.get("port")
        pid = row.get("pid")
        if type(pid) is not int or type(number) is not int or not 1 <= number <= 65535:
            continue
        if port and number != port or target and not link.same_folder(Path(row["folder"]), target):
            continue
        file = state_dir() / "viewer" / "engines" / f"{pid}.json"
        with contextlib.suppress(OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
            if file.is_symlink() or not owner_only(file) or file.stat().st_size > 65536:
                continue
            record = json.loads(file.read_bytes())
            if record["inst"] != row["inst"] or record["port"] != number:
                continue
            origin = f"http://127.0.0.1:{number}"
            with contextlib.closing(http.client.HTTPConnection("127.0.0.1", number, timeout=2)) as conn:
                body = json.dumps({"mint": record["mint"]})
                conn.request("POST", "/api/v1/code", body, {"Origin": origin, "Content-Type": "application/json"})
                response = conn.getresponse()
                if response.status != 200:
                    continue
                reply = json.loads(response.read(4096))
                if reply["inst"] != row["inst"] or not re.fullmatch(
                    re.escape(origin) + r"/\?t=[\w-]{43}", reply["url"]
                ):
                    continue
                return {"url": reply["url"], "pid": pid, "port": number, "engine": reply["engine"], "protocol": 1}
    raise CadError("E_REF_NOT_FOUND", "no matching project viewer is running", "start cadforai view FOLDER first")


def self_test(static: Path) -> dict:
    """Check all UI entry assets, an authenticated HTTP exchange and a real isolated CAD export."""
    from cad_for_ai.viewer.server import Server

    page = (static / "index.html").read_text(encoding="utf-8")
    assets = re.findall(r'(?:src|href)="/(assets/[\w.-]+)"', page)
    for asset in tuple(assets):
        if asset.endswith(".css"):
            sheet = (static / asset).read_text(encoding="utf-8")
            assets.extend(re.findall(r"""url\(["']?/(assets/[\w.-]+\.woff2)["']?\)""", sheet))
        if asset.endswith(".js"):
            script = (static / asset).read_text(encoding="utf-8")
            assets.extend(re.findall(r"""["'`]/(assets/[\w.-]+\.worker-[\w-]+\.js)["'`]""", script))
    if not any(path.endswith(".js") for path in assets) or any(not (static / path).is_file() for path in assets):
        raise ValueError("Missing or incomplete viewer bundle.")
    with tempfile.TemporaryDirectory(prefix="cadforai-self-test-") as directory:
        # File mode keeps this disposable diagnostic out of the user's AI workspace history.
        marker = Path(directory) / "probe.stl"
        marker.touch()
        with Server(marker, static=static) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                code = parse_qs(urlsplit(server.issue_url()).query)["t"][0]
                origin = f"http://127.0.0.1:{server.server_port}"
                with contextlib.closing(http.client.HTTPConnection(*server.server_address, timeout=5)) as conn:
                    conn.request("POST", "/api/v1/session", json.dumps({"code": code}), {"Origin": origin})
                    token = json.loads(conn.getresponse().read())["secret"]
                    conn.request("GET", "/api/v1/hello", headers={"X-CadForAI-Session": token})
                    hello = json.loads(conn.getresponse().read())
                    if not hello["ui"] or hello["protocol"] != 1:
                        raise ValueError("Unexpected viewer protocol or missing assets.")
                prefix = server.project.temp / "bracket"
                # Cold B-rep imports can exceed 30 seconds under concurrent CPU or disk load.
                server.project.bulk.timeout = 90
                result = server.project.bulk.submit("self-test", root=directory, output=str(prefix), q="00000000")
                index = json.loads(prefix.with_suffix(".json").read_bytes())
                faces, edges = (len(index[key]["rows"]) for key in ("faces", "edges"))
                if result["kind"] == "brep" and (faces, edges) != (11, 27):
                    raise ValueError(f"Unexpected reference geometry with {faces} faces and {edges} edges.")
                if not result["tris"] or prefix.with_suffix(".glb").read_bytes()[:4] != b"glTF":
                    raise ValueError("The geometry worker generated an invalid display model.")
                return {
                    "ok": True,
                    **hello,
                    "mcp_probe": 1,
                    "kind": result["kind"],
                    "faces": faces,
                    "edges": edges,
                    "tris": result["tris"],
                }
            finally:
                server.shutdown()
                thread.join(3)
