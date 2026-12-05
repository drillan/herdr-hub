# hc-hub の仲間の一覧と別のマシンの hub との link 実装計画

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** hc-hub のガードを「台帳に記録した相手だけを通す」形に改め、別のマシンの hub と link で send・read・wait をやりとりできるようにする。`members`・`link`・`unlink`・`sync`・`machines` を足す。

**Architecture:** 判断は純粋関数に寄せる。新しい `hc_hub_lib/members.py` が「`hc get` の結果（`TerminalView`）と台帳の行」から仲間かどうかと許す操作を決め、ガード・`members`・`sync` が同じ関数を使う。CLI（`scripts/hc-hub`）は `hc` を呼んで材料を集め、純粋関数に渡すだけにする。台帳は `link` の行だけ項目を増やし、ほかの行の形は変えない。

**Tech Stack:** Python 3.13（`uv run --script`）、pyyaml、pytest、ruff（select ALL）、mypy strict。テストは `tests/fake_hc.py` の偽物の hc と、CLI を subprocess で打つ形。

**Spec:** `docs/superpowers/specs/2026-12-05-hc-hub-cross-machine-design.md`（実装者は計画と一緒に必ず読む。用語と理由は spec が正）

## Global Constraints

- 検査コマンド：`uv run pytest -q`、`uv run ruff check .`、`uv run ruff format --check .`、`uv run mypy`。各タスクの最後にすべて通す
- 既存の不安定なテスト：`tests/test_detect.py::test_detect_cli_rejects_worker` は全体実行で一度落ち、単独では通った（2026-12-05）。このテストだけが落ちたら単独で打ち直して確かめ、計画の作業のせいにしない
- エラーは既存と同じく例外（`GuardError`・`LedgerError`・`HcError` など）で上げ、CLI は `hc-hub: <理由>` を標準エラーに出して終了コード 2
- エラーの文面は日本語。既存のメッセージの言い回しに合わせる
- 許す操作の集合：`GUARDED_OPS`（send・keys・interrupt・kill・rm・label・put・attach・wait・read・keep）。子に許すのは `{"read", "keys", "send", "wait"}`。link に指定できるのは `{"send", "read", "wait"}`
- 新しいラベル：`hc-hub.since=<ミリ秒の整数>`（`hc-hub start` が付ける）
- 台帳の新しい項目：`ops`（文字列のリスト）と `created_ms`（整数）。どちらも `link` の行だけに書く
- 台帳の `ts` は今後 `datetime.now(UTC).isoformat(timespec="milliseconds")` で書く（今は seconds。古い行の seconds の値も読めること）。比較は、ミリ秒の行はミリ秒で、秒の行だけ秒に切り捨てて行う
- 宛先は `hc get <t> --json` が返す `address` に正規化して照合する。別のマシンの宛先は `/` を含む（`roger/t9k`）。自分のマシンの名前を付けた宛先（`patraqushe/t1m`）は `hc get` が `t1m` を返す
- 名前の規則：`NAME_PATTERN`（`hc_hub_lib/roster.py`、`[a-z0-9_-]{1,32}`）
- `hc exec --on` は `machines` の中だけで、引数を固定して打つ。`hc exec` の `--timeout` に 10 を渡し、`run_hc` の時間の上限は 15 秒にする（設計の「builder が決める」に対する計画の判断）
- commit のメッセージは既存に合わせて日本語、`feat:`・`docs:`・`test:` の接頭辞。末尾に `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`

## Review Focus

- 秒の精度の古い `ts`（`2026-11-01T10:00:00+00:00`）と、同じ秒に作られた端末の `created_ms`：spawn の直後に記録した行が「別の端末」と誤判定されないこと（古い行だけ秒に切り捨てて比べる。ミリ秒の行はミリ秒で比べ、同じ秒の振り直しも見分ける）→ Task 2 のテスト `test_identity_same_second_is_same_terminal`・`test_identity_ms_precision_detects_reassignment_in_same_second`
- hub が同じ端末で交代したとき（`hc-hub.since` が新しくなる）：前任の spawn の行は、宛先が同じでも adopt まで仲間にならないこと → Task 2 のテスト `test_rows_before_since_need_adopt`
- 別のマシンの宛先に対して、worker が打つガード・他レーンの hub への send の規則・子の規則のどれもが通さないこと → Task 3 のテスト `test_remote_target_never_passes_label_rules`
- `hc get` が失敗する宛先（存在しない、別のマシンにつながらない）：ガードが空のラベルとして扱わず、エラーで止まること → Task 4 のテスト `test_cli_guard_unreachable_target_is_error`
- 古い台帳（`ops`・`created_ms` の無い行だけ）を新しい版が読めて、`link` の行にどちらかが欠けていればエラーになること → Task 1 のテスト `test_old_rows_still_parse` と `test_link_row_requires_ops_and_created_ms`

---

### Task 1: 台帳に link の行を足す

**Files:**
- Modify: `skills/hc-hub/scripts/hc_hub_lib/ledger.py`
- Modify: `skills/hc-hub/scripts/hc-hub`（`run_ledger` の `ts` の精度、`--event` の choices、`--address` の検査、`ledger list` の出力）
- Test: `tests/test_ledger.py`

