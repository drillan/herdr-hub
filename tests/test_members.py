import pytest
from hc_hub_lib.guard import GUARDED_OPS, GuardError
from hc_hub_lib.ledger import LedgerError, LedgerEvent
from hc_hub_lib.members import (
    CHILD_OPS,
    Hub,
    TerminalView,
    created_before,
    exclusion,
    hub_of,
    last_events,
    membership,
    not_before,
    parse_ts,
    terminal_view,
)

L = "hc-hub.lane"
R = "hc-hub.role"
SINCE_MS = 1_000_000_000_000
HUB = Hub(address="t1", lane="be", since_ms=SINCE_MS)
TS_PLUS_10 = "2001-09-09T01:46:50+00:00"


def view(
    address: str = "t7",
    *,
    created_ms: int = SINCE_MS + 9_000,
    labels: dict[str, str] | None = None,
    parent: str | None = None,
) -> TerminalView:
    return TerminalView(
        address=address,
        state="live",
        labels={L: "be", R: "impl"} if labels is None else labels,
        parent=parent,
        created_ms=created_ms,
    )


def row(  # noqa: PLR0913
    address: str,
    event: str = "spawn",
    *,
    ts: str = TS_PLUS_10,
    hub: str = "t1",
    lane: str = "be",
    ops: tuple[str, ...] | None = None,
    created_ms: int | None = None,
) -> LedgerEvent:
    return LedgerEvent(
        ts=ts,
        lane=lane,
        name="w",
        address=address,
        event=event,  # type: ignore[arg-type]
        hub=hub,
        preset=None,
        command=("x",) if event == "spawn" else None,
        template=None,
        brief=None,
        ops=ops,
        created_ms=created_ms,
    )


def spawn(address: str, **kw: object) -> LedgerEvent:
    return row(address, "spawn", **kw)  # type: ignore[arg-type]


def test_self_gets_every_op() -> None:
    m = membership(HUB, view("t1"), None)
    assert m is not None
    assert m.source == "self"
    assert m.ops == GUARDED_OPS


def test_own_spawn_is_member() -> None:
    m = membership(HUB, view(), spawn("t7"))
    assert m is not None
    assert m.source == "spawn"
    assert m.ops == GUARDED_OPS


def test_identity_same_second_is_same_terminal() -> None:
    t = view(created_ms=1_000_000_010_999)
    m = membership(HUB, t, spawn("t7", ts=TS_PLUS_10))
    assert m is not None
    assert m.source == "spawn"


def test_identity_ms_precision_detects_reassignment_in_same_second() -> None:
    t = view(created_ms=1_000_000_010_800)
    assert membership(HUB, t, spawn("t7", ts="2001-09-09T01:46:50.200+00:00")) is None


def test_newer_terminal_on_same_address_is_not_member() -> None:
    t = view(created_ms=SINCE_MS + 11_000)
    assert membership(HUB, t, spawn("t7")) is None


def test_rows_before_since_need_adopt() -> None:
    t = view(created_ms=SINCE_MS - 2_000)
    assert membership(HUB, t, spawn("t7", ts="2001-09-09T01:46:39+00:00")) is None


def test_other_hubs_spawn_needs_adopt() -> None:
    assert membership(HUB, view(), spawn("t7", hub="t0")) is None
    m = membership(HUB, view(), row("t7", "adopt", hub="t1"))
    assert m is not None
    assert m.source == "adopt"
    assert m.ops == GUARDED_OPS


def test_spawn_with_lane_label_mismatch_is_not_member() -> None:
    t = view(labels={L: "fe", R: "impl"})
    assert membership(HUB, t, spawn("t7")) is None


def test_link_member_gets_recorded_ops() -> None:
    last = row("t9", "link", ops=("send", "read"), created_ms=42)
    t = view("t9", created_ms=42, labels={L: "fe", R: "hub"})
    m = membership(HUB, t, last)
    assert m is not None
    assert m.source == "link"
    assert m.ops == {"send", "read"}


def test_link_requires_same_created_ms_and_hub_role() -> None:
    last = row("t9", "link", ops=("send",), created_ms=42)
    assert membership(HUB, view("t9", created_ms=43, labels={R: "hub"}), last) is None
    assert membership(HUB, view("t9", created_ms=42, labels={}), last) is None


def child(**kw: object) -> TerminalView:
    return view(parent="t1", created_ms=SINCE_MS + 1, **kw)  # type: ignore[arg-type]


def test_child_gets_limited_ops() -> None:
    m = membership(HUB, child(), None)
    assert m is not None
    assert m.source == "child"
    assert m.ops == CHILD_OPS


