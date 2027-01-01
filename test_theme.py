# -*- coding: utf-8 -*-
"""テーマ「深夜放送」と画面の動き・「戻せる残り時間」・「その場で返事」のテスト"""
import os
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace

# 設定の保存先を一時フォルダへ切り替えてから本体を読み込む（test_core.py と同じ理由）
DATA_TMP = tempfile.mkdtemp(prefix="sitesorter_theme_")
os.environ["APPDATA"] = DATA_TMP  # Windows
os.environ["HOME"] = DATA_TMP     # Linux（~/.config）
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragLeaveEvent, QFontInfo
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QWidget

import config
import rules
if not config.DATA_DIR.startswith(DATA_TMP):
    sys.exit("中止: 設定の保存先が一時フォルダではありません: " + config.DATA_DIR)

app = QApplication.instance() or QApplication([])
from ui import dialogs, submit_dialog, theme
from ui.drop_zone import DropZone
from ui.fx import fx, keys
from ui.main_window import MainWindow
from ui.zone_skin import pick_lines

ok = ng = 0
def check(name, cond):
    global ok, ng
    print(("  OK " if cond else "  NG ") + name)
    ok += bool(cond); ng += not cond

def wait(ms):
    t = time.time()
    while time.time() - t < ms / 1000:
        app.processEvents()
        time.sleep(0.005)

def until(cond, sec=15):
    t = time.time()
    while not cond() and time.time() - t < sec:
        wait(10)
    return cond()

def put(d, name):
    os.makedirs(d, exist_ok=True)
    fp = os.path.join(d, name); open(fp, "wb").write(b"x"); return fp

theme.set_theme("earth"); app.setStyleSheet(theme.qss())
errors = []  # 描画中の例外は呼び出し元に届かないので、ここで受けて最後に確かめる
old_hook = sys.excepthook
sys.excepthook = lambda *e: errors.append(e) or str(e[1]) == "試験" or old_hook(*e)
root = tempfile.mkdtemp(prefix="ui_onair_")
site = os.path.join(root, "現場A")
inbox = os.path.join(site, rules.INBOX)
mw = MainWindow({"site_folder": site}); os.makedirs(site, exist_ok=True); mw.refresh_inbox()
zone = DropZone(mw.settings, mw); mw.attach_zone(zone)
mw.show(); zone.show(); wait(50)
until(lambda: "GB" in mw.cap_label.text())  # 起動時の容量計算で字が変わる前に測らない
def min_size():
    return mw.minimumSizeHint().width(), mw.minimumSizeHint().height()
def dump(name):  # 環境ごとの違いを調べるための記録
    wait(400)
    ws = sorted(((w.minimumSizeHint().width(), type(w).__name__, QFontInfo(w.font()).family(),
                  (w.text() if hasattr(w, "text") and callable(w.text) else "")[:40])
                 for w in mw.stack.widget(0).findChildren(QWidget) if w.isVisible()), reverse=True)
    print("   ", name, min_size(), [mw.stack.widget(i).minimumSizeHint().width() for i in range(3)], ws[:14])
size_e = min_size()
dump("アース")

def pick_theme(key):
    i = mw.theme_combo.findData(key)
    mw.theme_combo.setCurrentIndex(i); mw.theme_combo.activated.emit(i); wait(30)

pick_theme("onair")
check("設定で「深夜放送」を選べて、次の起動でも残る",
      theme.is_onair() and config.load_settings()["theme"] == "onair")
dump("深夜放送")
check("同梱の書体で表示する（パソコンに入っていなくてもよい）",
      all("M PLUS 1" in QFontInfo(theme.font(14, w)).family() for w in (500, 700, 900))
      and "Anton" in QFontInfo(theme.font(40, num=True)).family())
check("窓の最小の幅は、ほかのテーマより広がらない",
      mw.minimumSizeHint().width() <= size_e[0])
mw.resize(mw.minimumSizeHint()); wait(30)
over = [b.text() for b in mw.stack.widget(0).findChildren(QPushButton)
        if b.isVisible() and b.width() < b.minimumSizeHint().width()]
check("最小の幅でも、短い字にしてボタンの字が切れない", not over)
mw.resize(1000, 720); wait(30)

mw.nav.setCurrentRow(2)
check("画面を替えると切り替えの動きが出て、画面はすぐ替わっている",
      mw.page_stage.isVisible() and mw.stack.currentIndex() == 2)
