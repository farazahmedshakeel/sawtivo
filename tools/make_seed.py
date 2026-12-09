"""Copy the app's sources into seed/, the copy Studio carries inside itself.

Run this before building SawtivoStudio.exe:

    py -3 tools/make_seed.py
    py -3 -m PyInstaller --noconsole --onefile --name SawtivoStudio ^
        --icon assets/sawtivo.ico --add-data "seed;seed" studio.py
"""

import os
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = os.path.join(ROOT, "seed")
FILES = (
    "sawtivo.py", "installer.py", "brand.py", "studio.py", "deploy.py", "auth.py",
    "build.bat", "requirements.txt", "requirements-build.txt",
    "Sawtivo.spec", "SawtivoSetup.spec",
    "README.md", "GUIDE.md", "LICENSE.txt", "LEGAL_NOTICES.txt",
    "PRIVACY_POLICY.txt", "TERMS_OF_SERVICE.txt",
)
FOLDERS = ("assets", "tests", "tools", "website", "worker")
SKIP = {"__pycache__", "build", "dist", "release", "seed", ".studio-backups", "screenshots"}


def main() -> int:
    if os.path.isdir(SEED):
        shutil.rmtree(SEED)
    os.makedirs(SEED)
    copied = 0
    for name in FILES:
        source = os.path.join(ROOT, name)
        if os.path.isfile(source):
            shutil.copy2(source, os.path.join(SEED, name))
            copied += 1
    for name in FOLDERS:
        source = os.path.join(ROOT, name)
        if os.path.isdir(source):
            shutil.copytree(source, os.path.join(SEED, name),
                            ignore=shutil.ignore_patterns(*SKIP))
            copied += 1
    total = sum(len(files) for _root, _dirs, files in os.walk(SEED))
    print(f"seed ready: {copied} items, {total} files in {SEED}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