**Interfaces:**
- Produces:
  - `EVENTS = ("spawn", "stop", "adopt", "link")`、`LedgerEvent.event` の型を `Literal["spawn", "stop", "adopt", "link"]` に広げる
  - `APPEND_EVENTS = ("spawn", "stop", "adopt")`：`ledger append --event` の `choices` はこちらに替える（今は `EVENTS` を直接使っている）
  - `event_dict(ev: LedgerEvent) -> dict[str, Any]`：`ops`・`created_ms` が `None` なら項目を除いた辞書。`append_event` と `ledger list` の出力の両方がこれを使う（`ledger list` の今の出力の形を変えない）
  - `ledger append --address` は `/` を含む値を拒否する（台帳の spawn・adopt・stop は同じマシンの端末だけ。ガードは `hc get` が返す `t7` の形で引くので、`patraqushe/t7` と書かれた行は永遠に当たらない）
  - `LedgerEvent` に `ops: tuple[str, ...] | None = None` と `created_ms: int | None = None` を末尾に足す（既定値付き。既存の呼び出しは変えない）
  - `LINK_OPS: frozenset[str] = frozenset({"send", "read", "wait"})`
  - `append_event` は `ops`・`created_ms` が `None` の行ではこの二つの項目を JSON に書かない

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_link_row_round_trip(tmp_path):
    ev = LedgerEvent(ts="2026-12-05T10:00:00.123+00:00", lane="be", name="ubuntu",
                     address="roger/t9k", event="link", hub="t1m", preset=None,
                     command=None, template=None, brief=None,
                     ops=("send", "read"), created_ms=1796439482338)
    append_event(tmp_path / "l.jsonl", ev)
    row = json.loads((tmp_path / "l.jsonl").read_text())
    assert row["ops"] == ["send", "read"] and row["created_ms"] == 1796439482338
    assert read_events(tmp_path / "l.jsonl") == [ev]

def test_old_rows_still_parse(tmp_path):
    # 今の版が書いた spawn の行（ops・created_ms の項目が無い）
    ev = LedgerEvent(ts="2026-11-01T10:00:00+00:00", lane="be", name="be-impl-1",
                     address="t7", event="spawn", hub="t1", preset="impl",
                     command=("claude",), template=None, brief=None)
    append_event(tmp_path / "l.jsonl", ev)
    assert "ops" not in json.loads((tmp_path / "l.jsonl").read_text())
    assert read_events(tmp_path / "l.jsonl")[0].ops is None

@pytest.mark.parametrize("drop", ["ops", "created_ms"])
def test_link_row_requires_ops_and_created_ms(tmp_path, drop): ...
    # link の行から drop の項目を消して書く → read_events が LedgerError（"2 行目" ではなく "1 行目が不正"）

def test_non_link_row_with_ops_is_error(tmp_path): ...   # spawn の行に ops → LedgerError
def test_link_ops_must_be_nonempty_subset(): ...         # ops=() と ops=("kill",) は LedgerEvent の生成で LedgerError
def test_link_row_needs_no_command(): ...                # link の行は command・template が None で作れる
def test_cli_append_rejects_link_event(tmp_path): ...    # ledger append --event link → argparse のエラー（終了コード 2、stderr に "invalid choice"）
def test_cli_append_rejects_remote_address(tmp_path): ... # --address roger/t7 → 2
def test_cli_list_omits_link_only_fields(tmp_path): ...  # spawn の行だけの台帳で、ledger list の要素に ops・created_ms の項目が無い
```

- [ ] **Step 2: 失敗を確かめる**

Run: `uv run pytest -q tests/test_ledger.py`
Expected: 新しいテストが FAIL（`unexpected keyword argument 'ops'` など）

- [ ] **Step 3: `ledger.py` を実装する**

`__post_init__` に足す規則：`event == "link"` なら `ops` と `created_ms` が必須で、`ops` は `LINK_OPS` の空でない部分集合。`event != "link"` なら両方 `None`。`_parse` の項目の照合は「必須の項目の集合（今の 10 項目）がそろっていて、余分な項目は `ops`・`created_ms` だけ」に変える。`created_ms` は `bool` でない `int`。

- [ ] **Step 4: `run_ledger` の `ts` を `timespec="milliseconds"` にする**

- [ ] **Step 5: テストと検査を通す**

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add skills/hc-hub/scripts/hc_hub_lib/ledger.py skills/hc-hub/scripts/hc-hub tests/test_ledger.py
git commit -m "feat: hc-hub の台帳に link の行（ops・created_ms）を足す"
```

### Task 2: 仲間の判断を純粋関数にする（members.py）

**Files:**
- Create: `skills/hc-hub/scripts/hc_hub_lib/members.py`
- Test: `tests/test_members.py`

