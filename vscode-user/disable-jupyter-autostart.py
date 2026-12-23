#!/usr/bin/env python3
"""Stop the compose jupyter service from auto-starting at boot.
DataLab kernels start on demand from the editor instead."""
import pathlib, re, shutil, sys
path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "~/mo2/sql/mysql.yml").expanduser()
lines = path.read_text().splitlines(keepends=True)
shutil.copy(path, str(path) + ".bak-autostart")
in_jupyter = False
for i, line in enumerate(lines):
    if re.match(r"^  jupyter:\s*$", line):
        in_jupyter = True
        continue
    if in_jupyter and re.match(r"^  \S", line):
        break
    if in_jupyter and re.match(r"^    restart:", line):
        lines[i] = '    restart: "no"\n'
        path.write_text("".join(lines))
        print("jupyter autostart disabled (restart: \"no\"); kernels start on demand.")
        break
else:
    print("No restart line found under jupyter; nothing changed.")
