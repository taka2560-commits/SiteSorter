# -*- coding: utf-8 -*-
"""自動更新のテスト（手元のサーバーを配布元に見立てて、確認・取得・差し替えを行う）"""
import functools
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time

# 設定の保存先を一時フォルダへ切り替えてから本体を読み込む（test_core.py と同じ理由）
DATA_TMP = tempfile.mkdtemp(prefix="sitesorter_upd_")
os.environ["APPDATA"] = DATA_TMP  # Windows
os.environ["HOME"] = DATA_TMP     # Linux（~/.config）
os.environ["NO_PROXY"] = "127.0.0.1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PySide6.QtWidgets import QApplication, QMessageBox

import config
if not config.DATA_DIR.startswith(DATA_TMP):
    sys.exit("中止: 設定の保存先が一時フォルダではありません: " + config.DATA_DIR)

app = QApplication.instance() or QApplication([])
import main as app_main
from core import updater as up
from make_latest import make_latest
from ui.main_window import MainWindow
from version import VERSION

ok = ng = 0
def check(name, cond):
    global ok, ng
    print(("  OK " if cond else "  NG ") + name)
    ok += bool(cond); ng += not cond

def wait_for(cond, sec=15):
    t = time.time()
    while not cond() and time.time() - t < sec:
        app.processEvents()
        time.sleep(0.01)
    return cond()

def error_of(fn):
    try:
        fn()
    except up.UpdateError as e:
        return str(e)
    return ""

def read(p):
    with open(p, "rb") as f:
        return f.read()

root = tempfile.mkdtemp(prefix="upd_srv_")
requests = []
class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        requests.append(self.path)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=root))
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{srv.server_port}"
latest_dir = os.path.join(root, "latest", "download")
os.makedirs(latest_dir)

def publish(version, data):
    """GitHub Releases と同じ配置で公開する"""
    d = os.path.join(root, "download", f"v{version}")
    os.makedirs(d, exist_ok=True)
    exe = os.path.join(d, up.EXE_NAME)
    with open(exe, "wb") as f:
        f.write(data)
    shutil.copy(make_latest(exe, version), latest_dir)
    return exe

def put_manifest(**kw):
    p = os.path.join(latest_dir, "latest.json")
    d = json.loads(read(p)); d.update(kw)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f)

NEW = b"new-exe" * 200000
appdir = tempfile.mkdtemp(prefix="upd_app_")
exe = os.path.join(appdir, up.EXE_NAME)
with open(exe, "wb") as f:
    f.write(b"old-exe")

print("[1] 版の比較・案内状の確認")
check("アプリの版番号が正しい形式", up.parse_version(VERSION) > (0, 0, 0))
check("数値として比べる（2.10.0 は 2.9.0 より新しい）",
      up.parse_version("2.10.0") > up.parse_version("2.9.0"))
publish("99.0.0", NEW)
info = up.fetch_latest(BASE)
check("make_latest.py が作った案内状を読める",
      info["version"] == "99.0.0" and info["size"] == len(NEW))
for label, bad in (("別のファイル名", {"file": "../evil.exe"}), ("ハッシュなし", {"sha512": ""}),
                   ("不正なサイズ", {"size": -1}), ("不正な版", {"version": "../9"})):
    publish("99.0.0", NEW); put_manifest(**bad)
    check(f"不正な案内状は使わない: {label}", error_of(lambda: up.fetch_latest(BASE)) != "")

import ssl
import certifi
ctx = up._ssl_context()
check("証明書とホスト名を必ず確認し、同梱の証明書一覧も使う",
      ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
      and ctx.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN
      and ctx.cert_store_stats()["x509_ca"] >= len(open(certifi.where(), encoding="utf-8").read()
                                                  .split("BEGIN CERTIFICATE")) - 5)

