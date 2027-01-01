# -*- coding: utf-8 -*-
"""エンジンv2テスト（setup.batから実行される）"""
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime

# 設定の保存先を一時フォルダへ切り替えてから本体を読み込む。
# このテストは rules.json を書き換え・削除するため、実環境の
# %APPDATA%\SiteSorter（ユーザーのルール）を壊さないよう隔離する。
DATA_TMP = tempfile.mkdtemp(prefix="sitesorter_data_")
os.environ["APPDATA"] = DATA_TMP  # Windows
os.environ["HOME"] = DATA_TMP     # Linux（~/.config）

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rules
from core.organizer import ensure_structure, organize, ingest_drop
from core.history import History

if not rules.RULES_PATH.startswith(DATA_TMP):
    sys.exit("中止: rules.json の保存先が一時フォルダではありません: " + rules.RULES_PATH)

ok = ng = 0
def check(name, cond):
    global ok, ng
    print(("  OK " if cond else "  NG ") + name)
    ok += bool(cond); ng += not cond

TODAY = datetime.now().strftime("%Y-%m-%d")
base = tempfile.mkdtemp(prefix="v2_")
inbox = os.path.join(base, rules.INBOX)
ensure_structure(base)
p = lambda *a: os.path.join(base, *a)
def put(d, name, data=b"x"):
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, name); open(fp, "wb").write(data); return fp

def count_waits(fn):
    """fn を実行し、(待機した回数, 戻り値) を返す。

    かかった時間で判定すると、ディスクの遅い機械ではフォルダ作成だけで超えてしまう
    """
    waits, real = [], time.sleep
    time.sleep = waits.append
    try:
        result = fn()
        return len(waits), result
    finally:
        time.sleep = real

print("[1] classify 優先順位")
check("キーワード>拡張子: 座標一覧.pdf→20", rules.get_destination("座標一覧.pdf") == "20_測量データ")
check("csv既定→20", rules.get_destination("data.csv") == "20_測量データ")
check("csv+キーワード→40", rules.get_destination("報告書一覧.csv") == "40_報告書・書類")
check("受領キーワード→12", rules.get_destination("支給データ.dwg") == rules.RECEIVE_DIR)
check("複数マッチ検出", "multi" in rules.classify("座標報告書.pdf"))
check("zip要確認", "zip" in rules.classify("納品.zip"))
check("点群→21/03", rules.get_destination("scan.las") == "21_3Dスキャン/03_エクスポート点群")
check("ルール外→90", rules.get_destination("メモ.txt") == rules.OTHERS)

print("[1b] 図面PDF判定（13_図面_PDF）")
check("拡張子.pdf既定→13", rules.get_destination("資料.pdf") == rules.DRAWING_PDF_DIR)
check("図面キーワード→13", rules.get_destination("A-1平面図.pdf") == rules.DRAWING_PDF_DIR)
check("報告書キーワード優先→40", rules.get_destination("完成報告書.pdf") == "40_報告書・書類")
check("DWGの「図」は誤爆しない", rules.get_destination("平面図.dwg") == rules.WORK_DIR)
check("13_図面_PDFがall_dirsに含まれる", rules.DRAWING_PDF_DIR in rules.all_dirs())

print("[2] Inbox一括仕分け（multi/zipはスキップ、ロック検知）")
put(inbox, "道路.dwg"); put(inbox, "座標.csv"); put(inbox, "納品.zip")
put(inbox, "座標報告書.pdf"); put(inbox, "支給図面.dxf")
put(inbox, "編集中.dwg"); put(inbox, "編集中.dwl")  # ロック
logs = []
ops = organize(base, log_cb=logs.append)
check("dwg→10", os.path.exists(p(rules.WORK_DIR, "道路.dwg")))
check("受領キーワードは12/日付_受領へ", os.path.exists(p(rules.RECEIVE_DIR, f"{TODAY}_受領", "支給図面.dxf")))
check("zipはInboxに残る", os.path.exists(p(rules.INBOX, "納品.zip")))
check("multiはInboxに残る", os.path.exists(p(rules.INBOX, "座標報告書.pdf")))
check("ロック中はスキップ", os.path.exists(p(rules.INBOX, "編集中.dwg")))
check("スキップ理由がログに", any("複数カテゴリ" in l for l in logs) and any("ロック検知" in l for l in logs))

print("[3] resolverで解決")
ops2 = organize(base, resolver=lambda kind, name, cands: (cands[0] if kind == "multi" else rules.OTHERS))
check("multi解決→20", os.path.exists(p("20_測量データ", "座標報告書.pdf")))
check("zip解決→90", os.path.exists(p(rules.OTHERS, "納品.zip")))

print("[4] 提出トグル（同時コピー・zip例外・元ファイル維持）")
desk = tempfile.mkdtemp(prefix="desk_")
f1 = put(desk, "平面図.dwg"); f2 = put(desk, "納品物.zip")
ops3 = ingest_drop(base, [f1, f2], toggle="submit")
check("10へコピー", os.path.exists(p(rules.WORK_DIR, "平面図.dwg")))
check("11/日付_提出へコピー", os.path.exists(p(rules.SUBMIT_DIR, f"{TODAY}_提出", "平面図.dwg")))
check("元ファイル維持", os.path.exists(f1) and os.path.exists(f2))
check("zipは11のみ", os.path.exists(p(rules.SUBMIT_DIR, f"{TODAY}_提出", "納品物.zip"))
      and not os.path.exists(p(rules.WORK_DIR, "納品物.zip")))
check("copy_dual記録", any(o["op"] == "copy_dual" for o in ops3))

print("[5] 受領トグル（ファイル=日付フォルダ / フォルダ=丸ごと）")
f3 = put(desk, "元図.pdf")
d1 = os.path.join(desk, "受領フォルダ"); put(d1, "中身.dwg")
ops4 = ingest_drop(base, [f3, d1], toggle="receive")
check("ファイル→12/日付_受領", os.path.exists(p(rules.RECEIVE_DIR, f"{TODAY}_受領", "元図.pdf")))
check("フォルダ→12直下丸ごと", os.path.exists(p(rules.RECEIVE_DIR, "受領フォルダ", "中身.dwg")))

print("[6] トグルなしドロップ（即仕分け、未確定はInbox仮置き、フォルダ=維持移動）")
f4 = put(desk, "断面.dxf"); f5 = put(desk, "謎ファイル.zip")
d2 = os.path.join(desk, "現場データ一式"); put(d2, "x.csv")
ops5 = ingest_drop(base, [f4, f5, d2])
check("dxf即仕分け→10", os.path.exists(p(rules.WORK_DIR, "断面.dxf")))
check("zip未確定→Inbox仮置き", os.path.exists(p(rules.INBOX, "謎ファイル.zip")))
check("フォルダ維持移動→Inbox", os.path.exists(p(rules.INBOX, "現場データ一式", "x.csv")))

print("[7] フォルダexpand（直下1階層のみ）")
d3 = os.path.join(desk, "展開対象"); put(d3, "y.sim"); 
sub = os.path.join(d3, "深い階層"); put(sub, "z.dwg")
ops6 = ingest_drop(base, [d3], resolver=lambda k, n, c: "expand" if k == "folder" else None)
check("直下ファイルは仕分け", os.path.exists(p("20_測量データ", "y.sim")))
check("サブフォルダはInboxへ", os.path.exists(p(rules.INBOX, "深い階層", "z.dwg")))

print("[8] 履歴v2: バッチUndo・copy_dual Undo・50件制限・旧形式移行")
hist = History(os.path.join(base, "h.json"))
hist.record(ops3)  # 提出（copy_dual + copy）
n = hist.undo_last()
check("提出Undoで2箇所削除", not os.path.exists(p(rules.WORK_DIR, "平面図.dwg"))
      and not os.path.exists(p(rules.SUBMIT_DIR, f"{TODAY}_提出", "平面図.dwg"))
      and not os.path.exists(p(rules.SUBMIT_DIR, f"{TODAY}_提出", "納品物.zip")))
check("元ファイルは残る", os.path.exists(f1))
hist.record(ops4)
hist.undo_last()
check("受領Undoで復元", os.path.exists(f3) and os.path.exists(os.path.join(d1, "中身.dwg")))
big = [{"op": "move", "src": f"/a/{i}", "dst": f"/b/{i}", "time": "t", "batch": str(i)} for i in range(80)]
hist.record(big)
check("50件制限", len(hist.recent()) == 50)
old_path = os.path.join(base, "old.json")
json.dump([[{"src": "/s1", "dst": "/d1", "time": "t"}], [{"src": "/s2", "dst": "/d2", "time": "t"}]],
          open(old_path, "w"))
h2 = History(old_path)
check("旧形式の自動移行", len(h2.recent()) == 2 and h2.recent()[0]["op"] == "move")

print("[9] rules.json v1→v2移行")
v1 = {"10_図面・CAD": [".dwg"], "20_測量データ": [".csv"]}
json.dump(v1, open(rules.RULES_PATH, "w", encoding="utf-8"), ensure_ascii=False)
rules.load_rules()
check("v1フォルダ維持", "10_図面・CAD" in rules.FOLDERS)
check("キーワード辞書が補完される", rules.KEYWORDS.get("20_測量データ"))
saved = json.load(open(rules.RULES_PATH, encoding="utf-8"))
check("v2形式で保存", "folders" in saved and "keywords" in saved)
os.remove(rules.RULES_PATH)
rules.load_rules()
check("既定に復帰", rules.WORK_DIR in rules.FOLDERS)

