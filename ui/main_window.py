# -*- coding: utf-8 -*-
"""① メインウィンドウ（サイドバー＋3ページ構成）"""
import os
import subprocess
import sys
from collections import Counter

from PySide6.QtCore import QCoreApplication, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
    QInputDialog,
    QLabel, QListWidgetItem, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QSpinBox, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

import rules
from config import HISTORY_PATH, save_settings
from core.history import History
from core.organizer import (_size_or_zero, archive_files, create_site,
                            ensure_structure, ingest_drop, preflight,
                            preview_dest, scan_inbox, send_to_inbox)
from core.unzip import received_zips
from core.worker import CapacityWorker, ExtractWorker, SortWorker
from ui import dialogs, theme
from ui.archive_dialog import ArchiveDialog
from ui.fx import fx
from ui.parts import ArrowBar, CapsuleTree, FxButton, PlateNav, ReplyButton, Rocker, Stage
from ui.retry_dialog import RetryDialog
from ui.rule_editor import RuleEditor
from ui.theme import COLORS
from version import VERSION

try:
    import qtawesome as qta
except ImportError:
    qta = None

MAX_SITES = 10
NAV_ITEMS = [("fa5s.inbox", "ダッシュボード"),
             ("fa5s.history", "履歴・Undo"),
             ("fa5s.cog", "設定")]


def _icon(btn, name, role):
    """role: 色の役割（theme.COLORS のキー）。テーマを替えたら recolor_icons() で付け直す"""
    if qta:
        btn.setProperty("icon_spec", [name, role])
        btn.setIcon(qta.icon(name, color=COLORS[role]))


def fmt_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def site_label(path: str) -> str:
    """現場の選択欄の表示。欄が狭くても見分けられるよう現場名を先に出す"""
    p = os.path.normpath(path)
    name = os.path.basename(p)
    return f"{name}　—　{os.path.dirname(p)}" if name else p


def locate(path: str) -> tuple:
    """履歴のパス → (現場名, 現場内の相対パス)。構成フォルダが見つからなければ現場名は空"""
    parts = os.path.normpath(path).split(os.sep)
    tops = {d.split("/")[0] for d in rules.all_dirs()}
    for i in range(len(parts) - 1, 0, -1):
        if parts[i] in tops:
            return parts[i - 1], os.path.join(*parts[i:])
    return "", os.path.join(*parts[-2:])


class DropFrame(QFrame):
    """「Inboxへ仮置き」専用ドロップ枠（仕分けせずInboxへストック）"""
    dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dropframe")
        self.setAcceptDrops(True)
        self.setMinimumHeight(84)
        lay = QVBoxLayout(self)
        self.label = QLabel("📥 ここにドロップで 00_Inbox へ仮置き\n（仕分けはしません）",
                            alignment=Qt.AlignCenter)
        lay.addWidget(self.label)

    def _set_hot(self, hot: bool):
        self.setProperty("hot", "true" if hot else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, e):
        if self.isEnabled() and e.mimeData().hasUrls():
            self._set_hot(True)
            e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self._set_hot(False)

    def dropEvent(self, e):
        self._set_hot(False)
        paths = [u.toLocalFile() for u in e.mimeData().urls()]
        e.acceptProposedAction()
        if paths:
            # エクスプローラ側を待たせないため、ドロップ完了後に移動する
            QTimer.singleShot(0, lambda: self.dropped.emit(paths))


