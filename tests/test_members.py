import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fake_hc import make_fake_hc, run_cli
from hc_hub_lib.guard import GUARDED_OPS, GuardError
from hc_hub_lib.ledger import LedgerError, LedgerEvent, event_dict
from hc_hub_lib.members import (
    CHILD_OPS,
    Hub,
    TerminalView,
    created_before,
    exclusion,
    hub_of,
    last_events,
    list_members,
    membership,
    not_before,
    parse_ts,
    terminal_view,
)

if TYPE_CHECKING:
    import subprocess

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


def link_row(address: str = "roger/t9k", event: str = "link") -> LedgerEvent:
    return LedgerEvent(
        ts=TS_PLUS_10,
        lane="be",
        name="rg",
        address=address,
        event=event,  # type: ignore[arg-type]
        hub="t1",
        preset=None,
        command=None,
        template=None,
        brief=None,
        ops=("read", "send") if event == "link" else None,
        created_ms=42 if event == "link" else None,
    )


def test_list_members_marks_unknown_and_children() -> None:
    last = {"roger/t9k": link_row()}
    child = view("t3", labels={L: "be", R: "impl"}, parent="t1")
    got = list_members(HUB, last, {"roger/t9k": None}, [child])
    by_addr = {m["address"]: m for m in got}
    assert by_addr["t1"]["source"] == "self"
    link = by_addr["roger/t9k"]
    assert link["state"] == "unknown"
    assert link["source"] == "link"
    assert link["ops"] == ["read", "send"]
    assert link["name"] == "rg"
    assert link["machine"] == "roger"
    assert by_addr["t3"]["source"] == "child"
    assert by_addr["t3"]["ops"] == sorted(CHILD_OPS)
    assert by_addr["t3"]["role"] == "impl"


def test_list_members_unreadable_row_lists_only_own_current_rows() -> None:
    last = {
        "t7": spawn("t7"),
        "t8": spawn("t8", hub="t0"),
        "t9": spawn("t9", ts="2001-09-09T01:46:39+00:00"),
        "roger/t9k": link_row(),
    }
    views: dict[str, TerminalView | None] = dict.fromkeys(last)
    got = list_members(HUB, last, views, [])
    assert sorted(m["address"] for m in got) == ["roger/t9k", "t1", "t7"]


def test_remote_address_in_spawn_row_gives_no_membership() -> None:
    t = view("roger/t7")
    assert membership(HUB, t, spawn("roger/t7")) is None
    assert membership(HUB, t, row("roger/t7", "adopt")) is None
    assert "別のマシン" in (exclusion(HUB, t, spawn("roger/t7")) or "")


def test_list_members_skips_stopped() -> None:
    last = {"roger/t9k": link_row(event="stop")}
    got = list_members(HUB, last, {}, [])
    assert [m["address"] for m in got] == ["t1"]


HUB_LABELS = {L: "be", R: "hub", "hc-hub.since": str(SINCE_MS)}
REMOTE = {"labels": {L: "ubuntu", R: "hub"}, "created_ms": 42}


def make_roster(tmp_path: Path, events: list[LedgerEvent]) -> Path:
    path = tmp_path / ".hc-hub.yml"
    path.write_text(
        json.dumps(
            {
                "presets": {"impl": {"role": "実装", "command": ["claude"]}},
                "defaults": {"approval": "auto"},
                "ledger": "ledger.jsonl",
                "lanes": {"be": {}, "fe": {}},
            }
        )
    )
    (tmp_path / "ledger.jsonl").write_text(
        "".join(json.dumps(event_dict(e), ensure_ascii=False) + "\n" for e in events)
    )
    return path


def hub_cli(hc: Path, roster: Path, *args: str) -> "subprocess.CompletedProcess[str]":
    return run_cli(
        *args,
        "--roster",
        str(roster),
        "--hc",
        str(hc),
        env_extra={"HC_TERMINAL_ID": "t5"},
    )


