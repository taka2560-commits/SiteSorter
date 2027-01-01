# -*- coding: utf-8 -*-
"""② クイック・インボックサー（常時最前面・高透過）

上の大きな枠＝通常の仕分け、下の「提出」「受領」の枠＝そのモードで処理。
落とした場所でモードが決まる（トグルの押し忘れ・戻し忘れが起きない）。
"""
import os
import subprocess
import sys
from collections import Counter

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QMenu, QVBoxLayout, QWidget,
)

from config import save_settings
from core.organizer import (
    WRITE_CHECK_INTERVAL, drop_snapshot, ingest_drop, summarize_ops,
)
from ui import dialogs, theme
from ui.parts import PillButton
from ui.zone_skin import ZoneLabel, ZonePanel

SITE_LABEL_CSS = ("font-size: 10px; color: rgba(255, 255, 255, 180); "
                  "background: transparent;")
IDLE_TEXT = "📥\nここにドロップ\n＝即仕分け"
W, H = 150, 220
MODE_TEXT = {None: "仕分け", "submit": "提出処理", "receive": "受領保管"}
BOX_TEXT = {"submit": "📤 提出", "receive": "📦 受領"}


def reveal(path: str) -> None:
    """エクスプローラで開く。ファイル・フォルダは選択した状態で表示する（Windows）"""
    if os.name == "nt" and os.path.exists(path):
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
        return
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
RESULT_MS = 8000   # 結果と「元に戻す」を出しておく時間
NOTICE_MS = 1500   # 短い通知（未設定・Undo完了など）


def open_target(ops: list):
    """「開く」で表示するパス: いちばん多く入ったフォルダの最初のファイル（無ければ None）"""
    dsts = [d for op in ops for d in (op.get("dst"), op.get("dst2")) if d]
    if not dsts:
        return None
    folder = Counter(os.path.dirname(d) for d in dsts).most_common(1)[0][0]
    return next(d for d in dsts if os.path.dirname(d) == folder)


