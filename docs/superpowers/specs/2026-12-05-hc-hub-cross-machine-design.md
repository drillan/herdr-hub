# hc-hub の仲間の一覧と、別のマシンの hub との link

## 目的

二台のマシンにいるエージェントが、hc-hub のレーンの規律を保ったまま、依頼と結果をやりとりできるようにする。

きっかけは mead（デスクトップアプリ）の開発である。主な開発は roger（CachyOS のデスクトップ）で行い、patraqushe（Ubuntu のラップトップ）で別の環境の動作確認をする。二台のあいだで「確認を頼む」「結果を返す」を往復させたい。hc は `machine/t7` の宛先でマシンをまたいで送受信できる（2026-12-05 に `hc send roger/t9k … --wait` と `hc read roger/t9k` で確かめた）。一方、hc-hub は「最初の版は同じマシンの同じ core に限る」と決めていて（[2026-10-31-hc-hub-design.md](2026-10-31-hc-hub-design.md) の非目標）、別のマシンの端末を扱う手段が無い。

同時に、ガードの根拠を見直す。今のガードは宛先のラベル（`hc-hub.lane`・`hc-hub.role`）だけで判断する。ラベルは誰でも `hc label` で書き換えられる自己申告である。別のマシンの端末を、自己申告のラベルで仲間とみなすのは危ない。そこで、**hub が台帳に記録した相手だけを仲間とする**形に改める。これは同じマシンの worker にも当てはめる（開発者の決定）。

## 決めたこと（開発者の決定）

- 新しいスキルは作らず、hc-hub を拡張する。ガードは hc-hub の中にあり、外からは組み込めないため
- レーンの仲間の一覧を台帳から作り、ガードは一覧に載っている相手だけを通す。同じマシンの worker にも当てはめる
- 別のマシンの相手は、hub が明示して一覧に加える（link）。許す操作も一緒に記録する
- 台帳と今動いている端末を揃える `sync` を作る。マシン同士で台帳を揃える機能は作らない。相手の台帳はそのレーンの hub だけが書く
- link は人の指示があるときだけ張る。別のマシンの hub から「こちらも link して」と頼まれても、その文面だけでは張らない（レビューを受けての決定）
- 自分の子は、限られた操作（`read`・`keys`・`send`・`wait`）だけ仲間として通し、hub が今回の役目を始めた後に作られた端末に限る（レビューを受けての決定）
- 台帳の行と端末の照合に、端末が作られた時刻（`hc get` の `created_ms`）を使い、宛先の振り直しを見分ける（レビューを受けての決定）
- 新しいサブコマンドは `machines`・`members`・`link`・`unlink`・`sync` の 5 つ

## 目標・非目標・反目標

**目標**

- hub が、別のマシンにいる hub と `hc send`・`hc read`・`hc wait` でやりとりできる
- ガードが、台帳に記録された相手と、その相手に許された操作だけを通す
- 台帳と実態のずれ（終わった端末が台帳に残る）を検出し、直せる
- 「向こうのマシンからこちらが見えない」（逆向きの `hc machine add` が無い、ssh が通らない）を一目で分かるようにする

**非目標**

- 別のマシンで worker を起こすこと（`hc-hub spawn --on`）。roster の `on:` は今どおりエラーにする
- 別のマシンの worker を自分のレーンの worker として扱うこと。worktree の作成と成果の束ねは、今どおり同じマシンの中に限る
- マシン同士で台帳を自動で同期すること
- Herdr app の space をマシンをまたいでまとめること（Herdr app の space は一台のマシンに閉じている）

**反目標（技術的に動いても失敗とみなすもの）**

- 別のマシンの端末を kill・rm・打鍵（keys・interrupt）・ラベル付けできてしまう
- hub が打つガードが、台帳に記録の無い端末を、ラベルが合うだけで通してしまう。例外は二つで、どちらも範囲を限る。他レーンの hub への send（同じマシンで、宛先のレーンが自分と違うときだけ）と、worker が打つガード（理由は「worker が打つガード」）
- 台帳が古くなり、終わった端末の宛先が一覧に残ったまま、その宛先が別の端末に振り直されてガードを通る
- 自分の台帳に、相手のマシンが書いた記録を取り込んでガードの判断に使う

