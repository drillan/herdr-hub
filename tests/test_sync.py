import json
from pathlib import Path

from fake_hc import make_fake_hc
from hc_hub_lib.ledger import LedgerEvent
from hc_hub_lib.members import Hub, TerminalView
from hc_hub_lib.sync import find_drift
from test_members import (
    HUB_LABELS,
    REMOTE,
    SINCE_MS,
    hub_cli,
    ledger_rows,
    link_row,
    make_roster,
    row,
    view,
)

L = "hc-hub.lane"
R = "hc-hub.role"
HUB = Hub(address="t1", lane="be", since_ms=SINCE_MS)
OLD_TS = "2001-09-09T01:46:39+00:00"  # since より前


def dead(address: str = "t7") -> TerminalView:
    return TerminalView(address, "exited", {L: "be", R: "impl"}, None, SINCE_MS + 9_000)


def kinds(found: list) -> list[tuple[str, str]]:  # type: ignore[type-arg]
    return [(f.kind, f.address) for f in found]


def test_ended_when_view_missing_or_not_live() -> None:
    last = {"t7": row("t7"), "t8": row("t8", "adopt")}
    found = find_drift(HUB, last, {"t7": None, "t8": dead("t8")}, [])
    assert kinds(found) == [("ended", "t7"), ("ended", "t8")]
    assert found[0].next == "hc-hub sync --apply"
    assert found[0].name == "w"


def test_live_current_member_has_no_finding() -> None:
    assert find_drift(HUB, {"t7": row("t7")}, {"t7": view()}, [view()]) == []


def test_replaced_when_terminal_created_after_row() -> None:
    late = view(created_ms=SINCE_MS + 60_000)
    found = find_drift(HUB, {"t7": row("t7")}, {"t7": late}, [late])
    assert kinds(found) == [("replaced", "t7")]


def test_unadopted_for_predecessor_and_pre_since_rows() -> None:
    last = {"t7": row("t7", hub="t0"), "t8": row("t8", ts=OLD_TS)}
    views: dict[str, TerminalView | None] = {"t7": view(), "t8": view("t8")}
    found = find_drift(HUB, last, views, [])
    assert kinds(found) == [("unadopted", "t7"), ("unadopted", "t8")]
    assert "adopt" in found[0].next


def test_unadopted_not_live_is_not_ended() -> None:
    found = find_drift(HUB, {"t7": row("t7", hub="t0")}, {"t7": dead()}, [])
    assert kinds(found) == [("unadopted", "t7")]
    assert "live でない" in found[0].detail


def test_unlisted_lane_terminal_but_not_children_or_members() -> None:
    child = view("t3", parent="t1")
    stray = view("t4")
    member = view("t7")
    found = find_drift(HUB, {"t7": row("t7")}, {"t7": member}, [child, stray, member])
    assert kinds(found) == [("unlisted", "t4")]


def test_unlisted_when_last_row_is_stop() -> None:
    stopped = row("t7", "stop")
    found = find_drift(HUB, {"t7": stopped}, {}, [view()])
    assert kinds(found) == [("unlisted", "t7")]


def test_link_unreachable_variants() -> None:
    def remote(**kw: object) -> TerminalView:
        base = {
            "address": "roger/t9k",
            "state": "live",
            "labels": {R: "hub"},
            "parent": None,
            "created_ms": 42,
        }
        return TerminalView(**{**base, **kw})  # type: ignore[arg-type]

    last = {"roger/t9k": link_row()}
    assert find_drift(HUB, last, {"roger/t9k": remote()}, []) == []
    for bad in (
        None,
        remote(state="exited"),
        remote(labels={R: "impl"}),
        remote(created_ms=43),
    ):
        found = find_drift(HUB, last, {"roger/t9k": bad}, [])
        assert kinds(found) == [("link_unreachable", "roger/t9k")]
        assert "unlink" in found[0].next


def spawned(address: str, name: str = "w") -> LedgerEvent:
    e = row(address, "spawn", hub="t5")
    return LedgerEvent(**{**e.__dict__, "name": name})


