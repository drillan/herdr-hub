from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from .guard import GUARDED_OPS, HUB_ROLE, LANE, ROLE, GuardError
from .ledger import LedgerError, LedgerEvent

SINCE = "hc-hub.since"
# since を付けた時の claude.session。同じ hub の打ち直しか後任かを見分ける
SINCE_SESSION = "hc-hub.since-session"
CHILD_OPS: frozenset[str] = frozenset({"read", "keys", "send", "wait"})
MS_PER_SECOND = 1000
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class TerminalView:
    address: str
    state: str
    labels: Mapping[str, str]
    parent: str | None
    created_ms: int


@dataclass(frozen=True)
class Membership:
    source: Literal["self", "spawn", "adopt", "link", "child"]
    ops: frozenset[str]
    event: LedgerEvent | None


@dataclass(frozen=True)
class Hub:
    address: str
    lane: str
    since_ms: int


@dataclass(frozen=True)
class Stamp:
    ms: int
    precise: bool


def terminal_view(raw: Mapping[str, Any]) -> TerminalView:
    address = raw.get("address")
    state = raw.get("state")
    created_ms = raw.get("created_ms")
    if not isinstance(address, str) or not isinstance(state, str):
        msg = "hc get の応答の address・state が文字列でない"
        raise GuardError(msg)
    if not isinstance(created_ms, int) or isinstance(created_ms, bool):
        msg = "hc get の応答の created_ms が整数でない"
        raise GuardError(msg)
    raw_labels = raw.get("labels") or {}
    if not isinstance(raw_labels, Mapping) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in raw_labels.items()
    ):
        msg = "hc get の応答の labels が文字列の辞書でない"
        raise GuardError(msg)
    parent = raw.get("parent")
    if parent is not None and not isinstance(parent, str):
        msg = "hc get の応答の parent が文字列でない"
        raise GuardError(msg)
    return TerminalView(
        address=address,
        state=state,
        labels=dict(raw_labels),
        parent=parent,
        created_ms=created_ms,
    )


def is_remote(address: str) -> bool:
    return "/" in address


def last_events(events: Sequence[LedgerEvent], lane: str) -> dict[str, LedgerEvent]:
    last: dict[str, LedgerEvent] = {}
    for ev in events:
        if ev.lane == lane:
            last[ev.address] = ev
    return last


def hub_of(me: str, labels: Mapping[str, str]) -> Hub:
    if labels.get(ROLE) != HUB_ROLE:
        msg = f"自分（{me}）は hub ではない（{ROLE}={labels.get(ROLE)!r}）"
        raise GuardError(msg)
    lane = labels.get(LANE)
    if not lane:
        msg = f"自分（{me}）に {LANE} が無い"
        raise GuardError(msg)
    since = labels.get(SINCE)
    if since is None or not since.isdecimal():
        msg = f"自分（{me}）に整数の {SINCE} が無い。hc-hub start で hub を始め直す"
        raise GuardError(msg)
    return Hub(address=me, lane=lane, since_ms=int(since))


def parse_ts(ts: str) -> Stamp:
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError as e:
        msg = f"ts を読めない: {ts!r}"
        raise LedgerError(msg) from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    ms = (dt - EPOCH) // timedelta(milliseconds=1)
    return Stamp(ms=ms, precise=_has_fraction(ts))


def _has_fraction(ts: str) -> bool:
    time_part = ts.split("T", 1)[-1]
    return "." in time_part


def created_before(created_ms: int, stamp: Stamp) -> bool:
    if stamp.precise:
        return created_ms <= stamp.ms
    return created_ms // MS_PER_SECOND <= stamp.ms // MS_PER_SECOND


def not_before(stamp: Stamp, since_ms: int) -> bool:
    if stamp.precise:
        return stamp.ms >= since_ms
    return stamp.ms // MS_PER_SECOND >= since_ms // MS_PER_SECOND


