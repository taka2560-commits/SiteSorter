# -*- coding: utf-8 -*-
"""自動更新: GitHub Releases の latest.json を見て、新しい EXE を取得し差し替える。

確認・取得は別スレッド、差し替えはアプリの終了直前（main.py）に行う。
EXE（PyInstaller）で動いているときだけ働く。失敗してもアプリの動作には影響しない。
"""
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import urllib.request

from PySide6.QtCore import QObject, QTimer, Signal

from config import DATA_DIR, write_json_atomic
from version import VERSION

RELEASES_URL = "https://github.com/taka2560-commits/SiteSorter/releases"
EXE_NAME = "SiteSorter.exe"
UPDATE_DIR = os.path.join(DATA_DIR, "update")
APPLIED_PATH = os.path.join(UPDATE_DIR, "applied.json")  # 最後に差し替えた版
FIRST_CHECK_MS = 10 * 1000
INTERVAL_MS = 6 * 60 * 60 * 1000
RETRY_MS = 15 * 60 * 1000          # 確認に失敗したとき、次に試すまで
TIMEOUT = 20                       # 通信が止まったとみなす秒数
MAX_MANIFEST = 64 * 1024
MAX_EXE = 500 * 1024 * 1024
CHUNK = 256 * 1024

_VERSION_RE = re.compile(r"\d{1,5}\.\d{1,5}\.\d{1,5}")


class UpdateError(Exception):
    """更新できない理由（画面にそのまま出す）"""


def parse_version(text) -> tuple:
    if not isinstance(text, str) or not _VERSION_RE.fullmatch(text):
        raise UpdateError("版の番号を読み取れません")
    return tuple(int(n) for n in text.split("."))


def _ssl_context() -> ssl.SSLContext:
    """証明書の確認方法。Windows の証明書に加えて、同梱の certifi でも確認する。

    Windows はルート証明書を必要になってから取り込むため、Windows の証明書だけだと
    GitHub への接続が PC や接続先によって CERTIFICATE_VERIFY_FAILED になる。
    Windows の証明書も使うのは、社内の通信検査（独自の証明書）がある環境のため。
    """
    ctx = ssl.create_default_context()
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN  # Python 3.13 以降の既定と同じ
    try:
        import certifi
        ctx.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass  # ソースから起動していて未導入なら Windows の証明書だけで確認する
    return ctx


def _open(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "SiteSorter",
                                               "Cache-Control": "no-cache"})
    res = urllib.request.urlopen(req, timeout=TIMEOUT, context=_ssl_context())
    if url.startswith("https:") and not res.geturl().startswith("https:"):
        res.close()
        raise UpdateError("暗号化されていない配布元に転送されました")
    return res


