# lanes（レーンと分離）

1 つの core の上で複数のレーンが並行して動く。レーンの分離は手順として守る規律であり、機構による遮断ではない。限界は末尾に書く。

## ラベル

分離の単位は space ID ではなくレーン名。space は作り直すと ID が変わるため。

| ラベル | 付ける相手 | 意味 |
|---|---|---|
| `hc-hub.lane=<レーン名>` | すべての hub・worker | 所属するレーン |
| `hc-hub.role=hub` | hub | レーンの hub |
| `hc-hub.since=<ミリ秒>` | hub | 在任の開始。`hc-hub start` が付ける。前任の hub の記録と見分けるのに使う |
| `hc-hub.since-session=<セッション>` | hub | `since` を付けたときの `claude.session`。`start` を打ち直したときに since を保つかの判断に使う |
| `hc-hub.role=<preset 名>` | `--preset` から起こした worker | 役割。常駐 agent（`--agent`）は preset を持っていても `hc-hub.role=<エントリ名>`。`hub` は hub 専用の予約語で、preset 名にも常駐 agent 名にも使えない |
| `hc-hub.brief=<依頼ファイルのパス>` | 依頼ファイルがある worker | 起動時の `--label` で付ける。値に `/` を含むパスを入れられる（実測） |
| `hc-hub.needs-human=1` | 人の判断を待つ worker | hub が付け外しする（[approvals.md](approvals.md)） |

- 子はラベルを継承しない。`hc run` のたびに `hc-hub.lane` と `hc-hub.role` を明示する
- `hc ls` の各行はラベル・名前・親を返さない。`hc ls --label hc-hub.lane=<レーン>` で候補を絞り、ラベル・`parent`・`state` は 1 件ずつ `hc get <t> --json` で読む
- `hc get` には、`hc-hub` 以外のラベル（`where` など）が後から付くことがある。`hc-hub.*` だけを見る
- hub がラベルを付けてよいのは、自分自身と、自分が起こした worker・引き継いだ worker だけ
- 人に見せるときのレーンと space の対応（例: space `backend` と `frontend`）は任意。hc-hub は space の存在に依存しない

## hub の起動

```bash
hc-hub start --lane <レーン名>
```

次の 5 つは CLI が行う。手で `hc label` を打って代えない。

- 自分のターミナルが worker のターミナル（hub 以外の `hc-hub.role`）であるか、自分のセッション（hc-session が付ける `claude.session`）が別の live なターミナルにもあれば、エラーで止まる（再起動の後に hub のセッションが worker のターミナルで再開した実例がある。`preflight` も同じ検査をする）
- レーン名は起動引数で受け取る。省略した場合、または roster の `lanes:` に無い名前の場合はエラーで止まる
- 同じレーンに `hc-hub.role=hub` の live なターミナルがすでにあればエラーで止まる（1 レーンに hub は 1 人。手での交代でも例外は設けない）
- 自分のターミナル（`HC_TERMINAL_ID`）に `hc-hub.lane=<レーン>` と `hc-hub.role=hub` を付ける
- 在任の開始として `hc-hub.since=<ミリ秒>` を付け、そのときの `claude.session` を `hc-hub.since-session` に残す。値は start を打った時刻。同じ端末で hub が交代しても、この値で前任の記録と見分けられる。前任の hub が起こした worker は、自分が `adopt` するまで仲間にしない（下の「操作前のガード」）

同じ hub が `start` を打ち直したとき（hc-session の restore で再開した後など）は、次の 3 つがすべて当てはまれば since を保つ。どれかが外れれば since は今の時刻になり、それまでに自分が起こした worker も仲間から外れる。続けて使う worker は `adopt` し直す。

- 今の `hc-hub.lane` が `--lane` と同じ
- `hc-hub.since-session` が今の `claude.session` と同じ
- 自分の端末の前面のプログラム（`hc get` の `foreground.name`）が `claude`。`claude.session` は hc-session が付けたまま残るので、Claude 以外のエージェントが同じ端末で後任になると、前任のセッションのラベルが一致してしまうため

