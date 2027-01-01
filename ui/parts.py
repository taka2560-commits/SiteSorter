# -*- coding: utf-8 -*-
"""自前で描く画面部品

- PillButton（戻せる残り時間）・ReplyButton（その場で返事）は全テーマで使う。
- ほかは「深夜放送」のときだけ自前で描き、アース・ナイトでは元の部品のまま表示する。
  テーマは起動中に切り替わるので、作るときではなく描くたびに theme.is_onair() を見る。
"""
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QBrush, QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen,
    QPixmap, QPolygonF, QTransform,
)
from PySide6.QtWidgets import (
    QAbstractButton, QCheckBox, QListWidget, QProgressBar, QPushButton,
    QTreeWidget, QWidget,
)

from ui import theme
from ui.fx import fx, keys, out
from ui.theme import CYAN, GREEN, INK, RING, YELLOW

SMOOTH = QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform


# ================= 絵の部品 =================
_mesh = None


def mesh() -> QBrush:
    """黒い板に敷く細かい点の網目"""
    global _mesh
    if _mesh is None:
        pm = QPixmap(4, 4)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2E2E2E"))
        p.drawEllipse(QPointF(1.5, 1.5), 1, 1)
        p.end()
        _mesh = QBrush(pm)
    return _mesh


def rounded(r: QRectF, rad: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(r, rad, rad)
    return path


def capsule(p, r: QRectF, base, ring=None, width=2.5, rad=None):
    """丸長の板（網目つき）と、内側に収まる縁"""
    rad = r.height() / 2 if rad is None else rad
    path = rounded(r, rad)
    p.fillPath(path, QColor(base))
    p.fillPath(path, mesh())
    if ring:
        h = width / 2
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(ring), width))
        p.drawRoundedRect(r.adjusted(h, h, -h, -h), rad - h, rad - h)


def slant(r: QRectF, k=.36, rad=7) -> QPainterPath:
    """斜めの板"""
    path = rounded(QRectF(-r.width() / 2, -r.height() / 2, r.width(), r.height()), rad)
    return QTransform().translate(r.center().x(), r.center().y()).shear(-k, 0).map(path)


