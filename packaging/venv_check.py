"""Run by setup.bat with the chosen Python: remove .venv if it was built by a different kind of Python
(for example an ARM64 Python, before an x64 one was installed), so setup rebuilds it cleanly."""
import shutil
import subprocess
import sys
from pathlib import Path

venv_py = Path(".venv") / "Scripts" / "python.exe"
if not venv_py.exists():
    venv_py = Path(".venv") / "bin" / "python"
if venv_py.exists():
    try:
        out = subprocess.run([str(venv_py), "-c", "import sys,sysconfig;print(sysconfig.get_platform(),'%d.%d' % sys.version_info[:2])"],
                             capture_output=True, text=True, timeout=30).stdout.split()
    except (OSError, subprocess.SubprocessError):
        out = []
    import sysconfig
    mine = [sysconfig.get_platform(), "%d.%d" % sys.version_info[:2]]
    if [x.upper() for x in out] != [x.upper() for x in mine]:
        print(f"      The existing .venv was made with a different Python ({' '.join(out) or 'broken'}); rebuilding it ...")
        shutil.rmtree(".venv", ignore_errors=True)
