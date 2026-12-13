"""CLI commands (section 5.1): every module of this package is one command and defines `NAME: str`, `HELP: str`,
`add_arguments(p: argparse.ArgumentParser) -> None` and `run(args: argparse.Namespace) -> int`. Packages add
commands by adding files. Each module obeys the lazy-import rule of section 2.2, so a missing extra fails only the
command that needs it, with E_DEP_MISSING: a module that cannot be imported is replaced by a stand-in command whose
run prints that error.

The package imports nothing at import time; `load_all()` imports every module (the help listing) and `find(name)`
imports only the module of one command when its file is named after it (the fast path of `cadforai ops`).
"""

from __future__ import annotations

import argparse
import importlib
import pkgutil
from types import ModuleType

__all__ = ["find", "load_all", "module_names"]


def module_names() -> list[str]:
    """The command modules of this package (file stems), sorted."""
    return sorted(info.name for info in pkgutil.iter_modules(__path__) if not info.name.startswith("_"))


def _stand_in(stem: str, exc: BaseException) -> ModuleType:
    """A command that reports why its module could not be imported (E_DEP_MISSING for a missing extra)."""
    from cad_for_ai.core.errors import wrap

    err = wrap(exc, op=f"cadforai {stem}")
    module = ModuleType(f"{__name__}.{stem}")
    module.NAME = stem  # type: ignore[attr-defined]
    module.HELP = f"(unavailable: {err.code})"  # type: ignore[attr-defined]

    def add_arguments(p: argparse.ArgumentParser) -> None:
        p.add_argument("rest", nargs=argparse.REMAINDER)

    def run(args: argparse.Namespace) -> int:
        from cad_for_ai.cli.format import error_envelope, exit_code, format_envelope, write_line

        env = error_envelope(f"cadforai {stem}", err)
        write_line(format_envelope(env))
        return exit_code(env)

    module.add_arguments = add_arguments  # type: ignore[attr-defined]
    module.run = run  # type: ignore[attr-defined]
    module.__cadforai_broken__ = exc  # type: ignore[attr-defined]
    return module


def _load(stem: str) -> ModuleType:
    try:
        return importlib.import_module(f"{__name__}.{stem}")
    except Exception as exc:  # noqa: BLE001 - incl. ImportError of a missing extra: the command reports it
        return _stand_in(stem, exc)


def load_all() -> dict[str, ModuleType]:
    """Import every module of this package and return NAME -> module (sorted by NAME)."""
    out: dict[str, ModuleType] = {}
    for stem in module_names():
        module = _load(stem)
        name = getattr(module, "NAME", stem)
        out[str(name)] = module
    return dict(sorted(out.items()))


def find(name: str) -> ModuleType | None:
    """The command `name`: its own module when the file is named after it, else a search of every module."""
    if name in module_names():
        module = _load(name)
        if getattr(module, "NAME", name) == name:
            return module
    return load_all().get(name)
