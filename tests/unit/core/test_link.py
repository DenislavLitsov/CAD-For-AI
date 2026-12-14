"""Signature provenance and fresh viewer heartbeat detection without writing to user state."""

from __future__ import annotations

import hashlib
import hmac
import json
import os

from cad_for_ai.core import link, paths
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.lib.viewer import presence
from cad_for_ai.serve.keyfile import owner_only, write_private


def test_signature_creation_and_change() -> None:
    key = paths.state_dir() / "viewer" / "key"
    assert not link.verify({"sig": "0" * 64}) and not key.exists()
    obj = {"z": [1, 2], "a": "hello"}
    obj["sig"] = link.sign(obj)
    assert owner_only(key) and key.stat().st_size == 32
    assert hmac.new(key.read_bytes(), b'{"a":"hello","z":[1,2]}', hashlib.sha256).hexdigest() == obj["sig"]
    assert link.verify(obj)
    assert not link.verify({**obj, "a": "changed"})
    write_private(key, os.urandom(32))
    assert not link.verify(obj)
    assert not link.verify({**obj, "sig": "é" * 64})


def test_presence_is_private_and_expires(ws: Workspace) -> None:
    presence.publish(ws, inst="engine", port=3999, mint="private")
    record = paths.state_dir() / "viewer" / "engines" / f"{os.getpid()}.json"
    assert owner_only(record)
    assert presence.status(ws) == ("open", None)
    assert "mint" not in link.viewers()[0]
    presence.remove("another")
    old = json.loads(record.read_text())
    old["heartbeat"] -= 31
    record.write_text(json.dumps(old))
    assert not link.viewers()
    assert link.viewers(max_age_s=90)[0]["folder"] == ws.root.as_posix()
    presence.remove("engine")
    assert not record.exists()
    record.write_text("{", encoding="ascii")
    assert not link.viewers()
