"""Register the orgfit connector with the Claude desktop app (Windows and macOS).

Run once, from the repository folder, with the virtual environment active:
    python mcp_server\\install_windows.py

It adds an "orgfit" entry to the desktop app's claude_desktop_config.json,
keeps every other entry, and saves a backup first. Then quit Claude fully
(system tray → Quit) and reopen it.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def config_paths() -> list[Path]:
    """Every config file the desktop app may read. Depending on the build, Claude for Windows reads
    %APPDATA%\\Claude, %LOCALAPPDATA%\\Claude-Data\\<id> or the MSIX package folder, so every one that exists is written.
    Quit Claude before running this: the app rewrites its config file when it quits."""
    if sys.platform == "win32":
        paths = [Path(os.environ["APPDATA"]) / "Claude" / "claude_desktop_config.json"]
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        # newer app builds keep their data in %LOCALAPPDATA%\Claude-Data\<package id>\
        paths += sorted((local / "Claude-Data").glob("*/claude_desktop_config.json")) if (local / "Claude-Data").is_dir() else []
        pkgs = local / "Packages"
        if pkgs.is_dir():
            for d in sorted(pkgs.glob("*Claude*")):
                paths.append(d / "LocalCache" / "Roaming" / "Claude" / "claude_desktop_config.json")
        return paths
    if sys.platform == "darwin":
        return [Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"]
    return [Path.home() / ".config" / "Claude" / "claude_desktop_config.json"]


def _read(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8-sig") or "{}")     # utf-8-sig: Notepad may add a BOM


def remove() -> int:
    for p in config_paths():
        if not p.exists():
            continue
        cfg = _read(p)
        if cfg.get("mcpServers", {}).pop("orgfit", None) is not None:
            shutil.copy(p, p.with_suffix(".json.bak"))
            p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            print(f"Removed 'orgfit' from {p} (backup saved as .json.bak).")
    return 0


def register(p: Path) -> bool:
    p.parent.mkdir(parents=True, exist_ok=True)
    cfg = {}
    if p.exists():
        shutil.copy(p, p.with_suffix(".json.bak"))
        try:
            cfg = _read(p)
        except json.JSONDecodeError:
            print(f"ERROR: {p} is not valid JSON, so it was left unchanged. Fix it in Claude (Settings > Developer > Edit Config) and rerun.")
            return False
    cfg.setdefault("mcpServers", {})["orgfit"] = {
        "command": sys.executable,
        "args": [str(REPO / "mcp_server" / "server.py")],
        "env": {"PYTHONIOENCODING": "utf-8"},
    }
    p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print(f"Registered 'orgfit' in {p}")
    return True


def main() -> int:
    if "--remove" in sys.argv:
        return remove()
    if not (REPO / ".venv").exists() and "VIRTUAL_ENV" not in os.environ:
        print("Warning: no virtual environment detected. Activate .venv first so the connector uses the right packages.")
    paths = config_paths()
    # first path always; MSIX paths only when that app folder exists (Claude is installed from the Store)
    targets = [paths[0]] + [p for p in paths[1:] if p.exists() or p.parent.parent.parent.exists()]
    if not all([register(p) for p in targets]):
        return 1
    print(f"  python: {sys.executable}")
    print(f"  server: {REPO / 'mcp_server' / 'server.py'}")
    print("Now quit the Claude desktop app completely (system tray icon → Quit) and open it again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
