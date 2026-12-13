"""What the generic suites of tests/contract parametrize over: op_names (built-in ops, reserved contracts only with
planned=True, never "name@1" aliases) and provider_names (ops with implements=, never planned ones), both read from
a manifest so that ops landing later are collected by the next run."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from cad_for_ai.testing import contract as tc


def _entry(name: str, *, stability: str = "beta", origin: str = "builtin", implements: str | None = None) -> object:
    return SimpleNamespace(name=name, stability=stability, origin=origin, implements=implements)


class _Registry:
    def __init__(self, entries: dict[str, object]) -> None:
        self.entries = entries

    def manifest(self) -> dict[str, object]:
        return self.entries


@pytest.fixture
def fake_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    entries = {
        "measure.volume": _entry("measure.volume"),
        "measure.volume@1": _entry("measure.volume"),
        "cam.face": _entry("cam.face", stability="planned"),
        "x.shop.face": _entry("x.shop.face", origin="dist:cadforai-shop==0.1.0", implements="cam.face"),
        "x.old.face": _entry(
            "x.old.face", origin="dist:cadforai-old==0.1.0", implements="cam.face", stability="planned"
        ),
    }
    registry = _Registry(entries)
    monkeypatch.setattr(tc, "_collection_registry", lambda plugins: registry)


def test_op_names_filters_aliases_planned_and_origin(fake_manifest: None) -> None:
    """Built-in ops by default; reserved contracts with planned=True; every origin with origin=None."""
    assert tc.op_names() == ["measure.volume"]
    assert tc.op_names(planned=True) == ["cam.face", "measure.volume"]
    assert tc.op_names(origin=None) == ["measure.volume", "x.shop.face"]


def test_provider_names_are_the_implementing_ops(fake_manifest: None) -> None:
    """Only available implementations of a reserved contract, whatever their origin."""
    assert tc.provider_names() == ["x.shop.face"]


def test_live_names_come_from_the_tree() -> None:
    """On this tree the generic suites see built-in ops and the 28 reserved contracts of WP-plugins."""
    names = tc.op_names(planned=True)
    assert "cam.face" in names and "ecad.board_outline" in names
    assert "cam.face" not in tc.op_names()


def test_collection_cache_directories_are_removed() -> None:
    """The manifest cache of a collection registry lives in a temp directory that is removed at exit (removing it
    explicitly works the same way), so test sessions leave no cadforai-collect-* directories behind."""
    from pathlib import Path

    path = tc._collection_dir()
    assert Path(path).is_dir() and Path(path).name.startswith("cadforai-collect-") and path in tc._COLLECT_DIRS
    tc._remove_collection_dirs([path])
    assert not Path(path).exists() and path not in tc._COLLECT_DIRS
