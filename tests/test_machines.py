import json
import socket
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fake_hc import make_fake_hc, run_cli
from hc_hub_lib import hc_client
from hc_hub_lib.machines import local_names, machine_report, sees_us

NAMES = frozenset({"patraqushe"})


def test_sees_us_matches_host_or_target() -> None:
    assert sees_us({"machines": [{"host": "patraqushe"}]}, NAMES)
    assert sees_us({"machines": [{"host": "x", "target": "driller@patraqushe"}]}, NAMES)
    assert sees_us({"machines": [{"name": "patraqushe"}]}, NAMES)
    assert not sees_us({"machines": [{"host": "x", "target": "u@y"}]}, NAMES)
    assert not sees_us({"machines": []}, NAMES)


def test_local_names_strips_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "box.example.com")
    assert local_names() == frozenset({"box.example.com", "box"})


def test_report_yes_no_unknown() -> None:
    yes = machine_report(
        "roger", "connected", {"machines": [{"host": socket.gethostname()}]}
    )
    assert yes["sees_us"] == "yes"
    assert "next" not in yes
    unknown = machine_report("roger", "connected", None)
    assert unknown["sees_us"] == "unknown"


def test_report_no_has_next_command() -> None:
    report = machine_report("roger", "connected", {"machines": []})
    assert report["sees_us"] == "no"
    assert report["next"].startswith("roger で hc machine add ")
    assert report["next"].endswith(" を打つ")


def test_report_unknown_when_machines_is_not_a_list() -> None:
    report = machine_report("roger", "connected", {"machines": "oops"})
    assert report["sees_us"] == "unknown"
    assert "next" not in report


def _machine_ls(name: str = "roger") -> str:
    return json.dumps({"machines": [{"name": name, "state": "connected"}]})


def _cli(fake: Path) -> subprocess.CompletedProcess[str]:
    return run_cli("machines", "--hc", str(fake))


def test_cli_machines_unknown_on_exec_failure(tmp_path: Path) -> None:
    fake = make_fake_hc(tmp_path, {}, [], machine_ls=_machine_ls())
    proc = _cli(fake)
    assert proc.returncode == 0, proc.stderr
    rows: list[dict[str, Any]] = json.loads(proc.stdout)
    assert rows[0]["name"] == "roger"
    assert rows[0]["state"] == "connected"
    assert rows[0]["sees_us"] == "unknown"
    log = (tmp_path / "exec.log").read_text()
    assert log == "--on roger --timeout 10 hc machine ls --json\n"


def test_cli_machines_no_and_yes(tmp_path: Path) -> None:
    fake = make_fake_hc(
        tmp_path, {}, [], machine_ls=_machine_ls(), exec_stdout='{"machines": []}'
    )
    rows = json.loads(_cli(fake).stdout)
    assert rows[0]["sees_us"] == "no"
    assert "hc machine add" in rows[0]["next"]
    remote = json.dumps({"machines": [{"host": socket.gethostname()}]})
    fake = make_fake_hc(tmp_path, {}, [], machine_ls=_machine_ls(), exec_stdout=remote)
    assert json.loads(_cli(fake).stdout)[0]["sees_us"] == "yes"


def test_run_hc_timeout_argument(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[float] = []

    def fake_run(*_a: object, **kw: float) -> subprocess.CompletedProcess[str]:
        seen.append(kw["timeout"])
        return subprocess.CompletedProcess([], 0, "{}", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    hc_client.run_hc("hc", ["ls"])
    hc_client.run_hc("hc", ["ls"], timeout=15)
    assert seen == [30, 15]


def test_sees_us_compares_short_forms() -> None:
    assert sees_us({"machines": [{"target": "user@patraqushe.local"}]}, NAMES)
    assert sees_us({"machines": [{"host": "patraqushe.example.com"}]}, NAMES)
    assert sees_us({"machines": [{"name": "patraqushe.lan"}]}, NAMES)


def test_cli_machines_skips_malformed_entries(tmp_path: Path) -> None:
    listing = json.dumps(
        {"machines": ["x", 3, {"state": "up"}, {"name": ""}, {"name": 5}]}
    )
    fake = make_fake_hc(tmp_path, {}, [], machine_ls=listing)
    proc = _cli(fake)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == []
    assert not (tmp_path / "exec.log").exists()