## 制約

- hc の宛先は `t7` か `machine/t7`。別のマシンの端末も `hc ls --label`・`hc get` で読める（`hc ls --label herdr.space=<roger の space id>` が `roger/t9k` を返すことを確かめた）
- マシンの登録は片方向である。patraqushe で `hc machine add roger` しても、roger からは patraqushe が見えない（roger の `hc machine ls` は空だった）
- roger から patraqushe への ssh は、Tailscale SSH の check モードでブラウザでの承認を求め、対話できない接続は 60 秒でタイムアウトした。`machines` はこの状態でも止まらずに結果を返す必要がある
- 台帳は 1 行ずつ追記する JSON Lines で、複数レーンの hub が同時に追記する（`append_event` は 1 回の write で書く）。今の読み込みは項目の過不足をエラーにする（`set(row) != expected`）ので、項目を足すと既存の台帳との互換が崩れる
- 台帳は「記録は依頼が届いたと確認できてから」と決めている（startup.md）。hub は spawn の直後、台帳に書く前に、worker の画面を読み、信頼の確認に答える
- hub 自身は台帳に載らない（`hc-hub start` はラベルを付けるだけで、台帳に書かない）
- `hc label` もガードの対象で、hub は自分の端末のラベルを外すときもガードを通す（context-and-handover.md）
- `hc run --parent <PARENT>` で、どの端末からでも任意の端末を親に指定して端末を作れる（`hc run --help`）。`parent` は、作るときに偽れる値である
- `hc get` は端末が作られた時刻 `created_ms`（ミリ秒）を返す
- 宛先の表記：`hc get roger/t9k` は `address: "roger/t9k"` を返し、自分のマシンの名前を付けた `hc get patraqushe/t1m` は `t1m` を返す（2026-12-05 実測）
- 今の `read_events` は、1 行でも読めない行があると台帳全体の読み込みを止める（ledger.py）

## 検討した作り方

| 案 | 中身 | 判断 |
|---|---|---|
| X. hc-hub の CLI とガードを拡張する | 既存の CLI に 5 つのサブコマンドを足し、ガードが台帳から仲間の一覧を作る。台帳に `link` の記録を足す | **採用**。判断の根拠が台帳一つにまとまり、既存の spawn・adopt・stop の記録をそのまま使える |
| Y. 許可リストを台帳とは別のファイルにする | `.hc-hub/members.json` などを別に持ち、ガードはそれを見る | 不採用。spawn・adopt・stop のたびに二か所に書くことになり、ずれる元が増える。「記録は台帳一本」の規律に反する |
| Z. 別のスキル（例: hc-link）にする | マシン間の部分だけを切り出す | 不採用。ガード自体を変える話で、外からは組み込めない |

ガードの範囲についても二通りを比べた。別のマシンの相手だけに一覧を当てはめる案は変更が小さいが、同じマシンの中ではラベルの自己申告という穴が残る。開発者は全員に当てはめる案を選んだ。

## 仲間の一覧（members）

レーン `L` の hub（自分）にとっての仲間は、次の和集合である。

1. **自分自身**（`HC_TERMINAL_ID`）。許す操作はすべて
2. **台帳の仲間**：台帳の行のうち `lane == L` のものを宛先ごとに時系列で畳み、最後の行が `spawn`・`adopt`・`link` のどれかである宛先。最後の行が `stop` なら仲間ではない。さらに次の条件を満たすものに限る
   - 最後の行が `spawn` なら、その行の `hub` が自分の宛先で、行の `ts` が自分の在任の開始（下の「hub の在任の開始」）より後であること。前任の hub が起こした worker は、自分が `adopt` するまで仲間にしない（起動時の点検で、引き継ぐかを hub が判断する手順を保つため）
   - `adopt` の行も同じく、`hub` が自分で、`ts` が在任の開始より後であること
   - 許す操作は、`spawn`・`adopt` ならすべて、`link` ならその行の `ops`
