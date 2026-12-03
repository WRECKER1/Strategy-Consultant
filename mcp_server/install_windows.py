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


def config_path() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "Claude" / "claude_desktop_config.json"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def remove() -> int:
    p = config_path()
    if not p.exists():
        print("No Claude desktop config found; nothing to remove.")
        return 0
    cfg = json.loads(p.read_text(encoding="utf-8") or "{}")
    if cfg.get("mcpServers", {}).pop("orgfit", None) is None:
        print("The orgfit connector was not registered.")
        return 0
    shutil.copy(p, p.with_suffix(".json.bak"))
    p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print(f"Removed 'orgfit' from {p} (backup saved as .json.bak).")
    return 0


def main() -> int:
    if "--remove" in sys.argv:
        return remove()
    if not (REPO / ".venv").exists() and "VIRTUAL_ENV" not in os.environ:
        print("Warning: no virtual environment detected. Activate .venv first so the connector uses the right packages.")
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    cfg = {}
    if p.exists():
        shutil.copy(p, p.with_suffix(".json.bak"))
        try:
            cfg = json.loads(p.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            print(f"ERROR: {p} is not valid JSON, so it was left unchanged. Fix it in Claude (Settings > Developer > Edit Config) and rerun.")
            return 1
    cfg.setdefault("mcpServers", {})["orgfit"] = {
        "command": sys.executable,
        "args": [str(REPO / "mcp_server" / "server.py")],
        "env": {"PYTHONIOENCODING": "utf-8"},
    }
    p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print(f"Registered 'orgfit' in {p}")
    print(f"  python: {sys.executable}")
    print(f"  server: {REPO / 'mcp_server' / 'server.py'}")
    print("Now quit the Claude desktop app completely (system tray icon → Quit) and open it again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
