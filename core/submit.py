# -*- coding: utf-8 -*-
"""提出パッケージの作成（UI非依存）

選んだファイルを 11_図面_提出済/<日付>_提出_<件名>/ にコピーし、
提出一覧（CSV・Excel でそのまま開ける UTF-8 BOM 付き）と、メール・アップロード用の zip を作る。
元のファイルは動かさない。作った物はすべて Undo で消せる操作として返す。
"""
import csv
import os
import zipfile
from datetime import datetime

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rules
from core.organizer import _batch_id, _now, _safe_path, copy_file, unique_path

LIST_NAME = "提出一覧.csv"
_BAD = '<>:"/\\|?*'


def safe_name(text: str, limit: int = 60) -> str:
    """フォルダ名・ファイル名に使えない文字を除く"""
    s = "".join("_" if c in _BAD or ord(c) < 32 else c for c in str(text)).strip(" .")
    return s[:limit].rstrip(" .")


def package_name(subject: str = "", to: str = "", day: str = "") -> str:
    """パッケージ名: 2026-12-06_提出_件名（件名が空なら提出先）"""
    day = day or datetime.now().strftime("%Y-%m-%d")
    label = safe_name(subject) or safe_name(to)
    return f"{day}_提出" + (f"_{label}" if label else "")


def _fmt_size(n: int) -> str:
    return f"{n / 1024:,.0f} KB" if n < 1024 ** 2 else f"{n / 1024 ** 2:,.1f} MB"


def write_list(path, rows, day, to="", subject="", note=""):
    """提出一覧 CSV（上に提出日・提出先・件名・備考、その下にファイル一覧）"""
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["提出日", day])
        w.writerow(["提出先", to])
        w.writerow(["件名", subject])
        w.writerow(["備考", note])
        w.writerow(["ファイル数", len(rows)])
        w.writerow([])
        w.writerow(["No", "ファイル名", "種類", "サイズ", "更新日時", "元の場所"])
        for i, r in enumerate(rows, 1):
            w.writerow([i, r["name"], r["ext"], _fmt_size(r["size"]), r["mtime"], r["from"]])


def create_package(base, files, to="", subject="", note="", make_zip=True, log_cb=None):
    """提出パッケージを作る。戻り値: (パッケージのフォルダ, zip のパス or None, 操作リスト)

    操作リスト: フォルダ作成（create）・各ファイルのコピー（copy）・一覧と zip（create）。
    提出物が1つも無ければ ValueError。途中で失敗したら作った分を消して例外。
    """
    files = [f for f in files if os.path.isfile(f) and not os.path.islink(f)]
    if not files:
        raise ValueError("提出するファイルがありません")
    day = datetime.now().strftime("%Y-%m-%d")
    batch = _batch_id()
    submit_root = os.path.join(base, rules.SUBMIT_DIR)
    folder = unique_path(os.path.join(submit_root, package_name(subject, to, day)), is_dir=True)
    _safe_path(base, folder)
    os.makedirs(folder)
    ops = [{"op": "create", "dst": folder, "time": _now(), "batch": batch}]
    zip_path = None
    try:
        rows = []
        for src in files:
            dst = copy_file(src, os.path.join(folder, os.path.basename(src)))
            ops.append({"op": "copy", "src": src, "dst": dst, "time": _now(), "batch": batch})
            st = os.stat(dst)
            try:
                origin = os.path.relpath(os.path.dirname(src), base)
                if origin.startswith(".."):
                    origin = os.path.dirname(src)
            except ValueError:  # 別ドライブ
                origin = os.path.dirname(src)
            rows.append({"name": os.path.basename(dst),
                         "ext": os.path.splitext(dst)[1].lstrip(".").upper(),
                         "size": st.st_size,
                         "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                         "from": origin})
        # 提出物に同じ名前のファイルがあっても上書きしない
        list_path = unique_path(os.path.join(folder, LIST_NAME))
        # 書く前に記録する（途中で失敗しても書きかけのファイルを後片付けで消せるように）
        ops.append({"op": "create", "dst": list_path, "time": _now(), "batch": batch})
        write_list(list_path, rows, day, to, subject, note)
        ops[-1]["time"] = _now()  # 作り終えた時刻（元に戻すとき、後から編集されたかの判定に使う）
        if make_zip:
            zip_path = unique_path(folder + ".zip")
            ops.append({"op": "create", "dst": zip_path, "time": _now(), "batch": batch})
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for name in sorted(os.listdir(folder)):
                    zf.write(os.path.join(folder, name), name)  # 日本語名は UTF-8 で格納
            ops[-1]["time"] = _now()
    except BaseException:
        undo_created(ops)
        raise
    if log_cb:
        log_cb(f"[提出パッケージ] {len(files)}件 → {os.path.relpath(folder, base)}"
               + (f"（zip: {os.path.basename(zip_path)}）" if zip_path else ""))
    return folder, zip_path, ops


def undo_created(ops):
    """create_package が途中で失敗したときの後片付け（作った順の逆に消す）"""
    for op in reversed(ops):
        p = op["dst"]
        try:
            if os.path.isdir(p):
                os.rmdir(p)
            elif os.path.exists(p):
                os.remove(p)
        except OSError:
            pass