hc-hub の版を上げた直後の hub には `hc-hub.since` がまだ無く、ガードがエラーで止まる。`hc-hub start` を打ち直す。

hub のターミナルは人が起こすため名前が無いことがある。hc には起動後に名前を付ける操作が見当たらないので、hub はラベルとアドレスで識別する。

## 操作前のガード

宛先を取る hc の操作（`send`・`keys`・`interrupt`・`kill`・`rm`・`label`・`put`・`attach`・`wait <t>`・`read`・`keep` など、宛先を取るものすべて）を打つ前に、毎回これを打つ。

```bash
hc-hub guard --op <op> <t>
```

`<op>` は打つ hc のサブコマンド名で、`send`・`keys`・`interrupt`・`kill`・`rm`・`label`・`put`・`attach`・`wait`・`read`・`keep` のどれか。これ以外の名前は CLI が拒否する。宛先は `hc get` が返す `address` に直してから照合する（別のマシンの端末は `roger/t9k` のように `/` を含む。自分のマシンの名前を付けた `patraqushe/t1m` は `t1m` になる）。

通らなければ非 0 で終わる。その場合は操作せず、エラーとして止まる。別の宛先や別の操作に切り替えて通さない。必要なら人に上げる（[escalation.md](escalation.md)）。

### hub が打つとき：仲間の一覧

hub のガードは、宛先のラベルではなく、台帳から作る**仲間の一覧**で判断する。ラベルは誰でも `hc label` で書き換えられる自己申告なので、それだけでは仲間とみなさない。一覧は `hc-hub members` で見られる（ガードと同じ計算を使う）。

自分に `hc-hub.lane`・`hc-hub.role`・`hc-hub.since` が無ければエラーで止まる（`hc-hub start` を打ち直す）。そのうえで、次のどれかに当たれば通す。

1. 宛先が自分自身。すべての操作を通す
2. 宛先が台帳の仲間で、許された操作である。台帳の仲間は、自分のレーンの行を宛先ごとに畳み、最後の行が `spawn`・`adopt`・`link` のどれかである宛先（最後が `stop` なら仲間ではない）
   - `spawn`・`adopt` の行は、`hub` が自分で、行の `ts` が自分の `hc-hub.since` より後のときだけ数える。前任の hub の記録は、自分が `adopt` するまで仲間にしない。さらに、宛先が今も自分のレーンのラベルを持ち、端末の `created_ms`（`hc get` が返す、端末が作られた時刻）が行の `ts` より前であることを確かめる。後に作られた端末は、宛先が別の端末に振り直されたものとみなす。許す操作はすべて
   - `link` の行は、別のマシンの hub を `hc-hub link` で加えたもの。宛先が今も `hc-hub.role=hub` を持ち、`created_ms` が link のときの記録と一致することを確かめる。許す操作は link のときに決めた範囲（`send`・`read`・`wait` から選ぶ）だけ
3. 宛先が、台帳にまだ無い自分の子である。`hc get` の `parent` が自分、同じマシンの端末、`created_ms` が自分の since より後、`hc-hub.lane` が自分と同じ、のすべてを満たすもの。spawn から `ledger append` までの間に画面を読み、信頼の確認に答えるための規則で、通すのは `read`・`keys`・`send`・`wait` だけ（[startup.md](startup.md)）
4. 宛先が同じマシンの他レーンの hub（`hc-hub.role=hub` で、`hc-hub.lane` が自分と違う）で、操作が `send`
5. 片付けの例外。宛先の最後の行が `stop` で、宛先が live でなく、同じマシンの端末で、操作が `rm`。`hc-hub sync --apply` で stop を書いた後の片付けに使う。別のマシンの端末は、unlink の後でも `rm` を通さない

仲間でも、宛先が live でない（`hc get` の `state` が `live` でない）なら `rm` 以外は通さない。ラベルの無い宛先は、どのレーンのものとも扱わない。

### worker が打つとき