print("[9b] 既存rules.json(v2)への13_図面_PDF自動追加")
old_v2 = {
    "folders": {rules.WORK_DIR: [".dwg"], "40_報告書・書類": [".pdf", ".xlsx"]},
    "keywords": {"40_報告書・書類": ["報告書"]},
    "project_exts": [],
}
json.dump(old_v2, open(rules.RULES_PATH, "w", encoding="utf-8"), ensure_ascii=False)
rules.load_rules()
check("13_図面_PDFが追加される", rules.DRAWING_PDF_DIR in rules.FOLDERS)
check("図面PDFキーワードが追加される",
      rules.KEYWORDS.get(rules.DRAWING_PDF_DIR) == rules.DRAWING_PDF_KEYWORDS)
check("40から.pdfが除去される", ".pdf" not in rules.FOLDERS["40_報告書・書類"])
check("既存設定(40のxlsx等)は維持", ".xlsx" in rules.FOLDERS["40_報告書・書類"])
saved2 = json.load(open(rules.RULES_PATH, encoding="utf-8"))
check("移行結果が保存される", rules.DRAWING_PDF_DIR in saved2["folders"])
os.remove(rules.RULES_PATH)
rules.load_rules()

print("[10] project_exts反映")
rules.save_rules(project_exts=[".lsproj", "rcp"])
check("21/02に反映（.付与/正規化）", {".lsproj", ".rcp"} <= rules.FOLDERS[rules.PROJECT_FOLDER])
os.remove(rules.RULES_PATH); rules.load_rules()


print("[12] preflight（事前確認リスト）とフォルダキャンセル")
from core.organizer import preflight
base3 = tempfile.mkdtemp(prefix="v2c_")
ensure_structure(base3)
ib = os.path.join(base3, rules.INBOX)
open(os.path.join(ib, "座標報告書.pdf"), "wb").write(b"x")
open(os.path.join(ib, "謎.zip"), "wb").write(b"x")
open(os.path.join(ib, "普通.dwg"), "wb").write(b"x")
pend = preflight(base3)
kinds = {k for _, k, _ in pend}
check("multi/zipのみ検出", len(pend) == 2 and kinds == {"multi", "zip"})
desk3 = tempfile.mkdtemp(prefix="desk3_")
dC = os.path.join(desk3, "キャンセル対象"); os.makedirs(dC)
open(os.path.join(dC, "f.dwg"), "wb").write(b"x")
opsC = ingest_drop(base3, [dC], resolver=lambda k, n, c: None)
check("フォルダキャンセルで元の場所に残る", os.path.exists(os.path.join(dC, "f.dwg")) and not opsC)
# 決定辞書resolver（メイン処理の方式）
decisions = {"座標報告書.pdf": "40_報告書・書類", "謎.zip": rules.OTHERS}
ops_d = organize(base3, resolver=lambda k, n, c: decisions.get(n))
check("決定辞書で一括解決", os.path.exists(os.path.join(base3, "40_報告書・書類", "座標報告書.pdf"))
      and os.path.exists(os.path.join(base3, rules.OTHERS, "謎.zip"))
      and os.path.exists(os.path.join(base3, rules.WORK_DIR, "普通.dwg")))
shutil.rmtree(base3); shutil.rmtree(desk3)


print("[13] 写真EXIF撮影日（既存機能の退行確認）")
base2 = tempfile.mkdtemp(prefix="v2p_")
ensure_structure(base2)
from PIL import Image
img = Image.new("RGB", (10, 10))
ex = Image.Exif(); ex[36867] = "2026:05:20 10:00:00"
img.save(os.path.join(base2, rules.INBOX, "現場A.jpg"), exif=ex)
Image.new("RGB", (10, 10)).save(os.path.join(base2, rules.INBOX, "スクショ.png"))
organize(base2)
check("EXIF日付フォルダ", os.path.exists(os.path.join(base2, "30_現場写真", "2026-05-20", "現場A.jpg")))
pdirs = os.listdir(os.path.join(base2, "30_現場写真"))
check("EXIFなしフォールバック", any(
    os.path.exists(os.path.join(base2, "30_現場写真", d, "スクショ.png")) for d in pdirs))
shutil.rmtree(base2)

print("[14] ドロップの書き込み中チェック（待機は1回だけ・判定は維持）")
import threading
import time
base4 = tempfile.mkdtemp(prefix="v2w_")
ensure_structure(base4)
desk4 = tempfile.mkdtemp(prefix="desk4_")
many = [put(desk4, "w%02d.dwg" % i) for i in range(6)]
t0 = time.perf_counter()
ops_w = ingest_drop(base4, many)
check("6件でも待ちは1回分（2秒未満）", time.perf_counter() - t0 < 2.0 and len(ops_w) == 6)
growing = put(desk4, "書込中.dwg")
stop = threading.Event()
def _writer():
    with open(growing, "ab") as fw:
        while not stop.is_set():
            fw.write(b"x"); fw.flush(); time.sleep(0.02)
th = threading.Thread(target=_writer); th.start()
time.sleep(0.1)
sk_w = []
try:
    ingest_drop(base4, [growing], toggle="receive", skipped=sk_w)
finally:
    stop.set(); th.join()
check("書き込み中はスキップ（toggle付きで収集）", len(sk_w) == 1
      and sk_w[0]["reason"] == "書き込み中" and sk_w[0]["toggle"] == "receive")
check("書き込み中のファイルは元の場所に残る", os.path.exists(growing))
shutil.rmtree(base4); shutil.rmtree(desk4)

print("[15] 一括仕分け中にInboxのファイルが消えても止まらない")
base5 = tempfile.mkdtemp(prefix="v2g_")
ensure_structure(base5)
ib5 = os.path.join(base5, rules.INBOX)
for n in ("a.dwg", "b.dwg", "c.dwg"):
    put(ib5, n)
def _vanish(done, total, name):
    gone = os.path.join(ib5, "c.dwg")
    if name == "a.dwg" and os.path.exists(gone):
        os.remove(gone)  # 処理中にエクスプローラで削除された想定
logs5 = []
try:
    ops_g = organize(base5, progress_cb=_vanish, log_cb=logs5.append)
    raised = None
except Exception as e:
    ops_g, raised = [], e
check("例外で止まらない", raised is None)
check("移動済みの2件は操作リストに残る（Undo可能）", len(ops_g) == 2)
check("消えたファイルは理由がログに出る",
      any("c.dwg" in l and "見つかりません" in l for l in logs5))
shutil.rmtree(base5)

print("[16] フォルダの個別仕分けで1件失敗しても残りと履歴は失われない")
import core.organizer as org
base6 = tempfile.mkdtemp(prefix="v2h_")
ensure_structure(base6)
d6 = os.path.join(tempfile.mkdtemp(prefix="desk6_"), "展開失敗")
for n in ("a.dwg", "b.dwg", "c.dwg"):
    put(d6, n)
_orig_move = org.move_file
def _flaky_move(src, dst, progress_cb=None):
    if os.path.basename(src) == "b.dwg":
        raise OSError("テスト用の移動失敗")
    return _orig_move(src, dst, progress_cb)
org.move_file = _flaky_move
logs6 = []
try:
    ops_h = ingest_drop(base6, [d6], log_cb=logs6.append,
                        resolver=lambda k, n, c: "expand" if k == "folder" else None)
finally:
    org.move_file = _orig_move
check("失敗した1件以外は仕分けされる",
      os.path.exists(os.path.join(base6, rules.WORK_DIR, "a.dwg"))
      and os.path.exists(os.path.join(base6, rules.WORK_DIR, "c.dwg")))
check("移動済みの2件は操作リストに残る", len(ops_h) == 2)
check("失敗した1件は元の場所に残り理由がログに出る",
      os.path.exists(os.path.join(d6, "b.dwg"))
      and any("b.dwg" in l and "テスト用の移動失敗" in l for l in logs6))
shutil.rmtree(base6); shutil.rmtree(os.path.dirname(d6))

print("[17] 仕分けワーカー: 途中で例外が出ても完了通知を出す")
from PySide6.QtCore import QCoreApplication
from core.worker import SortWorker
qapp = QCoreApplication.instance() or QCoreApplication([])
not_dir = put(tempfile.mkdtemp(prefix="v2x_"), "フォルダではない")
got, wlogs = [], []
wk = SortWorker(not_dir)  # 現場フォルダが壊れている想定（ensure_structureで失敗）
wk.finished_batch.connect(got.append)
wk.log.connect(wlogs.append)
wk.run()  # スレッドを起こさず同期実行
check("finished_batch が必ず出る", got == [[]])
check("エラー内容がログに出る", any(l.startswith("[エラー]") for l in wlogs))
shutil.rmtree(os.path.dirname(not_dir))

