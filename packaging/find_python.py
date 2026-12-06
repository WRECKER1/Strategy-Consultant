"""Print the best installed Python for OrgFit (used by setup.bat). Standard library only.

Prefers, in order: an x64 (AMD64) Python 3.13, 3.12, 3.14, 3.15, then any other 3.12-3.15. On Windows on ARM an
x64 Python runs through Windows' built-in emulation and has ready-made packages for everything, including the
analyst app; the ARM64 build does not (no pyarrow wheels). Prints nothing if no suitable Python is found.
"""
import re
import subprocess
import sys

PREF = ["3.13", "3.12", "3.14", "3.15"]
PROBE = "import platform,sys;print('%d.%d' % sys.version_info[:2], platform.machine())"


def candidates() -> list[str]:
    paths = []
    try:
        out = subprocess.run(["py", "-0p"], capture_output=True, text=True, timeout=20).stdout
        paths += [m.group(1).strip() for m in re.finditer(r"(\S.*?python(?:w)?\.exe)\s*$", out, re.M | re.I)]
    except (OSError, subprocess.SubprocessError):
        pass
    paths.append(sys.executable)
    seen, out = set(), []
    for p in paths:
        p = re.sub(r"^.*?\s(?=[A-Za-z]:\\)", "", p).strip()      # drop the "-V:3.13 *" tag column
        if p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return out


def main() -> int:
    found = []
    for p in candidates():
        try:
            ver, machine = subprocess.run([p, "-c", PROBE], capture_output=True, text=True, timeout=20).stdout.split()
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        if ver in PREF:
            found.append((machine.upper() not in ("AMD64", "X86_64"), PREF.index(ver), p, ver, machine))
    if not found:
        return 1
    found.sort()
    best = found[0]
    if "-v" in sys.argv:
        for f in found:
            print(f"  candidate: Python {f[3]} {f[4]}  {f[2]}", file=sys.stderr)
    print(best[2])
    return 0


if __name__ == "__main__":
    sys.exit(main())
