# -*- coding: utf-8 -*-
"""テーマ定義（3種切替: earth=アース / night=ナイト / onair=深夜放送）

深夜放送だけは見た目の指定（QSS）に加えて、ui/parts.py・ui/zone_skin.py の部品が
自分で描く。ほかの2つでは、それらの部品も普通の部品として表示される。
"""
import os

from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication

from config import resource_path

THEMES = {
    "earth": {
        "label": "アース",
        "primary": "#31658F", "secondary": "#246169", "accent": "#F5993D",
        "bg": "#222629", "surface": "#2B3036", "surface2": "#262B2F",
        "log_bg": "#1B1F22", "border": "#3A4046",
        "text": "#EFF2F5", "muted": "#9AA4AD",
        "primary_hi": "#3A77A8", "head_text": "#7FB4D9",
        "sec_text": "#7FCBD4", "disabled": "#5A636B",
        "ok": "#6FCF97", "ng": "#F0705A",
    },
    "night": {
        "label": "ナイト",
        "primary": "#1F74C1", "secondary": "#183095", "accent": "#F5CD3D",
        "bg": "#181B1E", "surface": "#24292E", "surface2": "#1F2428",
        "log_bg": "#121518", "border": "#30363D",
        "text": "#E0E5EA", "muted": "#8B949E",
        "primary_hi": "#2B86D9", "head_text": "#7FB0E0",
        "sec_text": "#9DB3F0", "disabled": "#586069",
        "ok": "#6FCF97", "ng": "#F0705A",
    },
    "onair": {
        "label": "深夜放送",
        "primary": "#4C4C4C", "secondary": "#616161", "accent": "#FF9F05",
        "bg": "#0A0A0A", "surface": "#161616", "surface2": "#1E1E1E",
        "log_bg": "#050505", "border": "#3C3C3C",
        "text": "#FFFFFF", "muted": "#C4C4C4",
        "primary_hi": "#5A5A5A", "head_text": "#E0E0E0",
        "sec_text": "#FFFFFF", "disabled": "#7A7A7A",
        "ok": "#00FF01", "ng": "#F0340F",
    },
}

# 深夜放送の決まった色。黄は「いま選んでいる物・押すべき物」だけに使う
YELLOW, INK, RING, CYAN, GREEN = "#FFFF00", "#111111", "#616161", "#78FEFF", "#00FF01"

CURRENT = "earth"
COLORS = dict(THEMES["earth"])  # 参照保持のため中身を入れ替える


def set_theme(name: str) -> None:
    global CURRENT
    if name in THEMES:
        CURRENT = name
    COLORS.clear()
    COLORS.update(THEMES[CURRENT])
    if is_onair():
        _load_fonts()


def is_onair() -> bool:
    return CURRENT == "onair"


# ---------- 深夜放送の書体（assets/fonts に同梱。無ければ Windows の書体で表示する） ----------
_FALLBACK = ["Yu Gothic UI", "Meiryo UI", "sans-serif"]
_FONT_FILES = {500: "MPLUS1-500.ttf", 700: "MPLUS1-700.ttf", 900: "MPLUS1-900.ttf",
               "num": "Anton.ttf"}
_families = {}  # 太さ（num=大きい数字・英字）-> 書体名。環境で名前の付き方が違うので、読み込んだ結果を使う


def _load_fonts() -> None:
    if _families or QGuiApplication.instance() is None:
        return
    for key, name in _FONT_FILES.items():
        try:
            with open(resource_path(os.path.join("assets", "fonts", name)), "rb") as f:
                # ファイルのまま渡すと、EXE の展開先を終了時に消せなくなるおそれがある
                fid = QFontDatabase.addApplicationFontFromData(f.read())
        except OSError:
            continue
        found = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        if found:
            _families[key] = found[0]


def font(px: float, weight: int = 900, italic: bool = False, num: bool = False) -> QFont:
    """深夜放送の書体。num=True は大きい数字・英字用"""
    fam = _families.get("num" if num else weight)
    f = QFont()
    f.setFamilies(([fam] if fam else []) + _FALLBACK)
    f.setPixelSize(max(1, round(px)))
    f.setWeight(QFont.Normal if num else QFont.Weight(weight))
    f.setItalic(italic)
    return f