hit = mw.stack.childAt(mw.chk_extract.mapTo(mw.stack, QPoint(10, 10)))
check("動いている間も、下のボタンを押せる", hit is mw.chk_extract)
mw.nav.setCurrentRow(0); mw.nav.setCurrentRow(1); mw.nav.setCurrentRow(0)
check("続けて替えても、切り替えの動きは終わって消える",
      until(lambda: not mw.page_stage.isVisible()))

def batch3(*names):
    for n in names:
        put(inbox, n)
    mw.refresh_inbox()
    mw._run()

flew = []
real_fly = mw.inbox_stage.fly
mw.inbox_stage.fly = lambda rows, back=False, done=None: (
    flew.append((len(rows), back)), real_fly(rows, back=back, done=done))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
os.makedirs(os.path.join(inbox, "残るフォルダ"), exist_ok=True)
batch3("a.dwg", "b.docx")
until(lambda: flew)
check("一括仕分けで、動いたファイルの行だけが飛ぶ", flew == [(2, False)])
until(lambda: not mw.inbox_stage.isVisible())
check("飛び終わると幕が消え、一覧は本当の中身だけになる",
      not mw.inbox_stage.isVisible() and mw.inbox_list.topLevelItemCount() == 1)
mw._undo()
check("元に戻すと、戻ったファイルの行だけが逆向きに飛ぶ", flew[1:] == [(2, True)])
until(lambda: not mw.inbox_stage.isVisible())

mw.chk_motion.setChecked(False)
check("「動き」を切ると設定に残る",
      not fx.on and config.load_settings()["motion"] is False)
mw.nav.setCurrentRow(1)
check("切っていれば、切り替えの動きは出ず画面だけ替わる",
      not mw.page_stage.isVisible() and mw.stack.currentIndex() == 1)
mw.nav.setCurrentRow(0); wait(20); flew.clear()
mw._run()
until(lambda: mw.inbox_stage.isVisible())
check("切っていても仕分けは同じように終わり、終わりの字は動かさずに出す",
      mw.inbox_stage.isVisible() and os.path.exists(os.path.join(site, rules.WORK_DIR, "a.dwg")))
until(lambda: not mw.inbox_stage.isVisible())
check("動かない字も、決まった時間で消える", not mw.inbox_stage.isVisible())
mw._undo(); wait(20)
mw.chk_motion.setChecked(True)

seen = []
fx.run(mw, "t", 40, seen.append); until(lambda: seen and seen[-1] == 1.0)
check("動きは 0 から始まって必ず 1 で終わる", seen[0] == 0.0 and seen[-1] == 1.0)
def boom(t):
    if t:
        raise ValueError("試験")
fx.run(mw, "bad", 400, boom); wait(120)
check("動きの途中で失敗しても、同じ失敗を繰り返さない", len(errors) == 1)
errors.clear()
check("行きすぎて戻る動きの通り道", keys(0, (0, 2), (.5, 9), (1, 4)) == 2
      and keys(.5, (0, 2), (.5, 9), (1, 4)) == 9 and keys(1, (0, 2), (.5, 9), (1, 4)) == 4)

for name in ("onair", "earth", "night"):
    pick_theme(name)
    b = mw.btn_recalc
    wrong = []
    for _ in range(5):  # 一瞬で終わる計算・連打でも、成功を失敗と取り違えない
        b.click(); until(lambda: b._state != "wait")
        wrong += [b._msg] if b._state != "ok" else []
    check(f"「再計算」は終わるとその場で返事をする（{name}）", not wrong and b._msg == "できました")
    mw.settings["site_folder"] = os.path.join(root, "無い現場")
    b.click()
    check(f"計算できないときは、失敗と分かる返事をする（{name}）", b._state == "ng")
    mw.settings["site_folder"] = site
b.SHOW_MS = 50; b.click(); until(lambda: not b._state)
check("返事は少したつと元の字に戻る", b._state == "" and b.text() == "再計算")

up = SimpleNamespace(state="idle", text="", ready=None, check=lambda manual=False: None)
mw.updater = up
b = mw.btn_check_update
def up_state(state):
    up.state = state; mw._show_update_state()
up_state("checking"); up_state("latest")
check("自動の更新確認では、ボタンは返事をしない", b._state == "")
b.click(); up_state("checking"); up_state("latest")
check("「更新を確認」を押したときは、ボタンが返事をする", b._msg == "最新です")
b.click(); up_state("checking"); up_state("error")
check("更新を確認できないときは、失敗と分かる", b._state == "ng" and b._msg == b.NG_TEXT)
mw.updater = None

