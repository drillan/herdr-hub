import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any, Literal, cast

EVENTS = ("spawn", "stop", "adopt", "link")
APPEND_EVENTS = ("spawn", "stop", "adopt")
LINK_OPS: frozenset[str] = frozenset({"send", "read", "wait"})
LINK_ONLY_FIELDS = ("ops", "created_ms")
APPEND_MODE = 0o644


class LedgerError(Exception):
    pass


@dataclass(frozen=True)
class LedgerEvent:
    ts: str
    lane: str
    name: str
    address: str
    event: Literal["spawn", "stop", "adopt", "link"]
    hub: str
    preset: str | None
    command: tuple[str, ...] | None
    template: str | None
    brief: str | None
    ops: tuple[str, ...] | None = None
    created_ms: int | None = None

    def __post_init__(self) -> None:
        if self.event == "link":
            if self.ops is None or self.created_ms is None:
                msg = "link には ops と created_ms が要る"
                raise LedgerError(msg)
            if not self.ops or not set(self.ops) <= LINK_OPS:
                msg = f"ops は {sorted(LINK_OPS)} の空でない部分集合（{self.ops!r}）"
                raise LedgerError(msg)
        elif self.ops is not None or self.created_ms is not None:
            msg = "ops と created_ms は link の行だけが持つ"
            raise LedgerError(msg)
        if self.command is not None and self.template is not None:
            msg = "command と template は同時に持てない"
            raise LedgerError(msg)
        if self.event == "spawn" and self.command is None and self.template is None:
            msg = "spawn には command か template のどちらかが要る"
            raise LedgerError(msg)


def event_dict(ev: LedgerEvent) -> dict[str, Any]:
    row = asdict(ev)
    for key in LINK_ONLY_FIELDS:
        if row[key] is None:
            del row[key]
    return row


def append_event(path: Path, ev: LedgerEvent) -> None:
    # 複数レーンの hub が同時に追記する。1 行を 1 回の write で書かないと行が混ざる
    data = (json.dumps(event_dict(ev), ensure_ascii=False) + "\n").encode("utf-8")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, APPEND_MODE)
    except OSError as e:
        msg = f"台帳を開けない: {path}（{e.strerror}）"
        raise LedgerError(msg) from e
    try:
        written = os.write(fd, data)
    except OSError as e:
        msg = f"台帳へ追記できない: {path}（{e.strerror}）"
        raise LedgerError(msg) from e
    finally:
        os.close(fd)
    if written != len(data):
        msg = f"台帳への追記が途中で止まった: {path}（{written}/{len(data)} バイト）"
        raise LedgerError(msg)


def _optional_str(row: dict[str, Any], key: str) -> str | None:
    value = row[key]
    if value is not None and not isinstance(value, str):
        msg = f"{key} は文字列か null"
        raise ValueError(msg)
    return value


def _required_str(row: dict[str, Any], key: str) -> str:
    value = row[key]
    if not isinstance(value, str):
        msg = f"{key} は文字列"
        raise ValueError(msg)  # noqa: TRY004
    return value


def _command(row: dict[str, Any]) -> tuple[str, ...] | None:
    value = row["command"]
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(c, str) for c in value):
        msg = "command は文字列のリストか null"
        raise ValueError(msg)
    return tuple(cast("list[str]", value))


def _ops(row: dict[str, Any]) -> tuple[str, ...] | None:
    if "ops" not in row:
        return None
    value = row["ops"]
    if not isinstance(value, list) or not all(isinstance(o, str) for o in value):
        msg = "ops は文字列のリスト"
        raise ValueError(msg)
    return tuple(cast("list[str]", value))


def _created_ms(row: dict[str, Any]) -> int | None:
    if "created_ms" not in row:
        return None
    value = row["created_ms"]
    if not isinstance(value, int) or isinstance(value, bool):
        msg = "created_ms は整数"
        raise ValueError(msg)  # noqa: TRY004
    return value


def _parse(line: str) -> LedgerEvent:
    row = json.loads(line)
    if not isinstance(row, dict):
        msg = "JSON オブジェクトではない"
        raise TypeError(msg)
    row = cast("dict[str, Any]", row)
    required = {f.name for f in fields(LedgerEvent)} - set(LINK_ONLY_FIELDS)
    allowed = required | set(LINK_ONLY_FIELDS)
    if not required <= set(row) or not set(row) <= allowed:
        diff = sorted((set(row) ^ required) - set(LINK_ONLY_FIELDS))
        msg = f"項目が一致しない（過不足: {diff}）"
        raise ValueError(msg)
    event = row.get("event")
    if event not in EVENTS:
        msg = f"event は {'・'.join(EVENTS)} のいずれか（{event!r}）"
        raise ValueError(msg)
    return LedgerEvent(
        ts=_required_str(row, "ts"),
        lane=_required_str(row, "lane"),
        name=_required_str(row, "name"),
        address=_required_str(row, "address"),
        event=event,
        hub=_required_str(row, "hub"),
        preset=_optional_str(row, "preset"),
        command=_command(row),
        template=_optional_str(row, "template"),
        brief=_optional_str(row, "brief"),
        ops=_ops(row),
        created_ms=_created_ms(row),
    )


def read_events(path: Path) -> list[LedgerEvent]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as e:
        msg = f"台帳を読めない: {path}（{e.strerror}）"
        raise LedgerError(msg) from e
    except UnicodeDecodeError as e:
        msg = f"台帳が UTF-8 ではない: {path}（{e}）"
        raise LedgerError(msg) from e
    if text == "":
        return []
    # splitlines は JSON 内に生で出る U+2028 などでも割ってしまう
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    events: list[LedgerEvent] = []
    for number, line in enumerate(lines, start=1):
        try:
            events.append(_parse(line))
        except (ValueError, TypeError, KeyError, LedgerError) as e:
            msg = f"台帳 {path} の {number} 行目が不正: {e!r}"
            raise LedgerError(msg) from e
    return events