_QSS = """
QWidget {{
    background: {bg}; color: {text};
    font-family: "Yu Gothic UI", "Meiryo UI", sans-serif; font-size: 13px;
}}
QLabel {{ background: transparent; }}
QLineEdit, QListWidget, QTreeWidget, QTableWidget, QComboBox, QPlainTextEdit {{
    background: {surface}; border: 1px solid {border}; border-radius: 6px;
    padding: 4px 6px; selection-background-color: {primary};
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {surface}; border: 1px solid {border};
    selection-background-color: {primary};
}}
QTableWidget {{ alternate-background-color: {surface2}; gridline-color: {border}; }}
QHeaderView::section {{
    background: {surface}; color: {head_text}; border: none;
    border-bottom: 1px solid {border}; padding: 4px 8px; font-weight: bold;
}}
QTableCornerButton::section {{ background: {surface}; border: none; }}
QTabWidget::pane {{ border: 1px solid {border}; border-radius: 6px; }}
QTabBar::tab {{
    background: {surface}; color: {muted}; padding: 6px 18px;
    border-top-left-radius: 6px; border-top-right-radius: 6px;
}}
QTabBar::tab:selected {{ background: {primary}; color: {text}; }}
QPushButton {{
    background: transparent; border: 1px solid {secondary}; border-radius: 6px;
    color: {sec_text}; padding: 7px 14px;
}}
QPushButton:hover {{ background: {secondary}; color: {text}; }}
QPushButton:disabled {{ border-color: {border}; color: {disabled}; }}
QPushButton#primary {{
    background: {primary}; border: none; color: {text}; font-weight: bold;
}}
QPushButton#primary:hover {{ background: {primary_hi}; }}
QPushButton#primary:disabled {{ background: {surface}; color: {disabled}; }}
QProgressBar {{
    background: {surface}; border: none; border-radius: 5px;
    min-height: 18px; text-align: center; color: {text}; font-size: 11px;
}}
QProgressBar::chunk {{ background: {accent}; border-radius: 5px; }}
QPlainTextEdit#log {{
    background: {log_bg}; border: 1px solid {border}; border-radius: 6px;
    color: {muted}; font-family: Consolas, monospace; font-size: 12px;
}}
QMenu {{ background: {surface}; border: 1px solid {border}; }}
QMenu::item {{ padding: 6px 20px; }}
QMenu::item:selected {{ background: {primary}; }}
QScrollBar:vertical {{ background: {bg}; width: 10px; }}
QScrollBar::handle:vertical {{ background: {border}; border-radius: 5px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QListWidget#nav {{
    background: {surface}; border: none; border-radius: 0;
    font-size: 14px; padding: 8px 0;
}}
QListWidget#nav::item {{ padding: 12px 18px; border-left: 3px solid transparent; }}
QListWidget#nav::item:selected {{
    background: {bg}; border-left: 3px solid {accent}; color: {text};
}}
QFrame#dropframe {{
    background: {surface}; border: 2px dashed {secondary}; border-radius: 12px;
}}
QFrame#dropframe[hot="true"] {{ border: 2px dashed {accent}; background: {surface2}; }}
QFrame#dropframe:disabled {{ border: 2px dashed {border}; }}
QTreeWidget::item {{ padding: 4px 0; }}
QTreeWidget::item:selected {{ background: {primary}; color: {text}; }}
QFrame#guide {{
    background: {surface}; border: 1px solid {border}; border-radius: 12px;
}}
QFrame#updatebar {{ background: {surface}; border-top: 2px solid {accent}; }}
QLabel#guidetitle {{ font-size: 18px; font-weight: bold; }}
QLabel#capwarn {{ color: {accent}; font-weight: bold; }}
QMessageBox QLabel {{ color: {text}; }}
"""


