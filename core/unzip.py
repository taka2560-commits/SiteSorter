# -*- coding: utf-8 -*-
"""受領 zip の自動展開（UI非依存）

12_社外受領データ に入った zip を、原本の zip を残したまま同じ場所へ展開する。
- 日本語ファイル名: Windows の zip は Shift_JIS（UTF-8 フラグ無し）が多いので読み直す
- 不正なパス（../ ・絶対パス・ドライブ指定）は展開先の外に書かない（zip slip 対策）
- パスワード付き・壊れた zip・空き容量不足は展開しない（途中まで展開した分は消す）
- 中身が1つのフォルダだけなら、二重のフォルダにならないようそのフォルダ名で展開する
"""
import os
import shutil
import time
import unicodedata
import zipfile

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rules
from core.organizer import _batch_id, _now, _safe_path, _same_path, edited_since, unique_path

CHUNK = 4 * 1024 * 1024
MAX_MEMBERS = 50000           # これより多いファイル数の zip は展開しない
SPACE_MARGIN = 512 * 1024 * 1024  # 展開後も残す空き容量
_BAD = '<>:"|?*'


def member_name(info: zipfile.ZipInfo) -> str:
    """zip 内のファイル名。UTF-8 フラグが無ければ、作った OS に合わせて読み直す

    Windows の zip は Shift_JIS が多い。Mac の標準の圧縮は UTF-8 で書くのにフラグを付けない。
    半角カナの Shift_JIS は UTF-8 としても読めてしまうことがあるため、作成元で順番を決める。
    """
    name = info.filename
    if not info.flag_bits & 0x800:
        try:
            raw = name.encode("cp437")
        except UnicodeEncodeError:
            raw = b""
        order = ("utf-8", "cp932") if info.create_system == 3 else ("cp932", "utf-8")  # 3=Unix/Mac
        for enc in order if raw else ():
            try:
                # Mac は濁点を分けて書く（か＋゛）ので、Windows と同じ1文字にまとめる
                name = unicodedata.normalize("NFC", raw.decode(enc))
                break
            except UnicodeDecodeError:
                continue
    return name.replace("\\", "/")


def _clean_parts(name: str):
    """zip 内パス → 安全な部分のリスト。外へ出るパスなら None"""
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        return None
    parts = []
    for p in name.split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            return None
        p = "".join("_" if c in _BAD or ord(c) < 32 else c for c in p).rstrip(" .")
        parts.append(p or "_")
    return parts


def is_received_zip(base: str, path: str) -> bool:
    """12_社外受領データ 配下の zip ファイルか"""
    if not path.lower().endswith(".zip") or not os.path.isfile(path):
        return False
    root = os.path.normcase(os.path.abspath(os.path.join(base, rules.RECEIVE_DIR)))
    return os.path.normcase(os.path.abspath(path)).startswith(root + os.sep)


def received_zips(base: str, ops: list) -> list:
    """操作リストから、受領フォルダへ移動した zip を取り出す → [(zip のパス, batch), ...]"""
    return [(op["dst"], op.get("batch")) for op in ops
            if op.get("op") == "move" and is_received_zip(base, op.get("dst", ""))]