print("[2] 取得と照合")
publish("99.0.0", NEW)
d2 = os.path.join(root, "staged")
seen = []
path = up.download(info, d2, BASE, seen.append)
check("取得して照合できる", read(path) == NEW and seen[-1] == 100)
requests.clear()
check("取得済みなら通信しない", up.download(info, d2, BASE) == path and not requests)
for label, data in (("中身が違う", b"X" * len(NEW)), ("途中で切れた", NEW[:100]),
                    ("申告より大きい", NEW + b"x")):
    os.path.exists(path) and os.remove(path)
    with open(os.path.join(root, "download", "v99.0.0", up.EXE_NAME), "wb") as f:
        f.write(data)
    check(f"壊れたファイルは使わず、残さない: {label}",
          "壊れています" in error_of(lambda: up.download(info, d2, BASE)) and os.listdir(d2) == [])

print("[3] 差し替え")
publish("99.0.0", NEW)
path = up.download(info, d2, BASE)
real_rename = os.rename
def fail_second(a, b):
    if a.endswith(".new"):
        raise PermissionError("使用中")
    real_rename(a, b)
os.rename = fail_second
try:
    up.replace_exe(path, exe, info); failed = False
except OSError:
    failed = True
finally:
    os.rename = real_rename
check("差し替えに失敗したら元の EXE に戻す",
      failed and read(exe) == b"old-exe" and os.listdir(appdir) == [up.EXE_NAME])
bad_info = dict(info, sha512="0" * 128)
check("適用の直前にも照合する",
      error_of(lambda: up.replace_exe(path, exe, bad_info)) != "" and read(exe) == b"old-exe")
up.replace_exe(path, exe, info)
check("新しい EXE になり、古い EXE は .old に残る",
      read(exe) == NEW and read(exe + ".old") == b"old-exe" and not os.path.exists(exe + ".new"))
for n in ("SiteSorter-0.0.1.exe", "SiteSorter-99.0.0.exe", "x.exe.part", "メモ.txt"):
    open(os.path.join(d2, n), "ab").close()
up.cleanup(exe, d2)
check("次の起動で、古い EXE と使わない取得済みファイルだけを消す",
      not os.path.exists(exe + ".old")
      and sorted(os.listdir(d2)) == ["SiteSorter-99.0.0.exe", "メモ.txt"])

print("[4] 画面: 確認 → 通知 → 終了時に適用")
with open(exe, "wb") as f:
    f.write(b"old-exe")
mw = MainWindow({"site_folder": ""})
off = up.Updater(app)
mw.attach_updater(off)
check("開発中の起動では確認しない",
      off.state == "off" and not mw.btn_check_update.isEnabled()
      and not mw.update_banner.isVisibleTo(mw))
u = up.Updater(app, exe=exe, base_url=BASE)
mw.attach_updater(u)
publish(VERSION, NEW)
mw.btn_check_update.click()
check("確認中はもう一度押せない", not mw.btn_check_update.isEnabled())
check("同じ版なら「最新版です」",
      wait_for(lambda: u.state == "latest") and not mw.update_banner.isVisibleTo(mw)
      and mw.btn_check_update.isEnabled())
publish("99.0.0", NEW)
u.check()
check("新しい版を取得してバナーを出す",
      wait_for(lambda: u.state == "ready") and mw.update_banner.isVisibleTo(mw)
      and "v99.0.0" in mw.update_banner_label.text())
os.remove(os.path.join(latest_dir, "latest.json"))
u.check()
check("あとの確認に失敗しても、取得済みの更新は残る",
      wait_for(lambda: not u._busy) and u.state == "ready" and bool(u.ready))
quits, infos = [], []
real_exit, real_info = QApplication.exit, QMessageBox.information
QApplication.exit = staticmethod(lambda: quits.append(1))
QMessageBox.information = staticmethod(lambda *a, **k: infos.append(a))
mw.is_working = lambda: True
mw.btn_update.click()
check("仕分け・展開の途中は再起動しない", not quits and len(infos) == 1 and not u.restart)
del mw.is_working
mw.btn_update.click()
check("「再起動して更新」で終了に進む", len(quits) == 1 and u.restart)
QApplication.exit, QMessageBox.information = real_exit, real_info
u.restart = False
app_main.finish_update(u)
check("適用した版を覚え、その版より古い版で起動したら分かる",
      up.rolled_back_from() == "99.0.0")
