r"""Import every compiled package the tool loads and report Windows application-control blocks clearly.

Run by setup.bat after installation:  .venv\Scripts\python.exe packaging\import_check.py
"""
import importlib
import sys

MODULES = ["yaml", "rapidfuzz", "jsonschema", "rpds", "pydantic_core", "mcp", "pdfplumber", "pypdfium2", "PIL",
           "docx", "lxml.etree", "anthropic"]

blocked, failed = [], []
for m in MODULES:
    try:
        importlib.import_module(m)
    except Exception as exc:  # noqa: BLE001 - report every failure
        msg = str(exc)
        (blocked if "application control" in msg.lower() else failed).append((m, msg))

import yaml  # noqa: E402
print(f"Python {sys.version.split()[0]} | PyYAML C speedups: {'on' if getattr(yaml, '__with_libyaml__', False) else 'off (fine)'}")
for m, msg in blocked:
    print(f"[BLOCKED] {m}: {msg}")
for m, msg in failed:
    print(f"[ERROR]   {m}: {msg}")
if blocked:
    print("""
Windows blocked a file of a standard Python package ("application control policy").
This is a Windows security setting on this laptop, not a fault in the tool.
  1. Open Windows Security > App & browser control > Smart App Control settings.
     - If the laptop is managed by an institute or employer, Smart App Control
       is not the cause: ask IT, or use a personal laptop.
     - If it says On: the team should use another member's laptop for now.
       Do NOT turn Smart App Control off just for this test without thinking it
       through: on many Windows 11 builds it cannot be turned back on without
       resetting Windows.
  2. Write which package was blocked in TESTING_CHECKLIST.txt.""")
if blocked or failed:
    sys.exit(1)
print("IMPORT CHECK PASS")
