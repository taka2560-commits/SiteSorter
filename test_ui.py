# -*- coding: utf-8 -*-
"""画面まわりのテスト（起動・ドロップゾーン・二重起動・エラー記録）"""
import os
import shutil
import sys
import tempfile
import time

# 設定の保存先を一時フォルダへ切り替えてから本体を読み込む（test_core.py と同じ理由）
DATA_TMP = tempfile.mkdtemp(prefix="sitesorter_ui_")
os.environ["APPDATA"] = DATA_TMP  # Windows
os.environ["HOME"] = DATA_TMP     # Linux（~/.config）
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PySide6.QtCore import QLockFile, QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

import config
import rules
if not config.DATA_DIR.startswith(DATA_TMP):
    sys.exit("中止: 設定の保存先が一時フォルダではありません: " + config.DATA_DIR)

app = QApplication.instance() or QApplication([])
import main as app_main
from ui.drop_zone import DropZone
from ui.main_window import MainWindow

ok = ng = 0
def check(name, cond):
    global ok, ng
    print(("  OK " if cond else "  NG ") + name)
    ok += bool(cond); ng += not cond

def wait(ms):
    t = time.time()
    while time.time() - t < ms / 1000:
        app.processEvents()
        time.sleep(0.01)

def drop(zone, paths, pos=QPointF(5, 5)):
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(p) for p in paths])
    zone.dropEvent(QDropEvent(pos, Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))

def put(d, name):
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, name); open(fp, "wb").write(b"x"); return fp

print("[1] 書き込めない現場フォルダが設定されていても起動できる")
bad = tempfile.mkdtemp(prefix="ui_bad_")
open(os.path.join(bad, rules.INBOX), "w").close()  # 00_Inbox がファイル → 構成フォルダを作れない
try:
    mw_bad = MainWindow({"site_folder": bad})
    started = True
except Exception as e:
    started = False
    print("   ", type(e).__name__, e)
check("起動時に例外で落ちない", started)
check("原因がログに出る", started and "構成フォルダを作れません" in mw_bad.log_view.toPlainText())

print("[2] ドロップ処理でエラーが出ても「処理中…」のまま止まらない")
good = tempfile.mkdtemp(prefix="ui_good_")
mw = MainWindow({"site_folder": good})
zone = DropZone({"site_folder": bad}, mw)
drop(zone, [put(tempfile.mkdtemp(), "a.dwg")])
wait(1000)  # 作成直後のファイルは書き込み中チェック（0.5秒）の後に処理される
check("エラー表示に変わる", "処理できません" in zone.label.text())
check("ログに理由が出る", "ドロップを処理できませんでした" in mw.log_view.toPlainText())

print("[3] 見つからない現場フォルダには仕分けない（フォルダを作り直さない）")
gone = os.path.join(tempfile.mkdtemp(), "名前を変えた現場")
zone3 = DropZone({"site_folder": gone}, mw)
f3 = put(tempfile.mkdtemp(), "b.dwg")
drop(zone3, [f3])
wait(200)
check("「見つかりません」と表示", "見つかりません" in zone3.label.text())
check("ファイルは動かさず、現場フォルダも作らない", os.path.exists(f3) and not os.path.exists(gone))

print("[4] Inbox 一覧が読めなくても落ちない")
real_listdir = os.listdir
def _denied(path):
    if path.endswith(rules.INBOX):
        raise PermissionError(13, "アクセス拒否（テスト）")
    return real_listdir(path)
os.listdir = _denied
try:
    mw.refresh_inbox()
    survived = True
except Exception:
    survived = False
finally:
    os.listdir = real_listdir
check("一覧更新で例外にならず、理由を表示", survived and "読み込めません" in mw.inbox_label.text())

print("[5] メイン画面の Inbox 仮置きも履歴に残り、元に戻せる")
f5 = put(tempfile.mkdtemp(), "仮置き.pdf")
before = len(mw.history.recent())
mw._stock_to_inbox([f5])
check("履歴に記録される", len(mw.history.recent()) == before + 1)
mw._undo()
check("元に戻すと元の場所へ", os.path.exists(f5))

print("[6] 二重起動しない")
lock = QLockFile(os.path.join(config.DATA_DIR, "SiteSorter.lock"))
check("1つ目がロックを取得", lock.tryLock(100))
shown = []
real_info = QMessageBox.information
QMessageBox.information = staticmethod(lambda *a, **k: shown.append(a))
try:
    code = app_main.main()
finally:
    QMessageBox.information = real_info
    lock.unlock()