**Interfaces:**
- Consumes: `LedgerEvent`・`LINK_OPS`（Task 1）、`GUARDED_OPS`・`GuardError`・`LANE`・`ROLE`・`HUB_ROLE`（`guard.py`）
- Produces:
  - `SINCE = "hc-hub.since"`、`CHILD_OPS: frozenset[str] = frozenset({"read", "keys", "send", "wait"})`
  - `@dataclass(frozen=True) class TerminalView: address: str; state: str; labels: Mapping[str, str]; parent: str | None; created_ms: int`
  - `terminal_view(raw: Mapping[str, Any]) -> TerminalView`（`hc get --json` の辞書から作る。`address`・`state`・`created_ms` が型に合わなければ `GuardError`）
  - `is_remote(address: str) -> bool`（`"/" in address`）
  - `last_events(events: Sequence[LedgerEvent], lane: str) -> dict[str, LedgerEvent]`（`lane` の行だけを宛先ごとに畳み、最後の行を返す）
  - `@dataclass(frozen=True) class Membership: source: Literal["self", "spawn", "adopt", "link", "child"]; ops: frozenset[str]; event: LedgerEvent | None`
  - `@dataclass(frozen=True) class Hub: address: str; lane: str; since_ms: int`
  - `hub_of(me: str, labels: Mapping[str, str]) -> Hub`（role が hub でない、`since` が無い・整数でなければ `GuardError`）
  - `membership(hub: Hub, target: TerminalView, last: LedgerEvent | None) -> Membership | None`（仲間でなければ `None`。理由が要る判定には `exclusion(hub, target, last) -> str | None` を同じファイルに置き、`sync` が使う）
  - `@dataclass(frozen=True) class Stamp: ms: int; precise: bool`、`parse_ts(ts: str) -> Stamp`（ISO 8601 を UNIX ミリ秒に。小数秒のある値は `precise=True`、秒までの古い値は `precise=False`。読めなければ `LedgerError`）
  - `created_before(created_ms: int, stamp: Stamp) -> bool`：`precise` ならミリ秒で `created_ms <= stamp.ms`、そうでなければ秒に切り捨てて `created_ms // 1000 <= stamp.ms // 1000`
  - `not_before(stamp: Stamp, since_ms: int) -> bool`：`precise` ならミリ秒で `stamp.ms >= since_ms`、そうでなければ秒に切り捨てて比べる

`membership` の規則（spec の「仲間の一覧」「端末の同一性」「hub の在任の開始」「起動直後の扱い」をこの順で当てる）：

1. `target.address == hub.address` → `self`、`GUARDED_OPS`
2. `last` が `spawn`・`adopt`：`last.hub == hub.address`、`not_before(parse_ts(last.ts), hub.since_ms)`、`created_before(target.created_ms, parse_ts(last.ts))`、`target.labels.get(LANE) == hub.lane` のすべてで `GUARDED_OPS`
3. `last` が `link`：`target.created_ms == last.created_ms` かつ `target.labels.get(ROLE) == HUB_ROLE` で `frozenset(last.ops)`
4. `last` が `None` か `stop`、または 2 が外れた：`target.parent == hub.address`、`not is_remote(target.address)`、`target.created_ms >= hub.since_ms`、`target.labels.get(LANE) == hub.lane` のすべてで `child`、`CHILD_OPS`
5. どれにも当たらなければ `None`

- [ ] **Step 1: 失敗するテストを書く**（`tests/test_members.py`。`TerminalView` と `LedgerEvent` を直に組んで `membership` を呼ぶ）

```python
HUB = Hub(address="t1", lane="be", since_ms=1_000_000_000_000)

def test_self_gets_every_op(): ...                       # address == "t1" → source "self", ops == GUARDED_OPS
def test_own_spawn_is_member():                          # spawn(hub="t1", ts=since+10s), created 1 秒前 → GUARDED_OPS
def test_identity_same_second_is_same_terminal():
    # 古い秒の精度の ts（since+10s）。created_ms はその秒の 999 ms 後でも同じ端末とみなす
    t = view("t7", created_ms=1_000_000_010_999, labels={L: "be", R: "impl"})
    assert membership(HUB, t, spawn("t7", ts="2001-09-09T01:46:50+00:00")).source == "spawn"
def test_identity_ms_precision_detects_reassignment_in_same_second():
    # ミリ秒の ts（10.200 秒）の後、同じ秒の 10.800 秒に作られた端末は別の端末
    t = view("t7", created_ms=1_000_000_010_800, labels={L: "be", R: "impl"})
    assert membership(HUB, t, spawn("t7", ts="2001-09-09T01:46:50.200+00:00")) is None
def test_newer_terminal_on_same_address_is_not_member():  # created_ms が ts の 1 秒後 → None（parent も別）
def test_rows_before_since_need_adopt():                 # spawn の ts が since の 1 秒前、hub="t1" → None
def test_other_hubs_spawn_needs_adopt():                 # spawn(hub="t0") → None。adopt(hub="t1", ts>=since) なら GUARDED_OPS
def test_spawn_with_lane_label_mismatch_is_not_member():  # labels の lane が "fe" → None
def test_link_member_gets_recorded_ops():                # link(ops=("send","read"), created_ms=X)、target created_ms=X, role=hub → {"send","read"}
def test_link_requires_same_created_ms_and_hub_role():   # created_ms 違い → None、role が無い（shell に戻った）→ None
def test_child_gets_limited_ops():                       # last=None, parent="t1", created>=since, lane=be → source "child", CHILD_OPS
def test_child_created_before_since_is_not_member():     # created_ms < since → None
def test_remote_child_is_not_member():                   # address "roger/t5", parent "t1" → None
def test_stopped_row_falls_back_to_child_rule():         # last=stop、子の条件を満たす → child、満たさない → None
def test_terminal_view_rejects_bad_payload():            # created_ms が文字列 → GuardError
def test_hub_of_requires_since():                        # labels に since が無い → GuardError（"hc-hub start" を含む）
def test_last_events_folds_per_address_and_lane(): ...
```

