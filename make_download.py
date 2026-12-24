"""Makes Ariadne.zip, the download for people: one file that opens with a double-click.

    python3 make_download.py site/Ariadne.zip

Inside is "Ariadne.command": a few lines of shell that look for Python, followed by the program
itself as a zip, which Python runs as it is.
"""

import io
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ["__init__", "__main__", "appledouble", "archive", "bring", "check", "common", "disk", "facts", "guard", "lock", "meta", "npm", "partly",
         "page", "records", "scan", "shared", "trial", "versions", "ziphead"]
START = b'''#!/bin/sh
# Ariadne. Looks for Python 3.9 or newer, then runs the program at the end of this file.
for py in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  [ -x "$py" ] || continue
  # Apple's own python3 is only a stand-in until its developer tools are there
  [ "$py" = /usr/bin/python3 ] && ! /usr/bin/xcode-select -p >/dev/null 2>&1 && continue
  "$py" -I -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null && exec "$py" -I "$0" "$@"
done
echo "Ariadne needs Python 3.9 or newer. The installer is free: https://www.python.org/downloads/macos/"
echo "Install it, then open Ariadne again."
exit 1
'''


def entry(name: str, mode: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    info.external_attr = (0o100000 | mode) << 16
    return info


def build() -> bytes:
    program = io.BytesIO()
    program.write(START)
    with zipfile.ZipFile(program, "a") as z:
        z.writestr(entry("__main__.py", 0o644), "import sys\nfrom ariadne.__main__ import main\nsys.exit(main())\n")
        for name in FILES:
            z.writestr(entry("ariadne/%s.py" % name, 0o644), (HERE / "ariadne" / (name + ".py")).read_bytes())
        for p in sorted((HERE / "ariadne" / "pages").iterdir()):
            z.writestr(entry("ariadne/pages/" + p.name, 0o644), p.read_bytes())
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(entry("Ariadne/Ariadne.command", 0o755), program.getvalue())
        z.writestr(entry("Ariadne/LICENSE", 0o644), (HERE / "LICENSE").read_bytes())
    return out.getvalue()


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].endswith(".zip") or sys.argv[1].startswith("-"):
        print("usage: python3 make_download.py site/Ariadne.zip", file=sys.stderr)
        sys.exit(2)
    Path(sys.argv[1]).write_bytes(build())
