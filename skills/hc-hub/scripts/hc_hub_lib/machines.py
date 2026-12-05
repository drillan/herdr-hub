import socket
from collections.abc import Mapping
from typing import Any

YES = "yes"
NO = "no"
UNKNOWN = "unknown"


def local_names() -> frozenset[str]:
    full = socket.gethostname()
    return frozenset({full, full.split(".", 1)[0]})


def _short(name: str) -> str:
    return name.split(".", 1)[0]


def _entry_names(entry: Mapping[str, Any]) -> set[str]:
    names: set[str] = set()
    for key in ("host", "name"):
        value = entry.get(key)
        if isinstance(value, str):
            names.add(_short(value))
    target = entry.get("target")
    if isinstance(target, str):
        names.add(_short(target.rsplit("@", 1)[-1]))
    return names


def sees_us(remote_listing: Mapping[str, Any], local_names: frozenset[str]) -> bool:
    machines = remote_listing.get("machines")
    if not isinstance(machines, list):
        return False
    shorts = {_short(n) for n in local_names}
    return any(
        isinstance(entry, dict) and _entry_names(entry) & shorts for entry in machines
    )


def machine_report(
    name: str, state: str, remote: Mapping[str, Any] | None
) -> dict[str, Any]:
    report: dict[str, Any] = {"name": name, "state": state}
    if remote is None or not isinstance(remote.get("machines"), list):
        report["sees_us"] = UNKNOWN
    elif sees_us(remote, local_names()):
        report["sees_us"] = YES
    else:
        report["sees_us"] = NO
        mine = socket.gethostname().split(".", 1)[0]
        report["next"] = f"{name} で hc machine add {mine} を打つ"
    return report