check("2つ目は案内を出して終了する", code == 0 and shown and "既に起動" in shown[0][2])

print("[7] 想定外のエラーを error.log とログ画面に残す")
app_main.install_excepthook(lambda: mw)
try:
    raise RuntimeError("テスト用のエラー")
except RuntimeError:
    sys.excepthook(*sys.exc_info())
sys.excepthook = sys.__excepthook__
log_text = open(app_main.ERROR_LOG, encoding="utf-8").read()
check("error.log に詳細", "テスト用のエラー" in log_text and "Traceback" in log_text)
check("ログ画面に案内", "想定外のエラー" in mw.log_view.toPlainText())

print("[8] ドロップゾーンの受け口: 落とした場所で 通常／提出／受領 が決まる")
import subprocess
import ui.drop_zone as dzmod
from ui import dialogs
from ui.rule_editor import RuleEditor
from ui.sendto import (SendToServer, decode_payload, parse_args,
                       shortcut_script, SENDTO_ENTRIES)
site8 = tempfile.mkdtemp(prefix="ui_site_")
mw8 = MainWindow({"site_folder": site8})
z8 = DropZone({"site_folder": site8}, mw8)
z8.show(); wait(50)
def center(w):
    return QPointF(w.mapTo(z8, w.rect().center()))
check("各枠の位置でモードが分かる",
      z8.mode_at(center(z8.box_submit).toPoint()) == "submit"
      and z8.mode_at(center(z8.box_receive).toPoint()) == "receive"
      and z8.mode_at(center(z8.label).toPoint()) is None)
d8 = tempfile.mkdtemp()
f_sub, f_rec, f_nor = put(d8, "提出図.dwg"), put(d8, "受領図.dwg"), put(d8, "作業図.dwg")
drop(z8, [f_sub], center(z8.box_submit)); wait(1000)
check("「提出」に落とす → 10と11へ同時コピー（元は残る）",
      os.path.exists(f_sub) and "提出" in z8.label.text()
      and os.listdir(os.path.join(site8, rules.SUBMIT_DIR)))
drop(z8, [f_rec], center(z8.box_receive)); wait(1000)
check("「受領」に落とす → 12_社外受領データへ",
      not os.path.exists(f_rec) and "受領" in z8.label.text()
      and os.listdir(os.path.join(site8, rules.RECEIVE_DIR)))
drop(z8, [f_nor], center(z8.label)); wait(1000)
check("上の枠に落とす → 通常の仕分け",
      os.path.exists(os.path.join(site8, rules.WORK_DIR, "作業図.dwg")) and "処理" in z8.label.text())

print("[9] 結果の「開く」: 仕分けた先を開く")
opened = []
real_reveal = dzmod.reveal
dzmod.reveal = opened.append
try:
    check("結果表示中は「開く」「戻す」が出る",
          z8.btn_open.isVisibleTo(z8) and z8.btn_undo.isVisibleTo(z8))
    z8.btn_open.click()
finally:
    dzmod.reveal = real_reveal
check("仕分けたファイルの場所を開く",
      opened == [os.path.join(site8, rules.WORK_DIR, "作業図.dwg")])
check("開く先: いちばん多く入ったフォルダのファイル",
      dzmod.open_target([{"dst": "/a/x/1"}, {"dst": "/a/y/2"}, {"dst": "/a/y/3"}]) == "/a/y/2"
      and dzmod.open_target([]) is None)
z8._reset_label()
check("表示が戻ると「開く」も消える", not z8.btn_open.isVisibleTo(z8))

print("[10] 確認画面での選択を覚える")
saved_learned = [dict(r) for r in rules.LEARNED]
real_ask_zip, real_offer = dialogs.ask_zip, dialogs.offer_learn
asked10 = []
def _ask_zip(parent, name):
    asked10.append(name)
    return rules.RECEIVE_DIR