def _row_failure(hub: Hub, target: TerminalView, last: LedgerEvent) -> str | None:
    if is_remote(last.address) or is_remote(target.address):
        return "別のマシンの端末は spawn・adopt の記録では仲間にならない。link で結ぶ"
    if last.hub != hub.address:
        return f"前任の hub（{last.hub}）の記録で、自分の記録ではない。adopt で引き継ぐ"
    stamp = parse_ts(last.ts)
    if not not_before(stamp, hub.since_ms):
        return "在任の開始より前の記録。adopt で引き継ぐ"
    if not created_before(target.created_ms, stamp):
        return "記録の後に作られた端末で、別の端末に替わった（宛先が振り直された）"
    if target.labels.get(LANE) != hub.lane:
        return f"レーンのラベルが合わない（{LANE}={target.labels.get(LANE)!r}）"
    return None


def _link_failure(target: TerminalView, last: LedgerEvent) -> str | None:
    if target.created_ms != last.created_ms:
        return "link の created_ms が記録と違う。別の端末に替わった"
    if target.labels.get(ROLE) != HUB_ROLE:
        return "link の相手が hub でない"
    return None


def _is_child(hub: Hub, target: TerminalView) -> bool:
    return (
        target.parent == hub.address
        and not is_remote(target.address)
        and target.created_ms >= hub.since_ms
        and target.labels.get(LANE) == hub.lane
    )


def _judge(
    hub: Hub, target: TerminalView, last: LedgerEvent | None
) -> tuple[Membership | None, str | None]:
    if target.address == hub.address:
        return Membership("self", GUARDED_OPS, None), None
    reason: str | None = None
    if last is not None and last.event in ("spawn", "adopt"):
        reason = _row_failure(hub, target, last)
        if reason is None:
            return Membership(last.event, GUARDED_OPS, last), None
    elif last is not None and last.event == "link":
        reason = _link_failure(target, last)
        if reason is None:
            return Membership("link", frozenset(last.ops or ()), last), None
        return None, reason
    if _is_child(hub, target):
        return Membership("child", CHILD_OPS, None), None
    if reason is None and last is not None and last.event == "stop":
        reason = "台帳の最後の行が stop で、子の条件も満たさない"
    return None, reason or "台帳に無く、子の条件も満たさない"


def membership(
    hub: Hub, target: TerminalView, last: LedgerEvent | None
) -> Membership | None:
    return _judge(hub, target, last)[0]


def exclusion(hub: Hub, target: TerminalView, last: LedgerEvent | None) -> str | None:
    return _judge(hub, target, last)[1]


def _member(
    address: str,
    name: str,
    view: TerminalView | None,
    source: str,
    ops: Iterable[str],
) -> dict[str, Any]:
    return {
        "address": address,
        "name": name,
        "role": None if view is None else view.labels.get(ROLE),
        "machine": address.split("/", 1)[0] if is_remote(address) else None,
        "ops": sorted(ops),
        "source": source,
        "state": "unknown" if view is None else view.state,
    }


def list_members(
    hub: Hub,
    last: Mapping[str, LedgerEvent],
    views: Mapping[str, TerminalView | None],
    children: Sequence[TerminalView],
) -> list[dict[str, Any]]:
    out = [_member(hub.address, "hub", views.get(hub.address), "self", GUARDED_OPS)]
    for address, ev in last.items():
        if ev.event == "stop" or address == hub.address:
            continue
        view = views.get(address)
        if view is None:
            # hc get に失敗した宛先。自分の今の記録と link だけを載せ、状態は分からない
            source = ev.event
            if source != "link" and not (
                ev.hub == hub.address and not_before(parse_ts(ev.ts), hub.since_ms)
            ):
                continue
            ops = (ev.ops or ()) if source == "link" else GUARDED_OPS
            out.append(_member(address, ev.name, None, source, tuple(ops)))
            continue
        found = membership(hub, view, ev)
        if found is not None:
            out.append(_member(address, ev.name, view, found.source, tuple(found.ops)))
    listed = {m["address"] for m in out}
    out.extend(
        _member(c.address, c.address, c, "child", CHILD_OPS)
        for c in children
        if c.address not in listed
    )
    return out
