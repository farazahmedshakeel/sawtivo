#!/usr/bin/env python3
"""Build release/sawtivo-site.zip with the site, the worker and the push guide."""

import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.path.join(ROOT, "release", "sawtivo-site.zip")
FOLDERS = ("website", "worker")
FILES = ("PUSH-TO-GITHUB.md",)
SKIP = {"__pycache__", ".studio-backups"}


def main() -> int:
    os.makedirs(os.path.dirname(TARGET), exist_ok=True)
    count = 0
    with zipfile.ZipFile(TARGET, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in FILES:
            path = os.path.join(ROOT, name)
            if os.path.isfile(path):
                archive.write(path, name)
                count += 1
        for folder in FOLDERS:
            base = os.path.join(ROOT, folder)
            for current, folders, files in os.walk(base):
                folders[:] = sorted(item for item in folders if item not in SKIP)
                for name in sorted(files):
                    if name.startswith(".") and name not in ("_headers",):
                        continue
                    full = os.path.join(current, name)
                    relative = os.path.relpath(full, ROOT).replace("\\", "/")
                    archive.write(full, relative)
                    count += 1
    size = os.path.getsize(TARGET)
    print(f"{TARGET}  {count} files  {size / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