3. **自分の子のうち、台帳に無いもの**（下の「起動直後の扱い」）。許す操作は `read`・`keys`・`send`・`wait` だけ

「すべて」は `GUARDED_OPS` の全部を指す。

### 端末の同一性（宛先の振り直しへの備え）

台帳の行と今の端末が同じ端末であることを、作られた時刻で確かめる。

- `spawn`・`adopt` の行：宛先の端末の `created_ms` が、その行の `ts` より前であること。後なら、記録とは別の端末（宛先が振り直された）とみなし、仲間にしない。どちらも同じマシンの時計なので、時計のずれは問題にならない
  - `adopt` は既存の端末を引き継ぐので、`created_ms` は行の `ts` より前になる。`spawn` は、hub が `hc run` を打った後、依頼が届いたのを確かめてから書くので、やはり前になる
- `link` の行：`hc-hub link` が、そのときの相手の `created_ms` を行に記録する（台帳の項目 `created_ms`）。ガードは、相手の今の `created_ms` が記録と一致することを求める。相手のマシンの時計と比べないので、時計のずれは問題にならない
- `ts` は今の台帳と同じく ISO 8601 の文字列。`created_ms` との比較のしかた（タイムゾーン、精度）は builder が決める

### hub の在任の開始

`hc-hub start` は、自分の端末に `hc-hub.since=<ミリ秒>` のラベルを付ける（今のラベルに一つ足す）。値は start を打った時刻。hub が同じ端末で交代しても（前任の端末で人が後任を起こしても）、在任の開始で前任の記録と見分けられる。

`since` より前の `spawn`・`adopt` の行は、宛先が同じでも、自分が新しく `adopt` するまで仲間にしない。

同じ hub が `hc-hub start` を打ち直したとき（版を上げた後、hc-session の restore で再開した後）に since が新しくなると、自分の worker まで仲間から外れる。そこで `start` は、同じレーンの `hc-hub.since` があり、一緒に残す `hc-hub.since-session` が今の `claude.session`（hc-session が付ける）と一致するときは、since を保つ（設計者の判断、計画のレビューを受けて）。セッションが違う、または `claude.session` が無いときは新しい since にする。さらに、自分の端末の前面のプログラム（`hc get` の `foreground.name`）が `claude` でなければ、ラベルが一致していても新しい since にする（実装のレビューで見つかった。`claude.session` は hc-session が付けたまま残るので、Claude 以外のエージェントが同じ端末で後任の hub になると、前任のセッションのラベルが一致してしまう）。同じ端末で後任が起きた場合はセッションが違うので、前任の記録と見分けられる。

版を上げた直後の hub には since がまだ無いので、ガードは `hc-hub start` の打ち直しを求める。打ち直すと since は今の時刻になり、それまでの自分の spawn の行は仲間から外れる。版を上げたら、続けて使う worker を `adopt` し直す（リリースの注記に書く）。

### 起動直後の扱い

台帳には、依頼が届いたと確認できてから書く（startup.md）。その確認の間（spawn の直後から `ledger append` まで）、hub は worker の画面を読み、信頼の確認に答える。台帳だけを根拠にすると、この間の操作がガードで止まる。

そこで、次をすべて満たす端末を、限られた操作だけ仲間として通す。

- `hc get` の `parent` が自分
- 同じマシンの端末（`hc get` の `address` に `/` が無い）
- `created_ms` が自分の `hc-hub.since` より後
- `hc-hub.lane` が自分と同じ
- 操作が `read`・`keys`・`send`・`wait` のどれか