class MainWindow(QMainWindow):
    def __init__(self, settings: dict):
        super().__init__()
        self.settings = settings
        self.history = History(HISTORY_PATH, on_error=self.log)
        self.worker = None
        self.cap_worker = None
        self.extract_workers = []  # 受領 zip の展開中ワーカー
        self.zone = None
        self.updater = None
        self.retry_items = []
        self._cap_ok = False      # 今の現場の容量を計算できた（「再計算」の返事に使う）
        self._closing = False     # アプリの終了処理中（新しい容量計算を始めない）
        self._asked_update = False  # 「更新を確認」を押した（結果をそのボタンで返事する）
        fx.set_on(self.settings.get("motion", True))
        self._archive_checked_paths: set = set()
        self.setWindowTitle("SiteSorter - 現場フォルダ自動整理")
        self.resize(860, 640)
        self.setMinimumSize(760, 560)
        self._build_ui()
        if self.settings.get("site_folder"):
            self._set_folder(self.settings["site_folder"], save=False)
        else:
            self.refresh_inbox()  # 現場が未設定なら案内を出す

    def attach_zone(self, zone) -> None:
        self.zone = zone
        base = self.settings.get("site_folder")
        if base:
            zone.set_site(base)

    # ================= UI構築 =================
    def _build_ui(self):
        root = QWidget()
        vbox = QVBoxLayout(root)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(0)
        hbox = QHBoxLayout()
        vbox.addLayout(hbox, 1)
        hbox.setContentsMargins(0, 0, 0, 0)
        hbox.setSpacing(0)

        self.nav = PlateNav()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(168)
        for _icon_name, label in NAV_ITEMS:
            self.nav.addItem(QListWidgetItem(label))
        hbox.addWidget(self.nav)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._page_dashboard())
        self.stack.addWidget(self._page_history())
        self.stack.addWidget(self._page_settings())
        hbox.addWidget(self.stack, 1)
        vbox.addWidget(self._update_banner())
        self.page_stage = Stage(self.stack)        # 画面の切り替え
        self.inbox_stage = Stage(self.inbox_list)  # 行が飛ぶ・終わりの字
        self._recolor_icons()

        self.nav.currentRowChanged.connect(self._on_nav)
        self.nav.setCurrentRow(0)
        self.setCentralWidget(root)
        self._update_buttons()

    # ---------- 自動更新 ----------
    def _update_banner(self) -> QFrame:
        """更新の準備ができたときだけ、どのページでも画面の下に出す"""
        self.update_banner = QFrame()
        self.update_banner.setObjectName("updatebar")
        row = QHBoxLayout(self.update_banner)
        row.setContentsMargins(16, 8, 16, 8)
        self.update_banner_label = QLabel("")
        row.addWidget(self.update_banner_label, 1)
        self.btn_update = FxButton("再起動して更新")
        self.btn_update.setObjectName("primary")
        self.btn_update.clicked.connect(self._restart_to_update)
        row.addWidget(self.btn_update)
        self.update_banner.hide()
        return self.update_banner

    def attach_updater(self, updater) -> None:
        self.updater = updater
        updater.changed.connect(self._show_update_state)
        self._show_update_state()

    def _show_update_state(self):
        u, b = self.updater, self.btn_check_update
        busy = u.state in ("checking", "downloading")
        self.update_label.setText(u.text)
        b.setEnabled(u.state != "off" and not busy)
        if self._asked_update and busy:
            b.begin("確認中" if u.state == "checking" else "取得中")
        elif self._asked_update:
            self._asked_update = False
            b.reply(u.state != "error", {"latest": "最新です", "ready": "準備できました",
                                         "error": ""}.get(u.state, "新しい版あり"))
        if u.ready:
            self.update_banner_label.setText(
                f"v{u.ready[1]['version']} の準備ができました（あとで終了したときにも更新されます）")
        self.update_banner.setVisible(bool(u.ready))

    def is_working(self) -> bool:
        return self.is_extracting() or (self.worker is not None and self.worker.isRunning())

    def _restart_to_update(self):
        if self.is_working():
            QMessageBox.information(self, "SiteSorter",
                                    "仕分け・展開の途中です。終わってから更新してください。")
            return
        self.updater.restart = True
        # quit() は、この画面が closeEvent を断ると取り消されるので使わない
        QApplication.exit()  # 差し替えと再起動は main.py が終了直前に行う

    def _check_update(self):
        if self.updater:
            self._asked_update = True
            self.updater.check(manual=True)

    def _on_nav(self, row: int):
        old, before = self.stack.currentIndex(), None
        if theme.is_onair() and fx.on and self.isVisible() and row != old:
            self.page_stage.stop()  # 前の切り替えの途中なら、その絵を写し込まない
            before = self.stack.grab()
        self.stack.setCurrentIndex(row)
        if row == 1:
            self._refresh_history_list()
        if before is not None:
            self.page_stage.switch_page(before, NAV_ITEMS[row][1], back=row < old)

    # ---------- ページ1: ダッシュボード ----------
    def _page_dashboard(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 14)

        row = QHBoxLayout()
        row.addWidget(QLabel("現場:"))
        self.site_combo = QComboBox()
        # 既定では中のパスの長さに合わせて広がり、窓を小さい画面に収められなくなる
        self.site_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.site_combo.setMinimumContentsLength(16)
        self._fill_site_combo()
        self.site_combo.activated.connect(
            lambda i: self._set_folder(self.site_combo.itemData(i)))
        row.addWidget(self.site_combo, 1)
        btn_browse = FxButton("参照...")
        _icon(btn_browse, "fa5s.folder-open", "sec_text")
        btn_browse.clicked.connect(self._browse)
        row.addWidget(btn_browse)
        btn_zone = FxButton("ゾーン再表示")
        _icon(btn_zone, "fa5s.crosshairs", "sec_text")
        btn_zone.setToolTip("ドロップゾーンが見当たらない時に画面内へ呼び戻します")
        btn_zone.clicked.connect(self._reset_zone)
        row.addWidget(btn_zone)
        layout.addLayout(row)

        rowA = QHBoxLayout()
        btn_new = FxButton("新規現場セットアップ", short="新規現場")
        _icon(btn_new, "fa5s.plus", "sec_text")
        btn_new.clicked.connect(self._new_site)
        rowA.addWidget(btn_new)
        btn_old = FxButton("旧版検知 → 99_Archive", short="旧版検知")
        _icon(btn_old, "fa5s.box-open", "sec_text")
        btn_old.clicked.connect(self._detect_old)
        rowA.addWidget(btn_old)
        btn_pkg = FxButton("提出パッケージ作成", short="提出パッケージ")
        _icon(btn_pkg, "fa5s.file-archive", "sec_text")
        btn_pkg.setToolTip("図面を選んで 11_図面_提出済 に日付付きフォルダ・提出一覧（CSV）・zip を作ります")
        btn_pkg.clicked.connect(self.open_submit_package)
        rowA.addWidget(btn_pkg)
        self.btn_retry = FxButton("ロック中: 0")
        _icon(self.btn_retry, "fa5s.lock", "sec_text")
        self.btn_retry.setEnabled(False)
        self.btn_retry.setToolTip("使用中でスキップされたファイルの再試行リスト")
        self.btn_retry.clicked.connect(self._open_retry)
        rowA.addWidget(self.btn_retry)
        self._site_buttons = (btn_old, btn_pkg)  # 現場が無いと使えないボタン
        rowA.addStretch()
        self.cap_warn = QLabel("")
        self.cap_warn.setObjectName("capwarn")
        rowA.addWidget(self.cap_warn)
        layout.addLayout(rowA)

        # 現場が使えないときは案内、使えるときは作業欄（容量・Inbox・実行）を出す
        layout.addWidget(self._site_guide(), 1)
        self.work_area = QWidget()
        outer, layout = layout, QVBoxLayout(self.work_area)
        layout.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.work_area, 1)

        rowC = QHBoxLayout()
        self.cap_bar = ArrowBar(gauge=True)
        self.cap_bar.setRange(0, 100)
        self.cap_bar.setTextVisible(True)
        self.cap_bar.setFormat("容量 -")
        rowC.addWidget(self.cap_bar, 1)
        self.cap_label = QLabel("")
        rowC.addWidget(self.cap_label)
        self.btn_recalc = ReplyButton("再計算")
        self.btn_recalc.clicked.connect(self._recalc_clicked)
        rowC.addWidget(self.btn_recalc)
        layout.addLayout(rowC)

        self.drop_frame = DropFrame()
        self.drop_frame.dropped.connect(self._stock_to_inbox)
        layout.addWidget(self.drop_frame)

        row2 = QHBoxLayout()
        self.inbox_label = QLabel("00_Inbox 待機: -")
        row2.addWidget(self.inbox_label, 1)
        btn_refresh = FxButton("更新")
        _icon(btn_refresh, "fa5s.sync-alt", "sec_text")
        btn_refresh.clicked.connect(self.refresh_inbox)
        row2.addWidget(btn_refresh)
        layout.addLayout(row2)
        self.inbox_list = CapsuleTree()
        self.inbox_list.setHeaderLabels(["ファイル", "仕分け先（予定）", "サイズ"])
        self.inbox_list.setRootIsDecorated(False)
        self.inbox_list.setUniformRowHeights(True)
        self.inbox_list.setToolTip("ダブルクリックでエクスプローラに表示します")
        self._fit_columns(self.inbox_list)
        self.inbox_list.itemDoubleClicked.connect(self._reveal_item)
        layout.addWidget(self.inbox_list, 1)

        row3 = QHBoxLayout()
        self.btn_run = FxButton("Inboxを処理（一括仕分け）")
        self.btn_run.setObjectName("primary")
        self.btn_run.setMinimumHeight(36)
        _icon(self.btn_run, "fa5s.play", "text")
        self.btn_run.clicked.connect(self._run)
        row3.addWidget(self.btn_run, 2)
        self.btn_undo = FxButton("直前の処理を元に戻す")
        _icon(self.btn_undo, "fa5s.undo-alt", "sec_text")
        self.btn_undo.clicked.connect(self._undo)
        row3.addWidget(self.btn_undo, 1)
        layout.addLayout(row3)

        self.progress = ArrowBar()
        self.progress.setTextVisible(True)
        layout.addWidget(self.progress)
        layout = outer

        self.log_view = QPlainTextEdit(readOnly=True)
        self.log_view.setObjectName("log")
        self.log_view.setMaximumHeight(120)
        layout.addWidget(self.log_view)
        return page

    def _site_guide(self) -> QFrame:
        """現場が未設定・見つからないときの案内（最初にすることを画面の中央に出す）"""
        self.guide = QFrame()
        self.guide.setObjectName("guide")
        lay = QVBoxLayout(self.guide)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(14)
        self.guide_title = QLabel("", alignment=Qt.AlignCenter)
        self.guide_title.setObjectName("guidetitle")
        self.guide_text = QLabel("", alignment=Qt.AlignCenter)
        self.guide_text.setWordWrap(True)
        row = QHBoxLayout()
        b_open = FxButton("現場フォルダを選ぶ")
        b_open.setObjectName("primary")
        b_open.clicked.connect(self._browse)
        b_new = FxButton("新しい現場を作る")
        b_new.clicked.connect(self._new_site)
        self.btn_guide_retry = FxButton("もう一度確認")
        self.btn_guide_retry.clicked.connect(
            lambda: self._set_folder(self.settings.get("site_folder")))
        row.addStretch()
        for b in (b_open, b_new, self.btn_guide_retry):
            b.setMinimumHeight(36)
            row.addWidget(b)
        row.addStretch()
        lay.addStretch()
        lay.addWidget(self.guide_title)
        lay.addWidget(self.guide_text)
        lay.addLayout(row)
        lay.addStretch()
        return self.guide

    def _show_guide(self, base):
        """案内の文面を、未設定か・見つからないかで切り替える（base が空なら未設定）"""
        if base:
            self.guide_title.setText("現場フォルダが見つかりません")
            self.guide_text.setText(
                f"{base}\n\nドライブの接続を確認するか、移動・名前変更した場合は選び直してください。")
        else:
            self.guide_title.setText("最初に現場フォルダを選びます")
            self.guide_text.setText(
                "選んだフォルダの中に 00_Inbox などの整理用フォルダを作ります。\n"
                "そのあとは、小さなドロップゾーンにファイルを落とすだけで仕分けできます。")
        self.btn_guide_retry.setVisible(bool(base))

    @staticmethod
    def _fit_columns(tree):
        """最後の列は内容に合わせ、残りの幅を前の2列で分ける"""
        h = tree.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)

    def _reveal_item(self, item, _col=0):
        from ui.drop_zone import reveal
        path = item.data(0, Qt.UserRole)
        if path and os.path.exists(path):
            reveal(path)

    # ---------- ページ2: 履歴・Undo ----------
    def _page_history(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 14)
        row = QHBoxLayout()
        row.addWidget(QLabel("操作履歴（直近50回の処理・新しい順）　行を開くとファイルごとの行き先が見えます"), 1)
        btn_re = FxButton("更新")
        btn_re.clicked.connect(self._refresh_history_list)
        row.addWidget(btn_re)
        layout.addLayout(row)
        self.hist_list = CapsuleTree()
        self.hist_list.setHeaderLabels(["日時・ファイル", "内容", "現場"])
        self.hist_list.setUniformRowHeights(True)
        self._fit_columns(self.hist_list)
        self.hist_list.currentItemChanged.connect(lambda *_: self._update_buttons())
        self.hist_list.itemDoubleClicked.connect(self._reveal_item)
        layout.addWidget(self.hist_list, 1)
        self.btn_undo2 = FxButton("選択した処理を元に戻す")
        _icon(self.btn_undo2, "fa5s.undo-alt", "sec_text")
        self.btn_undo2.clicked.connect(self._undo_selected)
        layout.addWidget(self.btn_undo2)
        return page

    def _refresh_history_list(self):
        """1回の処理を1行にまとめて表示する（開くとファイルごとの行き先）"""
        kinds = {"move": "移動", "copy": "コピー", "copy_dual": "同時コピー",
                 "extract": "zip展開", "create": "作成"}
        tree = self.hist_list
        role = Qt.UserRole + 1
        cur = tree.currentItem()  # 更新しても選択・開閉を保つ
        selected = (cur.parent() or cur).data(0, role) if cur else None
        tops = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
        opened = {t.data(0, role) for t in tops if t.isExpanded()}
        tree.clear()
        keep = None
        for batch, ops in self.history.batches():
            children, sites, folders = [], [], []
            for op in ops:
                dst = str(op.get("dst") or "")
                site, rel = locate(dst)
                name = os.path.basename(str(op.get("src") or dst))
                kind = kinds.get(op.get("op"), str(op.get("op")))
                child = QTreeWidgetItem([name, f"{kind} → {rel}", ""])
                child.setData(0, Qt.UserRole, dst)
                child.setToolTip(0, str(op.get("src") or ""))
                child.setToolTip(1, dst)
                children.append(child)
                sites.append(site)
                folders.append(rel.split(os.sep)[0])
            counts = Counter(kinds.get(op.get("op"), str(op.get("op"))) for op in ops)
            uniq = list(dict.fromkeys(folders))
            text = ("・".join(f"{k}{n}件" for k, n in counts.items()) + f" → {uniq[0]}"
                    + (f" ほか{len(uniq) - 1}フォルダ" if len(uniq) > 1 else ""))
            t = str(ops[-1].get("time") or "")[5:16].replace("T", " ")
            top = QTreeWidgetItem([t, text, sites[0]])
            top.setData(0, role, batch)
            top.setToolTip(1, "\n".join(uniq))
            top.addChildren(children)
            tree.addTopLevelItem(top)
            top.setExpanded(batch in opened)
            if batch == selected:
                keep = top
        tree.setCurrentItem(keep or tree.topLevelItem(0))
        self._update_buttons()

    # ---------- ページ3: 設定 ----------
    def _page_settings(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 14)

        row = QHBoxLayout()
        row.addWidget(QLabel("テーマ:"))
        self.theme_combo = QComboBox()
        for key in theme.THEMES:
            self.theme_combo.addItem(theme.THEMES[key]["label"], key)
        cur = self.settings.get("theme", "earth")
        self.theme_combo.setCurrentIndex(
            max(0, list(theme.THEMES).index(cur) if cur in theme.THEMES else 0))
        self.theme_combo.activated.connect(self._change_theme)
        row.addWidget(self.theme_combo)
        row.addStretch()
        btn_rules = FxButton("ルール編集（拡張子・キーワード）")
        _icon(btn_rules, "fa5s.cog", "sec_text")
        btn_rules.clicked.connect(self._edit_rules)
        row.addWidget(btn_rules)
        layout.addLayout(row)

        rowT = QHBoxLayout()
        rowT.addWidget(QLabel("容量警告の閾値:"))
        self.th_spin = QSpinBox()
        self.th_spin.setRange(10, 100000)
        self.th_spin.setSuffix(" GB")
        self.th_spin.setValue(int(self.settings.get("capacity_threshold_gb", 100)))
        self.th_spin.valueChanged.connect(self._save_threshold)
        rowT.addWidget(self.th_spin)
        rowT.addStretch()
        layout.addLayout(rowT)

        rowS = QHBoxLayout()
        rowS.addWidget(QLabel("エクスプローラの右クリック「送る」:"))
        btn_sadd = FxButton("メニューに追加")
        btn_sadd.setToolTip("「SiteSorter で仕分け／提出／受領」を右クリック →「送る」に追加します。"
                            "EXE の場所を変えたら追加し直してください。")
        btn_sadd.clicked.connect(self._install_sendto)
        btn_sdel = FxButton("メニューから外す")
        btn_sdel.clicked.connect(self._uninstall_sendto)
        for b in (btn_sadd, btn_sdel):
            b.setEnabled(os.name == "nt")
            rowS.addWidget(b)
        rowS.addStretch()
        layout.addLayout(rowS)

        self.chk_motion = Rocker("画面の動きを付ける（切でも表示と操作は変わりません）")
        self.chk_motion.setChecked(fx.on)
        self.chk_motion.toggled.connect(self._save_motion)
        layout.addWidget(self.chk_motion)

        self.chk_extract = Rocker("12_社外受領データ に入れた zip を自動で展開する（原本の zip は残します）")
        self.chk_extract.setChecked(bool(self.settings.get("auto_extract_zip", True)))
        self.chk_extract.toggled.connect(self._save_auto_extract)
        layout.addWidget(self.chk_extract)

        rowU = QHBoxLayout()
        rowU.addWidget(QLabel(f"バージョン: v{VERSION}"))
        self.btn_check_update = ReplyButton("更新を確認")
        self.btn_check_update.clicked.connect(self._check_update)
        rowU.addWidget(self.btn_check_update)
        self.update_label = QLabel("")
        self.update_label.setWordWrap(True)
        rowU.addWidget(self.update_label, 1)
        layout.addLayout(rowU)

        layout.addWidget(QLabel("新規現場の雛形ファイル（テンプレート）:"))
        self.tpl_table = QTableWidget(0, 2)
        self.tpl_table.setHorizontalHeaderLabels(["雛形ファイル", "配置先フォルダ"])
        self.tpl_table.horizontalHeader().setStretchLastSection(True)
        self.tpl_table.setColumnWidth(0, 320)
        self.tpl_table.setMaximumHeight(140)
        for t in self.settings.get("templates", []):
            r = self.tpl_table.rowCount()
            self.tpl_table.insertRow(r)
            self.tpl_table.setItem(r, 0, QTableWidgetItem(t.get("src", "")))
            self.tpl_table.setItem(r, 1, QTableWidgetItem(t.get("dst", "")))
        self.tpl_table.itemChanged.connect(lambda *_: self._save_templates())
        layout.addWidget(self.tpl_table)
        rowP = QHBoxLayout()
        btn_tadd = FxButton("雛形を追加...")
        btn_tadd.clicked.connect(self._add_template)
        btn_tdel = FxButton("選択行を削除")
        btn_tdel.clicked.connect(self._del_template)
        rowP.addWidget(btn_tadd)
        rowP.addWidget(btn_tdel)
        rowP.addStretch()
        layout.addLayout(rowP)

        layout.addWidget(QLabel("仕分けルール（優先順位: 提出/受領 → 学習ルール → キーワード → 拡張子 → 90_その他）:"))
        self.rules_table = QTableWidget(0, 3)
        self.rules_table.setHorizontalHeaderLabels(["フォルダ", "対象拡張子", "キーワード"])
        self.rules_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.rules_table.setAlternatingRowColors(True)
        self.rules_table.verticalHeader().setVisible(False)
        self._fill_rules_table()
        layout.addWidget(self.rules_table, 1)
        return page

    def _fill_rules_table(self):
        t = self.rules_table
        photo = rules.photo_dir()
        folders = sorted(set(rules.FOLDERS) | set(rules.KEYWORDS))
        t.setRowCount(len(folders) + 2 + len(rules.LEARNED))
        for i, folder in enumerate(folders):
            exts = " ".join(sorted(rules.FOLDERS.get(folder, set())))
            if folder == photo:
                exts += "　※撮影日別"
            kws = " ".join(rules.KEYWORDS.get(folder, []))
            t.setItem(i, 0, QTableWidgetItem(folder))
            t.setItem(i, 1, QTableWidgetItem(exts))
            t.setItem(i, 2, QTableWidgetItem(kws))
        t.setItem(len(folders), 0, QTableWidgetItem(rules.SUBMIT_DIR))
        t.setItem(len(folders), 1, QTableWidgetItem("提出トグル専用（聖域）"))
        t.setItem(len(folders), 2, QTableWidgetItem("-"))
        t.setItem(len(folders) + 1, 0, QTableWidgetItem(rules.OTHERS))
        t.setItem(len(folders) + 1, 1, QTableWidgetItem("上記以外すべて"))
        t.setItem(len(folders) + 1, 2, QTableWidgetItem("-"))
        for i, r in enumerate(rules.LEARNED, start=len(folders) + 2):
            t.setItem(i, 0, QTableWidgetItem(r["folder"]))
            t.setItem(i, 1, QTableWidgetItem(f"学習ルール {r['ext'] or '（全種類）'}"))
            t.setItem(i, 2, QTableWidgetItem(r["keyword"]))
        t.resizeColumnsToContents()

    # ================= 動作 =================
    def _change_theme(self, idx: int):
        key = self.theme_combo.itemData(idx)
        theme.set_theme(key)
        self.settings["theme"] = key
        save_settings(self.settings)
        app = QApplication.instance()
        if app:
            app.setStyleSheet(theme.qss())
        if self.zone:
            self.zone.apply_theme()
        self._recolor_icons()
        self.refresh_inbox()  # 要確認などの色を付け直す
        self.log(f"テーマを「{theme.THEMES[key]['label']}」に変更しました")

    def _recolor_icons(self):
        """アイコンは作ったときの色のままなので、今のテーマの色で作り直す"""
        if not qta:
            return
        for b in self.findChildren(QPushButton):
            if b.property("icon_spec"):
                _icon(b, *b.property("icon_spec"))
        for i, (name, _label) in enumerate(NAV_ITEMS):
            self.nav.item(i).setIcon(qta.icon(name, color=COLORS["muted"]))

    def _save_motion(self, on: bool):
        fx.set_on(on)
        self.settings["motion"] = bool(on)
        save_settings(self.settings)

    def _edit_rules(self):
        dlg = RuleEditor(self)
        if dlg.exec():
            self._fill_rules_table()
            base = self.settings.get("site_folder")
            if base and os.path.isdir(base):
                try:
                    ensure_structure(base)
                except OSError as e:
                    self.log(f"[注意] 新しいフォルダを作れませんでした: {e}")
            self.log("仕分けルールを更新しました (rules.json)")
            self.refresh_inbox()

    def _save_auto_extract(self, on: bool):
        self.settings["auto_extract_zip"] = bool(on)
        save_settings(self.settings)

    # ---------- 受領 zip の自動展開 ----------
    def extract_received(self, base: str, ops: list, on_done=None, on_progress=None) -> int:
        """受領フォルダへ入った zip を別スレッドで展開する。展開を始めた zip の数を返す（0=なし）。

        展開の操作は元の処理と同じバッチで履歴に記録する（「元に戻す」で展開も取り消す）。
        """
        if not self.settings.get("auto_extract_zip", True):
            return 0
        targets = received_zips(base, ops)
        if not targets:
            return 0
        w = ExtractWorker(base, targets)
        w.log.connect(self.log)
        if on_progress:
            w.progress.connect(on_progress)

        def finished(ext_ops, w=w):
            self.history.attach(ext_ops)  # 元の移動と同じバッチの直後に記録
            if ext_ops:
                self.log(f"--- zip 展開完了: {len(ext_ops)}件 ---")
            if on_done:
                on_done(ext_ops)
            if self.stack.currentIndex() == 1:
                self._refresh_history_list()
        w.finished_ops.connect(finished)
        w.finished.connect(lambda w=w: self._extract_worker_done(w))
        self.extract_workers.append(w)
        w.start()
        self._update_buttons()
        return len(targets)

    def _extract_worker_done(self, w):
        w.wait()  # スレッドが完全に終わってから手放す
        if w in self.extract_workers:
            self.extract_workers.remove(w)
        self._update_buttons()

    def is_extracting(self) -> bool:
        return any(w.isRunning() for w in self.extract_workers)

    # ---------- 提出パッケージ ----------
    def open_submit_package(self, files=None):
        base = self.settings.get("site_folder")
        if not base or not os.path.isdir(base):
            QMessageBox.warning(self, "SiteSorter", "現場フォルダを指定してください。")
            return
        from ui.submit_dialog import SubmitDialog
        dlg = SubmitDialog(self, base, files or [])
        if dlg.exec() and dlg.ops:
            self.history.record(dlg.ops)
            if self.stack.currentIndex() == 1:
                self._refresh_history_list()
            self._update_buttons()

    def _install_sendto(self):
        from config import resource_path
        from ui.sendto import install_sendto
        # EXE では同梱ファイルの展開先が終了時に消えるので、EXE 自身のアイコンを使わせる
        ico = ("" if getattr(sys, "frozen", False)
               else resource_path(os.path.join("assets", "app.ico")))
        try:
            made = install_sendto(ico if os.path.exists(ico) else "")
        except (OSError, subprocess.SubprocessError) as e:
            QMessageBox.warning(self, "SiteSorter", f"「送る」メニューに追加できませんでした:\n{e}")
            return
        self.log(f"右クリック「送る」に {len(made)} 項目を追加しました"
                 "（ファイルを選んで右クリック →「送る」→「SiteSorter で…」）")

    def _uninstall_sendto(self):
        from ui.sendto import uninstall_sendto
        try:
            n = uninstall_sendto()
        except OSError as e:
            QMessageBox.warning(self, "SiteSorter", f"外せませんでした:\n{e}")
            return
        self.log(f"右クリック「送る」から {n} 項目を外しました")

    def _reset_zone(self):
        if self.zone:
            self.zone.reset_position()
            self.log("ドロップゾーンを画面内に再表示しました")

    def _stock_to_inbox(self, paths: list):
        base = self.settings.get("site_folder")
        if not base or not os.path.isdir(base):
            self.refresh_inbox()  # 起動中に見つからなくなった。作り直さず案内を出す
            return
        try:
            ops = send_to_inbox(base, paths, log_cb=self.log)
        except OSError as e:
            self.log(f"[エラー] Inboxへの仮置きに失敗しました: {e}")
            return
        self.history.record(ops)
        self.refresh_inbox()

    # ---------- 容量モニター ----------
    def _recalc_clicked(self):
        """「再計算」を押したとき: 終わったらボタンで返事をする"""
        self.btn_recalc.begin("計算中")
        if not self._recalc_capacity():
            self.btn_recalc.reply(False)

    def _recalc_capacity(self) -> bool:
        """容量の計算を始める。現場が見つからない等で始められなければ False。

        呼んだ側で isRunning() を見て判断しないこと（一瞬で終わった計算を失敗と取り違える）
        """
        base = self.settings.get("site_folder")
        if self._closing or not base or not os.path.isdir(base):
            return False
        if self.cap_worker is not None and self.cap_worker.isRunning():
            return True
        self.cap_bar.setFormat("容量 計算中…")
        self._cap_ok = False
        self.cap_worker = CapacityWorker(base)
        self.cap_worker.done.connect(self._on_capacity)
        self.cap_worker.finished.connect(self._capacity_worker_done)
        self.cap_worker.start()
        return True

    def _capacity_worker_done(self):
        self.cap_worker.wait()  # スレッドが完全に終わってから次を始める
        # 計算中に現場を切り替えていた → 今の現場を計算する
        if self.cap_worker.base != self.settings.get("site_folder") and self._recalc_capacity():
            return
        self.btn_recalc.reply(self._cap_ok, "できました" if self._cap_ok else "")

    def _on_capacity(self, base, res):
        from datetime import datetime
        cache = self.settings.setdefault("capacity_cache", {})
        cache[base] = {"total": res["total"], "scan3d": res["scan3d"],
                       "time": datetime.now().isoformat(timespec="seconds")}
        save_settings(self.settings)
        if base == self.settings.get("site_folder"):
            self._show_capacity(cache[base])
            self._cap_ok = True

    def _show_capacity(self, res):
        gb = 1024 ** 3
        th = max(1, int(self.settings.get("capacity_threshold_gb", 100)))
        total, scan3d = res.get("total", 0), res.get("scan3d", 0)
        self.cap_bar.setValue(min(100, int(total * 100 / (th * gb))))
        self.cap_bar.setFormat(f"総容量 {total / gb:.1f} GB / 閾値 {th} GB（%p%）")
        self.cap_label.setText(f"3Dスキャン: {scan3d / gb:.1f} GB")
        self.cap_warn.setText("⚠ 容量警告: 閾値を超えています"
                              if total >= th * gb else "")

    def _save_threshold(self, v):
        self.settings["capacity_threshold_gb"] = int(v)
        save_settings(self.settings)
        cached = self.settings.get("capacity_cache", {}).get(
            self.settings.get("site_folder"))
        if cached:
            self._show_capacity(cached)

    # ---------- テンプレート設定 ----------
    def _save_templates(self):
        tpls = []
        for r in range(self.tpl_table.rowCount()):
            i0, i1 = self.tpl_table.item(r, 0), self.tpl_table.item(r, 1)
            src = (i0.text() if i0 else "").strip()
            dst = (i1.text() if i1 else "").strip()
            if src:
                tpls.append({"src": src, "dst": dst})
        self.settings["templates"] = tpls
        save_settings(self.settings)

    def _add_template(self):
        path, _ = QFileDialog.getOpenFileName(self, "雛形ファイルを選択")
        if not path:
            return
        r = self.tpl_table.rowCount()
        self.tpl_table.insertRow(r)
        self.tpl_table.setItem(r, 0, QTableWidgetItem(path))
        self.tpl_table.setItem(r, 1, QTableWidgetItem("40_報告書・書類"))
        self._save_templates()

    def _del_template(self):
        r = self.tpl_table.currentRow()
        if r >= 0:
            self.tpl_table.removeRow(r)
            self._save_templates()

    # ---------- 新規現場・旧版検知 ----------
    def _new_site(self):
        name, ok = QInputDialog.getText(self, "新規現場セットアップ",
                                        "現場名（フォルダ名）:")
        if not ok or not name.strip():
            return
        parent = QFileDialog.getExistingDirectory(self, "作成先（親フォルダ）を選択")
        if not parent:
            return
        try:
            base = create_site(parent, name.strip(),
                               self.settings.get("templates", []),
                               log_cb=self.log)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "SiteSorter", f"現場を作成できませんでした:\n{e}")
            return
        self.log(f"新規現場を作成しました: {base}")
        self.switch_site(base)

    def _detect_old(self):
        base = self.settings.get("site_folder")
        if not base or not os.path.isdir(base):
            return
        dlg = ArchiveDialog(self, base, preselected=self._archive_checked_paths)
        if not dlg.exec():
            self._archive_checked_paths = set(dlg.selected())
            return
        self._archive_checked_paths = set()
        sel = dlg.selected()
        if not sel:
            return
        ops = archive_files(base, sel, log_cb=self.log)
        self.history.record(ops)
        self.log(f"--- 旧版アーカイブ: {len(ops)}件 ---")
        self.refresh_inbox()
        self._recalc_capacity()

    # ---------- ロック中リトライ ----------
    def add_retry_items(self, items: list, base: str = None):
        """base: スキップした時の現場（あとで現場を切り替えても、元の現場で再試行する）"""
        base = base or self.settings.get("site_folder")
        for it in items:
            it.setdefault("base", base)
        known = {it["path"] for it in self.retry_items}
        for it in items:
            if it["path"] not in known:
                self.retry_items.append(it)
                known.add(it["path"])
        self._update_retry_button()

    def _update_retry_button(self):
        self.retry_items = [it for it in self.retry_items
                            if os.path.exists(it["path"])]
        n = len(self.retry_items)
        self.btn_retry.setText(f"ロック中: {n}")
        self.btn_retry.setEnabled(n > 0)

    def _open_retry(self):
        if not self.retry_items:
            return
        dlg = RetryDialog(self, self.retry_items)
        if not dlg.exec():
            self._update_retry_button()
            return
        sel = dlg.selected()
        resolver = dialogs.gui_resolver(self)
        still = []
        groups = {}
        for it in sel:
            groups.setdefault((it.get("base"), it.get("toggle")), []).append(it)
        for (base, toggle), its in groups.items():
            if not base or not os.path.isdir(base):
                self.log(f"[注意] 現場フォルダが見つからないため再試行できません: {base}")
                still += its
                continue
            sk = []
            try:
                ops = ingest_drop(base, [it["path"] for it in its], toggle=toggle,
                                  log_cb=self.log, resolver=resolver, skipped=sk)
            except OSError as e:
                self.log(f"[エラー] 再試行できませんでした: {e}")
                still += its
                continue
            self.history.record(ops)
            self.extract_received(base, ops)
            for it in sk:
                it["base"] = base
            still += sk
        sel_paths = {it["path"] for it in sel}
        self.retry_items = ([it for it in self.retry_items
                             if it["path"] not in sel_paths] + still)
        self._update_retry_button()
        self.refresh_inbox()

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, "現場の作業フォルダを選択")
        if path:
            self._set_folder(path)

    def switch_site(self, path: str):
        self._set_folder(path)

    def _set_folder(self, path: str, save: bool = True):
        path = (path or "").strip()
        if not path:
            return
        path = os.path.normpath(path)
        self.settings["site_folder"] = path
        # 同じ現場が「C:/現場」と「C:\現場」のように別の書き方で2つ並ばないようにする
        hist = {}
        for p in [path, *self.settings.get("site_history", [])]:
            hist.setdefault(os.path.normcase(os.path.normpath(p)), os.path.normpath(p))
        self.settings["site_history"] = list(hist.values())[:MAX_SITES]
        self.site_combo.blockSignals(True)
        self._fill_site_combo()
        self.site_combo.setCurrentIndex(0)
        self.site_combo.blockSignals(False)
        if save:
            save_settings(self.settings)
        if os.path.isdir(path):
            try:
                ensure_structure(path)
                self.log(f"対象フォルダ: {path}")
            except OSError as e:
                self.log(f"[注意] 現場フォルダに構成フォルダを作れません"
                         f"（書き込み権限・空き容量を確認してください）: {e}")
        else:
            self.log(f"[注意] 現場フォルダが見つかりません（ドライブ未接続・移動済み？）: {path}")
        if self.zone:
            self.zone.set_site(path)
        self.refresh_inbox()
        cached = self.settings.get("capacity_cache", {}).get(path)
        if cached:
            self._show_capacity(cached)
        self._recalc_capacity()

    def _fill_site_combo(self):
        self.site_combo.clear()
        for p in self.settings.get("site_history", []):
            self.site_combo.addItem(site_label(p), p)
            self.site_combo.setItemData(self.site_combo.count() - 1, p, Qt.ToolTipRole)

    def refresh_inbox(self):
        self.inbox_list.clear()
        base = self.settings.get("site_folder")
        ok = bool(base) and os.path.isdir(base)
        self.drop_frame.setEnabled(ok)
        self.work_area.setVisible(ok)
        self.guide.setVisible(not ok)
        for b in self._site_buttons:
            b.setEnabled(ok)
        if not ok:
            self._show_guide(base)
            self.inbox_label.setText("00_Inbox 待機: 現場フォルダ未指定")
            self._update_buttons()
            return
        inbox = os.path.join(base, rules.INBOX)
        try:
            dirs = sorted(d for d in os.listdir(inbox)
                          if os.path.isdir(os.path.join(inbox, d))) \
                if os.path.isdir(inbox) else []
            files = scan_inbox(base)
        except OSError as e:
            self.inbox_label.setText(f"00_Inbox を読み込めません: {e}")
            self._update_buttons()
            return
        sizes = {f: _size_or_zero(f) for f in files}  # 一覧中に移動・削除されても落ちない
        total = sum(sizes.values())
        for d in dirs:
            self._add_inbox_row(os.path.join(inbox, d), f"📁 {d}",
                                "skip", "対象外（フォルダは Inbox に残ります）", "")
        n_ask = 0
        for f in files:
            kind, dest = preview_dest(os.path.basename(f))
            n_ask += kind == "ask"
            self._add_inbox_row(f, os.path.basename(f), kind, dest, fmt_size(sizes[f]))
        self.inbox_label.setText(
            f"00_Inbox 待機: <b style='color:{COLORS['accent']}'>"
            f"{len(files)}件</b>"
            + (f" ＋フォルダ{len(dirs)}" if dirs else "")
            + f" / 合計 {fmt_size(total)}"
            + (f" / 要確認 {n_ask}件（実行時に移動先を選びます）" if n_ask else ""))
        self._update_buttons()

    def _add_inbox_row(self, path, name, kind, dest, size):
        it = QTreeWidgetItem([name, dest, size])
        it.setData(0, Qt.UserRole, path)
        it.setToolTip(0, name)
        it.setToolTip(1, dest)
        it.setTextAlignment(2, Qt.AlignRight | Qt.AlignVCenter)
        if kind != "auto":
            it.setForeground(1, QColor(COLORS["accent" if kind == "ask" else "muted"]))
        self.inbox_list.addTopLevelItem(it)

    # ---------- 仕分け・元に戻すの動き（深夜放送） ----------
    def _inbox_paths(self) -> set:
        t = self.inbox_list
        return {t.topLevelItem(i).data(0, Qt.UserRole) for i in range(t.topLevelItemCount())}

    def _snap_rows(self, paths: set) -> list:
        """Inbox 一覧のうち paths の行を写し取る [(位置, 行の絵), ...]。見えていない行は含めない"""
        t, view = self.inbox_list, self.inbox_list.viewport()
        if not (theme.is_onair() and not self._closing and t.isVisible()
                and not self.isMinimized()):
            return []
        rows = []
        for i in range(t.topLevelItemCount()):
            item = t.topLevelItem(i)
            r = QRect(0, t.visualItemRect(item).y(), view.width(), t.visualItemRect(item).height())
            if item.data(0, Qt.UserRole) in paths and view.rect().contains(r):
                rows.append((r.translated(view.pos()), view.grab(r)))
        return rows

    def _update_buttons(self):
        running = self.is_working()
        has_folder = bool(self.settings.get("site_folder"))
        self.btn_run.setEnabled(has_folder and not running)
        can = self.history.can_undo() and not running
        self.btn_undo.setEnabled(can)
        if hasattr(self, "btn_undo2"):
            self.btn_undo2.setEnabled(can and self.hist_list.currentItem() is not None)

    def log(self, msg: str):
        self.log_view.appendPlainText(msg)

    def _run(self):
        base = self.settings.get("site_folder")
        if not base or not os.path.isdir(base):
            QMessageBox.warning(self, "SiteSorter", "現場フォルダを指定してください。")
            return
        try:
            files = scan_inbox(base)
        except OSError as e:
            QMessageBox.warning(self, "SiteSorter", f"00_Inbox を読み込めません:\n{e}")
            return
        if not files:
            self.log("00_Inbox にファイルがありません。")
            return
        reply = QMessageBox.question(
            self, "一括仕分けの確認",
            f"00_Inbox 内の {len(files)} 件のファイルを仕分けします。\nよろしいですか？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if reply != QMessageBox.Yes:
            return
        # 要確認項目（複数マッチ・zip）をメインスレッドで先に解決
        decisions = dialogs.confirm_inbox_pending(self, preflight(base))
        resolver = ((lambda kind, name, cands: decisions.get(name))
                    if decisions else None)
        self.progress.setValue(0)
        self.worker = SortWorker(base, resolver=resolver)
        self.worker.progress.connect(
            lambda v, name: (self.progress.setValue(v),
                             self.progress.setFormat(f"%p%  {name}")))
        self.worker.log.connect(self.log)
        self.worker.skipped_found.connect(self._on_skipped)
        self.worker.finished_batch.connect(self._on_finished)
        # スレッド終了後にボタンを戻す（finished_batch の時点ではまだ実行中のことがある）
        self.worker.finished.connect(self._update_buttons)
        self.worker.start()
        self._update_buttons()  # start 後に判定しないと実行中扱いにならず二重実行できる

    def _on_skipped(self, items: list):
        self.add_retry_items(items, self.worker.base)

    def _on_finished(self, ops: list):
        self.history.record(ops)
        self.progress.setValue(100)
        self.progress.setFormat("完了")
        self.log(f"--- 処理完了: {len(ops)}操作 ---")
        moved = {op.get("src") for op in ops}
        self.inbox_stage.stop()
        rows = self._snap_rows(moved)  # 一覧から消える前に写し取る
        self.refresh_inbox()
        if rows:
            left = self.inbox_list.topLevelItemCount()
            self.inbox_stage.fly(rows, done=lambda: self.inbox_stage.word(
                "DONE", f"{len(moved)}件を仕分けました" + (f"（残り {left}件）" if left else "")))
        self._recalc_capacity()
        # 仕分けた現場（途中で現場を切り替えていても、仕分けを実行した現場）で展開する
        base = self.worker.base if self.worker is not None else self.settings.get("site_folder")
        if base:
            self.extract_received(base, ops)

    def _undo(self):
        self.after_undo(self.history.undo_last(log_cb=self.log))

    def _undo_selected(self):
        """履歴で選んだ処理（ファイルの行ならその処理全体）を元に戻す"""
        item = self.hist_list.currentItem()
        if item is None:
            return
        item = item.parent() or item
        batch = item.data(0, Qt.UserRole + 1)
        groups = self.history.batches()
        ops = dict(groups).get(batch)
        if not ops:  # ドロップゾーン側で先に戻した等
            self._refresh_history_list()
            return
        if self.history.moved_on_by(batch) is not None:
            QMessageBox.information(
                self, "元に戻せません",
                "この処理のファイルは、別の処理でさらに移動されています。\n"
                "先にそちらの処理を元に戻してください。")
            return
        if batch != groups[0][0]:  # 直前の処理なら従来どおり確認なし
            reply = QMessageBox.question(
                self, "元に戻す確認",
                f"{item.text(0)} の処理（{item.text(1)}）を元に戻します。\n"
                "ほかの処理はそのまま残ります。よろしいですか？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if reply != QMessageBox.Yes:
                return
        msgs = []
        n = self.history.undo_batch(batch, log_cb=lambda m: (msgs.append(m), self.log(m)))
        self.after_undo(n)
        if n < len(ops):  # この画面にはログが無いので、戻せなかった理由をここで伝える
            bad = [m for m in msgs if m.startswith(("[Undo失敗]", "[Undo不可]"))]
            QMessageBox.warning(
                self, "一部を元に戻せませんでした",
                f"{len(ops)}件のうち {n}件を元に戻しました。\n\n" + "\n".join(bad[:8])
                + (f"\nほか{len(bad) - 8}件" if len(bad) > 8 else ""))

    def after_undo(self, n: int):
        """Undo後の表示更新（メイン画面・ドロップゾーン共通）"""
        self.log(f"--- Undo完了: {n}操作を元に戻しました ---")
        self.inbox_stage.stop()
        before = self._inbox_paths()
        self.refresh_inbox()
        rows = self._snap_rows(self._inbox_paths() - before)  # Inbox へ戻ってきた行
        if rows:
            self.inbox_stage.fly(rows, back=True)
        if self.stack.currentIndex() == 1:
            self._refresh_history_list()

    def wait_for_worker(self):
        """アプリ終了時: 一括仕分けの途中で止めるとファイルが移動途中になるため完了を待つ"""
        self._closing = True

        def workers():
            return [w for w in (self.worker, self.cap_worker, *self.extract_workers)
                    if w is not None]
        while True:
            waited = workers()
            for w in waited:
                w.wait()  # 展開途中で止めると中途半端なフォルダが残る
            # 完了の通知はもう自動では届かない。ここで受け取らないと、移動した分が履歴に
            # 残らず元に戻せない
            QCoreApplication.sendPostedEvents()
            # 通知を受けて受領 zip の展開が始まることがある。「動いているか」で判断すると、
            # 一瞬で終わった展開の通知を受け損ねるので、新しく始まったものが無くなるまで繰り返す
            if all(w in waited for w in workers()):
                return

    def closeEvent(self, e):
        e.ignore()
        self.hide()
