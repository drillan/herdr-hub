import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from hc_hub_lib.guard import HUB_ROLE, LANE, ROLE, SESSION, check_placement_tab
from hc_hub_lib.hc_client import hc_json, run_hc
from hc_hub_lib.members import SINCE, SINCE_SESSION, is_remote
from hc_hub_lib.roster import NAME_PATTERN, Resolved, Roster, RosterError

STATE_DIR = ".hc-hub"
# 起こした直後の worker は herdr-app ls にまだ出ないことがある。値は観察からの見積もり
TAB_LOOKUP_TRIES = 10
TAB_LOOKUP_INTERVAL_SECONDS = 0.5


class SpawnError(Exception):
    pass


def ensure_state_dir(roster: Roster) -> Path:
    # spawn-argv の出力を受ける置き場。台帳に書く前の最初の起動でも要る
    path = roster.path.parent / STATE_DIR
    try:
        path.mkdir(exist_ok=True)
    except OSError as e:
        msg = f"{path} を作れない: {e}"
        raise SpawnError(msg) from e
    return path


def start_hub(  # noqa: PLR0913
    roster: Roster,
    lane: str,
    self_address: str,
    ls_hubs: Sequence[Mapping[str, Any]],
    *,
    now_ms: int,
    self_labels: Mapping[str, str],
    foreground_is_claude: bool,
) -> list[str]:
    if lane not in roster.lanes:
        msg = f"未知のレーン {lane!r}（roster: {roster.path}）"
        raise RosterError(msg)
    others = [
        h["address"]
        for h in ls_hubs
        if h.get("state") == "live"
        and h.get("address") != self_address
        and not is_remote(str(h.get("address")))
    ]
    if others:
        msg = f"レーン {lane} にはすでに live な hub がいる: {', '.join(others)}"
        raise SpawnError(msg)
    session = self_labels.get(SESSION, "")
    since = str(now_ms)
    if foreground_is_claude:
        since = _kept_since(self_labels, lane, session) or since
    labels = [f"{LANE}={lane}", f"{ROLE}=hub", f"{SINCE}={since}"]
    if session:
        # 空の値のラベルは付けない。claude.session が無ければ since は保たれない
        labels.append(f"{SINCE_SESSION}={session}")
    return labels


def _kept_since(self_labels: Mapping[str, str], lane: str, session: str) -> str | None:
    # 同じレーン・同じセッションの打ち直し（restore を含む）は since を保つ。
    # 後任は端末が同じでもセッションが違うので、新しい since になる。
    # claude.session は消えないので、前面が Claude でない後任は呼び出し側で除く
    since = self_labels.get(SINCE)
    if (
        since is not None
        and since.isdecimal()
        and session
        and self_labels.get(LANE) == lane
        and self_labels.get(SINCE_SESSION) == session
    ):
        return since
    return None


def foreground_is_claude(terminal: Mapping[str, Any]) -> bool:
    # foreground は端末の起動直後に null になりうる。null・欠落は claude でない
    fg = terminal.get("foreground")
    return isinstance(fg, dict) and fg.get("name") == "claude"


def require_lane_hub(self_labels: Mapping[str, str], lane: str) -> None:
    if LANE not in self_labels or ROLE not in self_labels:
        msg = f"自分に {LANE} か {ROLE} が無い。先に hc-hub start を実行する"
        raise SpawnError(msg)
    if self_labels[ROLE] != HUB_ROLE:
        msg = (
            f"自分の {ROLE} が {HUB_ROLE} でない（{self_labels[ROLE]!r}）。"
            "hub だけが操作できる（先に hc-hub start）"
        )
        raise SpawnError(msg)
    if self_labels[LANE] != lane:
        msg = (
            f"自分のレーンは {self_labels[LANE]!r} で、{lane!r} ではない。"
            "自分のレーンでしか起動・記録できない"
        )
        raise SpawnError(msg)


def spawn_argv(  # noqa: PLR0913, PLR0917
    resolved: Resolved,
    lane: str,
    name: str,
    task: str,
    self_labels: Mapping[str, str],
    brief: str | None,
    *,
    role: str,
    cwd: Path,
) -> list[str]:
    require_lane_hub(self_labels, lane)
    if not cwd.is_absolute():
        msg = f"cwd {str(cwd)!r} は絶対パスでなければならない"
        raise SpawnError(msg)
    if not cwd.is_dir():
        msg = f"cwd {str(cwd)!r} は存在するディレクトリでない"
        raise SpawnError(msg)
    if not NAME_PATTERN.fullmatch(name):
        msg = f"名前 {name!r} は不正。1〜32 文字の a-z 0-9 - _ に限る"
        raise SpawnError(msg)
    if not NAME_PATTERN.fullmatch(role):
        msg = f"role {role!r} は不正。1〜32 文字の a-z 0-9 - _ に限る"
        raise SpawnError(msg)
    if role == HUB_ROLE:
        msg = f"role {HUB_ROLE!r} は hub 専用の予約語で、worker には使えない"
        raise SpawnError(msg)
    argv = [
        "run",
        "--bg",
        "--json",
        "--outlive-parent",
        "--name",
        name,
        "--cwd",
        str(cwd),
        "--label",
        f"{LANE}={lane}",
        "--label",
        f"{ROLE}={role}",
    ]
    if brief is not None:
        argv += ["--label", f"hc-hub.brief={brief}"]
    if resolved.placement == "tab":
        argv += ["--label", f"herdr.space={check_placement_tab(self_labels)}"]
    # task が `-` で始まってもオプションとして読まれないよう、どちらも `--` の後に置く
    if resolved.command is not None:
        return [*argv, "--", *resolved.command, task]
    if resolved.template is not None:
        return [*argv, "--", resolved.template, task]
    msg = "起動方法（command も template）が無い"
    raise SpawnError(msg)


def _items(value: object, where: str) -> list[Mapping[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        msg = f"herdr-app ls の {where} がオブジェクトの配列ではない"
        raise SpawnError(msg)
    return value


def find_tab(payload: Mapping[str, Any], address: str) -> str | None:
    hits: list[str] = []
    for space in _items(payload.get("spaces"), "spaces"):
        for tab in _items(space.get("tabs"), "tabs"):
            terminals = _items(tab.get("terminals"), "terminals")
            if any(t.get("terminal") == address for t in terminals):
                tab_id = tab.get("id")
                if not isinstance(tab_id, str) or not tab_id:
                    msg = f"herdr-app ls の tab に文字列の id が無い: {tab!r}"
                    raise SpawnError(msg)
                hits.append(tab_id)
    if len(hits) > 1:
        msg = f"{address} を含む tab が 2 つ以上ある: {hits}"
        raise SpawnError(msg)
    return hits[0] if hits else None


def name_tab(herdr_app: str, address: str, name: str) -> str:
    for attempt in range(TAB_LOOKUP_TRIES):
        tab = find_tab(hc_json(herdr_app, ["ls"]), address)
        if tab is not None:
            run_hc(herdr_app, ["do", "tab.rename", "--id", tab, "--name", name])
            return tab
        if attempt + 1 < TAB_LOOKUP_TRIES:
            time.sleep(TAB_LOOKUP_INTERVAL_SECONDS)
    waited = TAB_LOOKUP_TRIES * TAB_LOOKUP_INTERVAL_SECONDS
    msg = f"herdr-app ls に {address} を含む tab が {waited:g} 秒待っても出ない"
    raise SpawnError(msg)
