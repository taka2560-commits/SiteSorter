# -*- coding: utf-8 -*-
"""操作履歴 v2: 操作単位で記録、直近50回の処理（バッチ）を保持。バッチ単位Undo対応。

op種別: move（src←dstへ戻す） / copy（dstを削除） / copy_dual（dst,dst2を削除）
       / extract（zip の展開を取り消す） / create（作ったファイルを削除・フォルダは空なら削除）
旧形式（バッチの入れ子配列）は読み込み時に自動移行。
"""
import json
import os

from config import _backup_broken, write_json_atomic

MAX_BATCHES = 50   # 残す処理（バッチ）の数
MAX_OPS = 10000    # 操作の総数の目安（history.json の肥大防止）。超えたら古い処理から丸ごと外す


def _trim(ops: list) -> list:
    """古い処理から外す。処理の途中では切らない（一部だけ元に戻らないファイルが出るため）。

    いちばん新しい処理は、操作が MAX_OPS を超えていても丸ごと残す。
    """
    sizes, last = {}, {}
    for i, o in enumerate(ops):
        b = o.get("batch")
        sizes[b] = sizes.get(b, 0) + 1
        last[b] = i
    keep, total = set(), 0
    for b in sorted(last, key=last.get, reverse=True)[:MAX_BATCHES]:
        total += sizes[b]
        if keep and total > MAX_OPS:
            break
        keep.add(b)
    return [o for o in ops if o.get("batch") in keep]


def _offline_drives(ops: list) -> set:
    """操作のファイルがあるドライブ・共有フォルダのうち、今つながっていないもの"""
    drives = {os.path.splitdrive(str(o.get(k) or ""))[0]
              for o in ops for k in ("dst", "dst2")}
    return {d for d in drives if d and not os.path.exists(d + os.sep)}


