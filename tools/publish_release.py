#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Put the build files on the GitHub release, so they download from anywhere.

The files are:

    SawtivoSetup.exe        the installer, the one a normal user gets
    Sawtivo.exe             the app on its own, no install
    SawtivoStudio.exe       the creator panel, admin only
    Sawtivo-Everything.zip  all three in one file

The GitHub token comes from the sealed settings that Studio keeps. It is never
typed here and never printed.
"""

from __future__ import annotations

import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import deploy  # noqa: E402

RELEASE = os.path.join(ROOT, "release")
DIST = os.path.join(ROOT, "dist")


def build_bundle() -> str:
    """One zip with the setup, the app and Studio, for a new PC."""
    target = os.path.join(RELEASE, "Sawtivo-Everything.zip")
    parts = (
        (os.path.join(RELEASE, "SawtivoSetup-1.0.0.exe"), "SawtivoSetup.exe"),
        (os.path.join(DIST, "Sawtivo.exe"), "Sawtivo.exe"),
        (os.path.join(RELEASE, "SawtivoStudio.exe"), "SawtivoStudio.exe"),
    )
    missing = [path for path, _ in parts if not os.path.isfile(path)]
    if missing:
        raise SystemExit("Missing build files:\n  " + "\n  ".join(missing))
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, name in parts:
            archive.write(path, name)
    print(f"Bundle: {target}  {os.path.getsize(target) / (1024 * 1024):.1f} MB")
    return target


def main() -> int:
    settings = deploy.load_settings()
    if not settings.get("github_token"):
        print("No GitHub token in the sealed settings. Save the site details in Studio first.")
        return 1
    bundle = build_bundle()
    jobs = (
        (os.path.join(RELEASE, "SawtivoSetup-1.0.0.exe"), "SawtivoSetup.exe"),
        (os.path.join(DIST, "Sawtivo.exe"), "Sawtivo.exe"),
        (os.path.join(RELEASE, "SawtivoStudio.exe"), "SawtivoStudio.exe"),
        (bundle, "Sawtivo-Everything.zip"),
    )
    for path, name in jobs:
        if not os.path.isfile(path):
            print(f"Skipped {name}: the file is not built.")
            continue
        try:
            deploy.upload_release_file(settings, path, name, report=lambda line: print(" ", line))
        except deploy.DeployError as error:
            print(f"  Failed: {error}")
            return 1
    print("")
    for name in ("SawtivoSetup.exe", "Sawtivo.exe", "SawtivoStudio.exe", "Sawtivo-Everything.zip"):
        try:
            print(deploy.check_download(settings, name))
        except deploy.DeployError as error:
            print(f"{name}: {error}")
    print("")
    print("Setup download:", deploy.release_download_url(settings, "SawtivoSetup.exe"))
    print("All files:", deploy.release_download_url(settings))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
