"""The first calls of a process, made by several threads at once (an MCP client that sends its first tool calls
together, a script with a thread pool). The kernel modules import each other, as the parts of many outside packages do.
Threads that begin with different ones must not load them side by side: one of them would fail or go on with
half-loaded modules. Every case needs a fresh interpreter."""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

CHILD = textwrap.dedent(
    """
    import json, sys, threading, time

    class Slow:
        '''Every kernel module takes a moment to load, as on a busy computer: the threads meet inside the imports.'''

        def find_spec(self, name, path=None, target=None):
            if name.startswith("cad_for_ai.kernel."):
                time.sleep(0.01)

    sys.meta_path.insert(0, Slow())
    mode, folder = sys.argv[1:3]
    import cad_for_ai as cad
    from cad_for_ai.core.registry import Registry, use_registry

    CALLS = [
        ("mesh.primitive", {"shape": "box", "size_mm": [10, 20, 30], "save_as": "block"}),
        ("measure.volume", {"model": "fixture:cylinder:r_mm=2,h_mm=5,segments=64"}),
        ("std.gear", {"module_mm": 1, "teeth": 20, "width_mm": 5, "save_as": "gear"}),
        ("measure.bbox", {"model": "fixture:box"}),
    ]
    OPS = ("meta.units", "mesh.primitive", "measure.volume", "std.gear", "measure.bbox")
    loaded = lambda: "cad_for_ai.kernel" in sys.modules
    out, seen = {}, {}
    with use_registry(Registry(packages=[f"cad_for_ai.ops.{o}" for o in OPS], plugins=False, cache_dir=folder)) as reg:
        reg.manifest()
        assert cad.call("meta.units", value="1 in", workspace=folder).ok
        seen["one thread, no geometry"] = loaded()
        if mode == "server":
            from cad_for_ai.serve.session import AgentSession

            session = AgentSession(workspace=folder)
            session.start()
            session.find("box")
            session.describe("mesh.primitive")
            seen["server started"] = loaded()
            records = [session.start_call(op, params) for op, params in CALLS]
            for (op, _), record in zip(CALLS, records):
                assert record.wait(120)
                out[op] = json.loads(session.result_text(record))
            session.close()
        else:
            gate = threading.Barrier(len(CALLS) + 1)

            def call(op, params):
                gate.wait()
                out[op] = cad.call(op, workspace=folder, **params).to_dict()

            def load():
                gate.wait()
                try:
                    out["load"] = {"ok": cad.load("fixture:cylinder").kind == "mesh"}
                except Exception as exc:
                    out["load"] = {"ok": False, "error": repr(exc)}

            threads = [threading.Thread(target=call, args=c) for c in CALLS] + [threading.Thread(target=load)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
    print(json.dumps({"seen": seen, "out": out}))
    """
)


@pytest.mark.parametrize("mode", ["server", "threads"])
def test_first_calls_at_once_all_succeed(tmp_path: Path, mode: str) -> None:
    """Four different first calls at the same moment give the answers of the same calls made one by one: the box of
    10 x 20 x 30 mm, the 64-sided prism of radius 2 mm and height 5 mm, a gear, and the size of the sample box.
    Neither the start of a server nor a call without geometry loads the kernel."""
    import math

    argv = [sys.executable, "-c", CHILD, mode, tmp_path.as_posix()]
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=300, check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    answer = json.loads(proc.stdout.strip().splitlines()[-1])
    assert not any(answer["seen"].values()), answer["seen"]
    out = answer["out"]
    assert {op: env.get("error") for op, env in out.items() if not env["ok"]} == {}
    assert out["mesh.primitive"]["models"] == {"out": "block@v1"} and out["std.gear"]["models"] == {"out": "gear@v1"}
    prism = 64 / 2 * math.sin(2 * math.pi / 64) * 2**2 * 5
    assert out["measure.volume"]["data"]["volume_mm3"] == pytest.approx(prism, abs=0.01)
    assert out["measure.bbox"]["data"]["size_mm"] == [10, 20, 30]