dialogs.ask_zip = _ask_zip
dialogs.offer_learn = lambda parent, name, folder: rules.suggest_keyword(name)
try:
    drop(z8, [put(d8, "納品物_20261201.zip")]); wait(1000)
    check("1回目は確認し、「覚える」で学習ルールに保存",
          asked10 == ["納品物_20261201.zip"]
          and {"keyword": "納品物", "ext": ".zip", "folder": rules.RECEIVE_DIR} in rules.LEARNED)
    drop(z8, [put(d8, "納品物_20261215.zip")]); wait(1000)
    check("2回目は確認なしで同じ先へ（通常の仕分けとして）", asked10 == ["納品物_20261201.zip"]
          and "✔ 1件 処理" in z8.label.text() and "12_社外受領データ" in z8.label.text())
    check("ログに学習した内容が出る", "[学習]" in mw8.log_view.toPlainText())
    dialogs.offer_learn = lambda parent, name, folder: None
    asked10.clear()
    dec10 = dialogs.confirm_inbox_pending(mw8, [("見積_A.zip", "zip", None),
                                               ("納品物_追加.zip", "zip", None)])
    check("一括仕分けの確認: 学習済みは聞かない／「今回だけ」は保存しない",
          asked10 == ["見積_A.zip"] and dec10["納品物_追加.zip"] == rules.RECEIVE_DIR
          and not any(r["keyword"].startswith("見積") for r in rules.LEARNED))
finally:
    dialogs.ask_zip, dialogs.offer_learn = real_ask_zip, real_offer
dlg10 = dialogs.LearnDialog(mw8, "2026-12-01_納品データ_v2.zip", rules.OTHERS)
check("学習の確認画面: キーワード候補が入っている", dlg10.keyword() == "納品データ")
ed10 = RuleEditor(mw8)
check("ルール編集に「学習ルール」が出る", ed10.learn_table.rowCount() == len(rules.LEARNED) >= 1)
ed10.learn_table.selectRow(0); ed10._del(ed10.learn_table); ed10._save()
check("学習ルールを削除して保存できる", len(rules.LEARNED) == ed10.learn_table.rowCount())
rules.save_rules(learned=saved_learned)

print("[11] 右クリック「送る」: 起動引数・受け渡しデータ")
check("起動引数の解釈",
      parse_args(["SiteSorter.exe", "--sendto", "submit", "a.dwg", "b.pdf"]) == ("submit", ["a.dwg", "b.pdf"])
      and parse_args(["main.py", "--sendto", "normal", "x"]) == (None, ["x"])
      and parse_args(["main.py"]) == (None, None)
      and parse_args(["main.py", "--sendto", "悪い", "x"]) == (None, None))
check("不正な受け渡しデータは捨てる",
      decode_payload(b"not json") is None and decode_payload(b"[1]") is None
      and decode_payload('{"toggle": "rm", "paths": ["a"]}'.encode()) is None
      and decode_payload(b'{"toggle": null, "paths": [1, ""]}') is None
      and decode_payload(b"x" * (5 * 1024 * 1024)) is None
      and decode_payload('{"toggle": "receive", "paths": ["a.dwg"]}'.encode()) == ("receive", ["a.dwg"]))
script = shortcut_script(r"C:\Users\o'neil\SendTo", r"C:\Tools\SiteSorter.exe", "", r"C:\i.ico")
check("「送る」ショートカット作成スクリプト（3項目・引数・引用符のエスケープ）",
      script.count("$s.Save()") == 3 and "--sendto submit" in script
      and "o''neil" in script and all(t in script for t, _ in SENDTO_ENTRIES))

print("[12] 右クリック「送る」: 2つ目の起動は起動中の SiteSorter にファイルを渡して終わる")
server = SendToServer()
check("受付を開始できる", server.listen())
got12 = []
server.received.connect(lambda t, p: got12.append((t, p)))
lock12 = QLockFile(os.path.join(config.DATA_DIR, "SiteSorter.lock"))
lock12.tryLock(100)
f12 = put(d8, "送る図面.dwg")
env = dict(os.environ, APPDATA=DATA_TMP, HOME=DATA_TMP, QT_QPA_PLATFORM="offscreen")
proc = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py"),
                         "--sendto", "submit", f12], env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
t0 = time.time()
while (proc.poll() is None or not got12) and time.time() - t0 < 30:
    wait(50)
lock12.unlock()
check("2つ目の起動は正常終了する", proc.poll() == 0)
check("起動中の SiteSorter がファイルと「提出」を受け取る", got12 == [("submit", [f12])])
server.server.close()

print("[13] 「送る」で届いたファイルはドロップと同じ流れで処理し、結果を見せる")
z8.hide()
f13 = put(d8, "送られた断面.dxf")
z8.receive_paths([f13], None); wait(1000)
check("隠していたドロップゾーンを一時的に表示して結果を出す",
      z8.isVisible() and "処理" in z8.label.text()
      and os.path.exists(os.path.join(site8, rules.WORK_DIR, "送られた断面.dxf")))
z8._reset_label()
check("表示が戻ると元どおり隠れる", not z8.isVisible())