def test_cli_sync_apply_writes_stop_only_for_ended(tmp_path: Path) -> None:
    rows = [
        spawned("t8", "gone"),
        spawned("t9", "alive"),
        link_row("roger/t9k"),
    ]
    rows[2] = LedgerEvent(**{**rows[2].__dict__, "hub": "t5"})
    roster = make_roster(tmp_path, rows)
    hc = make_fake_hc(
        tmp_path,
        {
            "t5": {"labels": HUB_LABELS},
            "t9": {"labels": {L: "be", R: "impl"}, "created_ms": SINCE_MS + 9_000},
        },
        [{"address": "t9"}, {"address": "t5"}],
    )
    p = hub_cli(hc, roster, "sync")
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert out["applied"] == []
    assert [(f["kind"], f["address"]) for f in out["findings"]] == [
        ("ended", "t8"),
        ("link_unreachable", "roger/t9k"),
    ]
    assert len(ledger_rows(tmp_path)) == 3
    p = hub_cli(hc, roster, "sync", "--apply")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["applied"] == ["t8"]
    rows_now = ledger_rows(tmp_path)
    assert len(rows_now) == 4
    assert rows_now[-1]["event"] == "stop"
    assert rows_now[-1]["name"] == "gone"
    assert rows_now[-1]["address"] == "t8"
    assert rows_now[-1]["hub"] == "t5"


def test_cli_sync_ignores_remote_lane_terminals(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    hc = make_fake_hc(
        tmp_path,
        {"t5": {"labels": HUB_LABELS}, "roger/t9k": REMOTE},
        [{"address": "roger/t9k"}, {"address": "t5"}],
    )
    p = hub_cli(hc, roster, "sync")
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == {"findings": [], "applied": []}


def test_cli_sync_reports_unlisted(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    hc = make_fake_hc(
        tmp_path,
        {
            "t5": {"labels": HUB_LABELS},
            "t4": {"labels": {L: "be", R: "impl"}, "created_ms": SINCE_MS + 9_000},
        },
        [{"address": "t4"}],
    )
    p = hub_cli(hc, roster, "sync")
    out = json.loads(p.stdout)
    assert [(f["kind"], f["address"]) for f in out["findings"]] == [("unlisted", "t4")]


def test_mislabeled_own_live_row_is_reported() -> None:
    wrong = view(labels={L: "fe", R: "impl"})
    found = find_drift(HUB, {"t7": row("t7")}, {"t7": wrong}, [])
    assert kinds(found) == [("mislabeled", "t7")]
    assert "レーン" in found[0].detail
    assert found[0].next != "hc-hub sync --apply"


def test_cli_sync_apply_does_not_stop_mislabeled(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [spawned("t8")])
    hc = make_fake_hc(
        tmp_path,
        {
            "t5": {"labels": HUB_LABELS},
            "t8": {"labels": {L: "fe", R: "impl"}, "created_ms": SINCE_MS + 9_000},
        },
        [],
    )
    p = hub_cli(hc, roster, "sync", "--apply")
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert [(f["kind"], f["address"]) for f in out["findings"]] == [
        ("mislabeled", "t8")
    ]
    assert out["applied"] == []
    assert len(ledger_rows(tmp_path)) == 1


def test_reused_address_finished_is_replaced_not_ended() -> None:
    late = TerminalView("t7", "exited", {L: "be", R: "impl"}, None, SINCE_MS + 60_000)
    found = find_drift(HUB, {"t7": row("t7")}, {"t7": late}, [])
    assert kinds(found) == [("replaced", "t7")]


def test_reused_address_finished_other_lane_is_mislabeled_not_ended() -> None:
    wrong = TerminalView("t7", "exited", {L: "fe", R: "impl"}, None, SINCE_MS + 9_000)
    found = find_drift(HUB, {"t7": row("t7")}, {"t7": wrong}, [])
    assert kinds(found) == [("mislabeled", "t7")]


def test_unadopted_child_row_has_no_none_detail() -> None:
    child = view("t7", parent="t1")
    found = find_drift(HUB, {"t7": row("t7", hub="t0")}, {"t7": child}, [])
    assert all("None" not in f.detail for f in found)
    assert ("unadopted", "t7") not in kinds(found)


def test_unadopted_detail_never_starts_with_none() -> None:
    gone = dead("t7")
    found = find_drift(HUB, {"t7": row("t7", hub="t0", ts=OLD_TS)}, {"t7": gone}, [])
    assert found
    assert not found[0].detail.startswith("None")
