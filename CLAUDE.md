# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## プロジェクト概要

SiteSorter は、建設現場のプロジェクトフォルダを整理するデスクトップアプリケーション（Windows メイン、Linux 対応）。PySide6 GUI にシステムトレイアイコン、常時前面表示のドラッグ＆ドロップゾーン、バッチ仕分け、完全な元に戻す機能を備える。PyInstaller でスタンドアロン `.exe` として配布。

## コマンド

**環境セットアップ（Windows）:**
```bat
setup.bat          # venv 作成 → pip install -r requirements.txt → テスト実行
```

**アプリ起動:**
```bat
起動.bat            # venv 経由で起動（コンソール非表示）
# または直接:
venv\Scripts\pythonw.exe main.py
```

**テスト実行:**
```bash
python test_core.py       # コアエンジンテスト（分類・履歴・アンドゥ・EXIF）
python test_phase_d.py    # Phase D 機能テスト
python test_phase_e.py    # Phase E 機能テスト
python test_theme.py      # テーマ「深夜放送」・画面の動き・返事ボタン・残り時間
python test_update.py     # 自動更新（手元のHTTPサーバーを配布元に見立てる）
python test_ui.py         # 画面まわり（起動・ドロップゾーン・二重起動・エラー記録・学習・「送る」・zip展開・提出パッケージ）。画面なし環境は QT_QPA_PLATFORM=offscreen
```

**EXE ビルド:**
```bat
build.bat          # dist\SiteSorter.exe を生成（--onefile --noconsole）
```

## アーキテクチャ

### モジュール構成

```
main.py              # エントリポイント: QApplication・トレイ・MainWindow・DropZone
config.py            # 設定の読み書き・旧 APPDATA パスからの自動マイグレーション
version.py           # アプリの版番号（配布のたびに上げる）
make_latest.py       # 配布用の案内状 latest.json を作る（Release ワークフロー用）
rules.py             # ルールの読み書き・v1→v2 自動マイグレーション・フォルダ定義
core/
  organizer.py       # ファイル分類＋移動エンジン（539行）
  history.py         # アンドゥスタック（最大50バッチ）
  capacity.py        # ディスク容量計算（キャッシュあり）
  worker.py          # 非同期処理用 QThread ワーカー（一括仕分け・容量計算・zip 展開）
  unzip.py           # 受領 zip の自動展開と、その取り消し
  submit.py          # 提出パッケージ（コピー＋提出一覧CSV＋zip）の作成
  updater.py         # 自動更新（確認・取得・EXE の差し替え）
  versions.py        # 旧バージョンサフィックス検出（正規表現）
ui/
  main_window.py     # 3ページサイドバー: ダッシュボード／履歴／設定（663行）
  drop_zone.py       # 常時前面表示のドラッグ＆ドロップウィジェット
  theme.py           # テーマ定義（Earth・Night・onair=「深夜放送」）と同梱書体の読み込み
  fx.py              # 画面の動きの時計（`fx.run()`。設定「動き」が切なら終わりの形だけ描く）
  parts.py           # 自前で描く部品（ボタン・入切・選択肢・一覧・棒・控え・切り替えの幕）
  zone_skin.py       # ドロップゾーンの板（深夜放送の絵と動き）
  dialogs.py         # 確認ダイアログ（複数マッチ・zip・フォルダ・学習の確認）
  sendto.py          # 右クリック「送る」: 起動引数・起動中インスタンスへの受け渡し（QLocalServer）・ショートカット作成
  archive_dialog.py  # 旧バージョンアーカイブ UI
  retry_dialog.py    # 失敗・ロックファイルのリトライ UI
  rule_editor.py     # ソートルール編集 GUI（JSON バックエンド）
  submit_dialog.py   # 提出パッケージ作成ダイアログ
```

### データフロー

**バッチ仕分け（Inbox）:**
1. `organizer.preflight(base)` — Inbox をスキャンし、複数マッチ・zip ファイルをユーザー確認用にフラグ
2. ユーザーがダイアログで競合を解決
3. `organizer.organize(base, resolver_callback)` — 各ファイルを分類して移動／コピー
4. 操作を1バッチエントリとして `history.json` に記録

**ドラッグ＆ドロップ（DropZone）:**
0. 落とした場所でモードが決まる（`DropZone.mode_at()`）: 上の大きな枠＝通常、下の「提出」「受領」枠＝そのモード。トグルボタンは廃止
1. `organizer.ingest_drop(base, paths, toggle)` — ファイルを即時分類・移動
2. トグルモードで移動先が変わる: `None` = 通常分類、`submit` = 11 または 10、`receive` = 12。フォルダ（トグルなし）は `resolver("folder")` で `expand`（直下を個別仕分け）/ `keep`（丸ごと Inbox）/ `others`（丸ごと 90_その他）/ `None`（キャンセル）
   `submit` で元のファイルが 10_図面_作業用 の中にあるとき（と zip）は 11 だけにコピーする（10 へもコピーすると同じ図面が増える）
