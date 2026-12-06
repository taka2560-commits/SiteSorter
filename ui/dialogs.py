# -*- coding: utf-8 -*-
"""確認ダイアログ群（複数マッチ / zip移動先 / フォルダ投入 / 選択の学習）"""
import os

from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
    QPushButton, QVBoxLayout,
)

import rules
from config import save_settings

ZIP_RECENT_MAX = 3


def ask_multi(parent, name: str, candidates: list):
    """複数カテゴリ該当 → 移動先を選択。キャンセル=None"""
    item, ok = QInputDialog.getItem(
        parent, "移動先の選択",
        f"「{name}」は複数カテゴリに該当します。\n移動先を選んでください:",
        list(candidates), 0, False)
    return item if ok else None

def ask_zip(parent, name: str):
    """zip（トグルなし）→ 移動先を選択。キャンセル=None

    最近選んだ移動先を上に並べ、前回の選択を初期値にする。
    記憶は parent（メインウィンドウ）の settings["zip_recent"] に保存。
    """
    settings = getattr(parent, "settings", None)
    recent = list((settings or {}).get("zip_recent") or [])
    cands = rules.zip_destinations(recent)
    item, ok = QInputDialog.getItem(
        parent, "zipファイルの移動先",
        f"「{name}」の移動先を選んでください（上ほど最近使った移動先）。\n"
        "※納品zipはドロップゾーン下の「提出」に落とすと 11_図面_提出済 へ入ります。",
        cands, 0, False)
    if not ok:
        return None
    if settings is not None:
        settings["zip_recent"] = ([item] + [r for r in recent if r != item])[:ZIP_RECENT_MAX]
        save_settings(settings)
    return item


def ask_folder(parent, name: str):
    """フォルダ投入（トグルなし）→ expand / keep / others / None（キャンセル）"""
    box = QMessageBox(parent)
    box.setWindowTitle("フォルダの処理方法")
    box.setText(f"フォルダ「{name}」が投入されました。\nどう処理しますか？")
    b_expand = box.addButton("個別仕分け（直下1階層のみ）", QMessageBox.AcceptRole)
    b_keep = box.addButton("丸ごとInboxへ維持移動", QMessageBox.AcceptRole)
    b_others = box.addButton(f"丸ごと{rules.OTHERS}へ", QMessageBox.AcceptRole)
    box.addButton("キャンセル", QMessageBox.RejectRole)
    box.exec()
    clicked = box.clickedButton()
    if clicked is b_expand:
        return "expand"
    if clicked is b_keep:
        return "keep"
    if clicked is b_others:
        return "others"
    return None


class LearnDialog(QDialog):
    """「次回から自動で仕分けますか？」（確認画面で選んだ移動先を学習ルールにする）"""

    def __init__(self, parent, name: str, folder: str):
        super().__init__(parent)
        self.setWindowTitle("次回から自動で仕分けますか？")
        ext = os.path.splitext(name)[1].lower()
        lay = QVBoxLayout(self)
        info = QLabel(
            f"「{name}」を {folder} へ入れました。\n"
            f"次の語をファイル名に含む{ext or ''}ファイルは、次回から確認せずに "
            f"{folder} へ入れます。語は変更できます。")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.edit = QLineEdit(rules.suggest_keyword(name))
        lay.addWidget(self.edit)
        row = QHBoxLayout()
        row.addStretch()
        b_ok = QPushButton("覚える")
        b_ok.setObjectName("primary")
        b_ok.clicked.connect(self.accept)
        b_no = QPushButton("今回だけ")
        b_no.clicked.connect(self.reject)
        row.addWidget(b_ok)
        row.addWidget(b_no)
        lay.addLayout(row)
        # 1文字だと多くのファイルに一致してしまうため2文字以上
        self.edit.textChanged.connect(lambda t: b_ok.setEnabled(len(t.strip()) >= rules.LEARN_MIN_LEN))
        b_ok.setEnabled(len(self.keyword()) >= rules.LEARN_MIN_LEN)

    def keyword(self) -> str:
        return self.edit.text().strip()


def offer_learn(parent, name: str, folder: str):
    """学習するキーワードを返す（「今回だけ」なら None）"""
    dlg = LearnDialog(parent, name, folder)
    ok = dlg.exec() and len(dlg.keyword()) >= rules.LEARN_MIN_LEN
    return dlg.keyword() if ok else None


def _maybe_learn(parent, name: str, folder: str) -> None:
    """確認画面で移動先を選んだ直後に、学習するか尋ねて保存する"""
    if not folder or folder in rules._NOT_LEARNABLE:
        return
    kw = offer_learn(parent, name, folder)
    if not kw:
        return
    try:
        rules.learn(kw, os.path.splitext(name)[1].lower(), folder)
    except OSError as e:
        QMessageBox.warning(parent, "SiteSorter", f"ルールを保存できませんでした:\n{e}")
        return
    log = getattr(parent, "log", None)
    if log:
        log(f"[学習] 「{kw}」を含む{os.path.splitext(name)[1].lower()}ファイル → {folder}"
            "（設定 →ルール編集の「学習ルール」で変更・削除できます）")


def gui_resolver(parent):
    """ドロップ即時仕分け用（メインスレッドで同期的に呼ばれる前提）"""
    def resolver(kind, name, candidates):
        if kind == "multi":
            folder = ask_multi(parent, name, candidates)
            _maybe_learn(parent, name, folder)
            return folder
        if kind == "zip":
            folder = ask_zip(parent, name)
            _maybe_learn(parent, name, folder)
            return folder
        if kind == "folder":
            return ask_folder(parent, name)
        return None
    return resolver


def confirm_inbox_pending(parent, pending: list) -> dict:
    """Inbox一括処理前の要確認項目をまとめて解決 → {ファイル名: 移動先}

    キャンセルした項目は辞書に含めない（=スキップされInboxに残る）。
    """
    decisions = {}
    for name, kind, cands in pending:
        learned = rules.learned_folder(name)  # この確認中に覚えたルールで決まるものは聞かない
        if learned:
            decisions[name] = learned
            continue
        if kind == "multi":
            folder = ask_multi(parent, name, cands)
        else:
            folder = ask_zip(parent, name)
        if folder:
            decisions[name] = folder
            _maybe_learn(parent, name, folder)
    return decisions