worker（自分の `hc-hub.role` が `hub` でない）のガードは、ラベルで判断する。宛先の `hc-hub.lane` が自分と同じなら通し、それ以外は通さない。宛先が別のマシンの端末なら常に通さない。worker の cwd は worktree で、台帳（非追跡の `.hc-hub/`）が見えないためである。worker が送る相手を briefing に書かれた hub の宛先に限る規律は、briefing で守る（[briefing.md](briefing.md)）。

hub の命令（`guard`・`members`・`sync`・`link`）は、cwd から名簿と台帳を読む。repo の本体のチェックアウトで打つ。worker の worktree で打つと、adopt した worker が仲間として通らない。

### ガードの要らない操作

`hc wait --children any` と `hc ls` のように、宛先を取らない操作にガードは要らない。

`hc --help` の宛先を取る操作（`attach`・`read`・`kill`・`rm`・`label`・`keep`・`send`・`keys`・`interrupt`・`wait`・`put`・`get`）のうち、`get` だけはガードの対象にしない。`get` は読むだけで、ガード自身が両者のラベルを読むために使う。

## 越境の規則

- 干渉は自分のレーン内に留める。他のレーンの worker には、読むことも含めて触れない（例外は、ガードが宛先のラベルを確かめるための `hc get` だけ。画面の `hc read` も含め、それ以外の読み取りはしない）
- 同じマシンの hub 同士はレーンを越えて会話してよい。用途は限定しない（API の取り決めの擦り合わせなど）。手段は `hc send` だけ。他レーンの hub は自分の子ではないので、返事は相手の `hc send` として届く
- worker はレーンを越えない。worker が送るのは、briefing に書かれた hub のアドレスと、hub に指示された相手だけ。hub のアドレスは `<hc>` のタグに頼らず briefing に必ず書く（command 起動の依頼にはタグが付かない、実測）
- 別のマシンで worker を起こさない。roster の `on:`（別マシンを指す指定）は、書かれていたらエラーにする。hub は `hc exec --on`・`hc run --on` を手で打たない。`hc exec --on` は相手のマシンで任意のコマンドを動かせる強い操作で、`hc-hub machines` が引数を固定して CLI の中で打つだけにする。自分の継承コンテキストの外にある core へつなぐ使い方も同じ穴になる
- 別のマシンの hub とは、`hc-hub link <machine/t> --ops <op,...> --name <名>` で仲間に加えてから、許した操作（`send`・`read`・`wait` の範囲）だけでやりとりする。link は人の指示があるときだけ張る（[messaging.md](messaging.md)、[approvals.md](approvals.md)）。外すときは `hc-hub unlink <machine/t>`

## 通信経路

通信は `hc send` に一本化する。旧来の `herdr` の運用にあった `sendmessage`・`codex-queue` は持ち込まない。

- どちらもエージェントごとの経路で、エージェントを設定ファイルで選ぶ方針と合わない
- どちらもマシン全域で名前を解決し、レーンの分離をすり抜ける

## ガードの限界

ガードは hub が自分に課す規律であり、機構ではない。

- ラベルは誰でも `hc label` で書き換えられる自己申告。他の hub や worker の誤り・偽装は防げない。hub のガードは台帳を根拠にするが、worker のガードはラベルだけで判断する
- 台帳も hub が書く記録で、非追跡のファイルにすぎない。台帳を書き換えられる者には、仲間の一覧ごと破られる
- 子の規則が見る `parent` は偽れる。`hc run --parent <PARENT>` で、どの端末からでも任意の端末を親にして端末を作れる。偽った端末が子の規則を通っても、通るのは `read`・`keys`・`send`・`wait` だけで、`kill`・`rm`・`label` は通さない
- worker が勝手に起こした子はラベルを持たない。hub はそれを自分のレーンのものとして扱えない
- ガードを打ち忘れた操作は検査されない。宛先を取る操作の直前に、毎回打つ

worker の briefing にも、この規律と、機構的な遮断ではないことを書く。