3. ロック中・書き込み中・移動に失敗したファイルは理由をログに残してスキップし、`skipped` で画面に知らせる（`_note_failure()`。再試行できる）
4. 結果（`summarize_ops()` による移動先フォルダ別の件数・未処理件数）をドロップゾーンに表示し、表示中は「元に戻す」/ Ctrl+Z で `History.undo_batch()` によりそのドロップのバッチだけを取り消す（バッチIDは `_batch_id()` でマイクロ秒単位）。「開く」はいちばん多く入ったフォルダを開く（`open_target()` → `reveal()`。Windows はファイルを選択した状態）

**右クリック「送る」（ui/sendto.py）:**
1. 設定画面のボタンで `%APPDATA%\Microsoft\Windows\SendTo` に「SiteSorter で仕分け／提出／受領」のショートカットを作る（PowerShell + WScript.Shell）
2. ショートカットは `SiteSorter.exe --sendto normal|submit|receive ファイル…` で起動。既に起動中なら（ロック取得失敗）、`QLocalServer`（同じユーザーのみ）経由で起動中のインスタンスに渡して終了する
3. 受け取った側は `DropZone.receive_paths()` でドロップと同じ流れで処理（ゾーンを隠していれば結果表示の間だけ表示）

**受領 zip の自動展開（core/unzip.py）:**
1. ドロップ・Inbox 一括仕分け・再試行で 12_社外受領データ 配下へ移動した zip（`received_zips()`）を、`MainWindow.extract_received()` が `ExtractWorker`（別スレッド）で展開する。設定 `auto_extract_zip`（既定 ON）で止められる
2. 原本の zip は残し、同じフォルダに展開。中身が1つのフォルダだけならそのフォルダ名で展開（二重フォルダにしない）。元の更新日時を残す
3. 展開の操作（`extract`）は元の移動と同じバッチで履歴に記録。取り消しは zip の中身と同じファイル（サイズ一致）だけを消し、後から追加されたファイルは残す（`undo_extract()`）
4. ドロップゾーンは展開中「📦 展開中… N%」を出し、終わるまで「戻す」「開く」を出さない

**提出パッケージ（core/submit.py・ui/submit_dialog.py）:**
- 選んだファイルを `11_図面_提出済/<日付>_提出_<件名>/` にコピーし、`提出一覧.csv`（UTF-8 BOM・上に提出日/提出先/件名/備考）と同名の zip を作る。元のファイルは動かさない
- 操作は create（フォルダ・一覧・zip）と copy で記録し、元に戻すとすべて消える。途中で失敗したら作りかけを消す

**メイン画面（ui/main_window.py）:**
- Inbox 一覧の「仕分け先（予定）」は `organizer.preview_dest()`（ファイルは開かない。auto / ask=要確認 / skip=対象外）。`_dest_for()` の仕分け先を変えたらこちらも合わせる
- 履歴は `History.batches()` で1回の処理ごとに表示し、選んだ処理を `undo_batch()` で戻す。戻す前に `History.moved_on_by()` で、別の処理がさらに動かしたファイルでないか確かめる（先に戻すと移動先に無く、履歴から外れてしまうため）
- 現場が未設定・見つからないときは `work_area` を隠して案内（`guide`）を出す。切り替えは `refresh_inbox()`

**テーマ「深夜放送」と画面の動き（ui/theme.py・fx.py・parts.py・zone_skin.py）:**
- 起動中にテーマが替わるので、部品は作るときでなく描くたびに `theme.is_onair()` を見る。深夜放送以外では `super()` に任せ、アース・ナイトの見た目を変えない。全テーマで使うのは `PillButton`（戻せる残り時間）と `ReplyButton`（その場で返事）だけ
- ボタンは `QPushButton` でなく `FxButton` を使う（`short` は幅が足りないときの短い字）。アイコンは `_icon(btn, 名前, 色の役割)` で付ける（テーマを替えると `_recolor_icons()` が付け直す）
- 動きは必ず `fx.run()` で作る。切のときは `fn(1.0)` と `done` がすぐ呼ばれるので、`done` から自分を呼び直す繰り返しは書かない（`loop=True` を使う）。1つの動きは0.6秒以内、「DONE」だけ0.9秒
- `Stage`（幕）はクリックを通す。中身は先に切り替え、幕は写し取った絵を動かすだけなので、動きを止めても結果は同じ
- ドロップゾーンの文字の元は `DropZone._say()` で入れるラベル。深夜放送では `ZoneLabel` が自分を描かず、`ZonePanel` が同じ内容を描く。結果の行が入りきらなくても「⚠」の行は必ず出す（`pick_lines()`）
- 書体は `assets/fonts`（M PLUS 1・Anton。SIL OFL。ライセンス文を一緒に置く）。Windows では太さごとに書体の名前が違うので、名前を直に書かず `theme.font()` を使う
- 部品の属性に Qt のメソッド名（`x`・`y`・`font`・`style` など）を使わない