print("[18] ドロップの書き込み中チェック（GUIで待たない経路: drop_snapshot）")
from core.organizer import drop_snapshot
base7 = tempfile.mkdtemp(prefix="v2w_")
desk7 = tempfile.mkdtemp(prefix="desk7_")
f_ok = put(desk7, "静止.dwg")
f_wr = put(desk7, "書込中.dwg")
snap7 = drop_snapshot([f_ok, f_wr, desk7])
check("スナップショットは通常ファイルのみ", set(snap7) == {f_ok, f_wr})
with open(f_wr, "ab") as fh:  # 待機中にサイズが変わった＝コピー途中
    fh.write(b"more")
sk7 = []
waits, ops7 = count_waits(lambda: ingest_drop(base7, [f_ok, f_wr], skipped=sk7, snapshot=snap7))
check("snapshot指定時はingest_dropが待機しない", waits == 0)
check("変化なしのファイルは仕分けされる",
      os.path.exists(os.path.join(base7, rules.WORK_DIR, "静止.dwg")) and len(ops7) == 1)
check("変化したファイルは書き込み中としてスキップ",
      os.path.exists(f_wr) and [s["reason"] for s in sk7] == ["書き込み中"])
shutil.rmtree(base7); shutil.rmtree(desk7)

print("[19] しばらく変化のないファイルは待たずに仕分け（エクスプローラからすぐ消える）")
base8 = tempfile.mkdtemp(prefix="v2q_")
desk8 = tempfile.mkdtemp(prefix="desk8_")
f_old = put(desk8, "既存.dwg")
_orig_quiet = org.QUIET_SECONDS
org.QUIET_SECONDS = 0.2  # 作成日時は戻せないので、閾値を縮めて「古いファイル」を作る
try:
    time.sleep(0.3)
    check("変化のないファイルはスナップショット対象外", drop_snapshot([f_old]) == {})
    f_new = put(desk8, "作成直後.dwg")
    check("作成直後のファイルはスナップショット対象", set(drop_snapshot([f_new])) == {f_new})
    waits, ops8 = count_waits(lambda: ingest_drop(base8, [f_old]))
    check("変化のないファイルだけなら待機しない", waits == 0)
    check("待機なしでも仕分けされる",
          os.path.exists(os.path.join(base8, rules.WORK_DIR, "既存.dwg")) and len(ops8) == 1)
finally:
    org.QUIET_SECONDS = _orig_quiet
shutil.rmtree(base8); shutil.rmtree(desk8)

print("[20] ドロップ結果の集計（移動先フォルダごと）")
from core.organizer import summarize_ops
base9 = tempfile.mkdtemp(prefix="v2s_")
desk9 = tempfile.mkdtemp(prefix="desk9_")
fs9 = [put(desk9, n) for n in ("a.dwg", "b.dwg", "c.sim", "d.dwg")]
ops9 = ingest_drop(base9, fs9)
sm9 = summarize_ops(base9, ops9)
check("件数の多い順に集計", sm9 == [(rules.WORK_DIR, 3), ("20_測量データ", 1)])
g9 = put(desk9, "提出図.dwg")
check("提出の同時コピーは10と11の両方に数える",
      dict(summarize_ops(base9, ingest_drop(base9, [g9], toggle="submit")))
      == {rules.WORK_DIR: 1, rules.SUBMIT_DIR: 1})
check("操作なしは空", summarize_ops(base9, []) == [])

print("[21] ドロップ単位の元に戻す（後から別の処理があっても対象バッチだけ戻す）")
h9 = History(os.path.join(base9, "h9.json"))
h9.record(ops9)
other = put(desk9, "別処理.dwg")
ops_other = ingest_drop(base9, [other])
h9.record(ops_other)
n9 = h9.undo_batch(ops9[0]["batch"])
check("対象バッチの4件が元の場所へ戻る",
      n9 == 4 and all(os.path.exists(f) for f in fs9))
check("後から行った別の処理は残る",
      os.path.exists(os.path.join(base9, rules.WORK_DIR, "別処理.dwg"))
      and len(h9.recent()) == len(ops_other))
check("Undo済みのバッチは0件", h9.undo_batch(ops9[0]["batch"]) == 0)
check("連続ドロップでもバッチIDは別", ops9[0]["batch"] != ops_other[0]["batch"])
shutil.rmtree(base9); shutil.rmtree(desk9)

print("[22] zipの移動先候補（最近使った先を上に）")
z0 = rules.zip_destinations()
check("履歴なしは90_その他が先頭（従来の初期値）", z0[0] == rules.OTHERS and z0[1] == rules.RECEIVE_DIR)
z1 = rules.zip_destinations(["20_測量データ", rules.OTHERS])
check("最近使った先が先頭に来る", z1[:3] == ["20_測量データ", rules.OTHERS, rules.RECEIVE_DIR])
check("候補の集合は変わらない（重複なし）", sorted(z1) == sorted(z0) and len(set(z1)) == len(z1))
check("ルールから消えたフォルダは無視", rules.zip_destinations(["存在しない"]) == z0)

print("[23] フォルダを丸ごと90_その他へ")
base10 = tempfile.mkdtemp(prefix="v2o_")
dO = os.path.join(tempfile.mkdtemp(prefix="desk10_"), "雑多な資料")
put(dO, "a.dwg"); put(os.path.join(dO, "sub"), "b.txt")
opsO = ingest_drop(base10, [dO], resolver=lambda k, n, c: "others" if k == "folder" else None)
moved = os.path.join(base10, rules.OTHERS, "雑多な資料")
check("フォルダが中身ごと90_その他へ（解体しない）",
      os.path.exists(os.path.join(moved, "a.dwg"))
      and os.path.exists(os.path.join(moved, "sub", "b.txt")) and not os.path.exists(dO))
check("1操作として記録・集計は90_その他",
      len(opsO) == 1 and summarize_ops(base10, opsO) == [(rules.OTHERS, 1)])
hO = History(os.path.join(base10, "hO.json")); hO.record(opsO)
check("元に戻すと元の場所へ戻る",
      hO.undo_batch(opsO[0]["batch"]) == 1 and os.path.exists(os.path.join(dO, "sub", "b.txt")))
shutil.rmtree(base10); shutil.rmtree(os.path.dirname(dO))

import errno
import stat
import config
import core.organizer as org
from core.organizer import is_protected, move_file, move_tree
from core.versions import find_old_candidates

class _CrossDevice:
    """os.rename を失敗させ、別ドライブ間の移動（コピー＋元削除）を再現する"""
    def __enter__(self):
        self.real = os.rename
        def fail(a, b):
            raise OSError(errno.EXDEV, "別ドライブ（テスト）")
        os.rename = fail
    def __exit__(self, *a):
        os.rename = self.real

print("[24] 読み取り専用ファイルを「使用中」と誤判定しない")
d24 = tempfile.mkdtemp(prefix="ro_")
ro = put(d24, "受領図.dwg")
os.chmod(ro, stat.S_IREAD)
real_open = open
def _ro_open(path, mode="r", *a, **k):  # 読み取り専用ファイルは書き込みで開けない（Windowsの挙動）
    if path == ro and "+" in mode:
        raise PermissionError(13, "読み取り専用")
    return real_open(path, mode, *a, **k)
org.open = _ro_open
try:
    check("読み取り専用は使用中ではない", not org.is_locked(ro))
finally:
    del org.open
base24 = tempfile.mkdtemp(prefix="v2ro_")
with _CrossDevice():
    ops24 = ingest_drop(base24, [ro])
check("読み取り専用ファイルも別ドライブから移動できる",
      len(ops24) == 1 and not os.path.exists(ro)
      and os.path.exists(os.path.join(base24, rules.WORK_DIR, "受領図.dwg")))
src24 = put(d24, "提出図.dwg"); os.chmod(src24, stat.S_IREAD)
ops24b = ingest_drop(base24, [src24], toggle="submit")
h24 = History(os.path.join(base24, "h.json")); h24.record(ops24b)
check("読み取り専用のコピーも元に戻す（削除）できる",
      h24.undo_last() == 1 and not os.path.exists(ops24b[0]["dst"])
      and not os.path.exists(ops24b[0]["dst2"]))

print("[25] 別ドライブ移動で元を消せないとき、移動先にコピーを残さない")
base25 = tempfile.mkdtemp(prefix="v2rm_")
src25 = put(tempfile.mkdtemp(), "使用中.dwg")
real_remove = os.remove
def _no_remove(path):
    if path == src25:
        raise PermissionError(13, "使用中（テスト）")
    return real_remove(path)
os.remove = _no_remove
try:
    with _CrossDevice():
        logs25 = []
        ops25 = ingest_drop(base25, [src25], log_cb=logs25.append)
finally:
    os.remove = real_remove
check("元は残り、移動先には無く、記録もしない",
      os.path.exists(src25) and not ops25
      and not os.path.exists(os.path.join(base25, rules.WORK_DIR, "使用中.dwg")))
check("失敗理由がログに出る", any("使用中.dwg" in l for l in logs25))

print("[26] 現場フォルダ・構成フォルダはドロップしても移動しない")
base26 = tempfile.mkdtemp(prefix="v2pr_")
ensure_structure(base26)
put(os.path.join(base26, rules.WORK_DIR), "a.dwg")
logs26 = []
ops26 = ingest_drop(base26, [os.path.join(base26, rules.WORK_DIR)],
                    resolver=lambda k, n, c: "others", log_cb=logs26.append)