def extract_zip(base, zip_path, batch=None, log_cb=None, progress_cb=None):
    """zip を同じフォルダへ展開し、Undo 用の操作を返す（展開しなかったら None）。

    操作: {"op": "extract", "src": zip のパス, "dst": 展開先フォルダ, "strip": 除いた先頭フォルダ}
    """
    name = os.path.basename(zip_path)

    def log(msg):
        if log_cb:
            log_cb(msg)

    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as e:
        log(f"[展開しません] {name}: zip を開けません（壊れている可能性）: {e}")
        return None
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:
            log(f"[展開しません] {name}: ファイル数が多すぎます（{len(infos)}件）")
            return None
        if any(i.flag_bits & 0x1 for i in infos):
            log(f"[展開しません] {name}: パスワード付きの zip です（手動で展開してください）")
            return None
        entries = []
        for info in infos:
            parts = _clean_parts(member_name(info))
            if parts is None:
                log(f"[スキップ] {name}: 不正なパスの項目 {member_name(info)}")
                continue
            if parts:
                entries.append((info, parts))
        if not entries:
            log(f"[展開しません] {name}: 中身がありません")
            return None

        # 中身が1つのフォルダだけなら、そのフォルダ名で展開（二重フォルダにしない）
        tops = {parts[0] for _, parts in entries}
        strip = ""
        if len(tops) == 1 and all(len(p) > 1 or i.is_dir() for i, p in entries):
            strip = tops.pop()
            entries = [(i, p[1:]) for i, p in entries if p[1:]]
        root_name = strip or os.path.splitext(name)[0].rstrip(" .") or "展開"
        root = unique_path(os.path.join(os.path.dirname(zip_path), root_name), is_dir=True)
        _safe_path(base, root)

        total = sum(i.file_size for i, _ in entries if not i.is_dir())
        try:
            free = shutil.disk_usage(os.path.dirname(zip_path)).free
        except OSError:
            free = None
        if free is not None and total + SPACE_MARGIN > free:
            log(f"[展開しません] {name}: 空き容量が足りません"
                f"（必要 {total / 1024 ** 3:.1f} GB / 空き {free / 1024 ** 3:.1f} GB）")
            return None

        done = 0
        try:
            os.makedirs(root)
            for info, parts in entries:
                target = os.path.join(root, *parts)
                _safe_path(root, target)  # 念のため（展開先の外には書かない）
                if info.is_dir():
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                if os.path.exists(target):  # 大文字小文字違いなどで名前がぶつかったとき
                    target = unique_path(target)
                with zf.open(info) as fsrc, open(target, "wb") as fdst:
                    while True:
                        chunk = fsrc.read(CHUNK)
                        if not chunk:
                            break
                        fdst.write(chunk)
                        done += len(chunk)
                        if done > total + CHUNK:  # 申告サイズより大きい（zip bomb 等）
                            raise OSError("展開サイズが zip の申告より大きいため中止しました")
                        if progress_cb:
                            progress_cb(done, total or 1, name)
                try:  # 元の更新日時を残す（受領データの日付が分かるように）
                    t = time.mktime(info.date_time + (0, 0, -1))
                    os.utime(target, (t, t))
                except (OverflowError, ValueError, OSError):
                    pass
        except Exception as e:  # 圧縮形式が未対応（Deflate64 等）・壊れた中身・容量不足など
            shutil.rmtree(root, ignore_errors=True)  # 途中まで展開した分は残さない
            reason = ("この圧縮形式（Windows の大きな zip で使われる Deflate64 等）は展開できません。"
                      "エクスプローラで展開してください" if isinstance(e, NotImplementedError) else e)
            log(f"[展開失敗] {name}: {reason}（原本の zip はそのまま残しています）")
            return None

    log(f"[展開] {name} → {os.path.relpath(root, base)}")
    return {"op": "extract", "src": zip_path, "dst": root, "strip": strip,
            "time": _now(), "batch": batch or _batch_id()}


def undo_extract(op: dict, log_cb=None) -> bool:
    """展開を取り消す: zip の中身と同じファイル（サイズ一致・展開後に更新なし）だけを消し、空になったフォルダを消す。

    展開後にユーザーが追加・変更したファイルは残す。zip が無ければ照合できないので何も消さない。
    戻り値: 取り消した（または消す物が無い）なら True
    """
    root, zip_path, strip = op["dst"], op["src"], op.get("strip", "")
    if not os.path.isdir(root):
        return True
    if not os.path.isfile(zip_path):
        if log_cb:
            log_cb(f"[Undo] {os.path.basename(root)}: 元の zip が無いため展開先フォルダは残しました")
        return True
    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError):
        if log_cb:
            log_cb(f"[Undo] {os.path.basename(root)}: 元の zip を読めないため展開先フォルダは残しました")
        return True
    with zf:
        dirs = set()
        for info in zf.infolist():
            parts = _clean_parts(member_name(info))
            if not parts:
                continue
            if strip:
                if parts[0] != strip:
                    continue
                parts = parts[1:]
                if not parts:
                    continue
            target = os.path.join(root, *parts)
            if _same_path(target, root):
                continue
            dirs.update(os.path.dirname(os.path.join(root, *parts[:k]))
                        for k in range(1, len(parts) + 1))
            if info.is_dir():
                dirs.add(target)
            elif (os.path.isfile(target) and os.path.getsize(target) == info.file_size
                  and not edited_since(target, op)):
                os.remove(target)
    for d in sorted(dirs | {root}, key=len, reverse=True):  # 深い順に、空なら消す
        try:
            os.rmdir(d)
        except OSError:
            pass
    if log_cb:
        left = os.path.isdir(root)
        log_cb(f"[Undo] 展開を取り消しました: {os.path.basename(root)}"
               + ("（追加・変更されたファイルは残しました）" if left else ""))
    return True