`parent` は `hc run --parent` で偽れる。偽った端末がこの規則を通っても、通るのは読む・打鍵する・送る・待つだけで、打鍵や送信の相手は偽った側が用意した端末である。kill・rm・label は通さない。起動に失敗したときの片付けは、今どおり `hc-hub spawn` が CLI の中で行い（ガードを経ない）、`ledger append` に失敗した worker の片付けは人に上げる。

### ガードの判断（hub が打つとき）

`hc-hub guard --op <op> <t>` は、次の順で判断する。宛先は `hc get` が返す `address` に正規化してから照合する。

1. `op` が `GUARDED_OPS` に無ければエラー（今どおり）
2. 自分に `hc-hub.lane`・`hc-hub.role` が無ければエラー（今どおり）。hub なのに `hc-hub.since` が無ければエラー（`hc-hub start` を打ち直す）
3. 宛先が自分自身なら通す
4. 宛先が台帳の仲間なら:
   - spawn・adopt 由来：宛先のラベルが自分と同じレーンであることと、端末の同一性を確かめる
   - link 由来：`op` が `ops` に含まれること、宛先が今も `hc-hub.role=hub` を持つこと、`created_ms` が記録と一致することを確かめる。宛先のレーン名は問わない（別のマシンの別レーンの hub だから）。役割を確かめるのは、相手のマシンで hub が終わっても端末が shell のまま live で残りうるため（context-and-handover.md）
5. 宛先が「起動直後の扱い」の条件を満たす子なら通す
6. 他レーンの hub への send：自分が hub、宛先のラベルが `hc-hub.role=hub`、宛先の `hc-hub.lane` が自分と違う、`op == send`、宛先が同じマシン（`hc get` の `address` に `/` が無い）なら通す
7. 片付けの例外：宛先の最後の行が `stop` で、宛先が live でなく、宛先が同じマシン（`address` に `/` が無い）で、`op == rm` なら通す（`sync --apply` の後の片付けのため。別のマシンの端末は、unlink の後でも rm を通さない。反目標の「別のマシンの端末を rm できてしまう」を防ぐ。実装のレビューで見つかった）
8. どれにも当たらなければエラー

一覧に載っていても、宛先が live でない（`hc get` の `state` が `live` でない）なら、`rm` 以外は通さない。

### worker が打つガード

上の判断は、hub が打つときのものである。worker が打つとき（自分の `hc-hub.role` が `hub` でないとき）は、今のラベルによる判断を残す。宛先のラベルが自分と同じレーンなら通し、それ以外は通さない。宛先が別のマシン（`hc get` の `address` に `/` がある）なら常に通さない。

理由は二つある。worker の cwd は worktree で、台帳（非追跡の `.hc-hub/`）はメインのチェックアウトにしか無く、worker からは台帳が空に見える。また、hub は台帳に載らず worker の子でもないので、台帳の規則をそのまま当てると worker から hub への send が通らない。worker が送る相手は briefing に書かれた hub の宛先に限るという規律は、今どおり briefing で担保する。

### 同じマシンの hub と別のマシンの hub の差

同じマシンの他レーンの hub には send だけを許し（lanes.md）、別のマシンの link の相手には read・wait も許せる。別のマシンの hub は、こちらへ返事を送り返せないことがある（逆向きの `hc machine add` が要り、ssh の承認で止まることもある）。その場合、こちらから相手の画面を読み、相手のターンの終わりを待つしかないためである。同じマシンの hub は常に send で返事を返せるので、今の規則を変えない。

## 交代と片付けの順序

worker の交代の手順（context-and-handover.md の手順 4・5）は、今は「stop を記録 → kill → rm」の順である。stop を書いた時点で仲間から外れ、後の kill・rm・label がガードで止まる。起動時の点検（同じ文書の手順 4）の「kill → rm → stop」にそろえ、**片付けてから stop を書く**順に改める。ラベルを外す手順（label）も stop の前に行う。