check("10_図面_作業用 を丸ごと90へ → 移動しない",
      not ops26 and os.path.exists(os.path.join(base26, rules.WORK_DIR, "a.dwg")))
ops26b = ingest_drop(base26, [base26], resolver=lambda k, n, c: "expand")
check("現場フォルダそのものを個別仕分け → 何も動かさない",
      not ops26b and os.listdir(os.path.join(base26, rules.INBOX)) == [])
check("現場の親フォルダ・入れ子の構成フォルダも保護",
      is_protected(base26, os.path.dirname(base26))
      and is_protected(base26, os.path.join(base26, "21_3Dスキャン"))
      and is_protected(base26, os.path.join(base26, "21_3Dスキャン", "03_エクスポート点群")))
inbox_file = put(os.path.join(base26, rules.INBOX), "座標.sim")
check("Inbox内のファイル・フォルダは通常どおり扱える",
      not is_protected(base26, inbox_file)
      and len(ingest_drop(base26, [inbox_file])) == 1)
check("Inbox仮置き（メイン画面）でも構成フォルダは移動しない",
      org.send_to_inbox(base26, [os.path.join(base26, rules.OTHERS)]) == []
      and os.path.isdir(os.path.join(base26, rules.OTHERS)))

print("[27] 別ドライブのフォルダ移動とその「元に戻す」")
base27 = tempfile.mkdtemp(prefix="v2xd_")
d27 = os.path.join(tempfile.mkdtemp(), "受領一式")
put(d27, "a.dwg"); put(os.path.join(d27, "sub"), "b.txt")
with _CrossDevice():
    ops27 = ingest_drop(base27, [d27], resolver=lambda k, n, c: "keep")
    moved27 = os.path.join(base27, rules.INBOX, "受領一式")
    check("フォルダごとコピーされ、元は消える",
          len(ops27) == 1 and not os.path.exists(d27)
          and os.path.exists(os.path.join(moved27, "sub", "b.txt")))
    h27 = History(os.path.join(base27, "h.json")); h27.record(ops27)
    check("元に戻すと元の場所へ戻る（別ドライブでも）",
          h27.undo_last() == 1 and os.path.exists(os.path.join(d27, "sub", "b.txt"))
          and not os.path.exists(moved27))
d27b = os.path.join(tempfile.mkdtemp(), "途中失敗")
put(d27b, "a.dwg")
real_copytree = shutil.copytree
def _half_copytree(src, dst, **kw):
    os.makedirs(dst); open(os.path.join(dst, "途中.tmp"), "w").close()
    raise OSError(28, "空き容量不足（テスト）")
shutil.copytree = _half_copytree
try:
    with _CrossDevice():
        move_tree(d27b, os.path.join(base27, "dst"))
except OSError:
    pass
finally:
    shutil.copytree = real_copytree
check("フォルダのコピーに失敗したら途中のコピーを消し、元はそのまま",
      not os.path.exists(os.path.join(base27, "dst")) and os.path.exists(os.path.join(d27b, "a.dwg")))
real_rename27 = os.rename
def _in_use(a, b):
    raise PermissionError(13, "中のファイルが使用中（テスト）")
os.rename = _in_use
try:
    move_tree(d27b, os.path.join(base27, "dst2"))
    raised27 = False
except OSError:
    raised27 = True
finally:
    os.rename = real_rename27
check("同じドライブで移動できないときはコピーに切り替えない（中途半端に消さない）",
      raised27 and not os.path.exists(os.path.join(base27, "dst2"))
      and os.path.exists(os.path.join(d27b, "a.dwg")))

print("[28] 使用中で元に戻せなかった操作は履歴に残し、後で再試行できる")
base28 = tempfile.mkdtemp(prefix="v2uf_")
f28 = put(tempfile.mkdtemp(), "開いている.dwg")
ops28 = ingest_drop(base28, [f28])
h28 = History(os.path.join(base28, "h.json")); h28.record(ops28)
real_move = org.move_file
def _busy(*a, **k):
    raise PermissionError(13, "使用中（テスト）")
org.move_file = _busy
try:
    logs28 = []
    n28 = h28.undo_last(log_cb=logs28.append)
finally:
    org.move_file = real_move
check("1回目は失敗し、履歴に残る", n28 == 0 and len(h28.recent()) == 1
      and any("Undo失敗" in l for l in logs28))
check("閉じた後の再試行で戻せる", h28.undo_last() == 1 and os.path.exists(f28)
      and h28.recent() == [])
h28.record([{"op": "move", "src": f28 + ".x", "dst": f28 + ".消えた", "batch": "b"}])
check("移動先が消えている操作は履歴から外す（再試行しても戻せない）",
      h28.undo_last() == 0 and h28.recent() == [])
f28b = put(tempfile.mkdtemp(), "USBから.dwg")
ops28b = ingest_drop(base28, [f28b])
h28.record(ops28b)
usb28 = os.path.dirname(f28b)
shutil.rmtree(usb28)  # 元のドライブが外れている状態
real_makedirs = os.makedirs
def _no_drive(path, *a, **k):
    if path.startswith(usb28):
        raise FileNotFoundError(2, "ドライブが見つかりません（テスト）")
    return real_makedirs(path, *a, **k)
os.makedirs = _no_drive
try:
    n28b = h28.undo_last()
finally:
    os.makedirs = real_makedirs
check("元のドライブが未接続で戻せないときは履歴に残す（つないでから再試行できる）",
      n28b == 0 and len(h28.recent()) == 1)
check("ドライブをつないだ後の再試行で戻せる", h28.undo_last() == 1 and os.path.exists(f28b))

print("[29] 既に移動先にあるファイルは名前を変えない")
base29 = tempfile.mkdtemp(prefix="v2sp_")
ensure_structure(base29)
z29 = put(os.path.join(base29, rules.INBOX), "納品.zip")
ops29 = ingest_drop(base29, [z29], resolver=lambda k, n, c: None)
check("Inboxのzipを移動先未確定のまま → そのまま・記録なし",
      os.listdir(os.path.join(base29, rules.INBOX)) == ["納品.zip"] and not ops29)
w29 = put(os.path.join(base29, rules.WORK_DIR), "断面.dxf")
ops29b = ingest_drop(base29, [w29])
check("仕分け済みファイルを再ドロップ → そのまま・記録なし",
      os.listdir(os.path.join(base29, rules.WORK_DIR)) == ["断面.dxf"] and not ops29b)
check("move_file は同じ場所なら何もしない", move_file(w29, w29) == w29 and os.path.exists(w29))

print("[30] ルールのフォルダ名は現場フォルダ内に限る")
check("使えるフォルダ名", all(rules.valid_folder_name(n) for n in
      ("10_図面", "21_3Dスキャン/03_エクスポート点群", "21_3Dスキャン\\02_プロジェクト")))
check("使えないフォルダ名", not any(rules.valid_folder_name(n) for n in
      ("", " ", "/etc", "\\\\server\\share", "C:\\Windows", "C:x", "..", "a/../..",
       "a//b", "a/./b", "名前?", "x|y")))
saved30 = json.loads(json.dumps({"folders": {k: sorted(v) for k, v in rules.FOLDERS.items()},
                                  "keywords": rules.KEYWORDS}))
outside30 = os.path.join(tempfile.mkdtemp(), "現場の外")
rules._apply({"folders": {outside30: [".abc"], "../外": [".def"], "40_報告書・書類": [".xlsx"]},
              "keywords": {"40_報告書・書類": "報告書"}})
check("不正なフォルダ名のルールは読み込まない", list(rules.FOLDERS) == ["40_報告書・書類"])
check("キーワードが文字列1つでも1語として扱う（1文字ずつにしない）",
      rules.KEYWORDS["40_報告書・書類"] == ["報告書"])
base30 = tempfile.mkdtemp(prefix="v2rn_")
rules.FOLDERS[outside30] = {".abc"}  # 万一読み込まれても
ensure_structure(base30)
check("現場の外にフォルダを作らない", not os.path.exists(outside30))
rules._apply(saved30)

print("[31] 設定ファイルの破損・不正形式で起動が止まらない")
open(config.SETTINGS_PATH, "w").write("[1, 2]")
import warnings as _w
with _w.catch_warnings(record=True) as cw:
    _w.simplefilter("always")
    st31 = config.load_settings()
check("配列形式 → 既定値で起動し警告を出す", st31["theme"] == "earth" and cw)
check("壊れたファイルは .broken に退避", os.path.exists(config.SETTINGS_PATH + ".broken"))
config.save_settings({"theme": "night"})
check("保存は一時ファイル経由（.tmp が残らない）",
      json.load(open(config.SETTINGS_PATH, encoding="utf-8")) == {"theme": "night"}
      and not os.path.exists(config.SETTINGS_PATH + ".tmp"))
os.remove(config.SETTINGS_PATH); os.remove(config.SETTINGS_PATH + ".broken")

print("[32] 提出の同時コピーで2箇所目に失敗 → 1箇所目のコピーも残さない")
base32 = tempfile.mkdtemp(prefix="v2cd_")
s32 = put(tempfile.mkdtemp(), "提出図.dwg")
real_copy = org.copy_file
calls32 = []
def _second_fails(a, b, cb=None):
    calls32.append(b)
    if len(calls32) == 2:
        raise OSError(28, "空き容量不足（テスト）")
    return real_copy(a, b, cb)