print("[14] 受領 zip の自動展開（ドロップゾーン）")
import zipfile
def make_zip(path, entries):
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return path
site14 = tempfile.mkdtemp(prefix="ui_uz_")
mw14 = MainWindow({"site_folder": site14, "auto_extract_zip": True})
z14 = DropZone(mw14.settings, mw14); z14.show(); wait(50)
zip14 = make_zip(os.path.join(tempfile.mkdtemp(), "受領データ.zip"),
                 [("図面/平面図.dwg", b"a" * 1000), ("座標.sim", b"b")])
progress_seen = []
real_show = z14._show_result
undo_while_extracting = []
def _spy(*a, **k):
    r = real_show(*a, **k)
    if k.get("extracting") is not None:
        progress_seen.append(k["extracting"])
        undo_while_extracting.append(z14.btn_undo.isVisibleTo(z14) or z14._undo_batch is not None)
    return r
z14._show_result = _spy
drop(z14, [zip14], QPointF(z14.box_receive.mapTo(z14, z14.box_receive.rect().center())))
t0 = time.time()
while (mw14.is_extracting() or "展開中" in z14.label.text() or not progress_seen) and time.time() - t0 < 20:
    wait(50)
wait(100)
recv14 = os.path.join(site14, rules.RECEIVE_DIR)
day14 = os.listdir(recv14)[0]
root14 = os.path.join(recv14, day14, "受領データ")
check("展開中は進捗を表示し、その間は「戻す」を出さない（Ctrl+Z も無効）",
      0 in progress_seen and not any(undo_while_extracting))
check("原本の zip を残したまま、同じ場所に展開する",
      os.path.exists(os.path.join(recv14, day14, "受領データ.zip"))
      and os.path.exists(os.path.join(root14, "図面", "平面図.dwg")))
check("結果に展開件数を表示し、「開く」は展開先を開く",
      "zip 1件 展開" in z14.label.text() and z14._open_target == root14
      and z14.btn_undo.isVisibleTo(z14))
check("展開も同じバッチで履歴に記録",
      [o["op"] for o in mw14.history.recent()[-2:]] == ["move", "extract"]
      and len({o["batch"] for o in mw14.history.recent()[-2:]}) == 1)
z14.btn_undo.click(); wait(100)
check("「戻す」で展開したファイルも消え、zip は元の場所へ",
      os.path.exists(zip14) and not os.path.exists(root14))

print("[15] 設定で自動展開を止められる")
mw14.chk_extract.setChecked(False)
check("設定に保存される", mw14.settings["auto_extract_zip"] is False)
drop(z14, [zip14], QPointF(z14.box_receive.mapTo(z14, z14.box_receive.rect().center())))
wait(1000)
check("展開しない（zip だけ受領フォルダへ）",
      not mw14.is_extracting() and "展開" not in z14.label.text()
      and not os.path.exists(root14))
mw14.chk_extract.setChecked(True)

print("[16] Inbox の一括仕分けで受領フォルダに入った zip も展開する")
zip16 = make_zip(os.path.join(site14, rules.INBOX, "支給_配置図.zip"), [("配置図.pdf", b"p")])
mw14._on_finished([{"op": "move", "src": "x", "batch": "b16",
                    "dst": shutil.move(zip16, os.path.join(recv14, day14, "支給_配置図.zip"))}])
t0 = time.time()
while mw14.is_extracting() and time.time() - t0 < 20:
    wait(50)
wait(100)
check("一括仕分け後に展開される",
      os.path.exists(os.path.join(recv14, day14, "支給_配置図", "配置図.pdf")))
check("展開中は一括仕分け・元に戻すボタンを止め、終わったら戻す", mw14.btn_run.isEnabled())

print("[17] 提出パッケージ作成ダイアログ")
from ui.submit_dialog import SubmitDialog
f17a = put(os.path.join(site14, rules.WORK_DIR), "平面図.dwg")
f17b = put(tempfile.mkdtemp(), "仕様書.pdf")
dlg = SubmitDialog(mw14, site14, [f17a])
dlg.add_files([f17b, f17a, os.path.dirname(f17b)])
check("ファイルを追加（重複・フォルダは入れない）", dlg.files == [f17a, f17b] and dlg.list.count() == 2)
dlg.ed_subject.setText("第1回提出")
check("作成する名前を表示", dlg.name_label.text().endswith("_提出_第1回提出"))
real_q = QMessageBox.question
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)  # 「場所を開きますか」→ いいえ
try:
    dlg._create()
finally:
    QMessageBox.question = real_q
