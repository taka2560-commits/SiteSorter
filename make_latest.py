# -*- coding: utf-8 -*-
"""配布する EXE の案内状 latest.json を作る（Release ワークフロー用）

使い方: python make_latest.py dist/SiteSorter.exe → 同じフォルダに latest.json
"""
import hashlib
import json
import os
import sys

from version import VERSION


def make_latest(exe: str, version: str = VERSION) -> str:
    h = hashlib.sha512()
    with open(exe, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    out = os.path.join(os.path.dirname(os.path.abspath(exe)), "latest.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"version": version, "file": os.path.basename(exe),
                   "size": os.path.getsize(exe), "sha512": h.hexdigest()}, f, indent=1)
    return out


if __name__ == "__main__":
    print(make_latest(sys.argv[1]))