org.copy_file = _second_fails
try:
    ops32 = ingest_drop(base32, [s32], toggle="submit")
finally:
    org.copy_file = real_copy
check("記録なし・10にコピーが残らない・元は残る",
      not ops32 and os.listdir(os.path.join(base32, rules.WORK_DIR)) == [] and os.path.exists(s32))

print("[33] フォルダの個別仕分けでも使用中・一時ファイル・リンクは動かさない")
base33 = tempfile.mkdtemp(prefix="v2ex_")
d33 = os.path.join(tempfile.mkdtemp(), "作業中フォルダ")
put(d33, "編集中.dwg"); put(d33, "編集中.dwl"); put(d33, "~$見積.xlsx"); put(d33, "座標.sim")
if hasattr(os, "symlink"):
    try:
        os.symlink(os.path.join(d33, "座標.sim"), os.path.join(d33, "リンク.sim"))
    except OSError:
        pass
sk33 = []
ops33 = ingest_drop(base33, [d33], resolver=lambda k, n, c: "expand", skipped=sk33)
left33 = sorted(os.listdir(d33))
check("使用中(.dwl有り)・ロック・一時ファイルは元フォルダに残る",
      {"編集中.dwg", "編集中.dwl", "~$見積.xlsx"} <= set(left33))
check("使用中は再試行リストへ", [os.path.basename(x["path"]) for x in sk33] == ["編集中.dwg"])
check("通常のファイルは仕分けられる",
      os.path.exists(os.path.join(base33, "20_測量データ", "座標.sim"))
      and [os.path.basename(o["src"]) for o in ops33] == ["座標.sim"])

print("[34] Inbox仮置き（メイン画面）も元に戻せる")
base34 = tempfile.mkdtemp(prefix="v2ib_")
f34 = put(tempfile.mkdtemp(), "仮置き.pdf")
ops34 = org.send_to_inbox(base34, [f34])
h34 = History(os.path.join(base34, "h.json")); h34.record(ops34)
check("仮置きの操作を返し、元に戻せる",
      len(ops34) == 1 and h34.undo_last() == 1 and os.path.exists(f34))

print("[35] 旧版検知は写真・3Dスキャンを対象にしない")
base35 = tempfile.mkdtemp(prefix="v2ov_")
ensure_structure(base35)
put(os.path.join(base35, "30_現場写真", "2026-06-01"), "現場 (1).jpg")
put(os.path.join(base35, "30_現場写真", "2026-06-01"), "現場 (2).jpg")
put(os.path.join(base35, "21_3Dスキャン", "01_RAWデータ_FLS"), "Scan_20260601.fls")
put(os.path.join(base35, "21_3Dスキャン", "01_RAWデータ_FLS"), "Scan_20260602.fls")
put(os.path.join(base35, rules.WORK_DIR), "縦断図_v1.dwg")
put(os.path.join(base35, rules.WORK_DIR), "縦断図_v2.dwg")
c35 = [c["rel"] for c in find_old_candidates(base35)]
check("図面の旧版だけが候補", len(c35) == 1 and c35[0].startswith(rules.WORK_DIR))

print("[36] 新規現場: 不正な名前・現場外への雛形配置を防ぐ")
parent36 = tempfile.mkdtemp(prefix="v2ns_")
bad36 = []
for nm in ("..", "a/b", "a\\b", "現場:1", "  "):
    try:
        org.create_site(parent36, nm)
    except ValueError:
        bad36.append(nm)
check("使えない現場名は作らない", len(bad36) == 5 and os.listdir(parent36) == [])
tpl36 = put(tempfile.mkdtemp(), "雛形.xlsx")
outside36 = os.path.join(tempfile.mkdtemp(), "外")
logs36 = []
b36 = org.create_site(parent36, "現場A", [{"src": tpl36, "dst": outside36},
                                         {"src": tpl36, "dst": "40_報告書・書類"}],
                      log_cb=logs36.append)
check("雛形は現場内だけに置き、現場外の指定はスキップ",
      not os.path.exists(outside36)
      and os.path.exists(os.path.join(b36, "40_報告書・書類", "雛形.xlsx"))
      and any("雛形スキップ" in l for l in logs36))

print("[37] 学習ルール（確認画面での選択を覚える）")
check("キーワード候補: 日付・版数・番号を除く",
      [rules.suggest_keyword(n) for n in
       ("2026-12-01_納品データ_v2.zip", "A社_図面一式_20261201.zip", "見積書(2).pdf",
        "第3回_打合せ資料.zip", "12345.zip")]
      == ["納品データ", "A社_図面一式", "見積書", "打合せ資料", "12345"])
saved37 = [dict(r) for r in rules.LEARNED]
rules_snap37 = ({k: set(v) for k, v in rules.FOLDERS.items()},
                {k: list(v) for k, v in rules.KEYWORDS.items()})
def _restore37():
    rules.save_rules(folders=rules_snap37[0], keywords=rules_snap37[1], learned=saved37)
check("学習前: 座標報告書.pdf は複数該当（確認）", "multi" in rules.classify("座標報告書.pdf"))
rules.learn("座標報告", ".pdf", "40_報告書・書類")
check("学習後: キーワード辞書より優先して自動で決まる",
      rules.classify("第2回_座標報告書.pdf") == {"folder": "40_報告書・書類"})
check("拡張子が違えば適用しない", "multi" in rules.classify("座標報告書.xlsx"))
rules.learn("納品", ".zip", rules.RECEIVE_DIR)
check("zipも学習でき、大文字小文字を区別しない",
      rules.classify("A社_NOUHIN_納品.ZIP") == {"folder": rules.RECEIVE_DIR})
rules.learn("納品", ".zip", rules.OTHERS)
check("同じ語・拡張子は上書き（重複しない）",
      [r["folder"] for r in rules.LEARNED if r["keyword"] == "納品"] == [rules.OTHERS])
rules.load_rules()
check("rules.json に保存され、読み込み直しても残る",
      rules.learned_folder("納品_最終.zip") == rules.OTHERS and len(rules.LEARNED) == 2)
rules._apply({"folders": {"10_図面_作業用": [".dwg"]}, "keywords": {},
              "learned": [{"keyword": "", "ext": ".zip", "folder": rules.OTHERS},
                          {"keyword": "x", "ext": "zip", "folder": rules.INBOX},
                          {"keyword": "y", "ext": "zip", "folder": "../外"},
                          {"keyword": "zz", "ext": "zip", "folder": rules.OTHERS}, "壊れた行"]})
check("不正な学習ルール（空の語・Inbox・現場外・壊れた行）は読み込まない",
      rules.LEARNED == [{"keyword": "zz", "ext": ".zip", "folder": rules.OTHERS}])
_restore37()
base37 = tempfile.mkdtemp(prefix="v2ln_")
rules.learn("支給", ".zip", rules.RECEIVE_DIR)
z37 = put(tempfile.mkdtemp(), "支給データ_20261201.zip")
asked = []
ops37 = ingest_drop(base37, [z37], resolver=lambda k, n, c: asked.append(n))
check("学習済みのzipはドロップで確認なしに仕分けられる",
      not asked and len(ops37) == 1
      and os.path.dirname(os.path.dirname(ops37[0]["dst"])) == os.path.join(base37, rules.RECEIVE_DIR))
_restore37()
check("後片付け: ルールが元に戻る", set(rules.FOLDERS) == set(rules_snap37[0]) and rules.LEARNED == saved37)
shutil.rmtree(base37)

print("[38] 受領 zip の自動展開")
import csv
import time as _time
import zipfile
import core.unzip as uz

class _Cp932Info(zipfile.ZipInfo):
    """Windows の zip と同じく、ファイル名を Shift_JIS（UTF-8 フラグ無し）で書く"""
    def _encodeFilenameFlags(self):
        return self.filename.encode("cp932"), self.flag_bits & ~0x800

def make_zip(path, entries, cp932=False):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries:
            info = (_Cp932Info if cp932 else zipfile.ZipInfo)(name, date_time=(2025, 4, 1, 9, 30, 0))
            zf.writestr(info, data)
    return path

base38 = tempfile.mkdtemp(prefix="v2uz_")
ensure_structure(base38)
desk38 = tempfile.mkdtemp(prefix="desk38_")
z1 = make_zip(os.path.join(desk38, "受領一式.zip"),
              [("受領一式/図面/平面図.dwg", b"dwg"), ("受領一式/座標.sim", b"sim")])
ops38 = ingest_drop(base38, [z1], toggle="receive")
tg38 = uz.received_zips(base38, ops38)
check("受領フォルダに入った zip を展開対象として見つける",
      len(tg38) == 1 and tg38[0][0].endswith("受領一式.zip"))
ext1 = uz.extract_zip(base38, tg38[0][0], tg38[0][1])
root1 = ext1["dst"]
check("中身が1つのフォルダなら二重にせず、そのフォルダ名で展開",
      os.path.basename(root1) == "受領一式"
      and os.path.exists(os.path.join(root1, "図面", "平面図.dwg"))
      and os.path.exists(os.path.join(root1, "座標.sim")))
