# -*- coding: utf-8 -*-
r"""設定の読み書き。保存先は %APPDATA%\SiteSorter（exe化対応）。

旧配置（アプリフォルダ直下）の settings.json / history.json / rules.json は
初回起動時に自動で新配置へコピーされる。
"""
import json
import os
import shutil
import sys
import time
import warnings

APP_DIR = os.path.dirname(os.path.abspath(
    sys.executable if getattr(sys, "frozen", False) else __file__))

if os.name == "nt":
    DATA_DIR = os.path.join(os.environ.get("APPDATA", APP_DIR), "SiteSorter")
else:
    DATA_DIR = os.path.join(os.path.expanduser("~"), ".config", "SiteSorter")
os.makedirs(DATA_DIR, exist_ok=True)

SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
HISTORY_PATH = os.path.join(DATA_DIR, "history.json")
RULES_PATH = os.path.join(DATA_DIR, "rules.json")

# 旧配置からの自動移行
for _name in ("settings.json", "history.json", "rules.json"):
    _old = os.path.join(APP_DIR, _name)
    _new = os.path.join(DATA_DIR, _name)
    if os.path.exists(_old) and not os.path.exists(_new):
        try:
            shutil.copy2(_old, _new)
        except OSError:
            pass

_MAX_JSON_SIZE = 10 * 1024 * 1024  # 10MB

DEFAULTS = {
    "theme": "earth",            # "earth" | "night" | "onair"
    "motion": True,              # 画面の動き（切でも表示と操作は変わらない）
    "site_folder": "",           # 現在の現場フォルダ
    "site_history": [],          # 現場履歴（先頭が最新）
    "drop_zone_pos": None,       # [x, y]
    "drop_zone_visible": True,
    "capacity_threshold_gb": 100,
    "capacity_cache": {},        # {現場パス: {total, scan3d, time}}
    "templates": [],             # [{src, dst}] 新規現場の雛形配置
    "zip_recent": [],            # zip の最近の移動先（先頭が最新・最大3件）
    "auto_extract_zip": True,    # 12_社外受領データ に入れた zip を自動で展開する
}


def load_settings() -> dict:
    try:
        size = os.path.getsize(SETTINGS_PATH)
    except FileNotFoundError:
        return dict(DEFAULTS)
    except OSError:
        return dict(DEFAULTS)

    if size > _MAX_JSON_SIZE:
        warnings.warn("settings.json が大きすぎます。デフォルト設定で起動します。", UserWarning)
        return dict(DEFAULTS)

    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except ValueError as e:  # JSON の破損・文字コードの破損（UnicodeDecodeError）
        warnings.warn(
            "settings.json が破損しています（デフォルト設定で起動）: %s" % e, UserWarning)
        data = {}
    except OSError as e:
        warnings.warn("settings.json の読み込みに失敗しました: %s" % e, UserWarning)
        data = {}

    if not isinstance(data, dict):
        warnings.warn("settings.json の形式が不正です（デフォルト設定で起動）", UserWarning)
        data = {}
    if not data:
        _backup_broken(SETTINGS_PATH)
    merged = dict(DEFAULTS)
    merged.update(data)
    return merged


def _backup_broken(path: str) -> None:
    """読めなかった設定ファイルを .broken として残す（次の保存で上書きされて失われないように）"""
    try:
        if os.path.getsize(path) > 2:  # 空・{} は退避不要
            shutil.copy2(path, path + ".broken")
    except OSError:
        pass


def write_json_atomic(path: str, data, indent=2) -> None:
    """JSON を一時ファイルに書いてから置き換える。

    書き込み中の停電・強制終了でファイルが途中で切れ、設定や履歴が
    丸ごと失われるのを防ぐ。
    """
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent)
        f.flush()
        os.fsync(f.fileno())
    for wait in (0.05, 0.1, 0.2, None):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # ウイルス対策ソフト等が一瞬つかんでいることがある（Windows）
            if wait is None:
                raise
            time.sleep(wait)


def save_settings(settings: dict) -> None:
    write_json_atomic(SETTINGS_PATH, settings, indent=2)


def resource_path(rel: str) -> str:
    """同梱リソースのパス解決（PyInstaller --onefile の _MEIPASS 対応）"""
    base = getattr(sys, "_MEIPASS", APP_DIR)
    return os.path.join(base, rel)
