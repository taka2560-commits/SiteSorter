# -*- coding: utf-8 -*-
"""画面の動き: 1つの時計で全部を進める（設定の「動き」が切なら、動かさずに終わりの形にする）"""
import time

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid


class Clock(QObject):
    """run() で頼まれた動きを約60分の1秒ごとに進める。動きが無い間は止まっている"""

    def __init__(self):
        super().__init__()
        self.on = True
        self._items = {}    # (持ち主, 名前) -> (開始, 長さ, 描く関数, 終わったら, 繰り返すか)
        self._timer = None  # QApplication ができてから作る

    @staticmethod
    def now() -> float:
        return time.perf_counter() * 1000

    def set_on(self, on: bool) -> None:
        self.on = bool(on)
        if not self.on:  # 動いている途中の物は、終わりの形にしてから止める
            for key, (_s, _ms, fn, done, loop) in list(self._items.items()):
                self._items.pop(key, None)
                if isValid(key[0]):
                    self._finish(fn, done, loop)

    def run(self, owner, name: str, ms: float, fn, delay=0, done=None, loop=False) -> None:
        """fn(0→1) を ms かけて呼ぶ。同じ持ち主・名前の動きは置き換える。

        owner: 動かす部品。途中で消えたら（画面を閉じた等）動きも捨てる
        loop: stop() するまで繰り返す
        """
        key = (owner, name)
        self._items.pop(key, None)
        if not self.on:
            self._finish(fn, done, loop)
            return
        fn(0.0)
        self._items[key] = (self.now() + delay, ms, fn, done, loop)
        if self._timer is None:
            self._timer = QTimer(QApplication.instance())
            self._timer.setTimerType(Qt.PreciseTimer)
            self._timer.setInterval(16)
            self._timer.timeout.connect(self.step)
        if not self._timer.isActive():
            self._timer.start()

    def stop(self, owner, name: str) -> None:
        self._items.pop((owner, name), None)

    @staticmethod
    def _finish(fn, done, loop):
        fn(0.0 if loop else 1.0)
        if done and not loop:
            done()

    def step(self) -> None:
        now = self.now()
        for key, item in list(self._items.items()):
            if self._items.get(key) is not item:
                continue  # この回の途中で置き換えられた・止められた
            start, ms, fn, done, loop = item
            t = (now - start) / ms
            if not isValid(key[0]):
                del self._items[key]
            elif t < 0:
                continue
            elif t < 1 or loop:
                try:
                    fn(t % 1.0)
                except Exception:
                    self._items.pop(key, None)  # 残すと、同じ例外を1秒に60回出し続ける
                    raise
            else:
                del self._items[key]
                self._finish(fn, done, False)
        if not self._items:
            self._timer.stop()


fx = Clock()


def out(t: float) -> float:
    """速く始まり、ゆっくり止まる"""
    return 1 - (1 - t) ** 3


def keys(t: float, *points) -> float:
    """(時点, 値) を順に通る。行きすぎて戻る動きに使う"""
    for (a, x), (b, y) in zip(points, points[1:]):
        if t <= b:
            return x + (y - x) * out((t - a) / (b - a))
    return points[-1][1]
