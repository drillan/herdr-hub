import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

from _paths import SCRIPT

_TEMPLATE = """#!{python}
import json
import subprocess
import sys
from pathlib import Path

TERMINALS = json.loads({terminals!r})
LS = json.loads({ls!r})
LOG = Path({log!r})
DIR = LOG.parent
PROBE_PATH = {probe_path!r}
WAIT_OVERRIDE = json.loads({wait_override!r})
READ_OVERRIDE = {read_override!r}
RM_FAILS = {rm_fails!r}
RUN_RESPONSE = {run_response!r}
MACHINE_LS = {machine_ls!r}
EXEC_STDOUT = {exec_stdout!r}
ARGS = sys.argv[1:]

if len(ARGS) == 3 and ARGS[0] == "get" and ARGS[2] == "--json" and ARGS[1] in TERMINALS:
    term = {{"address": ARGS[1], "state": "live", "created_ms": 0, "parent": None}}
    term.update(TERMINALS[ARGS[1]])
    print(json.dumps(term))
elif ARGS and ARGS[0] == "ls":
    print(json.dumps({{"terminals": LS}}))
elif len(ARGS) >= 3 and ARGS[0] == "label":
    with LOG.open("a") as f:
        f.write(" ".join(ARGS[1:]) + "\\n")
    print("{{}}")
elif ARGS and ARGS[0] == "run":
    with (DIR / "run.log").open("a") as f:
        f.write(" ".join(ARGS[1:]) + "\\n")
    i = ARGS.index("--")
    if ARGS[i + 1 : i + 3] == ["sh", "-c"]:
        (DIR / "script.sh").write_text(ARGS[i + 3])
    if RUN_RESPONSE is not None:
        print(RUN_RESPONSE)
    else:
        print(json.dumps({{"address": "t90", "agent": "sh"}}))
elif ARGS[:2] == ["machine", "ls"]:
    print(MACHINE_LS)
elif ARGS and ARGS[0] == "exec":
    with (DIR / "exec.log").open("a") as f:
        f.write(" ".join(ARGS[1:]) + "\\n")
    if EXEC_STDOUT is None:
        print("exec failed", file=sys.stderr)
        sys.exit(4)
    print(EXEC_STDOUT)
elif ARGS and ARGS[0] == "kill":
    with (DIR / "kill.log").open("a") as f:
        f.write(" ".join(ARGS[1:]) + "\\n")
    print("{{}}")
elif ARGS and ARGS[0] == "wait":
    default = {{"ended": True, "exit_code": 0, "reason": "exit", "signal": None}}
    with (DIR / "wait.log").open("a") as f:
        f.write(" ".join(ARGS[1:]) + "\\n")
    if isinstance(WAIT_OVERRIDE, list):
        n = len((DIR / "wait.log").read_text().splitlines()) - 1
        print(json.dumps(WAIT_OVERRIDE[min(n, len(WAIT_OVERRIDE) - 1)]))
    else:
        print(json.dumps(WAIT_OVERRIDE if WAIT_OVERRIDE is not None else default))
elif ARGS and ARGS[0] == "read":
    if READ_OVERRIDE is not None:
        sys.stdout.write(READ_OVERRIDE)
    else:
        proc = subprocess.run(
            ["/bin/sh", str(DIR / "script.sh")],
            capture_output=True,
            text=True,
            env={{"PATH": PROBE_PATH}},
            check=True,
        )
        sys.stdout.write(proc.stdout)
elif ARGS and ARGS[0] == "rm":
    with (DIR / "rm.log").open("a") as f:
        f.write(" ".join(ARGS[1:]) + "\\n")
    if RM_FAILS:
        sys.exit(3)
    print("{{}}")
else:
    msg = "fake: " + " ".join(ARGS)
    print(json.dumps({{"error": {{"kind": "unknown", "message": msg}}}}))
    sys.exit(3)
"""


def make_fake_hc(  # noqa: PLR0913
    tmp_path: Path,
    terminals: dict[str, dict[str, Any]],
    ls: list[dict[str, Any]],
    *,
    probe_path: str | None = None,
    wait_override: dict[str, Any] | list[dict[str, Any]] | None = None,
    read_override: str | None = None,
    rm_fails: bool = False,
    run_response: str | None = None,
    machine_ls: str = '{"machines": []}',
    exec_stdout: str | None = None,
) -> Path:
    script = tmp_path / "fake-hc"
    script.write_text(
        _TEMPLATE.format(
            python=sys.executable,
            terminals=json.dumps(terminals),
            ls=json.dumps(ls),
            log=str(tmp_path / "label.log"),
            probe_path=probe_path,
            wait_override=json.dumps(wait_override),
            read_override=read_override,
            rm_fails=rm_fails,
            run_response=run_response,
            machine_ls=machine_ls,
            exec_stdout=exec_stdout,
        )
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


_HERDR_APP_TEMPLATE = """#!{python}
import json
import sys
from pathlib import Path

PAYLOADS = json.loads({payloads!r})
DIR = Path({directory!r})
RENAME_FAILS = {rename_fails!r}
ARGS = sys.argv[1:]

if ARGS == ["ls"]:
    counter = DIR / "herdr-ls.count"
    n = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(n + 1))
    print(json.dumps(PAYLOADS[min(n, len(PAYLOADS) - 1)]))
elif ARGS[:2] == ["do", "tab.rename"]:
    with (DIR / "rename.log").open("a") as f:
        f.write(" ".join(ARGS[2:]) + "\\n")
    if RENAME_FAILS:
        print("rename failed", file=sys.stderr)
        sys.exit(1)
    print("{{}}")
else:
    print("fake herdr-app: " + " ".join(ARGS), file=sys.stderr)
    sys.exit(3)
"""


def herdr_ls(*tabs: tuple[str, list[str]]) -> dict[str, Any]:
    return {
        "recent": [],
        "spaces": [
            {
                "id": "sp1",
                "tabs": [
                    {"id": tab_id, "terminals": [{"terminal": t} for t in terms]}
                    for tab_id, terms in tabs
                ],
            }
        ],
    }


def make_fake_herdr_app(
    tmp_path: Path, payloads: list[dict[str, Any]], *, rename_fails: bool = False
) -> Path:
    script = tmp_path / "fake-herdr-app"
    script.write_text(
        _HERDR_APP_TEMPLATE.format(
            python=sys.executable,
            payloads=json.dumps(payloads),
            directory=str(tmp_path),
            rename_fails=rename_fails,
        )
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def run_cli(
    *args: str, env_extra: dict[str, str] | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "HC_TERMINAL_ID"}
    env.update(env_extra or {})
    return subprocess.run(
        ["uv", "run", "--script", str(SCRIPT), *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        env=env,
        cwd=cwd,
    )