def outlined(p, pos: QPointF, text: str, f, fill, width: float):
    """黒い縁取りの字（どんな色の上でも読める）"""
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)  # 線が重なる所を抜かない
    path.addText(pos, f, text)
    p.strokePath(path, QPen(QColor("#000"), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.fillPath(path, QColor(fill))


def tinted(icon, size: int, color, dpr: float) -> QPixmap:
    pm = icon.pixmap(QSize(size, size), dpr)
    p = QPainter(pm)
    p.setCompositionMode(QPainter.CompositionMode_SourceIn)
    p.fillRect(pm.rect(), QColor(color))
    p.end()
    return pm


def _by_keyboard(event) -> bool:
    """キーボードで来たときだけ水色の枠を出す（クリックのたびに光らせない）"""
    return event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason, Qt.ShortcutFocusReason)


# ================= ボタン =================
class FxButton(QPushButton):
    """押すとへこんで黄色が走り、離すと少し行きすぎて戻る（深夜放送）

    short: 窓が狭くて text が入らないときに代わりに出す字
    """

    def __init__(self, text="", parent=None, short=""):
        super().__init__(text, parent)
        self._short = short
        self._scale, self._angle, self._fill = 1.0, 0.0, 0.0
        self._kbd = False
        # 元の設定（Minimum）だと short の幅まで縮まない。ほかのテーマでは最小＝標準の幅なので変わらない
        pol = self.sizePolicy()
        pol.setHorizontalPolicy(pol.Policy.Preferred)
        self.setSizePolicy(pol)
        self.pressed.connect(self._press)
        self.released.connect(self._release)

    def _main(self) -> bool:
        return self.objectName() == "primary"

    def _font(self):
        return theme.font(16 if self._main() else 13, 900, italic=True)

    def _width_for(self, text: str) -> int:
        w = QFontMetrics(self._font()).horizontalAdvance(text)
        return w + (34 if not self.icon().isNull() else 12) + 22

    def sizeHint(self):
        if not theme.is_onair():
            return super().sizeHint()
        return QSize(self._width_for(self.text()), 38)

    def minimumSizeHint(self):
        if not theme.is_onair():
            return super().minimumSizeHint()
        return QSize(self._width_for(self._short or self.text()), 38)

    def _press(self):
        if not theme.is_onair():
            return
        s0 = self._scale

        def f(t):
            e = out(t)
            self._scale, self._angle, self._fill = s0 + (.94 - s0) * e, -1.2 * e, e
            self.update()
        fx.run(self, "push", 80, f)

    def _release(self):
        if not theme.is_onair():
            return

        def f(t):
            self._scale = keys(t, (0, .94), (.5, 1.04), (1, 1))
            self._angle = keys(t, (0, -1.2), (.5, .8), (1, 0))
            self._fill = 1 - out(max(0, t * 1.6 - .6))
            self.update()
        fx.run(self, "push", 240, f)

    def focusInEvent(self, e):
        self._kbd = _by_keyboard(e)
        super().focusInEvent(e)

    def _plate(self) -> QRectF:
        """ボタンの板の位置（行きすぎて膨らんでも切れないよう、少し内側）"""
        r = QRectF(self.rect())
        h = min(r.height() - 6, 46 if self._main() else 32)
        return QRectF(r.x() + 4, r.center().y() - h / 2, r.width() - 8, h)

    def paintEvent(self, e):
        if not theme.is_onair():
            super().paintEvent(e)
            return
        p = QPainter(self)
        p.setRenderHints(SMOOTH)
        main, on = self._main(), self.isEnabled()
        r = self._plate()
        c, h = r.center(), r.height()
        p.translate(c)
        p.scale(self._scale, self._scale)
        p.rotate(self._angle)
        p.translate(-c)
        ring = ("#3A3A3A" if not on else CYAN if self.hasFocus() and self._kbd
                else YELLOW if self.underMouse() or main and self.icon().isNull() else RING)
        capsule(p, r, "#0E0E0E" if on else "#141414", ring)
        if self._fill > .01 and on:
            p.save()
            p.setClipPath(rounded(r, h / 2))
            p.fillPath(slant(QRectF(r.x() - 20, r.y() - 2, (r.width() + 40) * self._fill, h + 4)),
                       QColor(YELLOW))
            p.restore()
        hot = self._fill > .5 and on  # 黄色が半分を越えたら字を黒にする
        x = r.x() + 5
        if not self.icon().isNull():
            d = h - 9
            disc = QRectF(x, c.y() - d / 2, d, d)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#262626" if not on else INK if hot
                              else YELLOW if main else "#4C4C4C"))
            p.drawEllipse(disc)
            i = int(d * .56)
            pm = tinted(self.icon(), i, "#666666" if not on else YELLOW if hot
                        else INK if main else "#FFFFFF", self.devicePixelRatioF())
            p.drawPixmap(QPointF(disc.center().x() - i / 2, disc.center().y() - i / 2), pm)
            x = disc.right() + 1
        f = self._font()
        p.setFont(f)
        p.setPen(QColor(theme.COLORS["disabled"] if not on else INK if hot else "#FFFFFF"))
        text = self.text()
        if self._short and self._width_for(text) > self.width():
            text = self._short
        # 大きいボタンは板の中央に。アイコンと重なる幅のときだけ、ほかと同じく残りの幅の中央に置く
        wide = main and QFontMetrics(f).horizontalAdvance(text) < 2 * (r.right() - 8 - x) - r.width()
        p.drawText(r if wide else QRectF(x, r.y(), r.right() - x - 6, h), Qt.AlignCenter, text)