folder17, zip17 = dlg.result_paths
check("作成できる（フォルダ・一覧・zip）",
      os.path.isdir(folder17) and os.path.exists(os.path.join(folder17, "提出一覧.csv"))
      and zip17 and os.path.exists(zip17) and len(dlg.ops) == 5)
check("ログに出る", "[提出パッケージ]" in mw14.log_view.toPlainText())
real_exec = SubmitDialog.exec
def _auto_exec(self):
    self.add_files([f17b]); self.ed_subject.setText("第2回")
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
    try:
        self._create()
    finally:
        QMessageBox.question = real_q
    return 1
SubmitDialog.exec = _auto_exec
try:
    n_before = len(mw14.history.recent())
    mw14.open_submit_package()
finally:
    SubmitDialog.exec = real_exec
check("メイン画面から作ると履歴に記録され、元に戻せる",
      len(mw14.history.recent()) == n_before + 4)
mw14._undo()
check("元に戻すとパッケージが消える",
      not any("第2回" in n for n in os.listdir(os.path.join(site14, rules.SUBMIT_DIR))))

print("[18] 総点検: 展開できなかった zip をドロップゾーンで知らせる・学習の最短文字数・進捗の間引き")
zpw = make_zip(os.path.join(tempfile.mkdtemp(), "パスワード付き.zip"), [("秘密.dwg", b"x")])
raw = bytearray(open(zpw, "rb").read())
for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
    i = raw.find(sig); raw[i + off] |= 0x1
open(zpw, "wb").write(bytes(raw))
drop(z14, [zpw], QPointF(z14.box_receive.mapTo(z14, z14.box_receive.rect().center())))
t0 = time.time()
while (mw14.is_extracting() or "展開中" in z14.label.text()) and time.time() - t0 < 20:
    wait(50)
wait(1000)
check("展開できなかった zip を表示し、理由はログ",
      "展開できず" in z14.label.text() and "パスワード付き" in mw14.log_view.toPlainText()
      and z14.btn_undo.isVisibleTo(z14))
z14._reset_label()
dlg18 = dialogs.LearnDialog(mw14, "図.pdf", rules.OTHERS)
ok_btn = [b for b in dlg18.findChildren(QPushButton) if b.text() == "覚える"][0]
dlg18.edit.setText("図")
one_char_disabled = not ok_btn.isEnabled()
dlg18.edit.setText("図面")
check("学習: 1文字では「覚える」を押せない", one_char_disabled and ok_btn.isEnabled())
from core.worker import ExtractWorker
many = make_zip(os.path.join(site14, rules.RECEIVE_DIR, "多数.zip"),
                [(f"f{i:04d}.txt", b"x") for i in range(1500)])
w18 = ExtractWorker(site14, [(many, "b18")])
emitted = []
w18.progress.connect(lambda v, n: emitted.append(v))
w18.run()  # スレッドを起こさず同期実行
check("進捗の通知は % が変わったときだけ（1500ファイルでも最大101回）",
      0 < len(emitted) <= 101 and emitted[-1] == 100)

print("[UX] 仕分け先の予告・履歴の個別Undo・初回案内")
from core.organizer import organize, preview_dest, send_to_inbox
from core.history import History
from ui.main_window import locate, site_label
root_ux = tempfile.mkdtemp(prefix="ui_ux_")
site_ux = os.path.join(root_ux, "A現場")
os.makedirs(site_ux)
mw_ux = MainWindow({"site_folder": ""})
check("現場が未設定なら案内を出し、作業欄と現場用ボタンは使えない",
      mw_ux.guide.isVisibleTo(mw_ux) and not mw_ux.work_area.isVisibleTo(mw_ux)
      and not any(b.isEnabled() for b in mw_ux._site_buttons)
      and not mw_ux.drop_frame.isEnabled())
mw_ux._set_folder(site_ux)
check("現場を選ぶと作業欄に切り替わる",
      not mw_ux.guide.isVisibleTo(mw_ux) and mw_ux.work_area.isVisibleTo(mw_ux)
      and all(b.isEnabled() for b in mw_ux._site_buttons))
check("選択欄は現場名が先頭・中身はフルパス",
      mw_ux.site_combo.itemText(0).startswith("A現場")
      and mw_ux.site_combo.itemData(0) == site_ux)
