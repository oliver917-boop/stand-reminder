"""Confirm the release zip has the program and none of this computer's settings."""

from __future__ import annotations

import sys
import zipfile


def main() -> None:
    archive = zipfile.ZipFile(sys.argv[1])
    names = [item.replace("\\", "/") for item in archive.namelist()]
    bad = [
        item
        for item in names
        if item.endswith("config.json")
        or item.endswith("stand.log")
        or "/.venv/" in item
        or item.endswith(".pyc")
    ]
    if bad:
        raise SystemExit("压缩包里不该有本机设置或打包环境：" + ", ".join(bad[:8]))
    for part in (
        "站一下.exe",
        "使用说明.txt",
        "_internal/",
        "_tkinter",
    ):
        if not any(part in item for item in names):
            raise SystemExit("压缩包里没有 " + part)
    print("压缩包检查通过", len(names), "个文件")


if __name__ == "__main__":
    main()
