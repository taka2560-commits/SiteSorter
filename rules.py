# -*- coding: utf-8 -*-
"""仕分けルール定義 v2（rules.json: 拡張子＋キーワード辞書。GUIから編集可能）"""
import json
import os
import re
import unicodedata

from config import _backup_broken, RULES_PATH as _CONFIG_RULES_PATH, write_json_atomic

RULES_PATH = _CONFIG_RULES_PATH  # %APPDATA%\SiteSorter\rules.json

_MAX_JSON_SIZE = 10 * 1024 * 1024  # 10MB

INBOX = "00_Inbox"
WORK_DIR = "10_図面_作業用"
SUBMIT_DIR = "11_図面_提出済"      # 聖域（提出トグル専用）
RECEIVE_DIR = "12_社外受領データ"  # 原本保管
DRAWING_PDF_DIR = "13_図面_PDF"    # 図面PDF専用
OTHERS = "90_その他"
ARCHIVE = "99_Archive_旧データ"
PROJECT_FOLDER = "21_3Dスキャン/02_プロジェクトデータ"

# 図面PDF判定用キーワード（ファイル名にこれらを含むPDFは13_図面_PDFへ）
DRAWING_PDF_KEYWORDS = ["図面", "図"]

DEFAULT = {
    "folders": {
        WORK_DIR: [".dwg", ".dxf", ".lsp"],
        DRAWING_PDF_DIR: [".pdf"],
        "20_測量データ": [".sim", ".sima", ".csv"],
        "21_3Dスキャン/01_RAWデータ_FLS": [".fls"],
        PROJECT_FOLDER: [],
        "21_3Dスキャン/03_エクスポート点群": [".e57", ".las", ".xyz", ".pts"],
        "30_現場写真": [".jpg", ".jpeg", ".png"],
        "40_報告書・書類": [".xlsx", ".docx"],
    },
    "keywords": {
        DRAWING_PDF_DIR: list(DRAWING_PDF_KEYWORDS),
        RECEIVE_DIR: ["支給", "参考", "元図", "貸与データ"],
        "20_測量データ": ["座標", "観測", "水準", "トラバース", "野帳", "手簿", "網平均"],
        "40_報告書・書類": ["報告書", "計算書", "打合せ", "議事録", "台帳", "計画書", "安全"],
    },
    "project_exts": [],
}

FOLDERS = {}
KEYWORDS = {}
PROJECT_EXTS = []
# 学習ルール: 確認画面での選択を覚えたもの [{"keyword", "ext", "folder"}, ...]
# キーワード辞書より優先（確認になった＝辞書では決まらなかったファイル用）
LEARNED = []
# 学習ルールの移動先にできないフォルダ（Inbox・聖域・アーカイブ）
_NOT_LEARNABLE = {INBOX, SUBMIT_DIR, ARCHIVE}
LEARN_MIN_LEN = 2  # 学習ルールのキーワードの最短文字数（1文字だと多くのファイルに一致する）
RULES = {}  # v1互換エイリアス（= FOLDERS）


def _as_list(v):
    """手編集の rules.json で "報告書" のように文字列1つが書かれても1語として扱う
    （そのまま回すと1文字ずつのキーワードになり、ほぼ全ファイルが一致してしまう）"""
    if isinstance(v, str):
        return v.replace(",", " ").split()
    return v if isinstance(v, (list, tuple, set)) else []


def _norm_exts(exts):
    out = set()
    for e in exts:
        e = str(e).lower().strip()
        if e and not e.startswith("."):
            e = "." + e
        if len(e) >= 2:
            out.add(e)
    return out


def _norm_learned(items) -> list:
    out, seen = [], set()
    for r in items if isinstance(items, list) else []:
        if not isinstance(r, dict):
            continue
        kw = str(r.get("keyword", "")).strip()
        folder = str(r.get("folder", "")).strip()
        ext = str(r.get("ext", "") or "").lower().strip()
        if ext and not ext.startswith("."):
            ext = "." + ext
        if (len(kw) < LEARN_MIN_LEN or not valid_folder_name(folder) or folder in _NOT_LEARNABLE
                or (kw.lower(), ext) in seen):
            continue
        seen.add((kw.lower(), ext))
        out.append({"keyword": kw, "ext": ext, "folder": folder})
    return out


def _apply(data: dict) -> None:
    global FOLDERS, KEYWORDS, PROJECT_EXTS, RULES, LEARNED
    FOLDERS = {str(f).strip(): _norm_exts(_as_list(x))
               for f, x in data.get("folders", {}).items() if valid_folder_name(f)}
    KEYWORDS = {str(f).strip(): [str(k) for k in _as_list(kws) if str(k).strip()]
                for f, kws in data.get("keywords", {}).items() if valid_folder_name(f)}
    PROJECT_EXTS = sorted(_norm_exts(data.get("project_exts", [])))
    if PROJECT_FOLDER in FOLDERS:
        FOLDERS[PROJECT_FOLDER] |= set(PROJECT_EXTS)
    LEARNED = _norm_learned(data.get("learned", []))
    RULES = FOLDERS


