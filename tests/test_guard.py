import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fake_hc import make_fake_hc, run_cli
from hc_hub_lib.guard import (
    GUARDED_OPS,
    GuardError,
    check_hub,
    check_own_terminal,
    check_placement_tab,
    check_worker,
)
from hc_hub_lib.ledger import LedgerEvent, event_dict
from hc_hub_lib.members import SINCE, Hub, TerminalView

if TYPE_CHECKING:
    import subprocess

L = "hc-hub.lane"
R = "hc-hub.role"
SINCE_MS = 1_000_000_000_000
HUB = Hub(address="t1", lane="be", since_ms=SINCE_MS)
TS_PLUS_10 = "2001-09-09T01:46:50+00:00"
TS_MINUS_10 = "2001-09-09T01:46:30+00:00"


def test_placement_tab_requires_space_label() -> None:
    assert check_placement_tab({"herdr.space": "sp1"}) == "sp1"
    with pytest.raises(GuardError, match=r"herdr\.space"):
        check_placement_tab({L: "be"})


def test_cli_space_prints_value_or_exits_2(tmp_path: Path) -> None:
    hc = make_fake_hc(
        tmp_path,
        {"t5": {"labels": {"herdr.space": "sp1"}}, "t6": {"labels": {L: "be"}}},
        [],
    )
    ok = run_cli("space", "--hc", str(hc), env_extra={"HC_TERMINAL_ID": "t5"})
    assert ok.returncode == 0, ok.stderr
    assert ok.stdout.strip() == "sp1"
    ng = run_cli("space", "--hc", str(hc), env_extra={"HC_TERMINAL_ID": "t6"})
    assert ng.returncode == 2
    assert "herdr.space" in ng.stderr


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
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        "".join(json.dumps(event_dict(e), ensure_ascii=False) + "\n" for e in events)
    )
    return path


def guard(
    hc: Path, roster: Path | None, op: str, target: str
) -> "subprocess.CompletedProcess[str]":
    args = ["guard", "--op", op, "--hc", str(hc)]
    if roster is not None:
        args += ["--roster", str(roster)]
    return run_cli(*args, target, env_extra={"HC_TERMINAL_ID": "t5"})


HUB_LABELS = {L: "be", R: "hub", SINCE: str(SINCE_MS)}


def test_cli_guard_hub_reads_ledger(tmp_path: Path) -> None:
    # t8 は台帳にある。t9 はラベルだけ同じレーン
    spawned = row("t8", hub="t5", ts=TS_PLUS_10)
    roster = make_roster(tmp_path, [spawned])
    hc = make_fake_hc(
        tmp_path,
        {
            "t5": {"labels": HUB_LABELS},
            "t8": {"labels": {L: "be", R: "impl"}, "created_ms": SINCE_MS + 9_000},
            "t9": {"labels": {L: "be", R: "impl"}, "created_ms": SINCE_MS + 9_000},
        },
        [],
    )
    ok = guard(hc, roster, "kill", "t8")
    assert ok.returncode == 0, ok.stderr
    ng = guard(hc, roster, "kill", "t9")
    assert ng.returncode == 2
    assert ng.stderr.startswith("hc-hub:")


def test_cli_guard_worker_uses_labels(tmp_path: Path) -> None:
    # roster が無くてもラベルで判断する
    hc = make_fake_hc(
        tmp_path,
        {
            "t5": {"labels": {L: "be", R: "impl"}},
            "t8": {"labels": {L: "be", R: "impl"}},
            "t9": {"labels": {L: "fe", R: "impl"}},
        },
        [],
    )
    missing = tmp_path / "none.yml"
    ok = guard(hc, missing, "send", "t8")
    assert ok.returncode == 0, ok.stderr
    ng = guard(hc, missing, "send", "t9")
    assert ng.returncode == 2
    assert ng.stderr.startswith("hc-hub:")