class ReplyButton(FxButton):
    """その場で返事をするボタン（全テーマ）

    begin() で縁の線が回り、reply() で閉じて返事を出す。だめなら首を振る。
    """
    NG_TEXT = "失敗。もう一度"
    SHOW_MS = 1600  # 返事を出しておく時間

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._state, self._msg = "", ""   # "" / wait / ok / ng
        self._angle0, self._close, self._dx = 0.0, 0.0, 0.0
        self._clear_timer = QTimer(self)
        self._clear_timer.setSingleShot(True)
        self._clear_timer.timeout.connect(self._clear)

    def sizeHint(self):  # 返事の字が入る幅を先に取っておく（押すたびに幅が変わらないように）
        size = super().sizeHint()
        if theme.is_onair():
            return QSize(max(size.width(), self._width_for(self.NG_TEXT)), size.height())
        fm = self.fontMetrics()
        extra = fm.horizontalAdvance(self.NG_TEXT) - fm.horizontalAdvance(self.text())
        return QSize(size.width() + max(0, extra), size.height())

    def minimumSizeHint(self):
        return self.sizeHint()

    def begin(self, msg: str):
        """処理中にする（処理中なら字だけ替える）"""
        self._clear_timer.stop()
        self._msg = msg
        if self._state != "wait":
            self._state = "wait"

            def f(t):
                self._angle0 = t
                self.update()
            fx.run(self, "ring", 900, f, loop=True)
        self.update()

    def reply(self, ok: bool, msg: str = ""):
        """結果を出す（begin() していなければ何もしない）"""
        if self._state != "wait":
            return
        self._state, self._msg = ("ok", msg) if ok else ("ng", msg or self.NG_TEXT)

        def f(t):
            self._close = out(t)
            self._dx = 0 if ok else keys(t, (0, 0), (.2, -6), (.45, 5), (.7, -3), (1, 0))
            self.update()
        fx.run(self, "ring", 260, f)
        self._clear_timer.start(self.SHOW_MS)

    def _clear(self):
        self._state = ""
        self.update()

    def paintEvent(self, e):
        if not self._state:
            super().paintEvent(e)
            return
        p = QPainter(self)
        p.setRenderHints(SMOOTH)
        c, onair = theme.COLORS, theme.is_onair()
        r = self._plate() if onair else QRectF(self.rect())
        rad = r.height() / 2 if onair else 6
        r.translate(self._dx, 0)
        inner = r.adjusted(1.5, 1.5, -1.5, -1.5)
        if onair:
            capsule(p, r, "#0E0E0E", "#3A3A3A", 3)
        else:
            p.setPen(QPen(QColor(c["border"]), 1))
            p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), rad, rad)
        # 縁を 28% の長さの線が回り、返事で一周を閉じる
        path = rounded(inner, rad - 1.5)
        length = path.length() / 3  # 破線の長さは線の太さ（3）を1とする
        n = .28 if self._state == "wait" else .28 + .72 * self._close
        color = {"wait": YELLOW if onair else c["accent"], "ok": c["ok"], "ng": c["ng"]}
        pen = QPen(QColor(color[self._state]), 3, Qt.SolidLine, Qt.FlatCap)
        pen.setDashPattern([length * n, length * (1 - n) + .001])
        pen.setDashOffset(-self._angle0 * length)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setFont(theme.font(13, 900, italic=True) if onair else self.font())
        p.setPen(QColor(c["muted"] if self._state == "wait" else c["text"]))
        p.drawText(r, Qt.AlignCenter, self._msg)


