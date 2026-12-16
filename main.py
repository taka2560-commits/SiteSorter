# -*- coding: utf-8 -*-
"""SiteSorter エントリポイント（タスクトレイ常駐）"""
import os
import sys
import traceback
import warnings
from datetime import datetime

from PySide6.QtCore import QLockFile, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

import rules
from config import DATA_DIR, load_settings, resource_path

ERROR_LOG = os.path.join(DATA_DIR, "error.log")
from core.updater import Updater, relaunch
from ui import theme
from ui.drop_zone import DropZone
from ui.main_window import MainWindow
from ui.sendto import SendToServer, parse_args, send_to_running


def make_tray(app, window, zone) -> QSystemTrayIcon:
    tray = QSystemTrayIcon(app.windowIcon(), parent=app)
    tray.setToolTip("SiteSorter - 現場フォルダ自動整理")
    menu = QMenu()
    act_main = menu.addAction("メインウィンドウを表示")
    act_main.triggered.connect(
        lambda: (window.show(), window.raise_(), window.activateWindow()))
    act_zone = menu.addAction("ドロップゾーンを表示/隠す")
    act_zone.triggered.connect(lambda: zone.setVisible(not zone.isVisible()))
    act_reset = menu.addAction("ドロップゾーンを画面内へ再表示")
    act_reset.triggered.connect(zone.reset_position)
    menu.addSeparator()
    act_quit = menu.addAction("終了")
    # quit() は、×で隠れるだけのメイン画面が開いていると取り消されることがある
    act_quit.triggered.connect(lambda: QApplication.exit())
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: (window.show(), window.raise_(), window.activateWindow())
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
        else None)
    tray.show()
    return tray


def log_error(text: str) -> None:
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now().isoformat(timespec='seconds')}\n{text}\n")
    except OSError:
        pass


def attach_updater(app, window, tray) -> Updater:
    """自動更新: 状態を画面に出し、準備ができたらトレイから1回だけ知らせる"""
    updater = Updater(app)
    window.attach_updater(updater)
    told = []

    def notify():
        if updater.ready and updater.ready[1]["version"] not in told:
            told.append(updater.ready[1]["version"])
            tray.showMessage("SiteSorter", f"v{told[-1]} の準備ができました。"
                             "メイン画面の「再起動して更新」か、アプリの終了時に更新します。")
    updater.changed.connect(notify)
    tray.messageClicked.connect(
        lambda: (window.show(), window.raise_(), window.activateWindow()))
    updater.start()
    return updater


def finish_update(updater) -> None:
    """終了直前: 取得済みの更新に差し替える（失敗しても今の版のまま終了・再起動する）"""
    err = updater.apply()
    if err:
        log_error(f"更新できませんでした: {err}")
        if updater.restart:
            QMessageBox.warning(None, "SiteSorter",
                                f"更新できませんでした。今の版のまま起動し直します。\n{err}")


def install_excepthook(window_ref):
    """想定外のエラーを error.log とメイン画面のログに残す。

    EXE（--noconsole）ではエラーの出力先が無く、操作が黙って失敗したように見えるため。
    """
    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log_error(text.rstrip("\n"))
        win = window_ref()
        if win is not None:
            try:
                win.log(f"[エラー] 想定外のエラーが発生しました: {exc}"
                        f"（詳細: {ERROR_LOG}）")
            except Exception:
                pass
    sys.excepthook = hook


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    toggle, sent_paths = parse_args(argv)  # 右クリック「送る」から起動されたとき
    try:  # HiDPI（125〜150%スケール）での端数処理を滑らかに
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except AttributeError:
        pass
    app = QApplication.instance() or QApplication(argv)
    app.setQuitOnLastWindowClosed(False)

    # 二重起動の防止（2つ動くと履歴・設定を互いに上書きし、元に戻せなくなる）
    lock = QLockFile(os.path.join(DATA_DIR, "SiteSorter.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        if sent_paths:
            # 「送る」: 起動中の SiteSorter にファイルを渡して終わる
            if send_to_running(toggle, sent_paths):
                return 0
            QMessageBox.warning(
                None, "SiteSorter",
                "起動中の SiteSorter にファイルを渡せませんでした。\n"
                "少し待ってからもう一度お試しください。")
            return 1
        QMessageBox.information(
            None, "SiteSorter",
            "SiteSorter は既に起動しています。\n"
            "タスクトレイのアイコンから画面を開いてください。")
        return 0

    # 2つ目の起動（「送る」）からファイルを受け取る。画面ができる前に届いた分は貯めておく
    server = SendToServer(app)
    pending = []
    server.received.connect(lambda t, p: pending.append((t, p)))
    if not server.listen():
        print("「送る」の受付を開始できませんでした", file=sys.stderr)

    window = None
    install_excepthook(lambda: window)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        settings = load_settings()
    theme.set_theme(settings.get("theme", "earth"))
    app.setStyleSheet(theme.qss())

    ico = resource_path(os.path.join("assets", "app.ico"))
    if os.path.exists(ico):
        app.setWindowIcon(QIcon(ico))

    window = MainWindow(settings)
    for w in caught:  # 設定ファイル破損などの警告を画面に出す（EXEではコンソールが無い）
        window.log(f"[注意] {w.message}")
    if rules.LOAD_ERROR:
        window.log(f"[注意] {rules.LOAD_ERROR}")
    zone = DropZone(settings, window)
    window.attach_zone(zone)
    tray = make_tray(app, window, zone)
    updater = attach_updater(app, window, tray)
    app.aboutToQuit.connect(window.wait_for_worker)

    server.received.disconnect()
    server.received.connect(zone.receive_paths)
    if sent_paths:
        pending.insert(0, (toggle, sent_paths))
    for t, p in pending:
        QTimer.singleShot(0, lambda t=t, p=p: zone.receive_paths(p, t))

    if not sent_paths:  # 「送る」で起動したときはメイン画面を出さず、結果はドロップゾーンに出す
        window.show()
    if settings.get("drop_zone_visible", True):
        zone.show()
    code = app.exec()
    server.server.close()
    tray.hide()
    finish_update(updater)  # 差し替え中に次の起動と重ならないよう、ロックしたまま行う
    lock.unlock()
    if updater.restart:
        relaunch(updater.exe)
    return code


if __name__ == "__main__":
    sys.exit(main())