- [ ] **Step 2: 失敗を確かめる**

Run: `uv run pytest -q tests/test_members.py`
Expected: FAIL（`ModuleNotFoundError: hc_hub_lib.members`）

- [ ] **Step 3: `members.py` を実装する**（上の Interfaces と規則のとおり）

- [ ] **Step 4: テストと検査を通す**

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add skills/hc-hub/scripts/hc_hub_lib/members.py tests/test_members.py
git commit -m "feat: hc-hub の仲間の判断（台帳・端末の同一性・在任の開始・子）を足す"
```

### Task 3: ガードの判断を組み替える（guard.py）

**Files:**
- Modify: `skills/hc-hub/scripts/hc_hub_lib/guard.py`
- Test: `tests/test_guard.py`

**Interfaces:**
- Consumes: `TerminalView`・`Hub`・`Membership`・`membership`・`is_remote`（Task 2）
- Produces:
  - `check_worker(op: str, self_labels: Mapping[str, str], target: TerminalView) -> None`（今の `check` のラベル判断。同じレーンなら通す。`is_remote(target.address)` なら常に `GuardError`。他レーンへは通さない）
  - `check_hub(op: str, hub: Hub, target: TerminalView, last: LedgerEvent | None) -> None`
  - 今の `check(op, self_labels, target_labels)` はこのタスクでは残し、Task 4 で CLI を差し替えたときに消す

`check_hub` の順序（spec の「ガードの判断（hub が打つとき）」）：

1. `op not in GUARDED_OPS` → エラー（今の文面）
2. `m = membership(hub, target, last)`。`m` があり `op in m.ops`：`target.state != "live"` かつ `op != "rm"` ならエラー、それ以外は通す
3. 他レーンの hub への send：`op == "send"`、`target.labels.get(ROLE) == HUB_ROLE`、`target.labels.get(LANE)` があって `!= hub.lane`、`not is_remote(target.address)` なら通す
4. 片付けの例外：`last` が `stop`、`target.state != "live"`、`op == "rm"` なら通す（spec の規則 7 のとおり。stop を書いた hub は問わない。前任が stop だけ書いて rm せずに終わった端末も、後任が片付けられるようにするため）
5. それ以外はエラー。文面に、仲間でない理由（`exclusion` の結果）か、許されていない操作であることを書く

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_hub_spawned_worker_every_op(): ...                 # 自分の spawn の行 → GUARDED_OPS すべて通る
def test_hub_child_only_limited_ops():                      # 台帳に無い子：read・keys・send・wait は通り、kill・rm・label は GuardError
def test_hub_link_only_recorded_ops(): ...                  # link(ops=("send",)) → send は通り、read・keys・kill は GuardError
def test_hub_dead_member_only_rm(): ...                     # 自分の spawn、state "ended" → rm だけ通る
def test_hub_cleanup_after_stop_allows_rm_only(): ...       # 最後が stop、ended → rm は通り、kill は GuardError
def test_hub_cleanup_after_predecessors_stop(): ...         # stop の行の hub が前任（"t0"）でも、ended なら rm は通る
def test_cross_lane_hub_send_requires_different_lane():     # 宛先 role=hub で lane が自分と同じ（ラベルを偽った worker）→ send も GuardError
def test_cross_lane_hub_send_same_machine_only(): ...       # 宛先 "roger/t9" で role=hub、lane=fe → GuardError
def test_label_only_target_is_refused_for_hub(): ...        # 台帳に無く、子でもなく、ラベルだけ同じレーン → GuardError
def test_predecessor_worker_needs_adopt_before_kill():
    # 前任 t0 の spawn(t7)、t7 は live。adopt 前は kill が GuardError、自分の adopt の行（ts >= since）の後は kill が通る
    ...
def test_remote_target_never_passes_label_rules():
    # 別のマシンの端末に、同じレーン・role=hub・parent=自分 のラベルと親を偽っても
    t = view("roger/t5", labels={L: "be", R: "hub"}, parent="t1", created_ms=HUB.since_ms + 1)
    with pytest.raises(GuardError):
        check_worker("send", {L: "be", R: "impl"}, t)
    with pytest.raises(GuardError):
        check_hub("send", HUB, t, None)
def test_worker_same_lane_still_passes(): ...               # 今の test_same_lane_allows_every_guarded_op を check_worker で
```

- [ ] **Step 2: 失敗を確かめる**

Run: `uv run pytest -q tests/test_guard.py`
Expected: FAIL（`ImportError: cannot import name 'check_hub'`）