class PillButton(QPushButton):
    """ドロップゾーンの「戻す」「開く」。timer があれば、残り時間を色の長さで見せる（全テーマ）"""

    def __init__(self, text: str, timer: QTimer = None, parent=None):
        super().__init__(text, parent)
        self._timer = timer
        self._tick = QTimer(self)
        self._tick.timeout.connect(self.update)

    def left(self) -> float:
        """残り時間の割合（1→0）。動きが「切」なら8段階で減らす"""
        t = self._timer
        if t is None or not t.isActive() or t.interval() <= 0:
            return 0.0
        k = max(0.0, min(1.0, t.remainingTime() / t.interval()))
        return k if fx.on else math.ceil(k * 8) / 8

    def showEvent(self, e):
        super().showEvent(e)
        if self._timer is not None:
            self._tick.start(60 if fx.on else 250)

    def hideEvent(self, e):
        self._tick.stop()
        super().hideEvent(e)

    def paintEvent(self, e):
        onair = theme.is_onair()
        if self._timer is None and not onair:
            super().paintEvent(e)
            return
        c = theme.COLORS
        p = QPainter(self)
        p.setRenderHints(SMOOTH)
        r = QRectF(self.rect())
        if onair:
            r.adjust(1, 0, -1, 0)
            rad, fill, inside = r.height() / 2, YELLOW, INK
            capsule(p, r, "#111111", YELLOW if self.underMouse() else RING, 2)
            p.setFont(theme.font(12, 900, italic=True))
            text = self.text().split()[-1]  # 記号は外す（板の形と字で分かる）
        else:
            rad, fill, inside = 6, c["accent"], c["bg"]
            p.setPen(QPen(QColor(c["accent"]), 1))
            p.setBrush(QColor(c["surface"]))
            p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), rad, rad)
            p.setFont(self.font())
            text = self.text()
        p.setPen(QColor(c["text"]))
        p.drawText(r, Qt.AlignCenter, text)
        k = self.left()
        if k > 0:
            p.setClipPath(rounded(r.adjusted(2, 2, -2, -2) if onair
                                  else r.adjusted(1, 1, -1, -1), rad - 1))
            part = QRectF(r.x(), r.y(), r.width() * k, r.height())
            p.setClipRect(part, Qt.IntersectClip)
            p.fillRect(part, QColor(fill))
            p.setPen(QColor(inside))
            p.drawText(r, Qt.AlignCenter, text)


class Rocker(QCheckBox):
    """傾く入切（深夜放送）。色だけに頼らず「入」「切」の字を必ず出す"""
    BOX = QSize(84, 36)

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._k = 0.0
        self._kbd = False
        self.toggled.connect(self._go)

    def _go(self, on: bool):
        a, b = self._k, float(on)
        if not theme.is_onair() or not self.isVisible():
            self._k = b
            return

        def f(t):
            self._k = a + (b - a) * keys(t, (0, 0), (.65, 1.12), (1, 1))
            self.update()
        fx.run(self, "rock", 200, f)

    def focusInEvent(self, e):
        self._kbd = _by_keyboard(e)
        super().focusInEvent(e)

    def sizeHint(self):
        if not theme.is_onair():
            return super().sizeHint()
        w = QFontMetrics(theme.font(13, 700)).horizontalAdvance(self.text())
        return QSize(self.BOX.width() + 12 + w + 4, self.BOX.height())

    def minimumSizeHint(self):
        return self.sizeHint() if theme.is_onair() else super().minimumSizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos) if theme.is_onair() else super().hitButton(pos)

    def paintEvent(self, e):
        if not theme.is_onair():
            super().paintEvent(e)
            return
        p = QPainter(self)
        p.setRenderHints(SMOOTH)
        w, h = self.BOX.width(), self.BOX.height()
        p.translate(0, (self.height() - h) / 2)
        p.setPen(QPen(QColor(CYAN if self.hasFocus() and self._kbd else RING), 2.5))
        p.setBrush(QColor("#000"))
        p.drawRoundedRect(QRectF(1.5, 1.5, w - 3, h - 3), 11, 11)
        half, lift = (w - 10) / 2, 5
        for i, (text, k) in enumerate((("入", self._k), ("切", 1 - self._k))):  # k=1 で沈む
            x, top, mid = 5 + i * half, 5 + lift * k, 5 + lift * .5
            a, b = (top, mid) if i == 0 else (mid, top)
            down = k > .5
            p.setPen(Qt.NoPen)
            p.setBrush(QColor((YELLOW if i == 0 else "#9A9A9A") if down else "#3A3A3A"))
            p.drawPolygon(QPolygonF([QPointF(x, a), QPointF(x + half, b),
                                     QPointF(x + half, h - 5), QPointF(x, h - 5)]))
            p.setPen(QColor(INK if down else "#C4C4C4"))
            p.setFont(theme.font(14, 900))
            p.drawText(QRectF(x, top, half, h - 5 - top), Qt.AlignCenter, text)
        p.setPen(QPen(QColor("#000"), 2))
        p.drawLine(QPointF(w / 2, 7), QPointF(w / 2, h - 6))
        p.setPen(QColor(theme.COLORS["text"]))
        p.setFont(theme.font(13, 700))
        p.drawText(QRectF(w + 12, 0, self.width() - w - 12, h),
                   Qt.AlignVCenter | Qt.AlignLeft, self.text())