def _migrate_v1(old: dict) -> dict:
    """v1（{フォルダ: [拡張子]} フラット形式）→ v2"""
    return {"folders": old,
            "keywords": json.loads(json.dumps(DEFAULT["keywords"])),
            "project_exts": []}


def _migrate_drawing_pdf(data: dict) -> bool:
    """既存rules.jsonに13_図面_PDF（図面PDF専用）を後付け追加する移行処理。

    既存の設定（フォルダ・キーワードの追加/変更内容）はそのまま維持し、
    13_図面_PDFが無い場合のみ追加する。また .pdf が既に他フォルダの
    拡張子ルールに含まれている場合は、判定が競合しないようそこから外す。
    変更があった場合はTrueを返す（呼び出し側で保存）。
    """
    changed = False
    folders = data.setdefault("folders", {})
    keywords = data.setdefault("keywords", {})

    if DRAWING_PDF_DIR not in folders:
        folders[DRAWING_PDF_DIR] = [".pdf"]
        changed = True
    if DRAWING_PDF_DIR not in keywords:
        keywords[DRAWING_PDF_DIR] = list(DRAWING_PDF_KEYWORDS)
        changed = True

    for folder, exts in folders.items():
        if folder == DRAWING_PDF_DIR or not isinstance(exts, list):
            continue
        if ".pdf" in exts:
            exts.remove(".pdf")
            changed = True

    return changed


def _save_raw(data: dict) -> None:
    write_json_atomic(RULES_PATH, data, indent=2)


_BAD_CHARS = set('<>:"|?*')


def valid_folder_name(name: str) -> bool:
    """仕分け先フォルダ名として使えるか（現場フォルダ内の相対パスに限る）。

    「21_3Dスキャン/03_エクスポート点群」のような / 区切りのサブフォルダは可。
    絶対パス・ドライブ指定・.. ・Windows で使えない文字は不可（現場の外に
    フォルダやファイルを作らないため）。
    """
    name = str(name).strip()
    if not name or os.path.isabs(name) or name.startswith(("/", "\\")):
        return False
    if any(c in _BAD_CHARS for c in name):
        return False
    parts = name.replace("\\", "/").split("/")
    return all(p.strip() and p.strip() not in (".", "..") for p in parts)


LOAD_ERROR = ""  # rules.json を読めず既定のルールで動いているときの理由（起動時に画面へ出す）