check("終了時に差し替わる", read(exe) == NEW)
publish("99.0.0", NEW)
ur = up.Updater(app, exe=exe, base_url=BASE)
ur._first_check()
check("手動で前の版に戻したら、同じ版には自動で更新しない",
      wait_for(lambda: ur.state == "skipped") and not ur.ready)
ur.check(manual=True)
check("「更新を確認」を押せば入れ直せる", wait_for(lambda: ur.state == "ready"))
ur.ready = None
publish("99.0.1", NEW)
ur.check()
check("さらに新しい版が出たら自動で更新する",
      wait_for(lambda: ur.state == "ready") and ur.ready[1]["version"] == "99.0.1")
with open(up.APPLIED_PATH, "w") as f:
    f.write('{"version": "%s"}' % VERSION)
check("更新が済んでいれば記録を消す",
      up.rolled_back_from() == "" and not os.path.exists(up.APPLIED_PATH))
u2 = up.Updater(app, exe=exe, base_url="http://127.0.0.1:1")
u2.check()
check("オフラインでも落ちず、エラー表示だけ", wait_for(lambda: u2.state == "error", 30))
check("失敗したら6時間待たずに再試行する",
      u2._retry.isActive() and u2._retry.interval() < up.INTERVAL_MS)
u2._retry.stop()
publish("99.0.0", NEW)
u3 = up.Updater(app, exe=os.path.join(appdir, "無い", up.EXE_NAME), base_url=BASE)
u3.check()
check("書き込めない場所の EXE は手動の案内だけ",
      wait_for(lambda: u3.state == "manual") and not u3.ready)

print("[5] メイン画面を開いたままでも「終了」「再起動して更新」で必ず終わる")
from PySide6.QtCore import QTimer
from ui.drop_zone import DropZone
app.setQuitOnLastWindowClosed(False)
mw.show()
zones = [DropZone({}, mw) for _ in range(5)]  # 閉じる順番で結果が変わるため画面を増やす
for z in zones:
    z.show()
tray = app_main.make_tray(app, mw, zones[0])
act_quit = [a for a in tray.contextMenu().actions() if a.text() == "終了"][0]
def ends(fn):
    guard = QTimer(); guard.setSingleShot(True)
    guard.timeout.connect(lambda: app.exit(99)); guard.start(3000)
    QTimer.singleShot(0, fn)
    code = app.exec(); guard.stop()
    return code == 0
check("トレイの「終了」", ends(act_quit.trigger))
check("ドロップゾーンの「終了」", ends(zones[0]._quit))
check("「再起動して更新」", ends(mw.btn_update.click))
tray.hide(); mw.hide()
for z in zones:
    z.hide()

print("[6] 取り下げた版・手動で入れ直した版")
u6 = up.Updater(exe=os.path.join(appdir, up.EXE_NAME), base_url=BASE)
u6._on_result("ready", "準備", ("x.exe", {"version": "9.9.9"}))
u6._on_result("error", "通信できません", None)
check("通信に失敗しても、準備済みの更新は残す", u6.ready is not None and u6.state == "ready")
u6._on_result("latest", "最新版です", None)
check("準備済みの版が取り下げられたら適用しない", u6.ready is None and u6.apply() == "")
u6._skip = "9.9.9"
u6._on_result("ready", "準備", ("x.exe", {"version": "9.9.9"}))
check("手動で入れ直すことにした版は、次の自動確認で断らない", u6._skip == "")

srv.shutdown()
for d in (root, appdir, DATA_TMP):
    shutil.rmtree(d, ignore_errors=True)
print(f"\n結果: OK={ok} NG={ng}")
sys.exit(1 if ng else 0)