check("原本の zip は残る", os.path.exists(tg38[0][0]))
check("元の更新日時を残す",
      _time.localtime(os.path.getmtime(os.path.join(root1, "座標.sim")))[:3] == (2025, 4, 1))
check("同じバッチで記録する（ドロップの「元に戻す」で一緒に戻る）",
      ext1["batch"] == ops38[0]["batch"] and ext1["op"] == "extract")

recv38 = os.path.dirname(tg38[0][0])
z2 = make_zip(os.path.join(recv38, "支給データ.zip"),
              [("配置図.pdf", b"pdf"), ("写真/現場.jpg", b"jpg")], cp932=True)
ext2 = uz.extract_zip(base38, z2)
check("Windows で作った zip（Shift_JIS のファイル名）も文字化けしない",
      os.path.exists(os.path.join(ext2["dst"], "配置図.pdf"))
      and os.path.exists(os.path.join(ext2["dst"], "写真", "現場.jpg"))
      and os.path.basename(ext2["dst"]) == "支給データ")

z3 = make_zip(os.path.join(recv38, "危険.zip"),
              [("../外へ.txt", b"x"), ("/絶対.txt", b"x"), ("C:/ドライブ.txt", b"x"),
               ("正常.txt", b"ok"), ("名前?.txt", b"x")])
logs38 = []
ext3 = uz.extract_zip(base38, z3, log_cb=logs38.append)
check("zip の外へ出るパスは展開しない（zip slip 対策）",
      not os.path.exists(os.path.join(recv38, "外へ.txt"))
      and not os.path.exists(os.path.join(os.path.dirname(recv38), "外へ.txt"))
      and sorted(os.listdir(ext3["dst"])) == ["名前_.txt", "正常.txt"]
      and sum("不正なパス" in l for l in logs38) == 3)

zpw = make_zip(os.path.join(recv38, "パスワード.zip"), [("秘密.dwg", b"x")])
raw = bytearray(open(zpw, "rb").read())  # 暗号化フラグを立てる（zipfile は書き込み時に消すため直接）
for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
    i = raw.find(sig)
    raw[i + off] |= 0x1
open(zpw, "wb").write(bytes(raw))
logs38.clear()
check("パスワード付き zip は展開しない",
      uz.extract_zip(base38, zpw, log_cb=logs38.append) is None
      and not os.path.exists(os.path.join(recv38, "パスワード"))
      and any("パスワード" in l for l in logs38))
bad = put(recv38, "壊れた.zip", b"not a zip")
check("壊れた zip は展開しない", uz.extract_zip(base38, bad) is None)

z5 = make_zip(os.path.join(recv38, "大容量.zip"), [("a.las", b"x" * 10)])
real_du = shutil.disk_usage
shutil.disk_usage = lambda p: real_du(p)._replace(free=1024)
try:
    logs38.clear()
    r5 = uz.extract_zip(base38, z5, log_cb=logs38.append)
finally:
    shutil.disk_usage = real_du
check("空き容量が足りなければ展開しない", r5 is None and any("空き容量" in l for l in logs38))

z6 = make_zip(os.path.join(recv38, "途中失敗.zip"), [("1.dwg", b"a"), ("2.dwg", b"b")])
calls6 = []
real_open38 = open
def _fail_second(path, mode="r", *a, **k):
    if "w" in mode:
        calls6.append(path)
        if len(calls6) == 2:
            raise OSError(28, "空き容量不足（テスト）")
    return real_open38(path, mode, *a, **k)
uz.open = _fail_second
try:
    r6 = uz.extract_zip(base38, z6)
finally:
    del uz.open
check("途中で失敗したら展開途中のフォルダを残さない",
      r6 is None and not os.path.exists(os.path.join(recv38, "途中失敗")) and os.path.exists(z6))

h38 = History(os.path.join(base38, "h.json"))
h38.record(ops38); h38.record([ext1])
put(os.path.join(root1, "図面"), "自分で追加.dwg")
n38 = h38.undo_batch(ops38[0]["batch"])
check("元に戻す: 展開したファイルを消し、zip を元の場所へ戻す",
      n38 == 2 and os.path.exists(z1) and not os.path.exists(os.path.join(root1, "座標.sim"))
      and not os.path.exists(os.path.join(root1, "図面", "平面図.dwg")))
check("元に戻す: 展開後に自分で追加したファイルは残す",
      os.path.exists(os.path.join(root1, "図面", "自分で追加.dwg")))
check("受領フォルダ以外の zip や zip 以外は対象外",
      uz.received_zips(base38, [{"op": "move", "dst": z1, "batch": "b"},
                                {"op": "move", "dst": os.path.join(root1, "図面", "自分で追加.dwg")},
                                {"op": "copy", "dst": z2}]) == [])
shutil.rmtree(base38); shutil.rmtree(desk38)

print("[39] 提出パッケージの作成")
import core.submit as sb
base39 = tempfile.mkdtemp(prefix="v2pk_")
ensure_structure(base39)
f39a = put(os.path.join(base39, rules.WORK_DIR), "平面図_v3.dwg", b"dwg-data")
f39b = put(tempfile.mkdtemp(prefix="desk39_"), "断面図.pdf", b"pdf-data")
logs39 = []
folder39, zip39, ops39 = sb.create_package(
    base39, [f39a, f39b, os.path.dirname(f39b)], to="○○建設 △△様",
    subject="第3回 変更図面/差替", note="差し替え分です", log_cb=logs39.append)
check("11_図面_提出済 に「日付_提出_件名」のフォルダ（使えない文字は置き換え）",
      os.path.dirname(folder39) == os.path.join(base39, rules.SUBMIT_DIR)
      and os.path.basename(folder39) == f"{TODAY}_提出_第3回 変更図面_差替")
check("提出物のコピーと提出一覧があり、元のファイルはそのまま",
      sorted(os.listdir(folder39)) == ["平面図_v3.dwg", "提出一覧.csv", "断面図.pdf"]
      and os.path.exists(f39a) and os.path.exists(f39b))
with open(os.path.join(folder39, "提出一覧.csv"), encoding="utf-8-sig", newline="") as f:
    rows39 = list(csv.reader(f))
check("提出一覧: 提出日・提出先・件名・備考とファイル一覧（Excel で開ける BOM 付き）",
      rows39[0] == ["提出日", TODAY] and rows39[1] == ["提出先", "○○建設 △△様"]
      and rows39[3] == ["備考", "差し替え分です"] and rows39[6][:2] == ["No", "ファイル名"]
      and [r[1] for r in rows39[7:]] == ["平面図_v3.dwg", "断面図.pdf"]
      and rows39[7][5] == rules.WORK_DIR)
with zipfile.ZipFile(zip39) as zf:
    names39 = sorted(zf.namelist())
check("zip に提出物と提出一覧が入る",
      zip39 == folder39 + ".zip" and names39 == ["平面図_v3.dwg", "提出一覧.csv", "断面図.pdf"])
check("操作: フォルダ作成・コピー×2・一覧・zip", [o["op"] for o in ops39]
      == ["create", "copy", "copy", "create", "create"] and len({o["batch"] for o in ops39}) == 1)
h39 = History(os.path.join(base39, "h.json")); h39.record(ops39)
check("元に戻すと作った物をすべて消す（元のファイルは残る）",
      h39.undo_last() == 5 and not os.path.exists(folder39) and not os.path.exists(zip39)
      and os.path.exists(f39a) and os.path.exists(f39b))
try:
    sb.create_package(base39, [os.path.dirname(f39b)])
    empty_err = False
except ValueError:
    empty_err = True
check("提出するファイルが無ければ作らない", empty_err
      and os.listdir(os.path.join(base39, rules.SUBMIT_DIR)) == [])
real_copy39 = sb.copy_file
calls39 = []
def _copy_fails(a, b, cb=None):
    calls39.append(a)
    if len(calls39) == 2:
        raise OSError(28, "空き容量不足（テスト）")
    return real_copy39(a, b, cb)
sb.copy_file = _copy_fails
try:
    sb.create_package(base39, [f39a, f39b], subject="失敗")
except OSError:
    pass
finally:
    sb.copy_file = real_copy39
check("途中で失敗したら作りかけを残さない",
      os.listdir(os.path.join(base39, rules.SUBMIT_DIR)) == [])
check("件名が空なら提出先を名前に使う",
      sb.package_name("", "A社", "2026-01-02") == "2026-01-02_提出_A社"
      and sb.package_name("", "", "2026-01-02") == "2026-01-02_提出")
shutil.rmtree(base39)

print("[40] 総点検: zip 展開・提出パッケージ・学習・履歴の不具合修正")
base40 = tempfile.mkdtemp(prefix="v2bc_")
ensure_structure(base40)
recv40 = os.path.join(base40, rules.RECEIVE_DIR, "2026-12-06_受領")
os.makedirs(recv40)
z40 = make_zip(os.path.join(recv40, "大きい.zip"), [("a.las", b"x"), ("b.las", b"y")])
real_zopen = zipfile.ZipFile.open
def _deflate64(self, name, mode="r", *a, **k):
    if mode == "r":
        raise NotImplementedError("That compression method is not supported")
    return real_zopen(self, name, mode, *a, **k)