class PushOption(QAbstractButton):
    """押すと、前に選んでいたのが跳ね上がる選択肢（1つだけ選べる。上下キーでも選べる）"""

    def __init__(self, name: str, note: str = "", parent=None):
        super().__init__(parent)
        self._note = note
        self._k = 0.0
        self._kbd = False
        self.setText(name)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover)
        self._note_w = QFontMetrics(theme.font(12, 700)).horizontalAdvance(note)
        name_w = QFontMetrics(theme.font(14, 900, italic=True)).horizontalAdvance(name)
        self.setMinimumSize(max(330, min(520, name_w + self._note_w + 64)), 46)
        self.toggled.connect(self._go)

    def _go(self, on: bool):
        def down(t):
            self._k = out(t)
            self.update()

        def up(t):
            self._k = keys(t, (0, 1), (.55, -.45), (1, 0))
            self.update()
        if not self.isVisible():
            self._k = float(on)
        elif on:
            fx.run(self, "push", 110, down)
        else:
            fx.run(self, "push", 230, up)

    def focusInEvent(self, e):
        self._kbd = _by_keyboard(e)
        super().focusInEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(SMOOTH)
        r = QRectF(2, 3, self.width() - 10, 36)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#000"))
        p.drawRoundedRect(r.translated(0, 5), 12, 12)
        face, down = r.translated(6 * max(0, self._k), 5 * self._k), self._k > .5
        p.setBrush(QColor(YELLOW if down else "#4C4C4C"))
        if self.hasFocus() and self._kbd or self.underMouse():
            p.setPen(QPen(QColor(CYAN if self.hasFocus() and self._kbd else "#9A9A9A"), 2))
        p.drawRoundedRect(face, 12, 12)
        p.setPen(QColor(INK if down else "#FFFFFF"))
        f = theme.font(14, 900, italic=True)
        p.setFont(f)
        p.drawText(face.adjusted(16, 0, 0, 0), Qt.AlignVCenter, QFontMetrics(f).elidedText(
            self.text(), Qt.ElideMiddle, int(face.width() - self._note_w - 46)))
        p.setPen(QColor("#333333" if down else "#C4C4C4"))
        p.setFont(theme.font(12, 700))
        p.drawText(face.adjusted(0, 0, -14, 0), Qt.AlignVCenter | Qt.AlignRight, self._note)