def load_rules() -> None:
    global LOAD_ERROR
    LOAD_ERROR = ""
    try:
        try:
            fsize = os.path.getsize(RULES_PATH)
        except FileNotFoundError:
            _apply(json.loads(json.dumps(DEFAULT)))
            return
        if fsize > _MAX_JSON_SIZE:
            raise OSError("rules.json が大きすぎます（%d bytes）" % fsize)
        with open(RULES_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("形式が不正")
        if "folders" not in data:  # v1形式 → 自動移行
            data = _migrate_v1(data)
            _save_raw(data)
        if _migrate_drawing_pdf(data):  # 図面PDFフォルダを後付け追加
            _save_raw(data)
        _apply(data)
        if not FOLDERS:
            raise ValueError("empty")
    except (OSError, ValueError, AttributeError, TypeError) as e:
        # 次の保存（学習・ルール編集）で上書きされる前に控えを残す
        _backup_broken(RULES_PATH)
        LOAD_ERROR = (f"rules.json を読めないため、既定の仕分けルールで動いています"
                      f"（元のファイルの控え: {RULES_PATH}.broken）: {e}")
        _apply(json.loads(json.dumps(DEFAULT)))


def save_rules(folders=None, keywords=None, project_exts=None, learned=None) -> None:
    data = {
        "folders": {f: sorted(x) for f, x in
                    (folders if folders is not None else FOLDERS).items()},
        "keywords": {f: list(k) for f, k in
                     (keywords if keywords is not None else KEYWORDS).items()},
        "project_exts": sorted(project_exts if project_exts is not None
                               else PROJECT_EXTS),
        "learned": [dict(r) for r in (learned if learned is not None else LEARNED)],
    }
    _save_raw(data)
    _apply(data)


_SEP_RE = re.compile(r"([\s_\-.・()（）\[\]【】]+)")
_JUNK_RE = re.compile(r"^(?:\d+|[vV]\.?\d+|[rR][eE][vV]\.?\d+|第?\d+[回版稿]?)?$")


def suggest_keyword(filename: str) -> str:
    """学習ルール用のキーワード候補。ファイル名の前後にある日付・番号・版数を除く。

    例: 「2026-12-01_納品データ_v2.zip」→「納品データ」。
    途中の部分は区切りごとそのまま残す（ファイル名にそのまま含まれる語にするため）。
    """
    stem = _nfc(os.path.splitext(os.path.basename(filename))[0])
    parts = _SEP_RE.split(stem)  # [語, 区切り, 語, 区切り, ...]
    words = parts[0::2]
    lo, hi = 0, len(words)
    while lo < hi and _JUNK_RE.match(words[lo]):
        lo += 1
    while hi > lo and _JUNK_RE.match(words[hi - 1]):
        hi -= 1
    if lo >= hi:
        return stem
    return "".join(parts[lo * 2:hi * 2 - 1]).strip()


def learn(keyword: str, ext: str, folder: str) -> None:
    """確認画面での選択を学習ルールとして保存（同じ語・拡張子があれば移動先を上書き）"""
    kw = str(keyword).strip()
    ext = str(ext or "").lower()
    rest = [r for r in LEARNED if (r["keyword"].lower(), r["ext"]) != (kw.lower(), ext)]
    save_rules(learned=rest + [{"keyword": kw, "ext": ext, "folder": folder}])


def _nfc(name: str) -> str:
    """Mac で作ったファイル名は濁点が分かれている（か＋゛）。キーワードと比べられるようまとめる"""
    return unicodedata.normalize("NFC", name)


def learned_folder(filename: str):
    """学習ルールに一致する移動先（なければ None）。大文字小文字は区別しない"""
    name = _nfc(filename).lower()
    ext = os.path.splitext(name)[1]
    for r in LEARNED:
        if r["keyword"].lower() in name and (not r["ext"] or r["ext"] == ext):
            return r["folder"]
    return None


def photo_dir() -> str:
    for folder in sorted(FOLDERS):
        if FOLDERS[folder] & {".jpg", ".jpeg"}:
            return folder
    return ""


def zip_destinations(recent=()) -> list:
    """zip の移動先候補。最近選んだ先 → 90_その他 → 12_社外受領データ → 残り。

    候補が多いと選ぶのに時間がかかるため、よく使う先を上に寄せる。
    rules.json の変更で無くなったフォルダは recent から除く。
    """
    cands = []
    for f in sorted(FOLDERS) + [RECEIVE_DIR, OTHERS]:
        if f not in cands:
            cands.append(f)
    head = []
    for f in list(recent) + [OTHERS, RECEIVE_DIR]:
        if f in cands and f not in head:
            head.append(f)
    return head + [f for f in cands if f not in head]


def all_dirs() -> list:
    fixed = {INBOX, WORK_DIR, SUBMIT_DIR, RECEIVE_DIR, OTHERS, ARCHIVE}
    return sorted(fixed | set(FOLDERS))


def classify(filename: str) -> dict:
    """仕分け判定（優先順位: 学習ルール → ②キーワード → ③拡張子 → ④90_その他）

    ①トグルは呼び出し側（ingest_drop）で処理。
    学習ルールは確認画面（複数該当・zip）での選択を覚えたもので、最優先。
    13_図面_PDF（図面PDF）のキーワードはPDF限定で、③拡張子と同じ段で判定する
    （他フォルダのキーワード一致がDWG等のファイルに誤爆しないようにするため）。
    戻り値: {"folder": str} / {"multi": [候補,...]} / {"zip": True}
    """
    filename = _nfc(filename)
    ext = os.path.splitext(filename)[1].lower()
    learned = learned_folder(filename)
    if learned:
        return {"folder": learned}
    hits = [f for f in sorted(KEYWORDS)
            if f not in (SUBMIT_DIR, DRAWING_PDF_DIR)
            and any(kw in filename for kw in KEYWORDS[f])]
    if len(hits) > 1:
        return {"multi": hits}
    if len(hits) == 1:
        return {"folder": hits[0]}
    if ext == ".zip":
        return {"zip": True}
    if ext == ".pdf" and DRAWING_PDF_DIR in FOLDERS:
        dp_kws = KEYWORDS.get(DRAWING_PDF_DIR, [])
        if (any(kw in filename for kw in dp_kws)
                or ".pdf" in FOLDERS[DRAWING_PDF_DIR]):
            return {"folder": DRAWING_PDF_DIR}
    for folder in sorted(FOLDERS):
        if ext in FOLDERS[folder]:
            return {"folder": folder}
    return {"folder": OTHERS}


def get_destination(filename: str) -> str:
    """v1互換: 単純判定（multi/zipはOTHERS扱いにせず先頭候補/90）"""
    c = classify(filename)
    if "folder" in c:
        return c["folder"]
    if "multi" in c:
        return c["multi"][0]
    return OTHERS


load_rules()
