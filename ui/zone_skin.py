# -*- coding: utf-8 -*-
"""ドロップゾーンの板。「深夜放送」のときだけ、枠・矢の流れ・結果の札を自分で描く

アース・ナイトでは何も描かず、QSS の板とラベルがそのまま見える。
文字の元はどのテーマでも DropZone のラベルで、ここでは同じ内容を描き直すだけ。
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QLabel, QWidget

from ui import theme
from ui.fx import fx, keys, out
from ui.parts import SMOOTH, capsule, outlined, rounded, slant
from ui.theme import CYAN, INK, RING, YELLOW

MODE = {None: "仕分け", "submit": "提出", "receive": "受領"}
MAX_LINES = 4  # 結果の札に出す行数（入りきらない分はツールチップで見られる）


def pick_lines(lines: list) -> list:
    """結果の札に出す行を選ぶ。入りきらないときも「⚠」の行（未処理など）は必ず残す"""
    warn = [s for s in lines if s.startswith("⚠")]
    rest = [s for s in lines if not s.startswith("⚠")]
    return (rest[:max(1, MAX_LINES - len(warn))] + warn)[:MAX_LINES]


class ZoneLabel(QLabel):
    """板の上の字。「深夜放送」では ZonePanel が描き直すので、自分では描かない"""

    def paintEvent(self, e):
        if not theme.is_onair():
            super().paintEvent(e)


class ZonePanel(QWidget):
    def __init__(self, zone):
        super().__init__(zone)
        self.zone = zone
        self.setObjectName("zone")
        self.setAttribute(Qt.WA_StyledBackground)  # QSS の背景・枠線を描かせる（アース・ナイト）
        self.result = None     # 結果の札: (件数, 提出/受領/空, [行, ...])
        self._drag = False     # ファイルを重ねているか
        self._belt = 1.0       # 狙っている枠に落ちてくる黄色い帯
        self._flow = 0.0       # 矢の流れ
        self._lock = None      # 狙いを囲む四隅の枠の位置
        self._squash = 1.0
        self._stamp = 1.0

    # ---------- 動き（DropZone から呼ばれる） ----------
    def _run(self, name, ms, attr, curve, **kw):
        def f(t):
            setattr(self, attr, curve(t))
            self.update()
        fx.run(self, name, ms, f, **kw)

    def aim(self, mode):
        """ドラッグ中に、狙っている枠が変わった（最初に重なったときも）"""
        if not theme.is_onair():
            return
        if not self._drag:
            self._drag = True
            self._run("flow", 700, "_flow", lambda t: t, loop=True)
        to = self._target(mode)
        start = self._lock or QRectF(-6, -6, self.width() + 12, self.height() + 12)

        def lock(t):
            k = keys(t, (0, 0), (.7, 1.05), (1, 1))
            return QRectF(*(a + (b - a) * k for a, b in zip(start.getRect(), to.getRect())))
        self._run("lock", 200, "_lock", lock)
        self._run("belt", 160, "_belt", out)

    def release(self, dropped=False):
        """ファイルが離れた・落とされた"""
        for name in ("flow", "lock", "belt"):
            fx.stop(self, name)
        self._drag, self._lock = False, None
        if dropped and theme.is_onair():
            self._run("squash", 260, "_squash",
                      lambda t: keys(t, (0, .9), (.5, 1.04), (1, 1)))
        self.update()

    def stamp(self):
        """件数の札を押す"""
        if theme.is_onair():
            self._run("stamp", 300, "_stamp", lambda t: t)

    # ---------- 位置 ----------
    def _box(self, mode) -> QRectF:
        box = self.zone.box_submit if mode == "submit" else self.zone.box_receive
        return QRectF(box.geometry()).adjusted(5, 2, -5, -2)

    def _target(self, mode) -> QRectF:
        if mode:
            return self._box(mode).adjusted(-4, -4, 4, 4)
        return QRectF(7, 7, self.width() - 14, self.zone.box_submit.y() - 11)

    # ---------- 描画 ----------
    def paintEvent(self, e):
        if not theme.is_onair():
            super().paintEvent(e)
            return
        z, w, h = self.zone, self.width(), self.height()
        p = QPainter(self)
        p.setRenderHints(SMOOTH)
        c = QPointF(w / 2, h / 2)
        p.translate(c)
        p.scale(.97 * self._squash, .97 * self._squash)  # 行きすぎて膨らんでも窓から切れない
        p.translate(-c)
        p.setOpacity(1 if self._drag or self.result else .86)
        capsule(p, QRectF(1, 1, w - 2, h - 2), "#0A0A0A", YELLOW if self._drag else RING, 3, 20)
        p.setOpacity(1)

        buttons = 28 if not z.btn_undo.isHidden() else 0
        top = QRectF(9, 9, w - 18, z.box_submit.y() - 15 - buttons)
        if self._drag:
            self._paint_drag(p, top)
        elif self.result:
            self._paint_result(p, top)
        else:
            self._paint_message(p, top)

        for mode in ("submit", "receive"):
            r, on = self._box(mode), self._drag and z._hover == mode
            path = slant(r, .2, 9)
            p.fillPath(path, QColor("#3E3E3E"))
            if on:
                p.save()
                p.setClipPath(path)
                p.fillRect(QRectF(r.x() - 9, r.y() - r.height() * (1 - self._belt),
                                  r.width() + 18, r.height()), QColor(YELLOW))
                p.restore()
            p.setPen(QColor(INK if on else "#FFFFFF"))
            p.setFont(theme.font(15, 900, italic=True))
            p.drawText(r, Qt.AlignCenter, MODE[mode])

        p.setPen(QColor(theme.COLORS["muted"]))
        p.setFont(theme.font(10.5, 700))
        g = QRectF(z.site_label.geometry())
        p.drawText(g, Qt.AlignCenter, QFontMetrics(p.font()).elidedText(
            z.site_label.text(), Qt.ElideRight, int(g.width())))
        if self._lock:
            self._paint_lock(p, self._lock)

    def _paint_drag(self, p, top):
        """矢が下へ流れ、狙っていれば黄色い帯が落ちてくる"""
        on = self.zone._hover is None
        p.save()
        p.setClipPath(rounded(top, 13))
        p.fillRect(top, QColor("#1A1A1A"))
        if on:
            p.fillRect(top.translated(0, -top.height() * (1 - self._belt)), QColor(YELLOW))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#D6D600" if on else "#2C2C2C"))
        x0, x1, x2 = top.left(), top.center().x(), top.right()
        y = top.y() - 44 + self._flow * 44
        while y < top.bottom():
            p.drawPolygon(QPolygonF([QPointF(x0, y), QPointF(x1, y + 26), QPointF(x2, y),
                                     QPointF(x2, y + 20), QPointF(x1, y + 46), QPointF(x0, y + 20)]))
            y += 44
        p.restore()
        p.setPen(QColor(INK if on else "#FFFFFF"))
        p.setFont(theme.font(22, 900, italic=True))
        p.drawText(top, Qt.AlignCenter, "離して\n" + MODE[self.zone._hover])

    def _paint_result(self, p, top):
        """件数の札と、入った先・注意の行"""
        count, mode, lines = self.result
        lines = pick_lines(lines)
        small = len(lines) > 2
        px, head, step = (30, 38, 17) if small else (44, 60, 22)

        t = self._stamp
        num, unit = theme.font(px, num=True), theme.font(px * .4, 900, italic=True)
        n_w = QFontMetrics(num).horizontalAdvance(str(count))
        u_text = f"件 {mode}".strip()
        total = n_w + 4 + QFontMetrics(unit).horizontalAdvance(u_text)
        s = keys(t, (0, 2.6), (.55, .92), (.78, 1.06), (1, 1)) * min(1, (top.width() - 8) / total)
        cap = QFontMetrics(num).capHeight()
        p.save()
        p.setOpacity(min(1, t / .3))
        p.translate(top.center().x(), top.y() + head / 2)
        p.rotate(-6 + 14 * max(0, 1 - t / .55))
        p.scale(s, s)
        outlined(p, QPointF(-total / 2, cap / 2), str(count), num, YELLOW, 8)
        outlined(p, QPointF(-total / 2 + n_w + 4, cap / 2 - 2), u_text, unit, "#FFFFFF", 6)
        p.restore()

        k = out(max(0, min(1, t * 1.6 - .6)))  # 札のあとから行が入ってくる
        p.save()
        p.setOpacity(k)
        f = theme.font(10.5, 700)
        fm = QFontMetrics(f)
        p.setFont(f)
        for i, line in enumerate(lines):
            bad = line.startswith("⚠")
            r = QRectF(top.x() + 24 * (1 - k), top.y() + head + 2 + step * i, top.width(), step - 2)
            p.fillPath(rounded(r, r.height() / 2), QColor(theme.COLORS["accent"] if bad else "#000000"))
            p.setPen(QColor(INK if bad else "#FFFFFF"))
            p.drawText(r, Qt.AlignCenter, fm.elidedText(
                line.lstrip("→＋📦⚠ "), Qt.ElideMiddle, int(r.width() - 12)))
        p.restore()

    def _paint_message(self, p, top):
        """待機中・処理中・注意などの短い案内（丸い印＋字）"""
        mark, *lines = self.zone.label.text().split("\n")
        if len(mark) > 2:  # 印の無い文
            lines = [mark, *lines]
            mark = "⚠" if "⚠" in "".join(lines) else ""
        d, y = (46, 18) if len(lines) < 3 else (32, 8)
        disc = QRectF(top.center().x() - d / 2, top.y() + y, d, d)
        m = disc.center()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.COLORS["accent"] if mark == "⚠" else YELLOW))
        p.drawEllipse(disc)
        if mark == "📥":
            s = d / 46
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(INK), 6 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(m + QPointF(0, -11) * s, m + QPointF(0, 10) * s)
            p.drawPolyline(QPolygonF([m + QPointF(-9, 2) * s, m + QPointF(0, 11) * s,
                                      m + QPointF(9, 2) * s]))
            lines = ["ここにドロップ", "で仕分け"]
        else:
            p.setPen(QColor(INK))
            p.setFont(theme.font(d * .56, 900))
            p.drawText(disc, Qt.AlignCenter, {"⚠": "!", "↶": "◀"}.get(mark, "…"))
        lines = [s.lstrip("⚠ ") for s in lines]
        px = 14
        while px > 10 and max(QFontMetrics(theme.font(px, 900, italic=True)).horizontalAdvance(s)
                              for s in lines or [""]) > top.width():
            px -= 1
        p.setPen(QColor("#FFFFFF"))
        p.setFont(theme.font(px, 900, italic=True))
        p.drawText(QRectF(top.x(), disc.bottom() + 6, top.width(), top.bottom() - disc.bottom() - 6),
                   Qt.AlignHCenter | Qt.AlignTop, "\n".join(lines))

    @staticmethod
    def _paint_lock(p, r):
        """狙いを囲む四隅の枠"""
        n = 15
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(CYAN), 3.5, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
        for x, y, a, b in ((r.left(), r.top(), 1, 1), (r.right(), r.top(), -1, 1),
                           (r.right(), r.bottom(), -1, -1), (r.left(), r.bottom(), 1, -1)):
            p.drawPolyline(QPolygonF([QPointF(x + a * n, y), QPointF(x, y), QPointF(x, y + b * n)]))