site_ux2 = os.path.join(root_ux, "B現場"); os.makedirs(site_ux2)
mw_ux._set_folder(site_ux2)
mw_ux.site_combo.activated.emit(1)
check("選択欄から現場を切り替えられる", mw_ux.settings["site_folder"] == site_ux)
missing = os.path.join(root_ux, "無い現場")
mw_ux._set_folder(missing)
check("見つからない現場は案内にパスを出し、作り直さない",
      mw_ux.guide.isVisibleTo(mw_ux) and missing in mw_ux.guide_text.text()
      and mw_ux.btn_guide_retry.isVisibleTo(mw_ux) and not os.path.exists(missing))
check("ドライブ直下でも表示が空にならない", site_label(os.path.abspath(os.sep)) != "")

mw_ux._set_folder(site_ux)
inbox_ux = os.path.join(site_ux, rules.INBOX)
for n in ("x.dwg", "y.jpg", "z.zip", "w.unknown", "w.tmp"):
    put(inbox_ux, n)
os.makedirs(os.path.join(inbox_ux, "フォルダ"))
mw_ux.refresh_inbox()
tree = mw_ux.inbox_list
rows = {tree.topLevelItem(i).text(0): tree.topLevelItem(i).text(1)
        for i in range(tree.topLevelItemCount())}
check("Inbox 一覧に仕分け先・要確認・対象外を出す",
      rows["x.dwg"] == rules.WORK_DIR and rows["w.unknown"] == rules.OTHERS
      and rows["y.jpg"].startswith(rules.photo_dir()) and rows["z.zip"].startswith("要確認")
      and rows["w.tmp"].startswith("対象外") and rows["📁 フォルダ"].startswith("対象外")
      and "要確認 1件" in mw_ux.inbox_label.text())
ops_ux = organize(site_ux)
check("予告どおりのフォルダに実際に仕分けられる",
      len(ops_ux) == 3 and all(
          op["dst"].startswith(os.path.join(site_ux, preview_dest(os.path.basename(op["src"]))[1]
                                            .split(os.sep)[0]) + os.sep) for op in ops_ux))

mw_ux.history = History(os.path.join(root_ux, "h.json"))
src_ux = os.path.join(root_ux, "元")
f1, f2 = put(src_ux, "仮置き.dwg"), put(src_ux, "別件.dwg")
mw_ux.history.record(send_to_inbox(site_ux, [f1]))
mw_ux.history.record(organize(site_ux))
other = os.path.join(site_ux, rules.OTHERS); os.makedirs(other, exist_ok=True)
moved2 = os.path.join(other, "別件.dwg"); os.rename(f2, moved2)
mw_ux.history.record([{"op": "move", "src": f2, "dst": moved2,
                       "time": "2026-01-02T03:04:05", "batch": "b_other"}])
mw_ux._on_nav(1)
h = mw_ux.hist_list
check("履歴は処理ごとに1行・新しい順・直前の処理を選択済み",
      h.topLevelItemCount() == 3 and h.topLevelItem(0).childCount() == 1
      and h.currentItem() is h.topLevelItem(0) and h.topLevelItem(0).text(2) == "A現場")
check("構成フォルダの外のパスでも履歴を表示できる", locate(f2)[0] == "" and locate("")[0] == "")
infos, asks, warns = [], [], []
saved = (QMessageBox.information, QMessageBox.question, QMessageBox.warning)
QMessageBox.information = staticmethod(lambda *a, **k: infos.append(a))
QMessageBox.question = staticmethod(lambda *a, **k: asks.append(a) or QMessageBox.Yes)
QMessageBox.warning = staticmethod(lambda *a, **k: warns.append(a))
h.setCurrentItem(h.topLevelItem(2))
mw_ux._undo_selected()
check("後の処理でさらに動かしたファイルの処理は戻さず、履歴も残す",
      len(infos) == 1 and not asks and len(mw_ux.history.batches()) == 3)
h.setCurrentItem(h.topLevelItem(1).child(0))  # ファイルの行を選んでも処理全体が対象
mw_ux._undo_selected()
check("途中の処理だけを確認のうえ戻せる（新しい処理は残る）",
      len(asks) == 1 and os.path.exists(os.path.join(inbox_ux, "仮置き.dwg"))
      and os.path.exists(moved2) and h.topLevelItemCount() == 2)
h.setCurrentItem(h.topLevelItem(1))
mw_ux._undo_selected()
check("先の処理を戻せば、仮置きも元に戻せる", os.path.exists(f1) and not warns)
os.remove(moved2)
h.setCurrentItem(h.topLevelItem(0))
mw_ux._undo_selected()
check("戻せなかったときは理由を画面に出す", len(warns) == 1 and "別件.dwg" in warns[0][2])
check("履歴が空なら戻すボタンは押せない",
      h.topLevelItemCount() == 0 and not mw_ux.btn_undo2.isEnabled())
