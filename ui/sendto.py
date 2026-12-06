# -*- coding: utf-8 -*-
"""エクスプローラの右クリック「送る」連携

- 「送る」メニューのショートカットは SiteSorter を `--sendto <mode> ファイル…` で起動する
- 既に起動していれば、2つ目の起動はファイル一覧をローカル接続で1つ目へ渡して終わる
  （二重起動はしない）。受け取った側はドロップと同じ流れで処理する
"""
import base64
import getpass
import hashlib
import json
import os
import subprocess
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

MODES = {"normal": None, "submit": "submit", "receive": "receive"}
SENDTO_ENTRIES = [  # (ショートカット名, mode)
    ("SiteSorter で仕分け", "normal"),
    ("SiteSorter で提出（10・11へコピー）", "submit"),
    ("SiteSorter で受領（12へ保管）", "receive"),
]
MAX_PAYLOAD = 4 * 1024 * 1024  # 受け取るデータの上限（不正・巨大な送信で固まらないように）


def server_name() -> str:
    """ユーザーごとの接続名（同じPCの別ユーザーのSiteSorterとは混ざらない）"""
    try:
        user = getpass.getuser()
    except Exception:
        user = os.environ.get("USERNAME", "") or os.environ.get("USER", "")
    return "SiteSorter-" + hashlib.sha1(user.encode("utf-8")).hexdigest()[:12]


def parse_args(argv: list):
    """`--sendto <mode> パス…` → (toggle, [パス…])。指定が無ければ (None, None)"""
    if "--sendto" not in argv:
        return None, None
    i = argv.index("--sendto")
    mode = argv[i + 1] if i + 1 < len(argv) else "normal"
    if mode not in MODES:
        return None, None
    return MODES[mode], [a for a in argv[i + 2:] if a]


def send_to_running(toggle, paths: list, timeout_ms: int = 3000) -> bool:
    """起動中の SiteSorter にファイル一覧を渡す。渡せたら True"""
    sock = QLocalSocket()
    sock.connectToServer(server_name())
    if not sock.waitForConnected(timeout_ms):
        return False
    data = json.dumps({"toggle": toggle, "paths": list(paths)}, ensure_ascii=False)
    sock.write(data.encode("utf-8"))
    ok = sock.waitForBytesWritten(timeout_ms)
    sock.disconnectFromServer()
    if sock.state() != QLocalSocket.UnconnectedState:
        sock.waitForDisconnected(timeout_ms)
    return ok


def decode_payload(raw: bytes):
    """受け取ったデータ → (toggle, [パス…])。形式が不正なら None"""
    if len(raw) > MAX_PAYLOAD:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    toggle, paths = data.get("toggle"), data.get("paths")
    if toggle not in MODES.values() or not isinstance(paths, list):
        return None
    paths = [p for p in paths if isinstance(p, str) and p]
    return (toggle, paths) if paths else None


class SendToServer(QObject):
    """2つ目の起動から届くファイル一覧を受け取る"""
    received = Signal(object, list)  # (toggle, paths)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)  # 同じユーザーのみ
        self.server.newConnection.connect(self._on_connection)
        self._buffers = {}

    def listen(self) -> bool:
        name = server_name()
        QLocalServer.removeServer(name)  # 前回異常終了したときの残骸を消す（ロック取得済みの前提）
        return self.server.listen(name)

    def _on_connection(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            self._buffers[sock] = bytearray()
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(lambda s=sock: self._done(s))
            if sock.state() == QLocalSocket.UnconnectedState:
                self._done(sock)  # 送り手がもう切断していた（切断の通知を受け損ねないように）

    def _read(self, sock):
        buf = self._buffers.get(sock)
        if buf is None:
            return
        buf += bytes(sock.readAll())
        if len(buf) > MAX_PAYLOAD:
            self._buffers.pop(sock, None)
            sock.abort()

    def _done(self, sock):
        buf = self._buffers.pop(sock, None)
        if buf is not None:
            buf += bytes(sock.readAll())
            payload = decode_payload(bytes(buf))
            if payload:
                self.received.emit(*payload)
        sock.deleteLater()


# ---------- 「送る」メニューへの登録（Windows） ----------
def sendto_dir() -> str:
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "SendTo")


def launch_target():
    """ショートカットから起動するプログラムと、前に付ける引数"""
    if getattr(sys, "frozen", False):  # EXE
        return sys.executable, ""
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw  # 黒い画面を出さない
    main = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
    return exe, f'"{main}"'


def _ps_quote(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def shortcut_script(folder: str, target: str, prefix_args: str, icon: str = "") -> str:
    """「送る」用ショートカット3つを作る PowerShell スクリプト"""
    lines = ["$ws = New-Object -ComObject WScript.Shell"]
    for title, mode in SENDTO_ENTRIES:
        lnk = os.path.join(folder, title + ".lnk")
        args = (prefix_args + " " if prefix_args else "") + f"--sendto {mode}"
        lines += [
            f"$s = $ws.CreateShortcut({_ps_quote(lnk)})",
            f"$s.TargetPath = {_ps_quote(target)}",
            f"$s.Arguments = {_ps_quote(args)}",
            f"$s.WorkingDirectory = {_ps_quote(os.path.dirname(target))}",
        ]
        if icon:
            lines.append(f"$s.IconLocation = {_ps_quote(icon)}")
        lines.append("$s.Save()")
    return "\n".join(lines)


def install_sendto(icon: str = "") -> list:
    """「送る」メニューにショートカットを作る（Windows専用）。作ったパスの一覧を返す"""
    if os.name != "nt":
        raise OSError("「送る」メニューは Windows のみ対応です")
    folder = sendto_dir()
    if not os.path.isdir(folder):
        raise OSError(f"「送る」フォルダが見つかりません: {folder}")
    target, prefix = launch_target()
    script = shortcut_script(folder, target, prefix, icon)
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")  # 日本語パスを壊さない
    res = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-EncodedCommand", encoded],
        capture_output=True, text=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    made = [os.path.join(folder, t + ".lnk") for t, _ in SENDTO_ENTRIES]
    if res.returncode != 0 or not all(os.path.exists(p) for p in made):
        raise OSError("ショートカットを作れませんでした: " + (res.stderr or "").strip()[:300])
    return made


def uninstall_sendto() -> int:
    """「送る」メニューから SiteSorter のショートカットを外す。消した数を返す"""
    n = 0
    for title, _ in SENDTO_ENTRIES:
        p = os.path.join(sendto_dir(), title + ".lnk")
        if os.path.exists(p):
            os.remove(p)
            n += 1
    return n