def ledger_rows(tmp_path: Path) -> list[dict[str, object]]:
    text = (tmp_path / "ledger.jsonl").read_text()
    return [json.loads(line) for line in text.splitlines()]


def fake(tmp_path: Path, extra: dict[str, dict[str, object]] | None = None) -> Path:
    terminals: dict[str, dict[str, object]] = {
        "t5": {"labels": HUB_LABELS},
        "t8": {"labels": {L: "be", R: "impl"}, "created_ms": SINCE_MS + 9_000},
        "roger/t9k": {
            "labels": {L: "ubuntu", R: "hub"},
            "created_ms": 42,
        },
        "roger/t9z": {"labels": {L: "ubuntu", R: "impl"}, "created_ms": 42},
    }
    terminals.update(extra or {})
    return make_fake_hc(tmp_path, terminals, [])


def link(
    hc: Path, roster: Path, target: str = "roger/t9k", *extra: str
) -> "subprocess.CompletedProcess[str]":
    args = extra or ("--ops", "send,read", "--name", "rg")
    return hub_cli(hc, roster, "link", target, *args)


def test_cli_link_writes_row_with_created_ms(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    p = link(fake(tmp_path), roster)
    assert p.returncode == 0, p.stderr
    last = ledger_rows(tmp_path)[-1]
    assert last["event"] == "link"
    assert last["ops"] == ["read", "send"]
    assert last["created_ms"] == 42
    assert last["address"] == "roger/t9k"
    assert last["name"] == "rg"
    assert last["hub"] == "t5"
    assert last["lane"] == "be"
    assert json.loads(p.stdout) == last


def test_cli_link_refuses_local_target(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    p = link(fake(tmp_path), roster, "t8")
    assert p.returncode == 2
    assert "別のマシン" in p.stderr
    assert ledger_rows(tmp_path) == []


def test_cli_link_refuses_non_hub(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    p = link(fake(tmp_path), roster, "roger/t9z")
    assert p.returncode == 2
    assert ledger_rows(tmp_path) == []


def test_cli_link_refuses_dead_target(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    hc = fake(tmp_path, {"roger/t9k": {**REMOTE, "state": "exited"}})
    assert link(hc, roster).returncode == 2


@pytest.mark.parametrize(
    "extra",
    [
        ("--ops", "kill", "--name", "rg"),
        ("--ops", "", "--name", "rg"),
        ("--ops", "send", "--name", "roger/t9k"),
    ],
)
def test_cli_link_refuses_bad_ops_and_name(
    tmp_path: Path, extra: tuple[str, ...]
) -> None:
    roster = make_roster(tmp_path, [])
    p = link(fake(tmp_path), roster, "roger/t9k", *extra)
    assert p.returncode == 2
    assert ledger_rows(tmp_path) == []


def test_cli_link_twice_is_error(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    hc = fake(tmp_path)
    assert link(hc, roster).returncode == 0
    p = link(hc, roster)
    assert p.returncode == 2
    assert len(ledger_rows(tmp_path)) == 1


def test_cli_unlink_requires_link_row(tmp_path: Path) -> None:
    spawned = LedgerEvent(
        ts=TS_PLUS_10,
        lane="be",
        name="w",
        address="t8",
        event="spawn",
        hub="t5",
        preset=None,
        command=("x",),
        template=None,
        brief=None,
    )
    roster = make_roster(tmp_path, [spawned])
    hc = fake(tmp_path)
    assert hub_cli(hc, roster, "unlink", "t8").returncode == 2
    assert link(hc, roster).returncode == 0
    p = hub_cli(hc, roster, "unlink", "roger/t9k")
    assert p.returncode == 0, p.stderr
    last = ledger_rows(tmp_path)[-1]
    assert last["event"] == "stop"
    assert last["name"] == "rg"
    assert last["address"] == "roger/t9k"
    assert hub_cli(hc, roster, "unlink", "roger/t9k").returncode == 2


def test_cli_unlink_works_when_target_unreachable(tmp_path: Path) -> None:
    row_ = link_row()
    row_ = LedgerEvent(**{**row_.__dict__, "hub": "t5"})
    roster = make_roster(tmp_path, [row_])
    hc = make_fake_hc(tmp_path, {"t5": {"labels": HUB_LABELS}}, [])
    p = hub_cli(hc, roster, "unlink", "roger/t9k")
    assert p.returncode == 0, p.stderr
    assert ledger_rows(tmp_path)[-1]["event"] == "stop"


def test_cli_members_lists_self_spawn_link_child(tmp_path: Path) -> None:
    spawned = LedgerEvent(
        ts=TS_PLUS_10,
        lane="be",
        name="w",
        address="t8",
        event="spawn",
        hub="t5",
        preset=None,
        command=("x",),
        template=None,
        brief=None,
    )
    roster = make_roster(tmp_path, [spawned])
    hc = make_fake_hc(
        tmp_path,
        {
            "t5": {"labels": HUB_LABELS},
            "t8": {"labels": {L: "be", R: "impl"}, "created_ms": SINCE_MS + 9_000},
            "t3": {
                "labels": {L: "be", R: "impl"},
                "created_ms": SINCE_MS + 9_000,
                "parent": "t5",
            },
            "roger/t9k": REMOTE,
        },
        [{"address": "t3"}, {"address": "t5"}, {"address": "roger/t9k"}],
    )
    assert link(hc, roster).returncode == 0
    p = hub_cli(hc, roster, "members")
    assert p.returncode == 0, p.stderr
    got = {m["address"]: m for m in json.loads(p.stdout)}
    assert {a: m["source"] for a, m in got.items()} == {
        "t5": "self",
        "t8": "spawn",
        "roger/t9k": "link",
        "t3": "child",
    }
    assert got["roger/t9k"]["state"] == "live"
    assert got["t5"]["state"] == "live"
    assert got["t5"]["role"] == "hub"


def test_cli_members_skips_remote_rows_of_lane_listing(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    hc = make_fake_hc(
        tmp_path,
        {"t5": {"labels": HUB_LABELS}},
        [{"address": "roger/t9k"}],
    )
    p = hub_cli(hc, roster, "members")
    assert p.returncode == 0, p.stderr
    assert [m["address"] for m in json.loads(p.stdout)] == ["t5"]


def test_cli_members_and_sync_survive_vanished_terminals(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    hc = make_fake_hc(
        tmp_path,
        {
            "t5": {"labels": HUB_LABELS},
            "t4": {"labels": {L: "be", R: "impl"}, "created_ms": SINCE_MS + 9_000},
            "t6": {"labels": {L: "be", R: "impl"}, "created_ms": "bad"},
        },
        [{"address": "t4"}, {"address": "gone"}, {"address": "t6"}],
    )
    for cmd in ("members", "sync"):
        p = hub_cli(hc, roster, cmd)
        assert p.returncode == 0, p.stderr


def test_cli_members_bad_row_view_becomes_unknown(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [row("t8", hub="t5", ts=TS_PLUS_10)])
    hc = make_fake_hc(
        tmp_path,
        {"t5": {"labels": HUB_LABELS}, "t8": {"created_ms": "bad"}},
        [],
    )
    for cmd in ("members", "sync"):
        p = hub_cli(hc, roster, cmd)
        assert p.returncode == 0, p.stderr


def test_cli_sync_apply_does_not_stop_unreadable_view(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [row("t8", hub="t5", ts=TS_PLUS_10)])
    hc = make_fake_hc(
        tmp_path,
        {"t5": {"labels": HUB_LABELS}, "t8": {"created_ms": "bad"}},
        [],
    )
    p = hub_cli(hc, roster, "sync", "--apply")
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["applied"] == []
    assert [f["kind"] for f in out["findings"]] == ["unreadable"]
    assert len(ledger_rows(tmp_path)) == 1