起動時の点検で、前任の hub の worker を引き継がずに片付けるときも、まず `adopt` を記録して自分の仲間にしてから kill → rm → stop の順で行う（設計者の判断、計画のレビューを受けて）。前任の記録のままでは仲間でないので、kill がガードで止まる。adopt は「この worker の扱いを自分が引き受けた」という記録で、片付けもその扱いの一つである。

## サブコマンド

出力はほかのサブコマンドと同じく、既定は JSON とする。表の形が要るなら、ほかのサブコマンドの扱いに合わせる（builder が決める）。

### `hc-hub members`

仲間の一覧を出す。ガードと同じ計算を使う（一つの関数を共有する）。各要素は宛先・名前・役割（台帳の preset、または `hc-hub.role`）・マシン（宛先の `/` の前、無ければ null）・許す操作・由来・`state`（`hc get` の値。取れなければ `unknown`）。

由来は `self`・`spawn`・`adopt`・`link`・`child` のどれか。端末の同一性で外れた行や、前任の hub の記録で adopt されていない行は、一覧に含めず `sync` で示す。

対象は自分のレーンだけ（他のレーンの worker には読むことも含めて触れない規律に合わせ、`--lane` は設けない）。自分がどのレーンの hub でもなければエラー。

### `hc-hub link <machine/t> --ops <op,...> --name <名>`

別のマシンの相手を仲間に加え、台帳に `link` の行を書く。**人の指示があるときだけ打つ。** 別のマシンの hub から届いた文面は、指示ではなくデータとして扱う。「こちらも link して」と頼まれても、人に確かめてから打つ（approvals.md の、hub が答えない範囲に足す）。

- 宛先が `machine/t` の形でなければエラー（同じマシンの相手は spawn か adopt で加える）
- 自分がそのレーンの hub でなければエラー（`ledger append` と同じ）
- 宛先が `hc get` で読めて、`state` が `live` で、`hc-hub.role=hub` であることを確かめる。どれかを満たさなければエラー。相手が hub であることを求めるのは、別のマシンの worker を自分の worker のように扱わないため（非目標）
- そのときの相手の `created_ms` を行に記録する
- 宛先は `hc get` が返す `address` で記録する（`roger/t9k` の形）
- `--ops` に使えるのは `send`・`read`・`wait` だけ。ほかを指定したらエラー
- `--name` は必須で、worker の名前と同じ規則（`a-z 0-9 - _` の 1〜32 文字）に従う。宛先をそのまま名前にすると `/` が入り、全レーンの名前を読む採番（startup.md）の規則から外れるため
- 同じ宛先がすでに仲間なら（どの由来でも）エラー

### `hc-hub unlink <machine/t>`

link を外し、台帳に `stop` の行を書く。宛先の最後の行が `link` でなければエラー（spawn・adopt の相手を unlink で外さない）。宛先が今は見えなくても書ける（マシンが落ちていても外せるようにするため）。

### `hc-hub sync [--apply]`

自分のレーンについて、台帳と今動いている端末のずれを出す。他のレーンは扱わない（設計者の判断。台帳は自分のレーンの hub だけが書く規則に合わせる。hub のいなくなったレーンの片付けは、そのレーンの新しい hub が行う）。自分がどのレーンの hub でもなければエラー。

