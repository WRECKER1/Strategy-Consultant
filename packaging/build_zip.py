"""Build the team test package: dist/OrgFit-Tool-<date>-<commit>.zip

Contents = every git-tracked file (so nothing local, secret or generated slips in)
+ the files in packaging/ copied to the zip root + VERSION.txt.
.bat and .txt files at the root get Windows (CRLF) line endings.

    python packaging/build_zip.py
"""
from __future__ import annotations

import subprocess
import sys
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.config_check import fingerprint  # noqa: E402

ROOT_FILES = ["START_HERE.txt", "TESTING_CHECKLIST.txt", "setup.bat", "orgfit.bat", "run_app.bat", "uninstall_connector.bat"]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def crlf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def main() -> int:
    dirty = git("status", "--porcelain")
    if dirty:
        print("Refusing to build: uncommitted changes. Commit first so VERSION.txt names the exact code.\n" + dirty)
        return 1
    commit = git("rev-parse", "--short", "HEAD")
    today = date.today().isoformat()
    fp = fingerprint()
    name = f"OrgFit-Tool-{today}-{commit}"
    out = ROOT / "dist" / f"{name}.zip"
    out.parent.mkdir(exist_ok=True)

    tracked = [p for p in git("ls-files").splitlines() if p]
    version = (f"{name}\ncommit: {git('rev-parse', 'HEAD')}\nbuilt: {today}\n"
               f"core config fingerprint (SHA-256): {fp}\n"
               "Status: Phases 0-3 complete (engine, report, analyst app). Phases 4-6 (validation, demo pack, AI use log) pending.\n")

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in tracked:
            src = ROOT / rel
            if src.is_file():
                data = src.read_bytes()
                if rel.endswith(".bat"):
                    data = crlf(data)
                z.writestr(rel, data)
        for f in ROOT_FILES:
            z.writestr(f, crlf((ROOT / "packaging" / f).read_bytes()))
        z.writestr("VERSION.txt", crlf(version.encode()))
    print(f"Built {out} ({out.stat().st_size // 1024} KB, {len(tracked) + len(ROOT_FILES) + 1} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