**自動更新（core/updater.py）:**
0. 通信は `_ssl_context()` を使う（Windows の証明書＋同梱の certifi）。Windows の証明書だけだと、EXE の Python 3.12 では GitHub への接続が失敗することがある。更新まわりを変えたら、ソースからだけでなく EXE で GitHub につないで確認する
1. `Updater` が起動10秒後と6時間ごとに GitHub Releases の `latest.json` を daemon スレッドで読み、新しければ EXE を `%APPDATA%\SiteSorter\update` に取得して sha512 を照合する。EXE で動いているとき（`sys.frozen`）だけ働く
2. 準備ができると `MainWindow.update_banner` とトレイで通知。「再起動して更新」または通常の終了で、`main.finish_update()` が `app.exec()` のあと（ワーカー完了後・ロックを持ったまま）に差し替える
3. `replace_exe()` は同じフォルダへコピー → 照合 → 今の EXE を `.old` に改名 → 新しい EXE を置く。失敗したら元に戻す。`.old` は次の版が起動して10秒後に消す。差し替えた版は `applied.json` に記録し、手動で前の版に戻したときは同じ版へ自動更新しない
4. 公開は `.github/workflows/release.yml`（手動実行・main のみ・同じ版は公開不可）。`latest.json` の形式やファイル名 `SiteSorter.exe` を変えると、配布済みのアプリが更新できなくなる

**学習ルール（rules.LEARNED）:**
- 確認画面（複数該当・zip）で移動先を選んだ直後に「次回から自動で仕分けますか？」と尋ね、「覚える」なら {キーワード, 拡張子, 移動先} を rules.json の `learned` に保存（`rules.learn()`）。キーワード候補は `rules.suggest_keyword()`（前後の日付・番号・版数を除く）
- ルール編集の「学習ルール」タブで変更・削除できる。Inbox・11_図面_提出済・99_Archive・現場外は移動先にできない

**分類優先順位（高 → 低）:**
1. トグルモード上書き（submit → フォルダ 11 または 10、receive → 12）
2. 学習ルール（確認画面での選択を覚えたもの。キーワード＋拡張子、大文字小文字は区別しない）
3. キーワードマッチ（ファイル名に設定キーワードを含む）
4. 拡張子マッチ（フォルダの拡張子リストに一致）
5. デフォルト → `90_その他`
6. 複数マッチ・zip → ユーザー判断が必要

### 標準フォルダ構成（v2）

```
00_Inbox               ← 起点。すべてのファイルはここから始まる
10_図面_作業用          ← CAD 作業ファイル
11_図面_提出済          ← 提出済図面（上書き禁止の意図で扱う）
12_社外受領データ        ← 外部受領データ
13_図面_PDF            ← PDF 図面
20_測量データ           ← 測量データ
21_3Dスキャン/
  01_RAWデータ_FLS
  02_プロジェクトデータ
  03_エクスポート点群
30_現場写真             ← 写真。EXIF 日付を読み取り YYYY-MM-DD サブフォルダを作成
40_報告書・書類          ← 報告書・書類
90_その他               ← 未分類
99_Archive_旧データ     ← 旧バージョンアーカイブ
```

### 設定ファイル（ユーザーごと）

`%APPDATA%\SiteSorter`（Windows）/ `~/.config/SiteSorter`（Linux）に保存。旧パスからは自動マイグレーション:

- `settings.json` — テーマ・画面の動き（`motion`）・現場フォルダパス・ドロップゾーン位置・容量キャッシュ・テンプレート
- `rules.json` — フォルダ定義（キーワード・拡張子）。v1→v2 マイグレーション内蔵
- `history.json` — アンドゥスタック（直近50バッチ。操作が計1万件を超えたら古いバッチから外すが、バッチの途中では切らない＝一部だけ戻らないのを防ぐ）。操作の種類: move / copy / copy_dual / extract（zip 展開）/ create（作成物）

JSON 読み込みの最大ファイルサイズ: **10 MB**（メモリ枯渇防止のため強制）

### セキュリティ上の不変条件

