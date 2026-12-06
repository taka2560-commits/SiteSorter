# -*- coding: utf-8 -*-
"""提出パッケージ作成ダイアログ

提出する図面を選ぶ（ドロップまたは「ファイルを追加」）→ 提出先・件名・備考を入れる →
11_図面_提出済 に日付付きフォルダ・提出一覧（CSV）・zip を作る。元のファイルは動かさない。
"""
import os

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)

import rules
from core.organizer import is_locked
from core.submit import create_package, package_name


class _FileList(QListWidget):
    """ファイルをドロップで追加できる一覧"""

    def __init__(self, on_drop, parent=None):
        super().__init__(parent)
        self.on_drop = on_drop
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.ExtendedSelection)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.on_drop([u.toLocalFile() for u in e.mimeData().urls()])
        e.acceptProposedAction()


class SubmitDialog(QDialog):
    def __init__(self, parent, base: str, files=None):
        super().__init__(parent)
        self.base = base
        self.files = []
        self.ops = []          # 作成後の操作リスト（履歴へ記録する）
        self.result_paths = None
        self.setWindowTitle("提出パッケージ作成")
        self.resize(600, 520)
        lay = QVBoxLayout(self)

        info = QLabel("提出するファイルをここにドロップするか「ファイルを追加」で選んでください。"
                      f"{rules.SUBMIT_DIR} に日付付きフォルダ（コピー）・提出一覧（CSV）・zip を作ります。"
                      "元のファイルは動かしません。")
        info.setWordWrap(True)
        lay.addWidget(info)

        self.list = _FileList(self.add_files)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        b_add = QPushButton("ファイルを追加...")
        b_add.clicked.connect(self._browse)
        b_del = QPushButton("選択を外す")
        b_del.clicked.connect(self._remove_selected)
        self.count_label = QLabel("")
        row.addWidget(b_add)
        row.addWidget(b_del)
        row.addStretch()
        row.addWidget(self.count_label)
        lay.addLayout(row)

        form = QFormLayout()
        self.ed_to = QLineEdit()
        self.ed_to.setPlaceholderText("例: ○○建設 △△様")
        self.ed_subject = QLineEdit()
        self.ed_subject.setPlaceholderText("例: 第3回 変更図面")
        self.ed_note = QPlainTextEdit()
        self.ed_note.setFixedHeight(56)
        self.name_label = QLabel("")
        form.addRow("提出先:", self.ed_to)
        form.addRow("件名:", self.ed_subject)
        form.addRow("備考:", self.ed_note)
        form.addRow("作成する名前:", self.name_label)
        lay.addLayout(form)
        for ed in (self.ed_to, self.ed_subject):
            ed.textChanged.connect(self._update_name)

        self.chk_zip = QCheckBox("zip にまとめる（メール・アップロード用）")
        self.chk_zip.setChecked(True)
        lay.addWidget(self.chk_zip)

        brow = QHBoxLayout()
        brow.addStretch()
        self.b_ok = QPushButton("作成")
        self.b_ok.setObjectName("primary")
        self.b_ok.clicked.connect(self._create)
        b_cancel = QPushButton("キャンセル")
        b_cancel.clicked.connect(self.reject)
        brow.addWidget(self.b_ok)
        brow.addWidget(b_cancel)
        lay.addLayout(brow)

        self.add_files(files or [])
        self._update_name()

    # ---------- ファイル一覧 ----------
    def add_files(self, paths):
        skipped = 0
        for p in paths:
            if not p or os.path.islink(p) or not os.path.isfile(p):
                skipped += 1  # フォルダ・リンクは対象外
                continue
            if any(os.path.normcase(p) == os.path.normcase(f) for f in self.files):
                continue
            self.files.append(p)
            try:
                rel = os.path.relpath(p, self.base)
                shown = p if rel.startswith("..") else rel
            except ValueError:  # 別ドライブ
                shown = p
            self.list.addItem(shown)
        self._update_count()
        if skipped:
            self.count_label.setText(self.count_label.text() + f"（フォルダ等 {skipped}件は対象外）")

    def _browse(self):
        start = os.path.join(self.base, rules.WORK_DIR)
        paths, _ = QFileDialog.getOpenFileNames(
            self, "提出するファイルを選択", start if os.path.isdir(start) else self.base)
        self.add_files(paths)

    def _remove_selected(self):
        for row in sorted((self.list.row(i) for i in self.list.selectedItems()), reverse=True):
            self.list.takeItem(row)
            del self.files[row]
        self._update_count()

    def _update_count(self):
        self.count_label.setText(f"{len(self.files)}件")
        self.b_ok.setEnabled(bool(self.files))

    def _update_name(self):
        self.name_label.setText(package_name(self.ed_subject.text(), self.ed_to.text()))

    # ---------- 作成 ----------
    def _create(self):
        busy = [os.path.basename(f) for f in self.files if is_locked(f)]
        if busy:
            ans = QMessageBox.question(
                self, "提出パッケージ作成",
                "次のファイルは使用中です（AutoCAD 等で開いている可能性）:\n"
                + "\n".join(busy[:10]) + ("\n…" if len(busy) > 10 else "")
                + "\n\n最後に保存した内容で提出します。続けますか？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                return
        log = getattr(self.parent(), "log", None)
        try:
            folder, zip_path, self.ops = create_package(
                self.base, self.files, to=self.ed_to.text().strip(),
                subject=self.ed_subject.text().strip(),
                note=self.ed_note.toPlainText().strip(),
                make_zip=self.chk_zip.isChecked(), log_cb=log)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "提出パッケージ作成", f"作成できませんでした:\n{e}")
            return
        self.result_paths = (folder, zip_path)
        self.accept()
        self._offer_open(folder, zip_path)

    def _offer_open(self, folder, zip_path):
        ans = QMessageBox.question(
            self.parent(), "提出パッケージ作成",
            f"作成しました:\n{os.path.relpath(folder, self.base)}"
            + (f"\n{os.path.basename(zip_path)}" if zip_path else "")
            + "\n\n場所を開きますか？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if ans == QMessageBox.Yes:
            from ui.drop_zone import reveal
            reveal(zip_path or folder)
