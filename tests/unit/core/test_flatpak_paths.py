"""A Flatpak client and the local viewer must resolve the same host directories."""

from pathlib import Path

import pytest

from cad_for_ai.core import paths


@pytest.mark.parametrize("configured", [True, False])
def test_host_xdg_and_fallbacks(tmp_path, monkeypatch, configured):
    monkeypatch.setattr(paths, "_platform", lambda: "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    functions = {"CONFIG": paths.config_dir, "CACHE": paths.cache_dir, "DATA": paths.data_dir, "STATE": paths.state_dir}
    for key in functions:
        name = f"XDG_{key}_HOME"
        if configured:
            monkeypatch.setenv(name, str(tmp_path / "host" / key))
        else:
            monkeypatch.delenv(name, raising=False)
    expected = {key: location() for key, location in functions.items()}
    monkeypatch.setenv("FLATPAK_ID", "test.client")
    for key, location in functions.items():
        name = f"XDG_{key}_HOME"
        monkeypatch.setenv(name, str(tmp_path / "sandbox" / key))
        if configured:
            monkeypatch.setenv(f"HOST_{name}", str(tmp_path / "host" / key))
        else:
            monkeypatch.delenv(f"HOST_{name}", raising=False)
        assert location() == expected[key]
        if not configured:
            monkeypatch.setenv(f"HOST_{name}", "relative")
            assert location() == expected[key]
