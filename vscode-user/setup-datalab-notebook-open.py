#!/usr/bin/env python3
"""Mount $HOME into the jupyter container and serve notebooks from there,
so double-clicking any .ipynb opens it in DataLab JupyterLab."""
import pathlib, re, shutil, sys
path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "~/mo2/sql/mysql.yml").expanduser()
home = str(pathlib.Path.home())
text = path.read_text()
shutil.copy(path, str(path) + ".bak-open")
if f"{home}:{home}" not in text:
    text = text.replace("- ./databases:/home/jovyan/databases",
                        f"- ./databases:/home/jovyan/databases\n      - {home}:{home}", 1)
if "browser-kernel" not in text:
    text = text.replace(f"- {home}:{home}",
                        f"- {home}:{home}\n      - {home}/.local/share/datalab/browser-kernel:/opt/conda/share/jupyter/kernels/xcpp17", 1)
if "root_dir=" not in text:
    text = re.sub(r"(?m)^(  jupyter:\n(?:    .*\n)*?)(    ports:)",
                  r"\1    command: start-notebook.sh --ServerApp.root_dir=" + home + r"\n\2",
                  text, count=1)
path.write_text(text)
print("Compose updated: home mounted, JupyterLab root =", home)