def fetch_latest(base_url: str = RELEASES_URL) -> dict:
    """最新版の案内状 {version, file, size, sha512} を読む（内容が不正なら UpdateError）"""
    with _open(f"{base_url}/latest/download/latest.json") as res:
        raw = res.read(MAX_MANIFEST + 1)
    try:
        if len(raw) > MAX_MANIFEST:
            raise ValueError
        info = json.loads(raw.decode("utf-8"))
        ok = (info["file"] == EXE_NAME and type(info["size"]) is int
              and 0 < info["size"] <= MAX_EXE
              and re.fullmatch(r"[0-9a-f]{128}", info["sha512"]))
    except (ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise UpdateError("更新情報の内容が正しくありません")
    parse_version(info["version"])
    return info


def verify(path: str, info: dict) -> bool:
    """サイズと sha512 が案内状と一致するか"""
    try:
        if os.path.getsize(path) != info["size"]:
            return False
        h = hashlib.sha512()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
    except OSError:
        return False
    return h.hexdigest() == info["sha512"]


def download(info: dict, dest_dir: str = None, base_url: str = RELEASES_URL,
             progress_cb=None) -> str:
    """EXE を取得して照合し、保存先を返す。取得済みならそのまま使う"""
    dest_dir = dest_dir or UPDATE_DIR
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, f"SiteSorter-{info['version']}.exe")
    if verify(path, info):
        return path
    if shutil.disk_usage(dest_dir).free < info["size"] * 2:
        raise UpdateError("空き容量が足りません")
    part = path + ".part"
    try:
        # latest ではなく版を指定して取る（確認と取得の間に次の版が出ても食い違わない）
        with _open(f"{base_url}/download/v{info['version']}/{EXE_NAME}") as res, \
                open(part, "wb") as f:
            done = 0
            while chunk := res.read(CHUNK):
                done += len(chunk)
                if done > info["size"]:
                    break
                f.write(chunk)
                if progress_cb:
                    progress_cb(done * 100 // info["size"])
        if not verify(part, info):
            raise UpdateError("取得したファイルが壊れています（次の確認時に取り直します）")
        os.replace(part, path)
    finally:
        _remove(part)
    return path


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def can_replace(exe: str) -> bool:
    """EXE のあるフォルダに書き込めるか（Program Files などは不可）"""
    probe = exe + ".new"
    try:
        with open(probe, "wb"):
            pass
        os.remove(probe)
        return True
    except OSError:
        return False


def replace_exe(staged: str, exe: str, info: dict) -> None:
    """実行中の EXE を新しい版に差し替える。失敗したら元の EXE に戻して例外を出す。

    Windows は実行中の EXE を上書きできないが改名はできる。先に同じフォルダへ
    コピーし終えてから改名するので、EXE が無い時間はほぼ生じない。
    """
    new, old = exe + ".new", exe + ".old"
    try:
        shutil.copyfile(staged, new)
        if not verify(new, info):
            raise UpdateError("更新ファイルが壊れています")
        if os.path.exists(old):
            os.remove(old)
        os.rename(exe, old)
        try:
            os.rename(new, exe)
        except OSError:
            os.rename(old, exe)
            raise
    finally:
        _remove(new)


def relaunch(exe: str) -> None:
    env = dict(os.environ)
    # 差し替え前の EXE の展開先を新しい EXE が使い回さないようにする（PyInstaller）
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen([exe], env=env, cwd=os.path.dirname(exe), close_fds=True)


def cleanup(exe: str, update_dir: str = None) -> None:
    """前回の更新で残った古い EXE と、もう使わない取得済みファイルを消す"""
    _remove(exe + ".old")
    update_dir = update_dir or UPDATE_DIR
    try:
        names = os.listdir(update_dir)
    except OSError:
        return
    for name in names:
        m = re.fullmatch(r"SiteSorter-(.+)\.exe", name)
        try:
            stale = name.endswith(".part") or (
                m and parse_version(m.group(1)) <= parse_version(VERSION))
        except UpdateError:
            continue
        if stale:
            _remove(os.path.join(update_dir, name))


def rolled_back_from() -> str:
    """差し替えたのに今それより古い版で動いているなら、その版（手動で前の版に戻した）。なければ空"""
    try:
        with open(APPLIED_PATH, encoding="utf-8") as f:
            ver = json.load(f)["version"]
        if parse_version(ver) > parse_version(VERSION):
            return ver
    except FileNotFoundError:
        return ""
    except (OSError, ValueError, KeyError, TypeError, UpdateError):
        pass
    _remove(APPLIED_PATH)
    return ""


class Updater(QObject):
    """確認の予定・状態の管理。changed で画面に知らせる。

    state: off（対象外） / idle / checking / downloading / latest / ready / skipped / manual / error
    """
    changed = Signal()
    _result = Signal(str, str, object)  # 別スレッド → GUI スレッド

    def __init__(self, parent=None, exe: str = None, base_url: str = RELEASES_URL):
        super().__init__(parent)
        if exe is None and getattr(sys, "frozen", False) and os.name == "nt":
            exe = sys.executable
        self.exe = exe
        self.base_url = base_url
        self.state = "idle" if exe else "off"
        self.text = "" if exe else "開発中の起動のため、更新は確認しません"
        self.ready = None        # 適用できる更新 (取得済みファイル, 案内状)
        self.restart = False     # 差し替えたあと起動し直すか
        self._busy = False
        self._skip = ""          # 手動で前の版に戻したため、自動では入れない版
        self._manual = False
        self._result.connect(self._on_result)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check)
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self.check)

    def start(self):
        if self.exe:
            QTimer.singleShot(FIRST_CHECK_MS, self._first_check)
            self._timer.start(INTERVAL_MS)

    def _first_check(self):
        cleanup(self.exe)  # 起動直後は更新前の EXE がまだ終了しきっていないことがある
        self._skip = rolled_back_from()
        self.check()

    def check(self, manual: bool = False):
        """manual: 画面の「更新を確認」から（前の版に戻していても取得する）"""
        if not self.exe or self._busy:
            return
        self._retry.stop()
        self._busy = True
        self._manual = manual
        self._set("checking", "更新を確認しています…")
        # 通信中でもアプリをすぐ終了できるよう daemon スレッドにする
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        last = -1

        def progress(v):
            nonlocal last
            if v != last:
                last = v
                self._emit("downloading", f"v{info['version']} を取得しています… {v}%")
        try:
            info = fetch_latest(self.base_url)
            ver = info["version"]
            if parse_version(ver) <= parse_version(VERSION):
                self._emit("latest", "最新版です")
            elif ver == self._skip and not self._manual:
                self._emit("skipped", f"v{ver} から前の版に戻したため、自動では更新しません。"
                                      "入れ直すには「更新を確認」を押してください")
            elif not can_replace(self.exe):
                self._emit("manual", f"v{ver} があります。EXE のあるフォルダに書き込めないため、"
                                     "手動で入れ替えてください")
            else:
                path = download(info, base_url=self.base_url, progress_cb=progress)
                self._emit("ready", f"v{ver} の準備ができました", (path, info))
        except UpdateError as e:
            self._emit("error", f"更新できませんでした: {e}")
        except Exception as e:  # オフライン・配布元の不調など
            self._emit("error", f"更新を確認できませんでした: {e}")

    def _emit(self, state, text, ready=None):
        try:
            self._result.emit(state, text, ready)
        except RuntimeError:
            pass  # アプリの終了と重なった

    def _on_result(self, state, text, ready):
        if state != "downloading":
            self._busy = False
        if state == "error":  # 一時的な通信の失敗で、次の確認まで6時間待たない
            self._retry.start(RETRY_MS)
        if ready:
            self.ready = ready
            if ready[1]["version"] == self._skip:
                self._skip = ""  # 手動で入れ直すことにした版。次の自動確認で断らない
        elif state == "latest":
            self.ready = None    # 準備済みの版が取り下げられた → 適用しない
        elif self.ready and state in ("error", "manual"):
            # 確認に失敗しても、取得済みの更新はそのまま適用できる
            state, text = "ready", f"v{self.ready[1]['version']} の準備ができました"
        self._set(state, text)

    def _set(self, state, text):
        self.state, self.text = state, text
        self.changed.emit()

    def apply(self) -> str:
        """取得済みの更新を適用する（アプリの終了直前に呼ぶ）。失敗した理由を返す（成功は空）"""
        if not self.ready:
            return ""
        path, info = self.ready
        try:
            replace_exe(path, self.exe, info)
        except (OSError, UpdateError) as e:
            return str(e)
        try:
            write_json_atomic(APPLIED_PATH, {"version": info["version"]})
        except OSError:
            pass  # 覚えられなくても更新自体は済んでいる
        return ""