- [ ] **Step 3: `guard.py` を実装する**

- [ ] **Step 4: テストと検査を通す**（CLI のガードは Task 4 まで今の `check` を呼んでいるので、このタスクでは `check` を消さずに残し、Task 4 で消す。全テストが通る状態で commit する）

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add skills/hc-hub/scripts/hc_hub_lib/guard.py tests/test_guard.py
git commit -m "feat: hc-hub のガードを、hub は仲間の一覧、worker はラベルで判断する形に分ける"
```

### Task 4: CLI のガードと start を新しい判断につなぐ

**Files:**
- Modify: `skills/hc-hub/scripts/hc-hub`（`build_parser` の `guard`・`start`、`run_hc_commands`、`run_start`）
- Modify: `skills/hc-hub/scripts/hc_hub_lib/spawn.py`（`start_hub`）
- Modify: `tests/fake_hc.py`（`hc get` の辞書に `address`・`state`・`created_ms`・`parent` が無ければ既定値を補う）
- Test: `tests/test_guard.py`、`tests/test_spawn.py`

**Interfaces:**
- Consumes: `check_worker`・`check_hub`（Task 3）、`terminal_view`・`hub_of`・`last_events`（Task 2）、`read_events`（Task 1）
- Produces:
  - `start_hub(roster, lane, self_address, ls_hubs, now_ms: int, self_labels: Mapping[str, str]) -> list[str]` が `f"{SINCE}={値}"` と `f"{SINCE_SESSION}={claude.session の値}"` も返す。`SINCE_SESSION = "hc-hub.since-session"`（members.py に置く）
  - since の値の決め方（spec の「hub の在任の開始」に足す設計者の判断）：自分のラベルに同じレーンの `hc-hub.since` があり、`hc-hub.since-session` が今の `claude.session`（hc-session が付ける）と一致すれば、今の since を保つ（同じ hub が start を打ち直しただけ。hc-session の restore で再開した hub も同じセッションなので保つ）。それ以外（since が無い、レーンが違う、セッションが違う、`claude.session` が無い）は `now_ms` にする。同じ端末で後任が起きた場合はセッションが違うので、新しい since になる
  - `hc-hub guard --op <op> [--roster <path>] [--hc <hc>] <t>`：`--roster` の既定は他のサブコマンドと同じ（`add_roster` を使う）。hub のときだけ roster を読む
  - CLI の内部関数 `load_target(hc: str, target: str) -> TerminalView`（`get_terminal` → `terminal_view`。以降のタスクも使う）

`run_start` は、`hc ls --label …` の結果から `is_remote` の宛先を `hc get` の前に除く（別のマシンの hub が同じレーン名を使っていても、自分のマシンの hub の数え方に入れない。つながらないマシンで止まらないため）。

`run_hc_commands` の `guard`：自分のラベルを読む。`hc-hub.role` が `hub` なら `hub_of` → roster を読む → `last_events(read_events(roster.ledger), hub.lane).get(target.address)` → `check_hub`。そうでなければ `check_worker`（自分に lane・role が無ければ今の文面でエラー）。

偽物の hc の既定値：`address` は辞書のキー、`state` は `"live"`、`created_ms` は `0`、`parent` は `None`。

既定値を補っても、次の既存のテストは書き換えが要る。Step 1 で一緒に直す。
- `tests/test_guard.py` の `check` を直に呼ぶテスト：worker 側のものは `check_worker` に、hub 側のもの（自分が `R: "hub"`）は `check_hub` に、台帳の行と `Hub` を組んで書き換える
- `tests/test_guard.py` の `test_cli_guard_uses_hc_get`・`test_cli_guard_hc_failure_is_error_not_empty_labels`：自分（t5）のラベルに `hc-hub.since` を足し、tmp_path に roster と台帳（t8 の spawn の行）を作って `--roster` を渡す
- `tests/test_spawn.py` の `start_hub` を呼ぶテスト：`now_ms` と `self_labels` を渡す。`hc-hub start` の CLI のテストは、`hc label` に渡るラベルに `hc-hub.since=` と `hc-hub.since-session=` が含まれることを確かめる形に直す

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_cli_guard_hub_reads_ledger(tmp_path): ...
    # roster と台帳を tmp_path に作る。台帳に自分（t5）の spawn(t8)。t9 はラベルだけ同じレーン。
    # t5 のラベルに since。guard --op kill t8 → 0、guard --op kill t9 → 2
def test_cli_guard_worker_uses_labels(tmp_path): ...        # 自分が impl なら roster が無くてもラベルで判断する
def test_cli_guard_hub_without_since_is_error(tmp_path): ... # stderr に "hc-hub start"
def test_cli_guard_unreachable_target_is_error(tmp_path): ... # get が失敗する宛先 → 2、stderr に hc の失敗の文面
def test_start_adds_since_label(): ...                       # start_hub(..., now_ms=123) が "hc-hub.since=123" を含む
def test_start_keeps_since_for_same_session(): ...           # labels に since=100・since-session=S・claude.session=S・同じレーン → since=100 のまま
def test_start_resets_since_for_new_session(): ...           # claude.session が違う、または無い → since=now_ms
def test_start_ignores_remote_hubs(): ...                    # ls_hubs に "roger/t9k"（同じレーン名の別のマシンの hub）→ エラーにしない
```