# ================= 一覧・メニュー・棒 =================
class PlateNav(QListWidget):
    """左の札: 黄色い板が、選んだ所へ滑る（深夜放送）"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._plate_y = None  # 板の位置（None なら選んでいる行の位置）
        self.currentRowChanged.connect(self._slide)

    def _row(self, i: int) -> QRectF:
        r = self.visualItemRect(self.item(i))
        return QRectF(0, r.y(), self.viewport().width(), r.height())

    def _slide(self, row: int):
        if row < 0 or not theme.is_onair() or not self.isVisible():
            self._plate_y = None
            return
        y1 = self._row(row).y()
        y0 = y1 if self._plate_y is None else self._plate_y

        def f(t):
            self._plate_y = y0 + (y1 - y0) * keys(t, (0, 0), (.75, 1.06), (1, 1))
            self.viewport().update()
        fx.run(self, "slide", 220, f)

    def changeEvent(self, e):
        if e.type() == e.Type.StyleChange:  # テーマで行の高さが変わる
            self._plate_y = None
        super().changeEvent(e)

    def paintEvent(self, e):
        if not theme.is_onair():
            super().paintEvent(e)
            return
        p = QPainter(self.viewport())
        p.setRenderHints(SMOOTH)
        full = QRectF(self.viewport().rect())
        p.fillRect(full, QColor("#0C0C0C"))
        p.fillRect(full, mesh())
        p.fillRect(QRectF(full.right() - 2, 0, 3, full.height()), QColor("#333333"))
        row = self.currentRow()
        if row >= 0:
            r = self._row(row)
            if self._plate_y is None:
                self._plate_y = r.y()
            p.fillPath(slant(QRectF(8, self._plate_y + 5, r.width() - 18, r.height() - 10), .2, 8),
                       QColor(YELLOW))
        for i in range(self.count()):
            r = self._row(i)
            on = i == row and abs(self._plate_y - r.y()) < r.height() * .5
            color = QColor(INK if on else "#FFFFFF")
            icon = self.item(i).icon()
            if not icon.isNull():
                p.drawPixmap(QPointF(22, r.center().y() - 10),
                             tinted(icon, 20, color, self.devicePixelRatioF()))
            p.setPen(color)
            p.setFont(theme.font(14.5, 900, italic=True))
            p.drawText(r.adjusted(50, 0, -6, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       self.item(i).text())


class CapsuleTree(QTreeWidget):
    """一覧の行を黒い丸長にし、選んだ行だけ黄色にする（深夜放送）。表の中は動かさない"""

    def drawRow(self, p, option, index):
        if theme.is_onair():
            r = QRectF(option.rect).adjusted(2, 1.5, -2, -1.5)
            on = self.selectionModel().isSelected(index)
            path = rounded(r, r.height() / 2)
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.fillPath(path, QColor(YELLOW if on else "#000000"))
            p.setClipPath(path)  # 選んだ行の左端が、丸長の外まで四角く塗られるのを防ぐ
            super().drawRow(p, option, index)
            p.restore()
            return
        super().drawRow(p, option, index)

    def drawBranches(self, p, rect, index):
        if not theme.is_onair():
            super().drawBranches(p, rect, index)
            return
        if not self.model().hasChildren(index):
            return
        # 開け閉めの三角
        c = QPointF(rect.right() - 7, rect.center().y() + 1)
        pts = ((-5, -3), (5, -3), (0, 4)) if self.isExpanded(index) else ((-3, -5), (4, 0), (-3, 5))
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(INK if self.selectionModel().isSelected(index) else YELLOW))
        p.drawPolygon(QPolygonF([c + QPointF(x, y) for x, y in pts]))
        p.restore()


class ArrowBar(QProgressBar):
    """進みは緑の矢、容量（gauge=True）は緑→黄→赤の色で見せる（深夜放送）"""

    def __init__(self, gauge=False, parent=None):
        super().__init__(parent)
        self._gauge = gauge

    def paintEvent(self, e):
        if not theme.is_onair():
            super().paintEvent(e)
            return
        p = QPainter(self)
        p.setRenderHints(SMOOTH)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        rad = r.height() / 2
        capsule(p, r, "#000000", RING, 2)
        span = max(1, self.maximum() - self.minimum())
        w = (r.width() - 6) * max(0, self.value() - self.minimum()) / span
        p.save()
        p.setClipPath(rounded(r.adjusted(3, 3, -3, -3), rad - 3))
        bar = QRectF(r.x() + 3, r.y(), w, r.height())
        if self._gauge:
            g = QLinearGradient(r.left(), 0, r.right(), 0)
            for at, color in ((0, "#00FF55"), (.35, "#9FFF37"), (.62, "#FDFF00"),
                              (.84, "#FF9A1E"), (1, "#FF4A2E")):
                g.setColorAt(at, QColor(color))
            p.fillRect(bar, g)
        elif w > 0:
            p.fillRect(bar, QColor(GREEN))
            p.setClipRect(bar, Qt.IntersectClip)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#01B803"))
            x, h = r.x() - 8, r.height()
            while x < bar.right():
                p.drawPolygon(QPolygonF([QPointF(x + a, r.y() + b * h) for a, b in
                                         ((0, 0), (9, 0), (16, .5), (9, 1), (0, 1), (7, .5))]))
                x += 22
        p.restore()
        f = theme.font(11.5, 700)
        fm = QFontMetrics(f)
        text = fm.elidedText(self.text(), Qt.ElideRight, int(r.width() - 24))
        outlined(p, QPointF(r.center().x() - fm.horizontalAdvance(text) / 2,
                            r.center().y() + (fm.ascent() - fm.descent()) / 2),
                 text, f, "#FFFFFF", 3.5)


# ================= 控え =================
class Slip(QWidget):
    """控えが口から1行ずつ印字される。lines: [(左の字, 右の字), ...] 先頭は見出し"""
    LINE, PAD, SLOT = 24, 22, 20

    def __init__(self, lines, parent=None):
        super().__init__(parent)
        self._lines = list(lines)
        self._n = float(len(self._lines))  # 出てきた行数
        self.setFixedSize(340, self.SLOT + self.LINE * len(self._lines) + self.PAD + 6)

    def start(self):
        total = len(self._lines)

        def f(t):
            self._n = t * total
            self.update()
        fx.run(self, "print", 90 * total, f)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHints(SMOOTH)
        w, total = self.width(), len(self._lines)
        full = self.LINE * total + self.PAD
        step = total if self._n >= total else int(self._n) + out(self._n % 1)  # 1行ずつ進む
        y0 = self.SLOT + full * step / total - full
        p.save()
        p.setClipRect(QRectF(0, self.SLOT, w, self.height()))
        left, right = 22, w - 22
        paper = [QPointF(left, y0), QPointF(right, y0)]
        n = (right - left) // 8  # 下の端はギザギザに切れている
        paper += [QPointF(right - (right - left) * i / n, y0 + full - 5 * (i % 2))
                  for i in range(n + 1)]
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#F4F1E6"))
        p.drawPolygon(QPolygonF(paper))
        p.setPen(QColor(INK))
        for i, (a, b) in enumerate(self._lines):
            r = QRectF(left + 14, y0 + 10 + self.LINE * i, right - left - 28, self.LINE)
            f = theme.font(13 if i else 15, 700 if i else 900)
            fm = QFontMetrics(f)
            p.setFont(f)
            p.drawText(r, Qt.AlignVCenter | Qt.AlignRight, b)
            p.drawText(r, Qt.AlignVCenter,
                       fm.elidedText(a, Qt.ElideMiddle, int(r.width() - fm.horizontalAdvance(b) - 10)))
        p.restore()
        capsule(p, QRectF(6, 4, w - 12, 20), "#4C4C4C", RING, 2)
        p.fillPath(rounded(QRectF(16, 12, w - 32, 7), 3.5), QColor("#000"))


# ================= 画面の上にかぶせる幕 =================
class Stage(QWidget):
    """親の上にかぶせて動きだけを描く（クリックは下へ通す。描くのは一度に1つ）"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self._draw, self._t = None, 0.0
        self._hold = QTimer(self)  # 動きが「切」のとき、字を出しておく時間
        self._hold.setSingleShot(True)
        self._hold.timeout.connect(self.stop)
        self.hide()

    def stop(self):
        fx.stop(self, "play")
        self._hold.stop()
        self._draw = None
        self.hide()

    def _cover(self, draw):
        self.stop()
        self._draw = draw
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()

    def _play(self, ms, draw, done=None):
        self._cover(draw)

        def f(t):
            self._t = t
            self.update()

        def end():
            self.stop()
            if done:
                done()
        fx.run(self, "play", ms, f, done=end)

    def paintEvent(self, _e):
        if self._draw is None:
            return
        p = QPainter(self)
        p.setRenderHints(SMOOTH)
        self._draw(p, self._t)

    def switch_page(self, before: QPixmap, name: str, back: bool):
        """矢羽の帯が走り、通ったところから次の画面が出る。before: 前の画面の絵"""
        w, h = self.parentWidget().width(), self.parentWidget().height()
        band, d = w * .42, h * .16

        def flip(p):
            p.translate(w, 0)
            p.scale(-1, 1)

        def draw(p, t):
            e = t * t * (3 - 2 * t)
            x = w + d - (w + band * 3 + d * 2) * e  # 先頭の帯の左はし
            p.save()
            if back:
                flip(p)
            p.save()  # まだ帯が来ていない所は前の画面のまま
            p.setClipRect(QRectF(0, 0, max(0, min(w, x + d + 2)), h))
            if back:
                flip(p)
            p.drawPixmap(0, 0, before)
            p.restore()
            p.setPen(Qt.NoPen)
            for i, color in enumerate((YELLOW, "#A3A300", "#3A3A00")):
                a = x + i * band
                p.setBrush(QColor(color))
                p.drawPolygon(QPolygonF([
                    QPointF(a + d, 0), QPointF(a + d + band + 1, 0), QPointF(a + band + 1, h / 2),
                    QPointF(a + d + band + 1, h), QPointF(a + d, h), QPointF(a, h / 2)]))
            p.restore()
            k, q = keys(t, (0, 0), (.25, 1)), max(0, (t - .72) / .28)  # 画面名の帯: 出る・消える
            p.setClipRect(QRectF(w * q, 0, w * k - w * q, h) if back
                          else QRectF(w * (1 - k), 0, w * k - w * q, h))
            p.fillRect(QRectF(0, h / 2 - 20, w, 40), QColor("#0A0A0A"))
            p.setFont(theme.font(19, 900, italic=True))
            p.setPen(QColor("#FFFFFF"))
            slide = (40 - 80 * t) * (-1 if back else 1)
            p.drawText(QRectF(slide, h / 2 - 20, w, 40), Qt.AlignCenter, name)
        self._play(420, draw)

    def fly(self, rows, back=False, done=None):
        """行が黄色く光って飛んでいく（back=True は戻ってくる）。rows: [(位置, 行の絵), ...]"""
        ms, gap = 300, min(45, 260 / len(rows))
        total = ms + gap * (len(rows) - 1)

        def draw(p, t):
            for i, (rect, pm) in enumerate(rows):
                u = max(0.0, min(1.0, (t * total - i * gap) / ms))
                u = 1 - u if back else u
                r = QRectF(rect)
                if back and u > 0:  # 戻ってくるまで、下にある本物の行を隠しておく
                    p.fillRect(r, QColor("#323232"))
                if u >= 1:
                    continue
                v = max(0, (u - .3) / .7) ** 2
                p.save()
                p.translate(v * r.width() * 1.1, 0)
                if u < .3:  # 黄色になりきったら元の字は描かない
                    p.drawPixmap(rect.topLeft(), pm)
                p.setOpacity(min(1, u / .3) * (1 - v * .6))
                p.fillPath(rounded(r, r.height() / 2), QColor(YELLOW))
                p.setPen(QColor(INK))
                p.setFont(theme.font(13, 900, italic=True))
                p.drawText(r.adjusted(18, 0, 0, 0), Qt.AlignVCenter, "◀◀◀" if back else "▶▶▶")
                p.restore()
        self._play(total, draw, done)

    def word(self, text: str, sub: str):
        """終わりの大きな字。動きが「切」でも、動かさずに同じ時間だけ出す"""
        ms = 900
        area = QRectF(self.parentWidget().rect())
        f = theme.font(min(118, area.height() * .55), num=True)
        fm = QFontMetrics(f)
        w, cap = fm.horizontalAdvance(text), fm.capHeight()
        g = QLinearGradient(-w / 2, 0, w / 2, 0)
        g.setColorAt(0, QColor("#FF7A00"))
        g.setColorAt(1, QColor("#FFE500"))

        def draw(p, t):
            still = not fx.on
            x = 0 if still else keys(t, (0, 60), (.18, 0), (.75, -8), (1, -40))
            squash = 1 if still or t < .8 else 1 - (t - .8) / .2 * .85
            op = 1 if still or t < .85 else max(0, 1 - (t - .85) / .15)
            p.setOpacity(.8 * op * (1 if still else min(1, t / .1)))
            p.fillPath(rounded(area, 16), QColor("#000"))
            p.setOpacity(op)
            p.translate(area.center().x() + x, area.center().y())
            p.shear(-.22, 0)
            p.scale(1, squash)
            path = QPainterPath()
            path.setFillRule(Qt.WindingFill)
            path.addText(QPointF(-w / 2, cap / 2 - 14), f, text)
            p.fillPath(path, QBrush(QColor("#FFFFFF")) if t < .1 and not still else QBrush(g))
            p.setFont(theme.font(18, 900, italic=True))
            p.setPen(QColor("#FFFFFF"))
            p.drawText(QRectF(-area.width() / 2, cap / 2 - 6, area.width(), 32), Qt.AlignCenter, sub)
        if fx.on:
            self._play(ms, draw)
        else:
            self._cover(draw)
            self._hold.start(ms)