class History:
    def __init__(self, path: str, on_error=None):
        self.path = path
        self.on_error = on_error  # 保存できなかったときの通知先（メッセージを受け取る関数）
        self.ops = self._load()

    def _load(self) -> list:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except OSError:
            return []
        except ValueError:  # 破損。次の保存で上書きされる前に控えを残す
            _backup_broken(self.path)
            return []
        if not isinstance(data, list):
            return []
        if data and isinstance(data[0], list):  # 旧形式: [[{src,dst,time},..],..]
            ops = []
            for i, batch in enumerate(data):
                for m in batch:
                    ops.append({"op": "move", "src": m.get("src"),
                                "dst": m.get("dst"), "time": m.get("time"),
                                "batch": f"legacy_{i}"})
            return _trim(ops)
        return _trim([o for o in data if isinstance(o, dict)])

    def _save(self) -> None:
        """保存できなくても例外にしない。

        ファイルの移動は済んでいるので、ここで止めると画面が処理中のまま固まる。
        履歴は手元（self.ops）に残っており、次に保存できたときにまとめて書かれる。
        """
        try:
            write_json_atomic(self.path, _trim(self.ops), indent=1)
        except OSError as e:
            if self.on_error:
                self.on_error(f"[注意] 履歴を保存できませんでした（アプリを終了するまでは"
                              f"元に戻せます。次の処理のときに保存し直します）: {e}")

    # ---------- 記録 ----------
    def record(self, ops: list) -> None:
        """1回の処理結果（操作リスト）を追記"""
        if ops:
            self.ops = _trim(self.ops + list(ops))
            self._save()

    def attach(self, ops: list) -> None:
        """後から完了した操作（zip の展開など）を、同じバッチの直後に記録する。

        途中に別の処理が記録されていても、1回の処理の操作が離れ離れにならないようにする
        （「直前の処理を元に戻す」で展開だけ・移動だけが戻るのを防ぐ）。
        """
        if not ops:
            return
        for op in ops:
            idx = max((i for i, o in enumerate(self.ops) if o.get("batch") == op.get("batch")),
                      default=None)
            if idx is None:
                self.ops.append(op)
            else:
                self.ops.insert(idx + 1, op)
        self.ops = _trim(self.ops)
        self._save()

    # ---------- 参照 ----------
    def can_undo(self) -> bool:
        return bool(self.ops)

    def recent(self) -> list:
        """履歴に残っている操作（古い順）"""
        return list(self.ops)

    def batches(self) -> list:
        """1回の処理（バッチ）ごとにまとめた履歴 → [(バッチID, [操作, ...]), ...] 新しい順"""
        groups = {}
        for op in self.ops:
            b = op.get("batch")
            ops = groups.pop(b, [])  # 入れ直して「最後の操作が新しい順」に並べる
            groups[b] = ops + [op]
        return list(reversed(list(groups.items())))

    def moved_on_by(self, batch):
        """このバッチで入れたファイルを、さらに動かした別のバッチのID（なければ None）。

        例: Inbox へ仮置き → 一括仕分け の後に仮置きだけを戻そうとした場合。
        先にその処理を戻さないと、移動先にファイルが無く履歴から外れてしまう。
        """
        def norm(p):
            return os.path.normcase(os.path.normpath(str(p)))
        mine = [o for o in self.ops if o.get("batch") == batch
                and o.get("op", "move") in ("move", "copy", "copy_dual")]
        offline = _offline_drives(mine)
        gone = {norm(o[k]) for o in mine for k in ("dst", "dst2")
                if o.get(k) and os.path.splitdrive(o[k])[0] not in offline
                and not os.path.exists(o[k])}
        if not gone:
            return None
        moved = set()  # gone とその親フォルダ（フォルダごと動かされた場合）
        for d in gone:
            while d not in moved:
                moved.add(d)
                d = os.path.dirname(d)
        for op in reversed(self.ops):
            if op.get("batch") == batch or op.get("op", "move") != "move" or not op.get("src"):
                continue
            if norm(op["src"]) in moved:
                return op.get("batch")
        return None

    # ---------- Undo ----------
    # 1操作のUndo結果: 戻せた / 戻す対象が無い（削除済み等） / 失敗（使用中等・再試行可）
    OK, GONE, FAILED = "ok", "gone", "failed"

    def _undo_op(self, op: dict, log_cb=None) -> str:
        from core.organizer import (_remove_file, edited_since, move_file, move_tree,
                                    unique_path)
        kind = op.get("op", "move")
        try:
            if kind == "move":
                if not os.path.exists(op["dst"]):
                    raise FileNotFoundError(op["dst"])
                if os.path.isdir(op["dst"]):
                    # フォルダは別ドライブでも戻せるよう専用の移動を使う
                    actual = move_tree(op["dst"], unique_path(op["src"], is_dir=True), log_cb)
                else:
                    actual = move_file(op["dst"], op["src"])
                if log_cb:
                    log_cb(f"[Undo] {os.path.basename(op['dst'])} → {actual}")
            elif kind in ("copy", "copy_dual"):
                targets = [op["dst"]] + ([op["dst2"]] if kind == "copy_dual" else [])
                edited = [t for t in targets if edited_since(t, op)]
                for t in targets:
                    if os.path.exists(t) and t not in edited:
                        _remove_file(t)
                if edited:  # コピーした後の作業を消さない
                    if log_cb:
                        for t in edited:
                            log_cb(f"[Undo不可] {os.path.basename(t)}: コピーの後に編集されているため"
                                   f"残しました（{t}）")
                    return self.GONE
                if log_cb:
                    log_cb(f"[Undo] コピー削除: {os.path.basename(op['dst'])}"
                           + ("（2箇所）" if kind == "copy_dual" else ""))
            elif kind == "extract":
                from core.unzip import undo_extract
                undo_extract(op, log_cb)
            elif kind == "create":
                p = op["dst"]
                if os.path.isdir(p):
                    try:
                        os.rmdir(p)  # 空のときだけ（中身を足していたら残す）
                        msg = f"[Undo] 作成したフォルダを削除: {os.path.basename(p)}"
                    except OSError:
                        msg = f"[Undo] {os.path.basename(p)}: 中にファイルがあるためフォルダは残しました"
                elif edited_since(p, op):  # 提出一覧に書き足した内容などを消さない
                    if log_cb:
                        log_cb(f"[Undo不可] {os.path.basename(p)}: 作成の後に編集されているため"
                               f"残しました（{p}）")
                    return self.GONE
                else:
                    if os.path.exists(p):
                        _remove_file(p)
                    msg = f"[Undo] 作成したファイルを削除: {os.path.basename(p)}"
                if log_cb:
                    log_cb(msg)
            else:
                return self.GONE
            return self.OK
        except Exception as e:  # 想定外の例外でも、取り出した操作を失わず履歴に戻す
            if kind == "move" and not os.path.exists(op.get("dst") or ""):
                # 移動先から消えている（削除・移動済み）→ 何度試しても戻せない
                if log_cb:
                    log_cb(f"[Undo不可] {os.path.basename(str(op.get('dst')))}: "
                           f"移動先にありません（削除・移動済み）")
                return self.GONE
            # 使用中・元のドライブが未接続など → ファイルは残っているので後で再試行できる
            if log_cb:
                log_cb(f"[Undo失敗] {os.path.basename(str(op.get('dst')))}: {e}"
                       "（履歴に残しました。使用中のファイルを閉じてから再度お試しください）")
            return self.FAILED

    def _undo_ops(self, targets: list, log_cb=None) -> int:
        """targets（self.ops から取り除き済み）を新しい順にUndo。

        失敗した操作は再試行できるよう元の順番で履歴の末尾に戻す。その操作に必要な物
        （展開の照合に使う zip・中身を消せなかったフォルダ）も、一緒に残して後で戻す。
        """
        def norm(p):
            return os.path.normcase(os.path.normpath(str(p or "")))
        count, failed = 0, []
        held = set()  # 展開を取り消せなかった zip（先に動かすと照合できず、取り消せなくなる）
        offline = _offline_drives(targets)
        for d in sorted(offline):
            if log_cb:
                log_cb(f"[Undo失敗] {d} に接続できません（履歴に残しました。"
                       "ドライブを接続してから再度お試しください）")
        for op in reversed(targets):
            if any(os.path.splitdrive(str(op.get(k) or ""))[0] in offline for k in ("dst", "dst2")):
                failed.append(op)
                continue
            kind = op.get("op", "move")
            if kind == "move" and norm(op.get("dst")) in held:
                failed.append(op)
                if log_cb:
                    log_cb(f"[Undo失敗] {os.path.basename(op['dst'])}: 展開したファイルを"
                           "消し終えていないため、まだ元の場所へ戻していません")
                continue
            if kind == "create" and failed and os.path.isdir(op.get("dst") or ""):
                failed.append(op)  # 中に戻せなかったファイルが残っている
                continue
            res = self._undo_op(op, log_cb)
            if res == self.OK:
                count += 1
            elif res == self.FAILED:
                failed.append(op)
                if kind == "extract":
                    held.add(norm(op.get("src")))
        self.ops = self.ops + list(reversed(failed))
        self._save()
        return count

    def undo_last(self, log_cb=None) -> int:
        """直近バッチ（同一batch IDの操作一式）をまとめてUndo"""
        if not self.ops:
            return 0
        last_batch = self.ops[-1].get("batch")
        targets = []
        while self.ops and self.ops[-1].get("batch") == last_batch:
            targets.insert(0, self.ops.pop())
        return self._undo_ops(targets, log_cb)

    def undo_batch(self, batch, log_cb=None) -> int:
        """指定バッチの操作一式をUndo（ドロップ直後の「元に戻す」用）。

        その後に別の処理が記録されていても、このバッチだけを戻す。
        既にUndo済み・履歴から押し出された場合は 0。
        """
        targets = [o for o in self.ops if o.get("batch") == batch]
        if not targets:
            return 0
        self.ops = [o for o in self.ops if o.get("batch") != batch]
        return self._undo_ops(targets, log_cb)

    def undo_one(self, log_cb=None) -> int:
        """直近1操作のみUndo"""
        if not self.ops:
            return 0
        return self._undo_ops([self.ops.pop()], log_cb)