QMessageBox.information, QMessageBox.question, QMessageBox.warning = saved
mw_ux.wait_for_worker()
shutil.rmtree(root_ux, ignore_errors=True)

print("[点検] 現場の切り替え・終了・現場が見つからなくなったとき")
from PySide6.QtCore import QTimer
import ui.main_window as mw_mod
from core import capacity
root_ck = tempfile.mkdtemp(prefix="ui_ck_")
site_a, site_b, site_c = (os.path.join(root_ck, n) for n in ("A", "B", "C"))
for s in (site_a, site_b, site_c):
    os.makedirs(s)

class FakeRetry:  # 全項目にチェックして「再試行」を押したことにする
    def __init__(self, _parent, items):
        self.items = list(items)
    def exec(self):
        return True
    def selected(self):
        return self.items
real_retry, mw_mod.RetryDialog = mw_mod.RetryDialog, FakeRetry
mw_ck = MainWindow({"site_folder": site_a})
mw_ck.history = History(os.path.join(root_ck, "h.json"))
locked = put(os.path.join(site_a, rules.INBOX), "ロック.dwg")
mw_ck.add_retry_items([{"path": locked, "toggle": None, "reason": "ロック中"}], site_a)
mw_ck._set_folder(site_b)
mw_ck._open_retry()
check("現場を切り替えた後の再試行は、元の現場で仕分ける",
      os.path.exists(os.path.join(site_a, rules.WORK_DIR, "ロック.dwg"))
      and os.listdir(os.path.join(site_b, rules.WORK_DIR)) == [])

real_calc = capacity.calc
capacity.calc = lambda b: (time.sleep(0.3), real_calc(b))[1]
mw_ck._set_folder(site_a)
mw_ck._set_folder(site_b)
wait(1500)
check("計算中に現場を切り替えても、容量表示が「計算中…」のまま残らない",
      "計算中" not in mw_ck.cap_bar.format()
      and site_b in mw_ck.settings.get("capacity_cache", {}))
capacity.calc = real_calc

mw_ck._set_folder(site_c)
mw_ck.cap_worker.wait()
os.rename(site_c, site_c + "_改名")
src_ck = put(os.path.join(root_ck, "元"), "x.dwg")
mw_ck._stock_to_inbox([src_ck])
mw_ck.add_retry_items([{"path": src_ck, "toggle": None, "reason": ""}], site_c)
mw_ck._open_retry()
check("起動中に見つからなくなった現場は、仮置き・再試行で作り直さない",
      not os.path.exists(site_c) and os.path.exists(src_ck)
      and mw_ck.guide.isVisibleTo(mw_ck) and len(mw_ck.retry_items) == 1)
mw_mod.RetryDialog = real_retry

mw_ck._set_folder(site_b)
inbox_b = os.path.join(site_b, rules.INBOX)
for i in range(30):
    put(inbox_b, f"n{i}.dwg")
make_zip(os.path.join(inbox_b, "支給資料.zip"), [("d/a.txt", b"x")])
real_q = QMessageBox.question
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
app.aboutToQuit.connect(mw_ck.wait_for_worker)
QTimer.singleShot(0, lambda: (mw_ck._run(), app.exit()))  # 仕分けを始めた直後に終了
app.exec()
app.aboutToQuit.disconnect(mw_ck.wait_for_worker)
QMessageBox.question = real_q
saved_ck = History(os.path.join(root_ck, "h.json"))
last_ck = saved_ck.batches()[0][1]
check("仕分け中に終了しても、動かした分（zip 展開を含む）が履歴に残る",
      len([o for o in last_ck if o["op"] == "move"]) == 31
      and [o["op"] for o in last_ck].count("extract") == 1)
saved_ck.undo_last()
check("次に起動したとき、すべて元に戻せる",
      len([f for f in os.listdir(inbox_b)]) == 31)
shutil.rmtree(root_ck, ignore_errors=True)

print("[総点検2] 履歴の保存失敗・展開中の別ドロップ・対象外の表示・ゾーンの位置と表示")
import core.history as hist_mod
root2 = tempfile.mkdtemp(prefix="ui_ck2_")
site2 = os.path.join(root2, "現場A"); os.makedirs(site2)
mw2 = MainWindow({"site_folder": site2}); zone2 = DropZone(mw2.settings, mw2)
mw2.attach_zone(zone2); zone2.show(); wait(50)
def until(cond, sec=15):
    t = time.time()
    while not cond() and time.time() - t < sec:
        wait(20)
    return cond()