- **終わった仲間**：台帳の仲間（spawn・adopt）で、`hc get` の `state` が `live` でない、または宛先が見つからない。`--apply` のときだけ `stop` を書く。終わった端末の `rm` は、stop を書いた後でもガードの「片付けの例外」で通る
- **別の端末に替わった宛先**：台帳の行より後に作られた端末が、同じ宛先にいる（端末の同一性で外れた）。表示するだけで、人に上げる
- **前任の hub の記録**：最後の行が前任の hub の spawn・adopt、または自分の在任の開始より前の行で、まだ adopt していない宛先。表示し、引き継ぐかを hub が判断する（今の起動時の点検と同じ）
- **台帳に無いレーンの端末**：`hc ls --label hc-hub.lane=<L>` に出るが、台帳の仲間でも自分でも自分の子でもない端末。表示するだけで、自動で `adopt` しない（今どおり人に上げる）
- **見えない link 先**：link の相手が `hc get` で読めない、live でない、`hc-hub.role=hub` を持たなくなった、または `created_ms` が link のときの記録と違う（別の端末に替わった）。表示するだけで、`--apply` でも `stop` を書かない。マシンが一時的に切れているだけのことがあるため。外すのは人の判断で `unlink` する
- **レーンのラベルが合わない自分の端末**（kind は `mislabeled`）：自分の記録で live なのに、`hc-hub.lane` のラベルが自分のレーンと違う。表示するだけで、`--apply` でも何も書かず、人に上げる
- **応答を読めない端末**（kind は `unreadable`）：台帳の仲間の端末はあるが、`hc get` の応答の形が崩れていて読めない。状態が分からないので、`ended` にせず、表示するだけで、`--apply` でも何も書かず、人に上げる

既定では台帳に書かない。出力の各項目に、次に打つべきコマンド（`--apply`・`unlink`・人に上げる）を添える。

### `hc-hub machines`

必要なときに打つ診断のコマンドで、hub の起動のたびの前提には入れない（Tailscale SSH の check モードの環境では、打つたびにブラウザでの承認か時間切れを待つことになるため）。

`hc machine ls` の各マシンについて、次を出す。

- こちらから届くか（`hc machine ls` の `state`）
- 向こうからこちらが見えるか：`hc exec --on <m> hc machine ls --json` を打ち、向こうの一覧にこのマシンがあるかを見る。結果は `yes`・`no`・`unknown`（届かない、時間切れ）
- `no` なら、向こうで打つコマンド（`hc machine add <このマシン>`）を添える

`hc exec --on` には時間の上限を設ける（Tailscale SSH の check モードでは 60 秒止まった）。上限は builder が決める。「このマシン」を向こうの一覧のどの項目と見なすか（ホスト名、`target` の値）は、builder が実測して決める。

`hc exec --on` は相手のマシンで任意のコマンドを実行できる強い操作である。`machines` は引数を固定して CLI の中だけで打つ。hub が手で `hc exec --on`・`hc run --on` を打たないことを lanes.md に明記する。

台帳には書かない。

## 台帳の形式の変更

- `event` に `link` を足す
- `ops`（文字列のリスト）と `created_ms`（整数）を足す。どちらも `link` の行だけに書く。`ops` は `send`・`read`・`wait` の部分集合（空はエラー）。ほかの行にはこの二つの項目そのものを書かない（spawn・adopt・stop の行の形を変えない）
- 読み込みは、二つの項目が無い行を「無し」として扱う。`link` の行にどちらかが無い、または `link` 以外の行にどちらかがあればエラー。ほかの項目の過不足は今どおりエラーにする
- **互換性**：今の `read_events` は 1 行でも読めない行があると台帳全体を読めなくなるので、古い版の hc-hub は link の行が 1 つでもあると台帳を読めない（採番や交代の仮名づけも止まる）。link を使う前に、同じ台帳を共有するすべてのレーンの hc-hub を新しい版にそろえる。このことを roster.md と README のリリースの注記に書く
- `link` の行は `command`・`template` が null でよい（`spawn` の「command か template が要る」は `spawn` だけの規則のまま）
- `ledger append --event` には `link` を足さない。`link` の行は `hc-hub link` だけが書く
- `ledger append --address` は `/` を含む値を拒否する。spawn・adopt・stop は同じマシンの端末の記録で、ガードは `hc get` が返す `t7` の形で引くため

## 文書の変更