# A package whose parts import each other and take a moment to load, as those of scipy, shapely and build123d do. It
# tells the program below when the first call has begun to load it.
PACKAGE = {
    "parts/__init__.py": "from parts import left",
    "parts/left.py": """
import sys, time
sys.loading.set()
time.sleep(1)
from parts.right import three
time.sleep(0.2)
ONE = 1
""",
    "parts/right.py": """
import time
time.sleep(0.2)
import parts.left
def three(): return parts.left.ONE + 2
""",
    "plugin.py": "from parts.right import three",
    "other.py": "",
    # A package may load something in a thread of its own and wait for it.
    "helped.py": """
import threading
def find():
    import late
    found.append(late.SEVEN)
found = []
thread = threading.Thread(target=find); thread.start(); thread.join(20)
SEVEN = found[0]
""",
    "late.py": "SEVEN = 7",
}
OUTSIDE = textwrap.dedent(
    """
    import json, sys, threading
    from pathlib import Path

    sys.path.insert(0, sys.argv[1])
    import cad_for_ai as cad
    from cad_for_ai.core.op import Metric, op
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.plugins.loader import load_file

    NUMBER = {"n": Metric("count", "a number")}
    out = {}

    def call(name, **params):
        out[name] = cad.call(name, workspace=sys.argv[1], **params).to_dict()

    def start(name, **params):
        thread = threading.Thread(target=call, args=(name,), kwargs=params)
        thread.start()
        return thread

    def plugin():
        record = load_file(Path(sys.argv[1], "plugin.py"))
        out["plugin"] = {"data": {"n": record.status}, "error": record.error}

    with use_registry(Registry(packages=(), plugins=False, cache_dir=sys.argv[1])):

        @op("x.demo.whole", version="1.0.0", returns=NUMBER)
        def whole() -> dict:
            '''Use a package.'''
            import parts

            return {"n": parts.left.ONE}

        @op("x.demo.part", version="1.0.0", returns=NUMBER)
        def part() -> dict:
            '''Use a part of the same package.'''
            from parts.right import three

            return {"n": three()}

        @op("x.demo.small", version="1.0.0", returns=NUMBER)
        def small(ours: bool = False) -> dict:
            '''Use nothing, or a module of the toolkit itself.

            Args:
                ours: load the module.
            '''
            if ours:
                import cad_for_ai.lib.calc.sections  # noqa: F401
            return {"n": 0}

        @op("x.demo.helped", version="1.0.0", returns=NUMBER)
        def helped() -> dict:
            '''Use a package that loads something in a thread of its own.'''
            import helped

            return {"n": helped.SEVEN}

        start("x.demo.small").join()  # what every call needs is loaded now
        out.clear()
        sys.loading = threading.Event()
        threads = [start("x.demo.whole")]
        assert sys.loading.wait(60)
        threads += [start("x.demo.part"), threading.Thread(target=plugin), start("x.demo.small", ours=True)]
        threads[2].start()
        import other  # what the program itself loads meanwhile does not wait for the calls

        early = "x.demo.whole" not in out
        for thread in threads:
            thread.join()
        start("x.demo.helped").join()
    print(json.dumps({"early": early, "out": out}))
    """
)


# One call in a program with a single thread. The threads that load the package begin inside the call.
MAPPED = textwrap.dedent(
    """
    import json, sys, threading

    sys.path.insert(0, sys.argv[1])
    import cad_for_ai as cad
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.op import Metric, op
    from cad_for_ai.core.registry import Registry, use_registry

    with use_registry(Registry(packages=(), plugins=False, cache_dir=sys.argv[1])):

        @op("x.demo.both", version="1.0.0", returns={"n": Metric("count", "a number")})
        def both(ctx: Ctx) -> dict:
            '''Use two parts of one package side by side.'''

            def use(part: bool) -> int:
                if not part:
                    import parts

                    return parts.left.ONE
                assert sys.loading.wait(60)
                from parts.right import three

                return three()

            return {"n": sum(ctx.map(use, [False, True], threads=2))}

        sys.loading = threading.Event()
        assert threading.active_count() == 1
        print(json.dumps(cad.call("x.demo.both", workspace=sys.argv[1]).to_dict()))
    """
)


def _run_with_package(folder: Path, program: str, *options: str) -> dict:
    for name, text in PACKAGE.items():
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    argv = [sys.executable, *options, "-c", program, folder.as_posix()]
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=300, check=False)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_one_call_whose_own_threads_load_parts_of_one_outside_package(tmp_path: Path) -> None:
    """An operation that works on several items at once (ctx.map), as check.intent does, on the command line or in an
    ordinary script. There is no second thread yet when the call begins."""
    reply = _run_with_package(tmp_path, MAPPED)
    assert reply.get("error") is None and reply["data"]["n"] == 1 + 3


@pytest.mark.parametrize("inherit", [False, True], ids=["usual threads", "threads that inherit the context"])
def test_calls_that_load_parts_of_one_outside_package(tmp_path: Path, inherit: bool) -> None:
    """Two calls and a plugin file that import different parts of an outside package at the same moment all get it
    complete. Who needs nothing from outside does not wait for them, such as a small call. Neither do threads without a
    call: the program's own and those a package starts while it loads, also in a Python whose threads take over the
    context of the thread that starts them (free-threaded builds do)."""
    if inherit and sys.version_info < (3, 14):
        pytest.skip("Python 3.14 introduced the option")
    answer = _run_with_package(tmp_path, OUTSIDE, *(["-X", "thread_inherit_context=1"] if inherit else []))
    assert answer["early"] and next(iter(answer["out"])) == "x.demo.small"
    assert {name: env.get("error") or env["data"]["n"] for name, env in answer["out"].items()} == {
        "x.demo.whole": 1,
        "x.demo.part": 3,
        "plugin": "ok",
        "x.demo.small": 0,
        "x.demo.helped": 7,
    }


def test_a_call_waits_once_for_a_package_and_not_for_each_of_its_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A wait has an end, so that a package that takes very long to load does not block other calls for good. The call
    then goes on without its turn. Asking again for every module of its own package would add up to hours."""
    from importlib import _bootstrap

    from cad_for_ai.core import imports

    class Turn:
        asked = 0

        def acquire(self, timeout: float) -> bool:
            self.asked += 1
            return False

    monkeypatch.setattr(_bootstrap, "_find_and_load", _bootstrap._find_and_load)  # put back at the end
    monkeypatch.setattr(imports, "_TURN", turn := Turn())
    imports._wait_before_loading()
    (tmp_path / "in_four_parts").mkdir()
    (tmp_path / "in_four_parts" / "__init__.py").write_text("from in_four_parts import a, b, c", encoding="utf-8")
    for part in "abc":
        (tmp_path / "in_four_parts" / f"{part}.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(tmp_path)
    with imports.in_turn(prepare=False):
        import in_four_parts  # noqa: F401
    assert turn.asked == 1 and "in_four_parts.c" in sys.modules