def test_child_created_before_since_is_not_member() -> None:
    t = view(parent="t1", created_ms=SINCE_MS - 1)
    assert membership(HUB, t, None) is None


def test_remote_child_is_not_member() -> None:
    t = view("roger/t5", parent="t1", created_ms=SINCE_MS + 1)
    assert membership(HUB, t, None) is None


def test_stopped_row_falls_back_to_child_rule() -> None:
    stop = row("t7", "stop")
    m = membership(HUB, child(), stop)
    assert m is not None
    assert m.source == "child"
    assert membership(HUB, view(), stop) is None


def test_terminal_view_rejects_bad_payload() -> None:
    with pytest.raises(GuardError):
        terminal_view({"address": "t1", "state": "live", "created_ms": "1"})
    with pytest.raises(GuardError):
        terminal_view({"address": 1, "state": "live", "created_ms": 1})
    t = terminal_view(
        {"address": "t1", "state": "live", "created_ms": 1, "labels": {L: "be"}}
    )
    assert t.parent is None
    assert t.labels == {L: "be"}


def test_hub_of_requires_since() -> None:
    with pytest.raises(GuardError, match="hc-hub start"):
        hub_of("t1", {L: "be", R: "hub"})
    with pytest.raises(GuardError, match="hc-hub start"):
        hub_of("t1", {L: "be", R: "hub", "hc-hub.since": "x"})
    with pytest.raises(GuardError):
        hub_of("t1", {L: "be", R: "impl", "hc-hub.since": "5"})
    assert hub_of("t1", {L: "be", R: "hub", "hc-hub.since": "5"}) == Hub("t1", "be", 5)


def test_last_events_folds_per_address_and_lane() -> None:
    a1 = spawn("t7")
    a2 = row("t7", "stop")
    b = spawn("t8")
    other = spawn("t9", lane="fe")
    assert last_events([a1, b, a2, other], "be") == {"t7": a2, "t8": b}


def test_parse_ts_formats() -> None:
    old = parse_ts("2026-11-01T10:00:00+00:00")
    assert not old.precise
    new = parse_ts("2026-12-05T10:00:00.123+00:00")
    assert new.precise
    assert new.ms % 1000 == 123
    assert parse_ts("2001-09-09T01:46:50+00:00").ms == 1_000_000_010_000
    with pytest.raises(LedgerError):
        parse_ts("yesterday")


def test_created_before_and_not_before_precision() -> None:
    old = parse_ts(TS_PLUS_10)
    precise = parse_ts("2001-09-09T01:46:50.200+00:00")
    assert created_before(1_000_000_010_999, old)
    assert not created_before(1_000_000_011_000, old)
    assert not created_before(1_000_000_010_201, precise)
    assert not_before(old, 1_000_000_010_500)
    assert not not_before(precise, 1_000_000_010_500)


def test_exclusion_reasons() -> None:
    assert exclusion(HUB, view("t1"), None) is None
    assert exclusion(HUB, view(), spawn("t7")) is None
    assert "前任" in (exclusion(HUB, view(), spawn("t7", hub="t0")) or "")
    old = spawn("t7", ts="2001-09-09T01:46:39+00:00")
    assert "在任の開始より前" in (exclusion(HUB, view(), old) or "")
    late = view(created_ms=SINCE_MS + 11_000)
    assert "別の端末に替わった" in (exclusion(HUB, late, spawn("t7")) or "")
    wrong_lane = view(labels={L: "fe"})
    assert "レーン" in (exclusion(HUB, wrong_lane, spawn("t7")) or "")
    link = row("t9", "link", ops=("send",), created_ms=42)
    assert "created_ms" in (
        exclusion(HUB, view("t9", created_ms=1, labels={R: "hub"}), link) or ""
    )
    assert "hub でない" in (
        exclusion(HUB, view("t9", created_ms=42, labels={}), link) or ""
    )
    assert "子の条件" in (exclusion(HUB, view(), None) or "")


def test_equality_boundaries() -> None:
    precise = parse_ts("2001-09-09T01:46:50.200+00:00")
    assert created_before(precise.ms, precise)
    assert not_before(precise, precise.ms)
    t = view(parent="t1", created_ms=SINCE_MS)
    m = membership(HUB, t, None)
    assert m is not None
    assert m.source == "child"


def test_child_with_other_lane_label_is_not_member() -> None:
    t = view(parent="t1", created_ms=SINCE_MS + 1, labels={L: "fe", R: "impl"})
    assert membership(HUB, t, None) is None


def test_foreign_row_with_malformed_ts_reports_predecessor() -> None:
    assert "前任" in (exclusion(HUB, view(), spawn("t7", hub="t0", ts="bad")) or "")