f2 = put(os.path.join(root2, "desk"), "a.dwg")
real_w = hist_mod.write_json_atomic
def _busy(*a, **k):
    raise PermissionError(13, "使用中（テスト）")
hist_mod.write_json_atomic = _busy
try:
    drop(zone2, [f2]); done = until(lambda: "✔ 1件" in zone2.label.text(), 5)
finally:
    hist_mod.write_json_atomic = real_w
check("履歴を保存できなくても「処理中…」で止まらず、その場で戻せる",
      done and zone2._undo_batch and "履歴を保存できません" in mw2.log_view.toPlainText())
import core.organizer as org2
real_mv, batch2 = org2.move_file, zone2._undo_batch
org2.move_file = _busy
try:
    zone2._undo_drop()
finally:
    org2.move_file = real_mv
check("使用中で戻せないとき「操作がありません」と出さず、理由と後で戻せることを知らせる",
      "戻せません" in zone2.label.text()
      and sum(o["batch"] == batch2 for o in mw2.history.recent()) == 1)

zpath = os.path.join(root2, "desk", "z.zip")
with zipfile.ZipFile(zpath, "w") as zf:
    for i in range(1500):
        zf.writestr(f"f{i}.txt", b"x")
g2 = put(os.path.join(root2, "desk"), "b.dxf")
zone2._begin([zpath], "receive"); wait(30); zone2._begin([g2], None)
until(lambda: os.path.exists(os.path.join(site2, rules.WORK_DIR, "b.dxf")))
until(lambda: not mw2.is_extracting()); wait(200)
check("zip の展開中に別のファイルを落としても、後の結果と「戻す」が上書きされない",
      "✔ 1件 処理" in zone2.label.text() and zone2.btn_undo.isVisibleTo(zone2)
      and "zip" not in zone2.label.text())

d2 = os.path.join(root2, "desk", "フォルダ"); put(d2, "c.dwg")
zone2._begin([d2], "submit"); wait(100)
check("「提出」にフォルダを落としたとき、対象外だと分かる",
      "1件 対象外" in zone2.label.text() and "ファイルのみ対象" in zone2.label.toolTip())

for p2 in (site2 + os.sep, os.path.join(root2, ".", "現場A"), site2):
    mw2._set_folder(p2)
check("同じ現場を別の書き方で選んでも、一覧に2つ並ばない",
      mw2.settings["site_history"] == [site2] and zone2.site_label.text() == "現場A")
zone2.set_site(os.path.abspath(os.sep))
check("ドライブ直下を現場にしても「未設定」と表示しない", "未設定" not in zone2.site_label.text())

zone2.toggle_visible()
check("隠したドロップゾーンは次の起動でも隠れたまま",
      not zone2.isVisible() and config.load_settings()["drop_zone_visible"] is False)
zone2.toggle_visible()
check("もう一度表示すると、次の起動でも表示する", config.load_settings()["drop_zone_visible"] is True)
far = DropZone({"site_folder": site2, "drop_zone_pos": [9000, 9000]}, mw2)
near = DropZone({"site_folder": site2, "drop_zone_pos": [20, 30]}, mw2)
check("外部モニターを外して画面の外になった位置は、画面内に直して表示する",
      any(s.geometry().contains(far.geometry().center()) for s in app.screens())
      and (near.x(), near.y()) == (20, 30))

from core.worker import SortWorker as SortWorker2
real_start = ExtractWorker.start
def _fast(self):
    real_start(self); self.wait()  # 終了の確認より先に、展開が一瞬で終わった場合
ExtractWorker.start = _fast
try:
    make_zip(os.path.join(site2, rules.INBOX, "支給一式.zip"), [("a.txt", b"x")])
    mw2.worker = SortWorker2(site2)
    mw2.worker.finished_batch.connect(mw2._on_finished)
    mw2.worker.start()
    mw2.wait_for_worker()
finally:
    ExtractWorker.start = real_start
check("終了と同時に zip の展開が一瞬で終わっても、履歴に記録する",
      sorted(o["op"] for o in mw2.history.batches()[0][1]) == ["extract", "move"])
shutil.rmtree(root2, ignore_errors=True)

shutil.rmtree(DATA_TMP, ignore_errors=True)
print(f"\n結果: OK={ok} NG={ng}")
sys.exit(1 if ng else 0)