for name in ("earth", "onair"):
    pick_theme(name)
    dwg = put(os.path.join(root, "desk"), f"{name}.dwg")
    zone._begin([dwg], None); until(lambda: zone._undo_batch); wait(30)
    l1 = zone.btn_undo.left(); wait(300); l2 = zone.btn_undo.left()
    check(f"「戻す」に残り時間が出て、減っていく（{name}）", 1 >= l1 > l2 > 0)
    zone.grab(); zone.btn_undo.click(); wait(30)
    check(f"残り時間のうちは戻せる（{name}）", os.path.exists(dwg))
fx.set_on(False); zone._reset_timer.start(8000)
check("動きを切っていれば、残り時間は8段階で減らす", zone.btn_undo.left() * 8 % 1 == 0)
fx.set_on(True); zone._reset_label()

md = QMimeData(); md.setUrls([QUrl.fromLocalFile(root)])
def enter(box):
    pos = QPointF(box.geometry().center() if box else QPoint(75, 60))
    zone.dragEnterEvent(SimpleNamespace(mimeData=lambda: md, position=lambda: pos,
                                        acceptProposedAction=lambda: None))
    wait(260)
enter(None)
on_top = zone.panel._lock
enter(zone.box_submit)
check("ドラッグ中は、狙っている枠を四隅の印が囲む",
      on_top.height() > 100 and zone.panel._lock.center().y() > on_top.bottom()
      and zone._hover == "submit")
zone.dragLeaveEvent(QDragLeaveEvent()); wait(20)
check("外へ出ると印は消え、動きも止まる",
      zone.panel._lock is None and (zone.panel, "flow") not in fx._items)
check("結果の行が多くても「⚠」は必ず出す",
      pick_lines(["→ A", "ほか2フォルダ", "📦 zip 1件 展開", "⚠ 1", "⚠ 2", "⚠ 3"])
      == ["→ A", "⚠ 1", "⚠ 2", "⚠ 3"])

def answer(fn):  # exec() の代わりに表示して操作し、その結果を返す
    def run(dlg):
        dlg.show(); dlg.activateWindow(); wait(30); fn(dlg); wait(20)
        return dlg.result()
    return run
Choice = dialogs.ChoiceDialog
Choice.exec = answer(lambda d: (QTest.keyClick(d.options[0], Qt.Key_Down),
                                QTest.keyClick(d.options[1], Qt.Key_Return)))
cand = [rules.WORK_DIR, "13_図面_PDF"]
check("移動先は矢印キーと Enter でも選べる", dialogs.ask_multi(mw, "x.pdf", cand) == cand[1])
Choice.exec = answer(lambda d: d.options[1].click() or d.reject())
check("キャンセルすると、どこも選ばない", dialogs.ask_multi(mw, "x.pdf", cand) is None)
check("一致した語を理由として出す",
      dialogs._reasons("支給_図面.pdf", ["12_社外受領データ", rules.WORK_DIR])
      == {"12_社外受領データ": "「支給」が一致"})
del Choice.exec

shown = []
SlipDlg = submit_dialog.SlipDialog
SlipDlg.exec = answer(lambda d: (shown.append(d.slip._lines), d.grab(), d.reject()))
fs = [put(os.path.join(root, "desk"), f"図{i:02}.pdf") for i in range(11)]
dlg = submit_dialog.SubmitDialog(mw, site, fs)
dlg._offer_open(os.path.join(site, "11_図面_提出済", "2027-01-01_提出_試験"), None)
check("提出の控えに、件数・提出日と、入りきらない分の件数が出る",
      shown and shown[0][:2] == [("提出一覧", "11件"), ("提出日", "2027-01-01")]
      and shown[0][-1][0] == "ほか3件")
del SlipDlg.exec

for name in ("night", "earth"):
    pick_theme(name); mw.nav.setCurrentRow(2); wait(20); mw.nav.setCurrentRow(0)
    check(f"ほかのテーマには切り替えの動きを付けない（{name}）", not mw.page_stage.isVisible())
dump("アースへ戻した")
check("深夜放送から戻すと、窓の最小の大きさも元どおり", min_size() == size_e)
for name in theme.THEMES:  # 全部の画面を描いてみる
    pick_theme(name)
    for i in range(3):
        mw.nav.setCurrentRow(i); wait(20); mw.grab()
    zone.grab()
check("描画の途中で例外が出ていない", not errors)
mw.wait_for_worker(); zone.hide(); mw.hide()
shutil.rmtree(root, ignore_errors=True)

shutil.rmtree(DATA_TMP, ignore_errors=True)
print(f"\n結果: OK={ok} NG={ng}")
sys.exit(1 if ng else 0)