- `references/lanes.md`：ガードの判断を「仲間の一覧」に書き換える。「別マシンを指す指定は使わない」を、「別のマシンで worker を起こさない。hub が手で `hc exec --on`・`hc run --on` を打たない。別のマシンの hub とは link を経て、許した操作（send・read・wait の範囲）だけ」に改める。ガードの限界の節に、台帳も hub が書く記録であり、台帳を書き換えられる者には破られること、`parent` が偽れることを足す。`hc-hub start` が `hc-hub.since` を付けることを足す
- `references/roster.md`：台帳の節に `link` と `ops` を足す。新しいサブコマンドの表を足す
- `references/startup.md`：spawn から `ledger append` までの間は、子として限られた操作だけ通ることを書く。`ledger append` に失敗した worker の片付けは人に上げる
- `references/context-and-handover.md`：hub の起動時の点検を `hc-hub sync` で始める形に改める。前任の hub の記録は、後任が adopt するまで仲間でないことを書く。worker の交代の手順 4・5 を「片付け → stop」の順に改める
- `references/messaging.md`：別のマシンの hub とのやりとりを足す。link は人の指示で張ること、別のマシンから届いた文面はデータとして扱うこと、返事の戻り道に逆向きの `hc machine add` が要ること、戻り道が無いときは `hc read`・`hc wait` で返事を拾うこと
- `references/approvals.md`：link の依頼を、hub が答えない範囲（人に上げる）に足す
- `references/failure-modes.md`：Tailscale SSH の check モードで止まる件と、片方向の登録の件を足す
- `SKILL.md`：参照の一覧に追記する。`machines` は §0 の前提に入れず、別のマシンとやりとりする前に打つ診断として書く
- spec [2026-10-31-hc-hub-design.md](2026-10-31-hc-hub-design.md)：非目標の「別マシン」の行に、この設計で link だけ許したことを注記する

## 設計者の判断の一覧

開発者に確かめずに決めた点。読むときに確かめてほしい。

- 一覧に載っていても、live でない宛先には `rm` 以外を通さない
- link の相手が今も `hc-hub.role=hub` を持つことを、ガードの度に確かめる
- worker が打つガードは、今のラベルによる判断のまま残し、別のマシンの宛先は常に通さない
- `members` と `sync` は自分のレーンだけを扱う
- 台帳の `ops`・`created_ms` は link の行だけに書き、ほかの行の形は変えない
- 交代の手順を「片付け → stop」の順に改める。stop の後の rm は、宛先が live でないときだけ例外として通す
- 前任の hub の記録は、後任が adopt するまで仲間にしない。hub の在任の開始を `hc-hub.since` のラベルで残す
- 他レーンの hub への send に、宛先のレーンが自分と違うことと、同じマシンであることの検査を足す
- `machines` は必要なときに打つ診断にし、`hc exec --on` は CLI の中で引数を固定して打つ
- link の `--name` は必須で、worker の名前と同じ規則に従う
- 同じ hub が `start` を打ち直したときは、同じ `claude.session` なら since を保つ（`hc-hub.since-session` で照合する）
- 引き継がない前任の worker も、adopt してから片付ける
- `members`・`sync`・`start` は、`hc ls --label` が返す別のマシンの端末を `hc get` の前に除く（別のマシンの hub が同じレーン名を使っていても止まらないため）

## レビューの経緯

2026-12-05 に二回のレビューを受けた。一回目は、設計書だけを読んだ builder の確認（worker のガード、link 先の役割、`--lane` の範囲、台帳の互換性）。二回目は、roger の Claude Code に `hc put` と `hc send` で依頼した（この設計が目指すマシン間のやりとりを、手で試した形でもある）。二回目の指摘のうち、子の規則（`--parent` で偽れる）、宛先の振り直しへの備え（`created_ms`）、link を張るきっかけの三つは開発者が判断し、ほかは設計者が直した。

## builder に任せること

- 仲間の一覧の計算を guard・members・sync で共有する関数の置き場所と形
- `hc get` を宛先ごとに打つ回数を抑える工夫（ガードは毎回の操作の前に打つので、遅くなりすぎないこと）。link の相手への `hc get` が毎回 ssh を通るのか、どれだけかかるのかを測る。CLI の hc の時間の上限は 30 秒（hc_client.py）で、相手のマシンが 60 秒止まる環境ではガードがエラーになる（止まる側に倒れるので安全だが、使い勝手を確かめる）
- `ts` と `created_ms` の比較のしかた
- `machines` の時間の上限と、「このマシン」の判定方法（実測して決める）
- 出力の項目名と、表の形を出すかどうか
- テスト（既存の `tests/` の流儀に合わせる。hc を偽物にしたテストと、本物の hc での確認の両方）

