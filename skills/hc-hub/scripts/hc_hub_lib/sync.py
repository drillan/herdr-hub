from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .guard import HUB_ROLE, LANE, ROLE
from .ledger import LedgerEvent
from .members import (
    Hub,
    TerminalView,
    created_before,
    exclusion,
    membership,
    not_before,
    parse_ts,
)

NEXT_APPLY = "hc-hub sync --apply"
NEXT_HUMAN = "人に上げて判断を仰ぐ"
NEXT_ADOPT = "引き継ぐなら hc-hub ledger append --event adopt"
NEXT_UNLINK = "人の判断で hc-hub unlink"


@dataclass(frozen=True)
class Finding:
    kind: Literal[
        "ended",
        "replaced",
        "unadopted",
        "unlisted",
        "link_unreachable",
        "mislabeled",
        "unreadable",
    ]
    address: str
    name: str | None
    detail: str
    next: str


def _not_live_detail(view: TerminalView | None) -> str:
    if view is None:
        return "宛先が見つからない"
    return f"live でない（{view.state}）"


def _identity_finding(hub: Hub, ev: LedgerEvent, view: TerminalView) -> Finding | None:
    # 端末が live かどうかに関わらず、記録の端末のままかを先に見る
    if not created_before(view.created_ms, parse_ts(ev.ts)):
        return Finding(
            "replaced",
            ev.address,
            ev.name,
            exclusion(hub, view, ev) or "別の端末に替わった",
            NEXT_HUMAN,
        )
    if view.labels.get(LANE) != hub.lane:
        return Finding(
            "mislabeled",
            ev.address,
            ev.name,
            exclusion(hub, view, ev) or "レーンのラベルが合わない",
            NEXT_HUMAN,
        )
    return None


def _row_finding(
    hub: Hub, ev: LedgerEvent, view: TerminalView | None
) -> Finding | None:
    own = ev.hub == hub.address and not_before(parse_ts(ev.ts), hub.since_ms)
    if not own:
        if view is not None and membership(hub, view, ev) is not None:
            return None
        detail = (
            exclusion(hub, view, ev) or ""
            if view is not None
            else "前任の hub か在任の開始より前の記録で、adopt していない"
        )
        if view is None or view.state != "live":
            detail = f"{detail}（{_not_live_detail(view)}。片付ける前に adopt する）"
        return Finding("unadopted", ev.address, ev.name, detail, NEXT_ADOPT)
    if view is None:
        return Finding("ended", ev.address, ev.name, _not_live_detail(view), NEXT_APPLY)
    found = _identity_finding(hub, ev, view)
    if found is not None:
        return found
    if view.state != "live":
        return Finding("ended", ev.address, ev.name, _not_live_detail(view), NEXT_APPLY)
    return None


def _link_finding(ev: LedgerEvent, view: TerminalView | None) -> Finding | None:
    if view is None or view.state != "live":
        detail = _not_live_detail(view)
    elif view.labels.get(ROLE) != HUB_ROLE:
        detail = "link の相手が hub でない"
    elif view.created_ms != ev.created_ms:
        detail = "link の created_ms が記録と違う。別の端末に替わった"
    else:
        return None
    return Finding("link_unreachable", ev.address, ev.name, detail, NEXT_UNLINK)


def find_drift(
    hub: Hub,
    last: Mapping[str, LedgerEvent],
    views: Mapping[str, TerminalView | None],
    lane_terminals: Sequence[TerminalView],
) -> list[Finding]:
    findings: list[Finding] = []
    for address, ev in last.items():
        if ev.event == "stop" or address == hub.address:
            continue
        view = views.get(address)
        found = (
            _link_finding(ev, view)
            if ev.event == "link"
            else _row_finding(hub, ev, view)
        )
        if found is not None:
            findings.append(found)
    for term in lane_terminals:
        if term.address == hub.address:
            continue
        prior = last.get(term.address)
        if prior is not None and prior.event != "stop":
            continue
        if membership(hub, term, prior) is None:
            findings.append(
                Finding(
                    "unlisted",
                    term.address,
                    None,
                    "台帳に無く、子の条件も満たさないレーンの端末",
                    NEXT_HUMAN,
                )
            )
    return findings