- [ ] **Step 2: 失敗を確かめる**

Run: `uv run pytest -q tests/test_guard.py tests/test_spawn.py`
Expected: FAIL

- [ ] **Step 3: 実装する**（`run_start` は `now_ms = time.time_ns() // 1_000_000` を渡す）

- [ ] **Step 4: 全テストと検査を通す**

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add skills/hc-hub/scripts/hc-hub skills/hc-hub/scripts/hc_hub_lib/spawn.py tests/
git commit -m "feat: hc-hub guard が台帳を読み、start が在任の開始を残す"
```

### Task 5: members・link・unlink

**Files:**
- Modify: `skills/hc-hub/scripts/hc-hub`（サブコマンド 3 つ）
- Modify: `skills/hc-hub/scripts/hc_hub_lib/members.py`（一覧を組む関数）
- Test: `tests/test_members.py`

**Interfaces:**
- Consumes: Task 1〜4 のすべて、`require_lane_hub`・`NAME_PATTERN`
- Produces:
  - `list_members(hub: Hub, last: Mapping[str, LedgerEvent], views: Mapping[str, TerminalView | None], children: Sequence[TerminalView]) -> list[dict[str, Any]]`（`views` の値が `None` は `hc get` に失敗した宛先で、`state` を `"unknown"` にする）。各要素の項目：`address`・`name`・`role`・`machine`・`ops`（並べた文字列のリスト）・`source`・`state`
  - `hc-hub members [--roster] [--hc]`：自分のレーン。JSON の配列を 1 行
  - `hc-hub link <machine/t> --ops <op,...> --name <名> [--roster] [--hc]`
  - `hc-hub unlink <machine/t> [--roster] [--hc]`

link の検査の順（spec の `link` の節）：自分がレーンの hub（`require_lane_hub` と `hub_of`）→ `--name` が `NAME_PATTERN` → `--ops` を `,` で割って空でない `LINK_OPS` の部分集合 → `load_target` → `is_remote(target.address)`（でなければエラー）→ `state == "live"` → `labels[ROLE] == HUB_ROLE` → `last_events` に同じ宛先の行があって最後が `stop` 以外ならエラー → `LedgerEvent(event="link", address=target.address, ops=..., created_ms=target.created_ms, hub=me, preset=None, command=None, template=None, brief=None)` を追記。出力は書いた行の JSON。

unlink：宛先の正規化は `hc get` が通れば `address`、通らなければ引数のまま（マシンが落ちていても外せるように）。最後の行が `link` でなければエラー。`stop` の行（`name` は link の行の名前を引き継ぐ）を追記。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_list_members_marks_unknown_and_children(): ...    # views に None → state "unknown"、children は source "child"
def test_cli_link_writes_row_with_created_ms(tmp_path):    # 偽物の hc に "roger/t9k": {labels: {R: "hub", L: "ubuntu"}, created_ms: 42}
    ...                                                     # 台帳の最後の行が event link、ops ["read","send"]（並べ替え）、created_ms 42
def test_cli_link_refuses_local_target(tmp_path): ...      # "t8" → 2、stderr に "別のマシン"
def test_cli_link_refuses_non_hub(tmp_path): ...           # role が impl → 2
def test_cli_link_refuses_bad_ops_and_name(tmp_path): ...  # --ops kill / --ops "" / --name "roger/t9k" → 2
def test_cli_link_twice_is_error(tmp_path): ...
def test_cli_unlink_requires_link_row(tmp_path): ...       # spawn の宛先 → 2。link の宛先 → stop を追記
def test_cli_unlink_works_when_target_unreachable(tmp_path): ... # get が失敗しても link の行があれば stop を書く
def test_cli_members_lists_self_spawn_link_child(tmp_path): ...
def test_cli_members_skips_remote_rows_of_lane_listing(tmp_path): ... # ls に "roger/t9k"（get は失敗する）→ members は 0 で終わり、子に含めない
```

- [ ] **Step 2: 失敗を確かめる**

Run: `uv run pytest -q tests/test_members.py`
Expected: FAIL

- [ ] **Step 3: 実装する**（`members` の子は `hc ls --label hc-hub.lane=<L> --json` の各行のうち、`is_remote` でない宛先だけを `load_target` し、`membership(...).source == "child"` のものを集める。`hc ls --label` は別のマシンの端末も返すので、`hc get` の前に除く。台帳の行の宛先の `hc get` に失敗したら `views` を `None` にして続ける）