以下は削除禁止の重要な制約:
- `organizer.py` の `_safe_path()` — すべての移動先パスがサイトルート内に収まることを検証（パストラバーサル対策）
- ファイル操作前にシンボリックリンクを拒否
- 書き込み中ファイルはダブルスタット（0.5秒間隔）で検出してスキップ。待機は呼び出しごとに1回（`_writing_set()`）で、ファイルごとに待たない（ドロップ処理はGUIスレッドで動くため、ファイル数に比例して画面が固まる）。ドロップゾーンでは `sleep` せず、`drop_snapshot()` → `QTimer` で0.5秒後に `ingest_drop(..., snapshot=)` を呼ぶ（GUIスレッドで待つとエクスプローラのドラッグ操作が終われず、ドラッグ画像が画面に残る）。ドロップ経路では作成・更新から `QUIET_SECONDS`（2秒）以上経ったファイルは待機を省く（コピー途中のファイルは作成・更新日時が新しいので必ず待機付きチェックに回る。使用中は `is_locked()` で検出）
- ロックファイルは捕捉して `retry_dialog.py` に渡す
- 現場フォルダそのもの・その親・構成フォルダ（`rules.all_dirs()`）は `is_protected()` でドロップ・仮置きの対象外（移動すると現場の構成が崩れる）
- ルールのフォルダ名は `rules.valid_folder_name()` で現場内の相対パスに限る（絶対パス・`..` 不可）。`ensure_structure()` も現場外には作らない
- 移動は失敗時に中途半端な状態を残さない: 別ドライブ移動で元を消せなければコピーを消す（`move_file`）、フォルダのコピー失敗時は途中のコピーを消す（`move_tree`）、提出の2箇所目のコピー失敗時は1箇所目を消す
- 元に戻すとき、コピー・展開・作成（提出一覧など）の後に編集されたファイルは消さない（`organizer.edited_since()`。操作の `time` は作り終えた時刻にする。更新日時が操作の時刻より新しいもの）。ドライブ未接続の操作は履歴に残す
- 終了時は `MainWindow.wait_for_worker()` がワーカーを待ち、完了通知まで受け取って履歴に記録する（待つだけだと記録されない）。通知を受けて新しいワーカーが始まることがあるので、「新しく始まったものが無い」ことを確かめて終える（`isRunning()` で判断すると、一瞬で終わった分の通知を受け損ねる）
- スキップ項目（`retry_items`）は元の現場 `base` を持ち、再試行はその現場で行う
- 元に戻せなかった操作（使用中など）は履歴に残して再試行可能にする。移動先が消えている操作だけ履歴から外す（`History._undo_ops`）。展開の取り消しに失敗したら、照合に使う zip も動かさず一緒に残す
- 履歴の保存に失敗しても例外にしない（`History._save` → `on_error`）。ファイルは移動済みなので、止めると画面が固まり「元に戻す」も失われる
- settings.json / rules.json / history.json は `config.write_json_atomic()`（一時ファイル → 置き換え）で保存する。読めなかったファイルは `.broken` に控えを残す
- zip の展開は展開先の外に書かない（`../`・絶対パス・ドライブ指定の項目は飛ばす）。パスワード付き・壊れた zip・空き容量不足・申告より大きい中身は展開せず、途中まで展開した分は消す。UTF-8 フラグの無いファイル名は、作成元（`create_system`）が Mac/Unix なら UTF-8、それ以外は cp932 から読み直す
- アプリの終了は `QApplication.exit()` を使う。`quit()` は、×で隠れるだけのメイン画面（`closeEvent` が ignore）が開いていると取り消されることがある
- 更新ファイルは sha512 の照合に通ったものだけを使い、差し替え直前にも照合する。仕分け・展開の途中は再起動しない
- 二重起動は `QLockFile`（`%APPDATA%\SiteSorter\SiteSorter.lock`）で防ぐ。想定外の例外は `error.log` とログ画面に出す（EXE はコンソールが無い）
- 仕分けループ内の失敗はファイル単位で捕捉し、移動済み分の操作（Undo用）を失わない。`SortWorker` は例外時も `finished_batch` を必ず送る

### テストの規約

`tempfile.mkdtemp()` で独立したフォルダツリーを作成し、ファイル／サブフォルダを手動セットアップしてコア関数を直接呼び出す（モックフレームワークなし）。アサーションは合否カウンターを使った手動チェック。新しいテストを追加する際は `test_core.py` のパターンに従う: 一時ディレクトリ作成 → シナリオセットアップ → 関数呼び出し → アサーション → クリーンアップ。

各テストファイルは本体モジュールを import する前に `APPDATA`（Linux は `HOME`）を一時フォルダへ向ける。`config.py` は import 時に保存先を決めるため、これを怠ると実環境の `%APPDATA%\SiteSorter\rules.json` を書き換え・削除してしまう。新しいテストファイルにも同じ冒頭処理を入れること。
