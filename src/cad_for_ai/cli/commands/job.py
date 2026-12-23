"""`cadforai job ls | status J | wait J [--timeout S] | result J | cancel J` (sections 5.1 and 5.3).

ls lists the workspace's jobs (newest first); status prints one job's state (done k of n, current step); wait
returns the final envelope when the job ends within --timeout seconds (default 30), else its status; result prints
the final envelope of an ended job (its status while it runs); cancel stops it. Envelopes keep the exit codes of
section 5.1; a job that is still running answers its status with exit 0.
"""

from __future__ import annotations

import argparse
import dataclasses
from typing import Any

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "job"
HELP = "list, wait for, read and cancel detached jobs (ls | status J | wait J | result J | cancel J)"
_ACTIONS = ("ls", "status", "wait", "result", "cancel")


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    p.add_argument("action", choices=_ACTIONS, help="ls, status, wait, result or cancel")
    p.add_argument("job", nargs="?", help="the job id j:<hex> (not for ls)")
    p.add_argument("--timeout", metavar="S", type=float, default=30.0, help="wait: seconds to wait (default 30)")
    p.add_argument("--detail", choices=("summary", "normal", "full"), help="envelope detail")
    add_common_flags(p)


def _status_dict(st: Any) -> dict[str, Any]:
    data = dataclasses.asdict(st)
    out = {k: v for k, v in data.items() if v not in (None, [], {}) or k in ("state", "id")}
    out.pop("pid", None)
    return out


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from cad_for_ai.cli import say_folder, workspace_root
    from cad_for_ai.cli.args import default_detail
    from cad_for_ai.cli.format import dumps_line, error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import session_state, set_session

    action = str(args.action)
    label = f"job {action}"
    try:
        root = workspace_root(args.ws)
        if args.ws:
            set_session(root, session_state()[1])
        from cad_for_ai.runner import jobs

        if action == "ls":
            rows = [[st.id, st.op, st.state, st.done, st.of, st.current] for st in jobs.list_jobs()]
            table = {"cols": ["id", "op", "state", "done", "of", "current"], "rows": rows}
            write_line(dumps_line(say_folder({"jobs": table}, args.ws)))
            return 0
        jid = str(args.job or "")
        if not jid.startswith("j:"):
            raise CadError(
                "E_PARAM_TYPE",
                f"{label} needs a job id j:<hex>, got {jid or 'nothing'}",
                "list the jobs with: cadforai job ls",
                param="job",
            )
        if action == "status":
            write_line(dumps_line(say_folder(_status_dict(jobs.status(jid, workspace=root)), args.ws)))
            return 0
        if action == "cancel":
            write_line(dumps_line(say_folder(_status_dict(jobs.cancel(jid, workspace=root)), args.ws)))
            return 0
        timeout = float(args.timeout) if action == "wait" else 0.0
        if timeout < 0:
            raise CadError("E_PARAM_RANGE", "--timeout must be >= 0", "pass --timeout 30", param="timeout")
        answer = jobs.wait(jid, timeout, workspace=root)
    except CadError as err:
        env = say_folder(error_envelope(label, err), args.ws)
        write_line(format_envelope(env))
        return exit_code(env)
    if isinstance(answer, jobs.JobStatus):
        write_line(dumps_line(say_folder(_status_dict(answer), args.ws)))
        return 0
    say_folder(answer, args.ws)
    detail = args.detail or default_detail()
    write_line(format_envelope(answer, detail=detail))
    return exit_code(answer)