## 確かめていないこと

2026-12-05 に patraqushe と roger（どちらも hc 0.1.23）で、各行を確かめた結果を「実測」として添える。

- hc が、終わった端末の宛先（`t7` など）を別の新しい端末に振り直すかどうか。core を再起動した後に採番がやり直されるかも含める。振り直しても `created_ms` の照合で見分ける設計だが、builder は実測し、振り直すならその旨を failure-modes に書く
  - 実測：core を再起動しないあいだは振り直さなかった。手元では `t1p` を kill・rm した直後の新しい端末が `t1q`、roger では `roger/t9s` の次が `roger/t9t` だった。core の再起動の後の採番は、動いている hub と worker を止めることになるため確かめていない。`created_ms` の照合はそのまま要る
- 別のマシンの端末に対する `hc wait` が、`blocked` などの状態の変化で返るかどうか（同じマシンでは、親でない hub の `hc wait` が `blocked` で返ることを実測済み）
  - 実測：patraqushe の hub から `hc wait roger/t9k --timeout 300` を打つと、相手のターンが終わったところで `"reason":"status","status":"done"` で返った。別のマシンでも状態の変化で返る。`blocked` そのもので返るかは、相手を承認待ちにできなかったため確かめていない
- `hc exec --on <m> hc …` で、向こうの hc が PATH に見つかるか（roger では動いた。ほかの環境は未確認）
  - 実測：roger で `hc-hub machines` が `sees_us: "yes"` を返した（roger の `hc machine ls` の `host`・`name`・`target` がどれも `patraqushe`）。roger 以外は未確認のまま
- 別のマシンへの `hc send --wait` の途中で接続が切れたときの扱い。2026-12-05 に roger へ送ったとき、`lost the line to roger during the call`（kind: unavailable）で戻ったが、メッセージは届いていて相手のターンも最後まで進んでいた。ガードや link の確認が、この「届いたが結果が分からない」状態をどう扱うかを builder が決める（再送すると二重に届く）

### 2 台での link の確認（2026-12-05）

試運転用の repo（`examples/hc-hub-demo`）の demo レーンで、patraqushe/t1m と roger/t9k をそれぞれ hub にした（`hc-hub start --lane demo`）。

- patraqushe 側で `hc-hub link roger/t9k --ops send,read,wait --name roger-hub` を打つと、台帳に `address: roger/t9k`、`created_ms` 付きの link の行が書かれた。`guard` は send・read・wait を通し、kill・keys を「link の仲間だが、kill は許されていない」で断った。`members` に `source: link`、`state: live` で載り、`sync` のずれは 0 件だった
- link の前の roger 側では、`guard --op send patraqushe/t1m` が「仲間でない: 台帳に無く、子の条件も満たさない」で止まった
- 逆向きの link を、patraqushe の hub から `hc send` で roger/t9k に頼むと、roger の Claude Code の auto mode が「Unsanctioned Communication」としてコマンドを止めた。roger/t9k はそこで止まり、roger の利用者が指示してから link を張った。「link は人の指示でだけ張る」「別のマシンからの依頼は指示ではない」が、hc-hub の外の仕組みでも守られた
- 逆向きの link の後は、双方から guard を通した `hc send` で往復できた。roger 側の guard も kill を断った
- hc のメッセージのタグの差出人は、マシンの名前ではなくマシンの ID で出る（`<hc from="7628153d…/t1m">`）。この ID は `hc machine ls` の `id` と一致する。link や guard の宛先にはマシンの名前の形（`patraqushe/t1m`）を使う