_QSS_ONAIR = """
QWidget {{
    background: {bg}; color: {text};
    font-family: {f700}; font-size: 13px; font-weight: 700;
}}
QLabel {{ background: transparent; }}
QToolTip {{ background: {surface}; color: {text}; border: 1px solid {ring}; }}
QSpinBox {{ background: #111; }}
QComboBox, QLineEdit {{
    background: #111; border: 2px solid {ring}; border-radius: 15px;
    padding: 4px 14px; font-family: {f900}; font-weight: 900;
    selection-background-color: {yellow}; selection-color: {ink};
}}
QComboBox:hover, QLineEdit:focus {{ border-color: {yellow}; }}
QComboBox:focus {{ border-color: {cyan}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background: {primary}; border: 2px solid {bg}; outline: 0;
    selection-background-color: {yellow}; selection-color: {ink};
}}
QPlainTextEdit {{
    background: #111; border: 2px solid {ring}; border-radius: 12px; padding: 4px 8px;
    selection-background-color: {yellow}; selection-color: {ink};
}}
QListWidget, QTreeWidget, QTableWidget {{
    background: #323232; border: 3px solid #585858; border-radius: 16px;
    padding: 5px 8px; outline: 0; gridline-color: #4C4C4C;
    selection-background-color: {yellow}; selection-color: {ink};
    alternate-background-color: #262626;
}}
QListWidget::item {{ padding: 3px 4px; }}
QListWidget::item:selected {{ background: {yellow}; color: {ink}; }}
QTreeWidget::item {{ padding: 5px 10px; border: none; background: transparent; }}
QTreeWidget::item:selected {{ background: transparent; color: {ink}; }}
QTreeWidget::branch {{ background: transparent; }}
QHeaderView, QHeaderView::section {{
    background: #323232; color: {head_text}; border: none; padding: 3px 12px;
    font-family: {f900}; font-weight: 900;
}}
QHeaderView::section:vertical {{ padding: 3px 4px; }}
QTableCornerButton::section {{ background: #323232; border: none; }}
QTabWidget::pane {{ border: 2px solid {ring}; border-radius: 12px; }}
QTabBar::tab {{
    background: #3E3E3E; color: {text}; padding: 7px 18px; margin-right: 4px;
    border-top-left-radius: 10px; border-top-right-radius: 10px;
    font-family: {f900}; font-weight: 900;
}}
QTabBar::tab:selected {{ background: {yellow}; color: {ink}; }}
QPushButton {{
    background: #0E0E0E; border: 2px solid {ring}; border-radius: 15px;
    color: {text}; padding: 6px 16px;
    font-family: {f900}; font-weight: 900; font-style: italic;
}}
QPushButton:hover, QPushButton:default {{ border-color: {yellow}; }}
QPushButton:focus {{ border-color: {cyan}; }}
QPushButton:pressed {{ background: {yellow}; color: {ink}; }}
QPushButton:disabled {{ border-color: #3A3A3A; color: {disabled}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator, QListWidget::indicator {{
    width: 14px; height: 14px; border-radius: 9px; background: #111; border: 2px solid #9A9A9A;
}}
QCheckBox::indicator:checked, QListWidget::indicator:checked {{
    background: {yellow}; border-color: {ink};
}}
QPlainTextEdit#log {{
    background: {log_bg}; border: 2px solid #3A3A3A; border-radius: 14px;
    color: {muted}; padding: 6px 10px;
    font-family: {f500}; font-size: 12px; font-weight: 500;
}}
QMenu {{ background: {surface}; border: 2px solid {ring}; }}
QMenu::item {{ padding: 6px 20px; }}
QMenu::item:selected {{ background: {yellow}; color: {ink}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #8A8A8A; border-radius: 5px; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QListWidget#nav {{ background: #0C0C0C; border: none; border-radius: 0; padding: 8px 0; }}
QListWidget#nav::item {{ min-height: 44px; }}
QFrame#dropframe {{
    background: #101010; border: 2px dashed #7A7A7A; border-radius: 20px;
}}
QFrame#dropframe[hot="true"] {{ background: {yellow}; border: 2px solid #FFF; }}
QFrame#dropframe[hot="true"] QLabel {{ color: {ink}; }}
QFrame#dropframe:disabled {{ border: 2px dashed {border}; }}
QFrame#guide {{ background: {surface}; border: 2px solid {ring}; border-radius: 20px; }}
QFrame#updatebar {{ background: {surface}; border-top: 3px solid {yellow}; }}
QLabel#guidetitle {{ font-family: {f900}; font-size: 20px; font-weight: 900; }}
QLabel#parttitle {{ font-family: {f900}; font-size: 16px; font-weight: 900; }}
QLabel#capwarn {{ color: {accent}; }}
"""


def qss() -> str:
    if not is_onair():
        return _QSS.format(**COLORS)

    def fam(weight):
        return ", ".join(f'"{n}"' for n in
                         [*filter(None, [_families.get(weight)]), *_FALLBACK[:-1]]) + ", sans-serif"
    return _QSS_ONAIR.format(**COLORS, yellow=YELLOW, ink=INK, ring=RING, cyan=CYAN,
                             f500=fam(500), f700=fam(700), f900=fam(900))


def _rgba(hexcolor: str, alpha: int) -> str:
    h = hexcolor.lstrip("#")
    return (f"rgba({int(h[0:2], 16)}, {int(h[2:4], 16)}, "
            f"{int(h[4:6], 16)}, {alpha})")


# 深夜放送のドロップゾーンの字（板と字は ZonePanel が描くので背景は出さない）。
# QLabel 全体を対象にすると、ツールチップの背景まで透明になる
ZONE_LABEL = "ZoneLabel { background: transparent; border: none; font-size: 11px; }"


def drop_idle() -> str:
    """ドロップゾーン通常時（高透過 約0.4）"""
    if is_onair():
        return "QWidget#zone { background: transparent; border: none; } " + ZONE_LABEL
    return (
        "QWidget#zone {{ background: {bg}; border: 2px dashed {bd};"
        " border-radius: 16px; }}"
        " QLabel {{ color: {tx}; font-size: 13px; background: transparent; }}"
    ).format(bg=_rgba(COLORS["bg"], 100), bd=_rgba(COLORS["head_text"], 170),
             tx=COLORS["text"])


def drop_active() -> str:
    """ドラッグ中（不透明度0.85・アクセント色で明示）"""
    if is_onair():
        return drop_idle()
    return (
        "QWidget#zone {{ background: {bg}; border: 2px dashed #FFFFFF;"
        " border-radius: 16px; }}"
        " QLabel {{ color: {tx}; font-size: 13px; font-weight: bold;"
        " background: transparent; }}"
    ).format(bg=_rgba(COLORS["accent"], 217), tx=COLORS["bg"])


# v1互換（旧コードからの参照用）
QSS = qss()
DROP_IDLE = drop_idle()
DROP_ACTIVE = drop_active()