- [ ] **Step 4: 全テストと検査を通す**

Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add skills/hc-hub/scripts tests/test_members.py
git commit -m "feat: hc-hub members・link・unlink を足す"
```

### Task 6: sync

**Files:**
- Create: `skills/hc-hub/scripts/hc_hub_lib/sync.py`
- Modify: `skills/hc-hub/scripts/hc-hub`
- Test: `tests/test_sync.py`

**Interfaces:**
- Consumes: Task 1〜5
- Produces:
  - `@dataclass(frozen=True) class Finding: kind: Literal["ended", "replaced", "unadopted", "unlisted", "link_unreachable"]; address: str; name: str | None; detail: str; next: str`
  - `find_drift(hub: Hub, last: Mapping[str, LedgerEvent], views: Mapping[str, TerminalView | None], lane_terminals: Sequence[TerminalView]) -> list[Finding]`
  - `hc-hub sync [--apply] [--roster] [--hc]`：JSON `{"findings": [...], "applied": [<stop を書いた宛先>]}`

分類（spec の `sync` の節。`exclusion` の結果で振り分ける）：
- `ended`：最後が自分の spawn・adopt で、`views` が `None` か `state != "live"`。`next` は `"hc-hub sync --apply"`。`--apply` のときだけ `stop` を書く（`name` は元の行から）
- `replaced`：最後が spawn・adopt で live だが、`created_before(created_ms, parse_ts(ts))` が偽。`next` は人に上げる旨
- `unadopted`：最後が他の hub の spawn・adopt、または在任の開始より前の行。`next` は「引き継ぐなら ledger append --event adopt」
- `unlisted`：`lane_terminals`（`hc ls --label hc-hub.lane=<L>` から `is_remote` の宛先を除いたもの）にいて、台帳の仲間でも自分でも子でもない。`next` は人に上げる旨
- `link_unreachable`：最後が link で、`None`・live でない・role が hub でない・`created_ms` 違い。`next` は「人の判断で hc-hub unlink」。`--apply` でも書かない

- [ ] **Step 1: 失敗するテストを書く**（各 `kind` に 1 つずつと、`--apply` が `ended` だけに stop を書くことを CLI で確かめる `test_cli_sync_apply_writes_stop_only_for_ended`、別のマシンの同じレーン名の端末を `unlisted` にしない `test_cli_sync_ignores_remote_lane_terminals`）

- [ ] **Step 2: 失敗を確かめる** — Run: `uv run pytest -q tests/test_sync.py` / Expected: FAIL

- [ ] **Step 3: 実装する**

- [ ] **Step 4: 全テストと検査を通す** — Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy` / Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add skills/hc-hub/scripts tests/test_sync.py
git commit -m "feat: hc-hub sync で台帳と生きている端末のずれを出す"
```

### Task 7: machines

**Files:**
- Create: `skills/hc-hub/scripts/hc_hub_lib/machines.py`
- Modify: `skills/hc-hub/scripts/hc_hub_lib/hc_client.py`（`run_hc` に `timeout: float = HC_TIMEOUT_SECONDS` の引数を足す）
- Modify: `skills/hc-hub/scripts/hc-hub`
- Modify: `tests/fake_hc.py`（`machine ls` と `exec` の応答を差し替えられるようにする）
- Test: `tests/test_machines.py`

**Interfaces:**
- Produces:
  - `sees_us(remote_listing: Mapping[str, Any], local_names: frozenset[str]) -> bool`（向こうの `machines` の各要素の `host`、`name`、`target` の `@` の後ろのどれかが `local_names` にあれば真）
  - `local_names() -> frozenset[str]`（`socket.gethostname()` と、その最初の `.` より前）
  - `machine_report(name: str, state: str, remote: Mapping[str, Any] | None) -> dict[str, Any]`（`remote` が `None` は届かない・時間切れで `sees_us: "unknown"`。`"no"` なら `next` に `f"{name} で hc machine add {<local の名前>} を打つ"`）
  - `hc-hub machines [--hc]`：各マシンに `hc exec --on <m> --timeout 10 hc machine ls --json` を `run_hc(..., timeout=15)` で打つ。`HcError` は `unknown` にして続ける。出力は JSON の配列

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_sees_us_matches_host_or_target(): ...          # {"machines": [{"host": "patraqushe", ...}]} → 真、target "driller@patraqushe" でも真
def test_report_no_has_next_command(): ...
def test_cli_machines_unknown_on_exec_failure(tmp_path): ... # exec が失敗する偽物 → sees_us "unknown"、終了コード 0
def test_run_hc_timeout_argument(): ...                 # 既定は 30、引数で変えられる
```

- [ ] **Step 2: 失敗を確かめる** — Run: `uv run pytest -q tests/test_machines.py` / Expected: FAIL

- [ ] **Step 3: 実装する**

- [ ] **Step 4: 本物の hc で確かめる**

Run: `uv run --script skills/hc-hub/scripts/hc-hub machines`
Expected: `roger` の行が出る。今は roger に patraqushe が登録されていないので `sees_us` は `"no"`（または ssh の承認で `"unknown"`）で、`next` に `hc machine add` の文面がある。結果を commit のメッセージに書く。`host` と `target` のどちらで一致したかも書く

- [ ] **Step 5: 全テストと検査を通す** — Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy` / Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add skills/hc-hub/scripts tests/
git commit -m "feat: hc-hub machines で、向こうのマシンからこちらが見えるかを確かめる"
```

### Task 8: runbook と spec の文書