def test_cli_guard_hub_without_since_is_error(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    hc = make_fake_hc(
        tmp_path,
        {"t5": {"labels": {L: "be", R: "hub"}}, "t8": {"labels": {L: "be"}}},
        [],
    )
    p = guard(hc, roster, "send", "t8")
    assert p.returncode == 2
    assert "hc-hub start" in p.stderr


def test_cli_guard_unreachable_target_is_error(tmp_path: Path) -> None:
    roster = make_roster(tmp_path, [])
    hc = make_fake_hc(tmp_path, {"t5": {"labels": HUB_LABELS}}, [])
    p = guard(hc, roster, "send", "t404")
    assert p.returncode == 2
    assert "fake: get t404 --json" in p.stderr


def test_cli_guard_without_terminal_id(tmp_path: Path) -> None:
    hc = make_fake_hc(tmp_path, {}, [])
    p = run_cli("guard", "--op", "send", "--hc", str(hc), "t9")
    assert p.returncode == 2
    assert "HC_TERMINAL_ID" in p.stderr


def test_keep_is_guarded() -> None:
    assert "keep" in GUARDED_OPS
    check_hub("keep", HUB, view(), row("t7"))
    with pytest.raises(GuardError):
        check_hub("keep", HUB, view(labels={L: "fe", R: "impl"}), None)
    with pytest.raises(GuardError):
        check_worker("keep", {L: "be", R: "impl"}, view(labels={L: "fe", R: "impl"}))


def test_own_terminal_without_role_or_as_hub_passes() -> None:
    check_own_terminal("t5", {}, [])
    check_own_terminal("t5", {"hc-hub.lane": "be", "hc-hub.role": "hub"}, [])


def test_own_terminal_with_worker_role_is_refused() -> None:
    # 再起動の後、hub のセッションが worker の端末で再開した（2026-11-11 に実測）
    labels = {"hc-hub.lane": "be", "hc-hub.role": "impl"}
    with pytest.raises(GuardError, match="worker の端末"):
        check_own_terminal("t15", labels, [])


def test_own_session_on_other_terminal_is_refused() -> None:
    with pytest.raises(GuardError, match="t1"):
        check_own_terminal("t15", {}, ["t1"])


def view(
    address: str = "t7",
    *,
    state: str = "live",
    created_ms: int = SINCE_MS + 9_000,
    labels: dict[str, str] | None = None,
    parent: str | None = None,
) -> TerminalView:
    return TerminalView(
        address=address,
        state=state,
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
    ops: tuple[str, ...] | None = None,
    created_ms: int | None = None,
) -> LedgerEvent:
    return LedgerEvent(
        ts=ts,
        lane="be",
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


def passes(op: str, target: TerminalView, last: LedgerEvent | None) -> bool:
    try:
        check_hub(op, HUB, target, last)
    except GuardError:
        return False
    return True


def test_hub_spawned_worker_every_op() -> None:
    for op in GUARDED_OPS:
        check_hub(op, HUB, view(), row("t7"))


def test_hub_unguarded_op_refused() -> None:
    with pytest.raises(GuardError, match="ガード対象外"):
        check_hub("nope", HUB, view(), row("t7"))


def test_hub_child_only_limited_ops() -> None:
    child = view(parent="t1")
    for op in ("read", "keys", "send", "wait"):
        check_hub(op, HUB, child, None)
    for op in ("kill", "rm", "label"):
        with pytest.raises(GuardError):
            check_hub(op, HUB, child, None)


def test_hub_link_only_recorded_ops() -> None:
    target = view("t9", labels={L: "fe", R: "hub"}, created_ms=5)
    last = row("t9", "link", ops=("send",), created_ms=5)
    check_hub("send", HUB, target, last)
    for op in ("read", "keys", "kill"):
        with pytest.raises(GuardError, match="許されていない"):
            check_hub(op, HUB, target, last)


def test_hub_dead_member_only_rm() -> None:
    dead = view(state="ended")
    check_hub("rm", HUB, dead, row("t7"))
    for op in GUARDED_OPS - {"rm"}:
        with pytest.raises(GuardError):
            check_hub(op, HUB, dead, row("t7"))


def test_hub_cleanup_after_stop_allows_rm_only() -> None:
    dead = view(state="ended")
    last = row("t7", "stop")
    check_hub("rm", HUB, dead, last)
    with pytest.raises(GuardError):
        check_hub("kill", HUB, dead, last)
    assert not passes("rm", view(), last)


def test_hub_cleanup_after_predecessors_stop() -> None:
    check_hub("rm", HUB, view(state="ended"), row("t7", "stop", hub="t0"))


def test_cross_lane_hub_send_requires_different_lane() -> None:
    other = view("t9", labels={L: "fe", R: "hub"})
    check_hub("send", HUB, other, None)
    same = view("t9", labels={L: "be", R: "hub"})
    with pytest.raises(GuardError):
        check_hub("send", HUB, same, None)
    with pytest.raises(GuardError):
        check_hub("read", HUB, other, None)


def test_cross_lane_hub_send_same_machine_only() -> None:
    with pytest.raises(GuardError):
        check_hub("send", HUB, view("roger/t9", labels={L: "fe", R: "hub"}), None)


def test_stopped_target_reason_says_stop() -> None:
    stop = LedgerEvent(
        ts="2026-12-05T00:00:00.000+00:00",
        lane="be",
        name="w",
        address="t7",
        event="stop",
        hub="t5",
        preset=None,
        command=None,
        template=None,
        brief=None,
    )
    with pytest.raises(GuardError, match="最後の行が stop"):
        check_hub("send", HUB, view(), stop)


def test_label_only_target_is_refused_for_hub() -> None:
    with pytest.raises(GuardError, match="台帳に無く"):
        check_hub("send", HUB, view(), None)


def test_predecessor_worker_needs_adopt_before_kill() -> None:
    target = view(created_ms=SINCE_MS - 20_000)
    spawned = row("t7", ts=TS_MINUS_10, hub="t0")
    with pytest.raises(GuardError, match="adopt"):
        check_hub("kill", HUB, target, spawned)
    check_hub("kill", HUB, target, row("t7", "adopt", ts=TS_PLUS_10))


def test_remote_target_never_passes_label_rules() -> None:
    t = view(
        "roger/t5",
        labels={L: "be", R: "hub"},
        parent="t1",
        created_ms=HUB.since_ms + 1,
    )
    with pytest.raises(GuardError):
        check_worker("send", {L: "be", R: "impl"}, t)
    with pytest.raises(GuardError):
        check_hub("send", HUB, t, None)


def test_remote_stopped_target_never_passes_cleanup() -> None:
    t = view("roger/t9", state="ended", labels={L: "fe", R: "hub"})
    with pytest.raises(GuardError):
        check_hub("rm", HUB, t, row("roger/t9", "stop"))


def test_worker_same_lane_still_passes() -> None:
    for op in GUARDED_OPS:
        check_worker(op, {L: "be", R: "impl"}, view())


def test_worker_unlabeled_target_refused() -> None:
    with pytest.raises(GuardError, match="ラベル"):
        check_worker("send", {L: "be", R: "impl"}, view(labels={}))


@pytest.mark.parametrize("self_labels", [{}, {L: "be"}])
def test_worker_self_without_lane_or_role_refused(
    self_labels: dict[str, str],
) -> None:
    with pytest.raises(GuardError, match="hc-hub start"):
        check_worker("send", self_labels, view())


def test_worker_unknown_op_refused() -> None:
    with pytest.raises(GuardError, match="exec"):
        check_worker("exec", {L: "be", R: "impl"}, view())


def test_worker_other_lane_refused() -> None:
    other = view(labels={L: "fe", R: "hub"})
    with pytest.raises(GuardError):
        check_worker("send", {L: "be", R: "impl"}, other)
    with pytest.raises(GuardError):
        check_worker("send", {L: "be", R: "hub"}, other)


def test_hub_cleanup_after_stop_requires_same_terminal() -> None:
    last = row("t7", "stop")
    late = view(state="ended", created_ms=SINCE_MS + 60_000)
    assert not passes("rm", late, last)
    other_lane = view(state="ended", labels={L: "fe", R: "impl"})
    assert not passes("rm", other_lane, last)
    assert passes("rm", view(state="ended"), last)