zipfile.ZipFile.open = _deflate64
logs40 = []
try:
    r40 = uz.extract_zip(base40, z40, log_cb=logs40.append)
finally:
    zipfile.ZipFile.open = real_zopen
check("未対応の圧縮形式（Deflate64 等）: 途中の展開先を残さず、理由をログに出す",
      r40 is None and not os.path.exists(os.path.join(recv40, "大きい"))
      and any("エクスプローラで展開" in l for l in logs40))

ext40 = uz.extract_zip(base40, z40)
open(z40, "wb").write(b"broken now")
h40 = History(os.path.join(base40, "h.json"))
h40.record([ext40])
logs40.clear()
check("元に戻す: zip が壊れていても止まらず、展開先は残す",
      h40.undo_last(log_cb=logs40.append) == 1 and os.path.isdir(ext40["dst"])
      and h40.recent() == [] and any("読めない" in l for l in logs40))

h40b = History(os.path.join(base40, "h2.json"))
h40b.record([{"op": "move", "src": "a1", "dst": "b1", "batch": "A"}])
h40b.record([{"op": "move", "src": "a2", "dst": "b2", "batch": "B"}])
h40b.attach([{"op": "extract", "src": "b1", "dst": "x", "batch": "A"}])
check("後から終わった展開は同じバッチの直後に記録（バッチが離れない）",
      [o["batch"] for o in h40b.recent()] == ["A", "A", "B"])
h40b.attach([{"op": "extract", "src": "z", "dst": "y", "batch": "C"}])
check("同じバッチが無ければ末尾に記録", h40b.recent()[-1]["batch"] == "C")

real_undo_extract = uz.undo_extract
def _boom(op, log_cb=None):
    raise ValueError("想定外（テスト）")
uz.undo_extract = _boom
try:
    h40c = History(os.path.join(base40, "h3.json"))
    h40c.record([{"op": "extract", "src": z40, "dst": ext40["dst"], "batch": "E"}])
    n40 = h40c.undo_last()
    survived40 = True
except Exception:
    survived40 = False
finally:
    uz.undo_extract = real_undo_extract
check("元に戻す中の想定外のエラーでも履歴を失わない（再試行できる）",
      survived40 and n40 == 0 and len(h40c.recent()) == 1)

base40p = tempfile.mkdtemp(prefix="v2pz_")
ensure_structure(base40p)
f40 = put(tempfile.mkdtemp(), "図面.dwg")
real_zwrite = zipfile.ZipFile.write
def _zip_fails(self, *a, **k):
    raise OSError(28, "空き容量不足（テスト）")
zipfile.ZipFile.write = _zip_fails
try:
    sb.create_package(base40p, [f40], subject="容量不足")
except OSError:
    pass
finally:
    zipfile.ZipFile.write = real_zwrite
check("提出パッケージ: zip の作成に失敗したら書きかけの zip もフォルダも残さない",
      os.listdir(os.path.join(base40p, rules.SUBMIT_DIR)) == [])

saved40 = [dict(r) for r in rules.LEARNED]
rules._apply({"folders": {k: sorted(v) for k, v in rules.FOLDERS.items()},
              "keywords": rules.KEYWORDS,
              "learned": [{"keyword": "図", "ext": ".pdf", "folder": rules.OTHERS},
                          {"keyword": "図面", "ext": ".pdf", "folder": rules.OTHERS}]})
check("学習ルール: 1文字のキーワードは使わない（多くのファイルに一致してしまう）",
      [r["keyword"] for r in rules.LEARNED] == ["図面"])
rules._apply({"folders": {k: sorted(v) for k, v in rules.FOLDERS.items()},
              "keywords": rules.KEYWORDS, "learned": saved40})
shutil.rmtree(base40); shutil.rmtree(base40p)

print("[41] 51件以上の処理も丸ごと元に戻せる（履歴は処理単位で残す）")
from core import history as hist_mod
site41 = tempfile.mkdtemp(prefix="hist41_")
ensure_structure(site41)
for i in range(60):
    open(os.path.join(site41, rules.INBOX, f"a{i:02}.dwg"), "w").close()
h41p = os.path.join(site41, "h.json")
h41 = History(h41p)
h41.record(organize(site41))
h41 = History(h41p)  # 再起動しても欠けない
check("60件の処理が丸ごと履歴に残る", len(h41.recent()) == 60)
check("60件すべて元に戻り、仕分け先に残らない",
      h41.undo_last() == 60 and os.listdir(os.path.join(site41, rules.WORK_DIR)) == []
      and len(os.listdir(os.path.join(site41, rules.INBOX))) == 60)
mk41 = lambda b, n: [{"op": "copy", "src": "s", "dst": f"d{i}", "batch": b} for i in range(n)]
for k in range(55):
    h41.record(mk41(f"k{k}", 3))
check("古い処理から丸ごと外れ、50回分が残る",
      [b for b, _ in h41.batches()] == [f"k{k}" for k in range(54, 4, -1)]
      and all(len(o) == 3 for _, o in h41.batches()))
real_max = hist_mod.MAX_OPS
hist_mod.MAX_OPS = 10
h41.record(mk41("big", 8))
check("総数の上限を超えたら、途中で切らずに古い処理を外す",
      [(b, len(o)) for b, o in h41.batches()] == [("big", 8)])
h41.record(mk41("huge", 25))
check("最新の処理は上限より多くても丸ごと残す",
      [(b, len(o)) for b, o in h41.batches()] == [("huge", 25)])
hist_mod.MAX_OPS = real_max
shutil.rmtree(site41)

print("[42] 総点検: 元に戻すときに編集した内容を消さない・履歴を失わない")
import subprocess
import time
import zipfile
from core import submit as submit_mod, unzip as unzip_mod
from core.organizer import archive_files as archive42, ingest_drop as ingest42
root42 = tempfile.mkdtemp(prefix="chk42_")
site42 = os.path.join(root42, "現場"); ensure_structure(site42)
def put42(name, data=b"x"):
    fp = os.path.join(root42, "元", name)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    with open(fp, "wb") as f:
        f.write(data)
    os.utime(fp, (1.6e9, 1.6e9))
    return fp
def edit42(fp, data):
    with open(fp, "wb") as f:
        f.write(data)
    later = time.time() + 60  # 操作のしばらく後に保存した状態
    os.utime(fp, (later, later))
h42 = History(os.path.join(root42, "h.json"))
h42.record(ingest42(site42, [put42("編集.dwg")], toggle="submit"))
work42, sub42 = h42.ops[-1]["dst"], h42.ops[-1]["dst2"]
edit42(work42, b"edited")
logs42 = []
n42 = h42.undo_last(logs42.append)
check("提出を戻しても、コピー後に編集した図面は残す（未編集の方は消す）",
      os.path.exists(work42) and not os.path.exists(sub42)
      and n42 == 0 and any("編集.dwg" in m and "残しました" in m for m in logs42))
future42 = put42("未来.dwg")
os.utime(future42, (time.time() + 9999, time.time() + 9999))
h42.record(ingest42(site42, [future42], toggle="submit"))
check("元の日時が未来でも、編集していなければ消す",
      h42.undo_last() == 1 and not os.path.exists(os.path.join(site42, rules.WORK_DIR, "未来.dwg")))

h42.record(ingest42(site42, [put42("後で移動.dwg")], toggle="submit"))
b42 = h42.ops[-1]["batch"]
h42.record(archive42(site42, [h42.ops[-1]["dst"]]))
check("提出のコピーを別の処理で動かしていたら検知する",
      h42.moved_on_by(b42) == h42.ops[-1]["batch"])

if os.name == "nt":
    free42 = next(d for d in "QZYXWVU" if not os.path.exists(d + ":\\"))
    h42.record([{"op": "move", "src": put42("q.dwg"), "dst": free42 + ":\\現場\\q.dwg",
                 "time": "2026-01-01T00:00:00", "batch": "offline"}])
    check("ドライブ未接続のときは履歴から外さない",
          h42.undo_last(logs42.append) == 0 and h42.ops[-1]["batch"] == "offline"
          and "接続できません" in logs42[-1])

zip42 = os.path.join(site42, rules.RECEIVE_DIR, "受領.zip")
with zipfile.ZipFile(zip42, "w") as zf:
    zf.writestr("d/編集.txt", "AAAA"); zf.writestr("d/そのまま.txt", "AAAA")
op42 = unzip_mod.extract_zip(site42, zip42, "b")
edit42(os.path.join(op42["dst"], "編集.txt"), b"BBBB")
unzip_mod.undo_extract(op42)
check("展開を戻しても、同じサイズで編集したファイルは残す",
      os.listdir(op42["dst"]) == ["編集.txt"])

folder42, _, _ = submit_mod.create_package(
    site42, [put42(submit_mod.LIST_NAME, b"customer")], make_zip=False)
with open(os.path.join(folder42, submit_mod.LIST_NAME), "rb") as f:
    kept42 = f.read()
check("提出物が「提出一覧.csv」でも上書きしない",
      kept42 == b"customer" and len(os.listdir(folder42)) == 2)