**Files:**
- Modify: `skills/hc-hub/references/lanes.md`、`roster.md`、`startup.md`、`context-and-handover.md`、`messaging.md`、`approvals.md`、`failure-modes.md`、`skills/hc-hub/SKILL.md`
- Modify: `docs/superpowers/specs/2026-10-31-hc-hub-design.md`（非目標の「別マシン」の行に注記）
- Modify: `README.md` か `docs/hc-hub.md`（リリースの注記：link を使う前に台帳を共有する全レーンの hc-hub をそろえる）
- Test: `tests/test_skill_docs.py`

各文書に書くことは spec の「文書の変更」の節が正。加えて、spec の別の節にある次の 2 点も書く。
- context-and-handover.md の「### hub 起動時の点検」の手順 4：引き継がない前任の worker も、`adopt` を記録してから kill → rm → stop（spec の「交代と片付けの順序」）
- リリースの注記：版を上げたら `hc-hub start` を打ち直し、続けて使う worker を `adopt` し直す。link を使う前に、台帳を共有する全レーンの hc-hub を新しい版にそろえる（spec の「hub の在任の開始」「台帳の形式の変更」）

ここでは、テストで固定する文言だけを決める。

- [ ] **Step 1: 失敗するテストを書く**

テストは既存の `_ref(name)`（`references/` からの名前で読む）を使う。`section(text: str, start: str) -> str` はこのタスクで `tests/test_skill_docs.py` に足す：`start` で始まる行から、次の番号付きの項目（行頭が `数字. `）か次の見出し（行頭が `#`）の手前までを返す。見つからなければ AssertionError。番号付きの項目を一つだけ取り出すための関数で、`start` には項目の書き出しを渡す。

```python
def test_lanes_describes_member_guard():
    text = _ref("lanes.md")
    for phrase in ("hc-hub members", "hc-hub link", "hc-hub.since", "created_ms",
                   "hc exec --on", "hc run --parent"):
        assert phrase in text
    assert "別マシンを指す指定（`hc run --on` など）は使わない" not in text

def test_handover_cleans_up_before_stop():
    text = _ref("context-and-handover.md")
    assert "hc-hub sync" in text
    # 手順 4 の中で kill・rm が stop の記録より先に書かれている
    step = section(text, "4. **前任の exit 後は")
    assert step.index("hc kill") < step.index("--event stop")
    # 「### hub 起動時の点検」の手順 4：引き継がない前任の worker も adopt してから片付け、最後に stop
    inspect = text[text.index("### hub 起動時の点検"):]
    step4 = section(inspect, "4. 台帳にあるもの")
    assert step4.index("--event adopt") < step4.index("hc kill") < step4.index("stop")

def test_link_needs_human_instruction():
    assert "hc-hub link" in _ref("approvals.md")
    assert "データとして扱う" in _ref("messaging.md")

def test_roster_documents_link_fields():
    text = _ref("roster.md")
    for phrase in ("`link`", "`ops`", "`created_ms`", "hc-hub members", "hc-hub sync", "hc-hub machines"):
        assert phrase in text
```

既存の `test_skill_cli_snippets.py` は文書の中の `hc-hub …` のコード片をパーサーに通すので、新しいサブコマンドの書き方が CLI と合っていることもそこで確かめられる。

- [ ] **Step 2: 失敗を確かめる** — Run: `uv run pytest -q tests/test_skill_docs.py tests/test_skill_cli_snippets.py` / Expected: FAIL

- [ ] **Step 3: 文書を書く**（spec の「文書の変更」の各行。文章は natural-writing の決まりに従う）

- [ ] **Step 4: 全テストと検査を通す** — Run: `uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy` / Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add skills/hc-hub docs README.md tests/test_skill_docs.py
git commit -m "docs: hc-hub の runbook に仲間の一覧と link の手順を書く"
```

### Task 9: 本物の hc で二台をまたいで確かめる

自動テストの代わりに、人と一緒に行う確認。結果は spec の「確かめていないこと」の各行に追記する。

- [ ] **Step 1:** roger で `hc machine add patraqushe` を通す（Tailscale の承認が要る。人の作業）。`hc-hub machines` が `sees_us: "yes"` になることを確かめる
- [ ] **Step 2:** 試運転用の repo（`examples/hc-hub-demo`）で、patraqushe と roger にそれぞれ hub を立て（`hc-hub start`）、patraqushe 側で `hc-hub link roger/<t> --ops send,read,wait --name roger-hub` を打つ。`hc-hub guard --op send roger/<t>` が通り、`--op kill` が通らないことを確かめる
- [ ] **Step 3:** roger 側でも人の指示で逆向きの link を張り、双方から `hc send` で往復できることを確かめる
- [ ] **Step 4:** 端末を閉じて開き直し、宛先の番号が振り直されるか、core を再起動したら採番がやり直されるかを見る。`hc wait roger/<t>` が blocked で返るかも見る
- [ ] **Step 5:** 結果を spec と `references/failure-modes.md` に書き、commit する

```bash
git add docs/superpowers/specs/2026-12-05-hc-hub-cross-machine-design.md skills/hc-hub/references/failure-modes.md
git commit -m "docs: hc-hub の link を二台のマシンで確かめた結果を書く"
```