class DropZone(QWidget):
    def __init__(self, settings: dict, main_window):
        super().__init__()
        self.settings = settings
        self.main_window = main_window
        self._drag_pos = None
        self._undo_batch = None   # 直前のドロップのバッチID（「元に戻す」の対象）
        self._open_target = None  # 「開く」で表示する移動先
        self._hover = None        # ドラッグ中に指している枠（None=通常 / submit / receive）
        self._auto_shown = False  # 「送る」で処理するために一時的に表示したか
        self._gen = 0             # ドロップごとに増やす（前のドロップの展開完了で表示を上書きしない）
        self._reset_timer = QTimer(self)
        self._reset_timer.setTimerType(Qt.PreciseTimer)  # 既定だと最大5%ずれ、残り時間の表示と合わない
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._reset_label)
        self._idle = theme.drop_idle()
        self._active = theme.drop_active()

        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAcceptDrops(True)
        self.setFixedSize(W, H)

        self.panel = ZonePanel(self)
        self.panel.setGeometry(0, 0, W, H)
        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(8, 8, 8, 8)
        self.label = ZoneLabel(IDLE_TEXT, alignment=Qt.AlignCenter)
        self.label.setWordWrap(True)
        lay.addWidget(self.label, 1)

        # 結果の直下に出すボタン（操作した場所で戻す・行き先を開く）
        rrow = QHBoxLayout()
        rrow.setSpacing(4)
        self.btn_undo = PillButton("↶ 戻す", self._reset_timer)  # 消えるまでの残り時間が見える
        self.btn_undo.setToolTip("今のドロップで移動・コピーしたファイルを元に戻します（Ctrl+Z）")
        self.btn_undo.clicked.connect(self._undo_drop)
        self.btn_open = PillButton("📂 開く")
        self.btn_open.setToolTip("仕分けた先のフォルダを開きます")
        self.btn_open.clicked.connect(self._open_result)
        for b in (self.btn_undo, self.btn_open):
            b.setFixedHeight(24)
            b.hide()
            rrow.addWidget(b)
        lay.addLayout(rrow)
        QShortcut(QKeySequence.Undo, self, activated=self._undo_drop)

        # 落とす場所でモードを選ぶ受け口（大きめにして狙いやすく）
        brow = QHBoxLayout()
        brow.setSpacing(4)
        self.box_submit = ZoneLabel(BOX_TEXT["submit"], alignment=Qt.AlignCenter)
        self.box_receive = ZoneLabel(BOX_TEXT["receive"], alignment=Qt.AlignCenter)
        self.box_submit.setToolTip(
            "ここに落とす: 10_図面_作業用 と 11_図面_提出済\\日付_提出 に同時コピー"
            "（zip と、もう 10 にある図面は 11 のみ）")
        self.box_receive.setToolTip(
            "ここに落とす: 12_社外受領データ\\日付_受領 へ原本保管（フォルダは丸ごと）")
        for b in (self.box_submit, self.box_receive):
            b.setFixedHeight(40)
            brow.addWidget(b)
        lay.addLayout(brow)

        self.site_label = ZoneLabel("（現場未設定）", alignment=Qt.AlignCenter)
        self.site_label.setStyleSheet(SITE_LABEL_CSS)
        lay.addWidget(self.site_label)

        self.apply_theme()
        pos = self.settings.get("drop_zone_pos")
        if pos:
            self.move(QPoint(*pos))
            if not any(s.geometry().contains(self.geometry().center())
                       for s in QApplication.screens()):
                self._move_to_corner()  # 外部モニターを外した等で、どの画面にも出ない位置だった

    # ---------- テーマ・表示 ----------
    def apply_theme(self):
        self._idle = theme.drop_idle()
        self._active = theme.drop_active()
        self.setStyleSheet(self._idle)
        c = theme.COLORS
        for b in (self.btn_undo, self.btn_open):
            b.setStyleSheet(
                f"QPushButton {{ background: {c['surface']}; color: {c['text']};"
                f" border: 1px solid {c['accent']}; border-radius: 6px;"
                f" font-size: 11px; font-weight: bold; padding: 2px; }}")
        self._paint_boxes()

    def _paint_boxes(self):
        """提出・受領の受け口の見た目（ドラッグ中に指している枠を強調）"""
        c = theme.COLORS
        self.panel.update()
        for mode, box in (("submit", self.box_submit), ("receive", self.box_receive)):
            if theme.is_onair():  # 枠は板（ZonePanel）が描く
                box.setStyleSheet(theme.ZONE_LABEL)
                continue
            if self._hover == mode:
                css = (f"background: {c['accent']}; color: {c['bg']};"
                       f" border: 2px solid #FFFFFF; font-weight: bold;")
            else:
                css = (f"background: {c['surface']}; color: {c['muted']};"
                       f" border: 1px dashed {c['border']};")
            box.setStyleSheet(f"QLabel {{ {css} border-radius: 8px; font-size: 11px; }}")

    def set_site(self, path: str) -> None:
        """path: 現場フォルダ（ドライブ直下などフォルダ名が無ければパスのまま表示）"""
        self.site_label.setText(os.path.basename(path or "") or path or "（現場未設定）")
        self.panel.update()

    def _say(self, text: str, result=None):
        """中央の表示を変える。result: 結果の札にする内容（件数, 提出/受領/空, [行, ...]）"""
        self.panel.result = result
        self.label.setText(text)
        self.panel.update()

    def _move_to_corner(self):
        g = QApplication.primaryScreen().availableGeometry()
        self.move(g.right() - self.width() - 40,
                  g.bottom() - self.height() - 60)

    def toggle_visible(self):
        """トレイの「表示/隠す」。次の起動でも同じ状態にする"""
        self._auto_shown = False
        self.setVisible(not self.isVisible())
        self.settings["drop_zone_visible"] = self.isVisible()
        save_settings(self.settings)

    def reset_position(self):
        """画面外・裏に行ったゾーンを画面内へ呼び戻す"""
        self._move_to_corner()
        self.show()
        self.raise_()
        self.settings["drop_zone_pos"] = [self.x(), self.y()]
        self.settings["drop_zone_visible"] = True
        save_settings(self.settings)

    def mode_at(self, pos: QPoint):
        """ゾーン内の位置 → モード（提出・受領の枠の上なら そのモード、ほかは通常=None）"""
        for mode, box in (("submit", self.box_submit), ("receive", self.box_receive)):
            if QRect(box.mapTo(self, QPoint(0, 0)), box.size()).contains(pos):
                return mode
        return None

    def _set_hover(self, mode, entered=False):
        if entered or mode != self._hover:
            self._hover = mode
            self._paint_boxes()
            self.panel.aim(mode)
        self._say(f"⬇\n離して{MODE_TEXT[mode]}")

    # ---------- D&D（即時仕分け） ----------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            self._reset_timer.stop()
            self.setStyleSheet(self._active)
            self._set_hover(self.mode_at(e.position().toPoint()), entered=True)
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            self._set_hover(self.mode_at(e.position().toPoint()))
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._reset_label()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()]
        toggle = self.mode_at(e.position().toPoint())  # 落とした枠のモードで処理する
        e.acceptProposedAction()
        self._hover = None
        self._paint_boxes()
        self.panel.release(dropped=True)
        # エクスプローラ側を待たせないため、ドロップ完了後に処理
        QTimer.singleShot(0, lambda: self._begin(paths, toggle))

    def receive_paths(self, paths: list, toggle=None):
        """右クリック「送る」から届いたファイルを、ドロップと同じ流れで処理する"""
        if not self.isVisible():
            self._auto_shown = True  # 結果を見せるため一時的に表示し、表示が消えたら隠す
            self.show()
        self.raise_()
        self._begin(list(paths), toggle)

    def _begin(self, paths: list, toggle):
        """書き込み中チェックの1回目のstatを取り、待機はイベントループに任せる。

        ここで sleep するとエクスプローラのドラッグ操作が終われず、
        ドロップしたファイルの画像がしばらく画面に残ってしまう。
        """
        base = self.settings.get("site_folder")
        self._gen += 1
        self._clear_undo()
        if not base or not os.path.isdir(base):
            # 見つからない現場（ドライブ未接続・名前変更）に構成フォルダを作り直して
            # そこへ仕分けてしまわないよう、処理しない
            self.setStyleSheet(self._idle)
            self._say("⚠\n現場フォルダ\n未設定" if not base
                      else "⚠\n現場フォルダが\n見つかりません")
            self._reset_timer.start(NOTICE_MS * 2)
            return
        self._say("⏳\n処理中…")
        snap = drop_snapshot(paths)
        # 最近変化したファイルがなければ待たずに処理（エクスプローラの一覧からすぐ消える）
        wait_ms = int(WRITE_CHECK_INTERVAL * 1000) if snap else 0
        QTimer.singleShot(wait_ms,
                          lambda: self._process(base, paths, toggle, snap))

    def _process(self, base: str, paths: list, toggle, snap: dict):
        resolver = dialogs.gui_resolver(self.main_window)
        sk, notes = [], []

        def log(msg):
            if msg.startswith("[スキップ]"):
                notes.append(msg)
            self.main_window.log(msg)
        try:
            ops = ingest_drop(base, paths, toggle=toggle,
                              log_cb=log, resolver=resolver,
                              skipped=sk, snapshot=snap)
        except Exception as e:
            # 現場フォルダに書き込めない等。「処理中…」のまま止めない
            if not isinstance(e, OSError):
                sys.excepthook(*sys.exc_info())  # 想定外のエラーは error.log へ
            self.main_window.log(f"[エラー] ドロップを処理できませんでした: {e}")
            self.setStyleSheet(self._idle)
            self._say("⚠\n処理できません\n（ログ参照）")
            self.label.setToolTip(str(e))
            self._reset_timer.start(RESULT_MS)
            return
        self.main_window.history.record(ops)
        if sk:
            self.main_window.add_retry_items(sk, base)
        self.setStyleSheet(self._idle)
        # 表示はいちばん後に結果を出した処理のもの（前の zip の展開の進捗で上書きしない）
        self._gen += 1
        gen = self._gen
        show = lambda **kw: gen == self._gen and self._show_result(
            base, ops, sk, toggle, notes=notes, **kw)
        n_zip = self.main_window.extract_received(
            base, ops,
            on_done=lambda ext: show(extracted=ext, extract_failed=n_zip - len(ext)),
            on_progress=lambda v, _name: show(extracting=v))
        extracting = bool(n_zip)
        show(extracting=0 if extracting else None)
        self.panel.stamp()
        self.main_window.refresh_inbox()

    def _show_result(self, base: str, ops: list, skipped: list, toggle,
                     extracting=None, extracted=None, extract_failed=0, notes=()):
        """どこへ仕分けたか・未処理の有無を、ドロップした場所に表示する。

        extracting: 受領 zip を展開中なら進捗（%）。その間は「戻す」「開く」を出さない
        extracted: 展開が終わった操作のリスト
        extract_failed: 展開できなかった zip の数（パスワード付き・壊れている等。理由はログ）
        notes: 「[スキップ]」のログ。skipped（再試行できる物）より多い分は対象外の物
        """
        excluded = max(0, len(notes) - len(skipped))
        mode = {"submit": "提出", "receive": "受領"}.get(toggle, "処理")
        summary = summarize_ops(base, ops)
        lines = [f"✔ {len(ops)}件 {mode}" if ops else "処理なし"]
        if summary:
            lines.append("→ " + summary[0][0])
            if len(summary) == 2:
                lines.append("＋ " + summary[1][0])
            elif len(summary) > 2:
                lines.append(f"ほか{len(summary) - 1}フォルダ")
        if extracting is not None:
            lines.append(f"📦 zip 展開中… {extracting}%")
        elif extracted:
            lines.append(f"📦 zip {len(extracted)}件 展開")
        if extract_failed:
            lines.append(f"⚠ zip {extract_failed}件 展開できず")
        if skipped:
            lines.append(f"⚠ {len(skipped)}件 未処理")
        if excluded:
            lines.append(f"⚠ {excluded}件 対象外")
        self._say("\n".join(lines),
                  (len(ops), mode if toggle else "", lines[1:]) if ops else None)

        tips = [f"{folder}: {n}件" for folder, n in summary]
        if skipped:
            tips.append("")
            tips += [f"⚠ {os.path.basename(it['path'])}（{it['reason']}）"
                     for it in skipped]
            tips.append("メイン画面の「ロック中」ボタンから再試行できます")
        if excluded:
            tips += ["", *notes]
        if extract_failed:
            tips += ["", "⚠ 展開できなかった zip があります（理由はメイン画面のログ）",
                     "原本の zip は 12_社外受領データ に入っています"]
        self.label.setToolTip("\n".join(tips))

        if extracting is not None:  # 展開が終わるまでは戻せない・表示を消さない
            self._clear_undo()
            self._reset_timer.stop()
            return
        if ops:
            self._undo_batch = ops[0].get("batch")
            # 展開したときは展開先フォルダを開く（中身をすぐ確認できるように）
            self._open_target = extracted[0]["dst"] if extracted else open_target(ops)
            self.btn_undo.show()
            self.btn_open.setVisible(bool(self._open_target))
        self._reset_timer.start(RESULT_MS if ops or skipped or excluded else NOTICE_MS)

    def _open_result(self):
        """仕分けた先を開く（いちばん多く入ったフォルダを、ファイルを選択した状態で）"""
        if self._open_target and os.path.exists(self._open_target):
            reveal(self._open_target)
        self._reset_timer.start(RESULT_MS)  # 開いた後も少しの間は「戻す」を押せるように

    def _undo_drop(self):
        """直前のドロップを取り消す（結果表示中のみ有効）"""
        if not self._undo_batch:
            return
        batch = self._undo_batch
        self._clear_undo()
        n = self.main_window.history.undo_batch(batch, log_cb=self.main_window.log)
        self.main_window.after_undo(n)
        self.setStyleSheet(self._idle)
        left = sum(o.get("batch") == batch for o in self.main_window.history.recent())
        lines = [f"↶\n{n}件 元に戻しました"] if n else []
        if left:  # 使用中など。履歴に残っているので後で戻せる
            lines.append(f"⚠ {left}件 戻せません\n（使用中など）")
        self._say("\n".join(lines) or "元に戻せる操作が\nありません")
        self.label.setToolTip("ファイルを閉じてから、メイン画面の「履歴・Undo」で"
                              "もう一度元に戻せます" if left else "")
        self._reset_timer.start(RESULT_MS if left else NOTICE_MS)

    def _clear_undo(self):
        self._undo_batch = None
        self._open_target = None
        self.btn_undo.hide()
        self.btn_open.hide()

    def _reset_label(self):
        self._reset_timer.stop()
        self._clear_undo()
        self._hover = None
        self.panel.release()
        self._paint_boxes()
        self.setStyleSheet(self._idle)
        self._say(IDLE_TEXT)
        self.label.setToolTip("")
        if self._auto_shown:  # 「送る」のために一時表示していたら元どおり隠す
            self._auto_shown = False
            self.hide()

    # ---------- ウィンドウのドラッグ移動 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self._drag_pos is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, e):
        if self._drag_pos is not None:
            self.settings["drop_zone_pos"] = [self.x(), self.y()]
            save_settings(self.settings)
        self._drag_pos = None

    # ---------- 右クリックメニュー ----------
    def contextMenuEvent(self, e):
        menu = QMenu(self)
        sites = self.settings.get("site_history", [])
        if sites:
            sub = menu.addMenu("現場を切り替え")
            current = self.settings.get("site_folder")
            for p in sites:
                mark = "● " if p == current else "　 "
                act = QAction(mark + (os.path.basename(p) or p), self)
                act.triggered.connect(
                    lambda checked=False, path=p:
                    self.main_window.switch_site(path))
                sub.addAction(act)
            menu.addSeparator()
        act_pkg = QAction("提出パッケージ作成…", self)
        act_pkg.triggered.connect(lambda: self.main_window.open_submit_package())
        menu.addAction(act_pkg)
        act_show = QAction("メインウィンドウを表示", self)
        act_show.triggered.connect(self._show_main)
        menu.addAction(act_show)
        menu.addSeparator()
        act_quit = QAction("終了", self)
        act_quit.triggered.connect(self._quit)
        menu.addAction(act_quit)
        menu.exec(e.globalPos())

    def _show_main(self):
        self.main_window.show()
        self.main_window.raise_()
        self.main_window.activateWindow()

    def _quit(self):
        QApplication.exit()  # quit() はメイン画面が開いていると取り消されることがある