print("[43] 総点検: 壊れた設定・ルール・履歴")
app42 = os.path.join(root42, "appdata")
data42 = os.path.join(app42, "SiteSorter") if os.name == "nt" \
    else os.path.join(app42, ".config", "SiteSorter")
os.makedirs(data42)
with open(os.path.join(data42, "settings.json"), "wb") as f:
    f.write('{"theme": "現場"}'.encode("cp932"))
r42 = subprocess.run(
    [sys.executable, "-W", "ignore", "-c",
     "import config; print(config.load_settings()['theme'])"],
    env=dict(os.environ, APPDATA=app42, HOME=app42), capture_output=True, text=True,
    cwd=os.path.dirname(os.path.abspath(__file__)))
check("文字化けした settings.json でも起動でき、控えを残す",
      r42.stdout.strip() == "earth" and "settings.json.broken" in os.listdir(data42))
for label, text in (("途中で切れた", '{"folders": {"50_独自": [".abc"]'), ("形式が違う", '["50_独自"]')):
    with open(rules.RULES_PATH, "w", encoding="utf-8") as f:
        f.write(text)
    rules.load_rules()
    err42 = rules.LOAD_ERROR
    rules.learn("契約図", ".pdf", rules.OTHERS)
    with open(rules.RULES_PATH + ".broken", encoding="utf-8") as f:
        check(f"壊れた rules.json（{label}）は控えを残して知らせる", err42 and f.read() == text)
    os.remove(rules.RULES_PATH); os.remove(rules.RULES_PATH + ".broken")
rules.load_rules()
check("rules.json が無いだけなら警告しない", rules.LOAD_ERROR == "")
hp42 = os.path.join(root42, "broken.json")
with open(hp42, "w") as f:
    f.write('[{"op": "mo')
check("壊れた history.json も控えを残す",
      History(hp42).ops == [] and os.path.exists(hp42 + ".broken"))
shutil.rmtree(root42, ignore_errors=True)

print("[44] 総点検: 提出の重複・元に戻すの続き・Mac の zip・失敗の通知")
import unicodedata
root44 = tempfile.mkdtemp(prefix="v2ck_")
def site44(name):
    b = os.path.join(root44, name); ensure_structure(b); return b
class _Busy:
    """指定した名前のファイルだけ削除できない状態（Excel・AutoCAD で開いている）を再現する"""
    def __init__(self, tail): self.tail = tail
    def __enter__(self):
        self.real = os.remove
        def rm(path):
            if str(path).endswith(self.tail):
                raise PermissionError(13, "使用中（テスト）")
            return self.real(path)
        os.remove = rm
    def __exit__(self, *a): os.remove = self.real

b44 = site44("提出")
w44 = put(os.path.join(b44, rules.WORK_DIR, "道路"), "平面図.dwg")
ops44 = ingest_drop(b44, [w44], toggle="submit")
check("10 にある図面の提出は 11 だけにコピーし、10 に重複を作らない",
      [o["op"] for o in ops44] == ["copy"] and rules.SUBMIT_DIR in ops44[0]["dst"]
      and os.listdir(os.path.join(b44, rules.WORK_DIR)) == ["道路"]
      and os.listdir(os.path.join(b44, rules.WORK_DIR, "道路")) == ["平面図.dwg"])
d44 = put(os.path.join(root44, "desk"), "外の図面.dwg")
check("10 の外にある図面は従来どおり 10 と 11 の両方",
      [o["op"] for o in ingest_drop(b44, [d44], toggle="submit")] == ["copy_dual"])

b44 = site44("展開")
z44 = make_zip(os.path.join(root44, "desk", "受領.zip"), [("a.dwg", b"1"), ("b.dwg", b"22")])
ops44 = ingest_drop(b44, [z44], toggle="receive")
ext44 = uz.extract_zip(b44, ops44[0]["dst"], ops44[0]["batch"])
h44 = History(os.path.join(root44, "h1.json")); h44.record(ops44); h44.attach([ext44])
with _Busy("b.dwg"):
    h44.undo_last()
check("展開したファイルを開いたまま戻すと、zip も履歴も残して続きをできるようにする",
      os.path.exists(ops44[0]["dst"]) and [o["op"] for o in h44.recent()] == ["move", "extract"])
check("閉じてからもう一度戻すと、展開先も消えて zip が元の場所へ戻る",
      h44.undo_last() == 2 and not os.path.exists(ext44["dst"]) and os.path.exists(z44)
      and h44.recent() == [])

b44 = site44("パッケージ")
fd44, zp44, ops44 = sb.create_package(b44, [d44], subject="第1.5回")
csv44 = os.path.join(fd44, sb.LIST_NAME)
with open(csv44, "ab") as f:
    f.write("送付状のメモ".encode("utf-8"))
os.utime(csv44, (_time.time() + 60,) * 2)
h44 = History(os.path.join(root44, "h2.json")); h44.record(ops44); h44.undo_last()
check("書き足した提出一覧は、元に戻しても消さない",
      os.path.exists(csv44) and not os.path.exists(zp44))
fd44b, _, ops44 = sb.create_package(b44, [d44], subject="第1.5回")
check("フォルダ名の重複は末尾に日時を付ける（点の前に入れない）",
      os.path.basename(fd44b).startswith(os.path.basename(fd44) + "_"))
h44 = History(os.path.join(root44, "h3.json")); h44.record(ops44)
with _Busy(sb.LIST_NAME):
    h44.undo_last()
h44.undo_last()
check("提出一覧を開いたまま戻しても、閉じて再度戻せば空フォルダが残らない",
      not os.path.exists(fd44b) and h44.recent() == [])

class _MacInfo(zipfile.ZipInfo):
    """Mac の標準の圧縮と同じく、UTF-8（濁点は分離）で書いてフラグを付けない"""
    def _encodeFilenameFlags(self):
        return unicodedata.normalize("NFD", self.filename).encode("utf-8"), self.flag_bits & ~0x800
def names44(cls, name, system):
    path = os.path.join(root44, f"n{system}.zip")
    with zipfile.ZipFile(path, "w") as zf:
        i = cls(name); i.create_system = system; zf.writestr(i, b"x")
    with zipfile.ZipFile(path) as zf:
        return [uz.member_name(i) for i in zf.infolist()]
check("Mac で作った zip の日本語名が文字化けしない（濁点も1文字にまとめる）",
      names44(_MacInfo, "配置図データ.pdf", 3) == ["配置図データ.pdf"])
check("Windows の zip は半角カナの名前も Shift_JIS として読む",
      names44(_Cp932Info, "ﾃｽ.pdf", 0) == ["ﾃｽ.pdf"])
nfd44 = unicodedata.normalize("NFD", "トラバース計算.xlsx")
check("Mac で作ったファイル名（濁点が分離）でもキーワードで仕分ける",
      nfd44 != "トラバース計算.xlsx" and rules.classify(nfd44) == {"folder": "20_測量データ"})

b44 = site44("失敗")
dir44 = os.path.join(root44, "desk", "資料"); put(dir44, "a.txt")
in44 = put(os.path.join(b44, rules.INBOX), "c.dwg")
real44 = os.rename, shutil.copyfileobj, org._chunk_copy
def _fail44(*a, **k):
    raise PermissionError(13, "使用中（テスト）")
os.rename, org._chunk_copy = _fail44, _fail44
sk44, sk44b = [], []
try:
    ingest_drop(b44, [dir44], resolver=lambda *a: "others", skipped=sk44)
    organize(b44, skipped=sk44b)
finally:
    os.rename, org._chunk_copy = real44[0], real44[2]
check("移動に失敗したフォルダ・ファイルを「未処理」として知らせ、再試行できる",
      [s["path"] for s in sk44] == [dir44] and [s["path"] for s in sk44b] == [in44]
      and "失敗" in sk44[0]["reason"])

import core.history as hist_mod
msgs44 = []
h44 = History(os.path.join(root44, "h4.json"), on_error=msgs44.append)
real_w44 = hist_mod.write_json_atomic
hist_mod.write_json_atomic = _fail44
try:
    h44.record([{"op": "move", "src": "a", "dst": "b", "batch": "1"}])
finally:
    hist_mod.write_json_atomic = real_w44
h44.record([{"op": "move", "src": "c", "dst": "d", "batch": "2"}])
check("履歴を保存できなくても止まらず知らせ、次の保存でまとめて書く",
      len(msgs44) == 1 and len(History(os.path.join(root44, "h4.json")).recent()) == 2)
real_rp44, tries44 = os.replace, []
def _busy_once(a, b):
    tries44.append(b)
    if len(tries44) < 3:
        raise PermissionError(13, "一瞬つかまれている（テスト）")
    return real_rp44(a, b)
os.replace = _busy_once
try:
    config.write_json_atomic(os.path.join(root44, "x.json"), {"a": 1})
finally:
    os.replace = real_rp44
check("設定・履歴の保存は、一瞬つかまれているだけなら待って書き直す",
      len(tries44) == 3 and os.path.exists(os.path.join(root44, "x.json")))
shutil.rmtree(root44, ignore_errors=True)

shutil.rmtree(base); shutil.rmtree(desk)
shutil.rmtree(DATA_TMP, ignore_errors=True)
print(f"\n結果: OK={ok} NG={ng}")
sys.exit(1 if ng else 0)
