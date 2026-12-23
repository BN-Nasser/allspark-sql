#!/usr/bin/env python3
"""Give the datalab jupyter service a fixed JUPYTER_TOKEN in the compose
file, so VS Code / Antigravity remember the server URL forever.
Prints the URL to paste once into Select Kernel > Existing Jupyter Server.
Never prints any other secret from the compose file."""
import pathlib, re, secrets, shutil, sys

path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "~/mo2/sql/mysql.yml").expanduser()
text = path.read_text()
shutil.copy(path, str(path) + ".bak-token")

m = re.search(r'(?m)^(\s*)JUPYTER_TOKEN:\s*"?([^"\n]+)"?\s*$', text)
if m:
    token = m.group(2).strip()
    print("JUPYTER_TOKEN already fixed in compose; keeping it.")
else:
    token = secrets.token_hex(16)
    # insert after the SQL_DATA_DIR (or MYSQL_KERNEL_PASSWORD) env line,
    # keeping its indentation; environment is a mapping in this compose.
    anchor = re.search(r'(?m)^(\s*)(?:SQL_DATA_DIR|MYSQL_KERNEL_PASSWORD):.*$', text)
    if not anchor:
        sys.exit("Could not find jupyter environment anchor; nothing changed.")
    indent = anchor.group(1)
    line = f'\n{indent}JUPYTER_TOKEN: "{token}"'
    text = text[:anchor.end()] + line + text[anchor.end():]
    path.write_text(text)
    print(f"Fixed token written to {path} (backup: {path}.bak-token)")

print("\nRecreate the jupyter container, then paste this URL ONCE into")
print("Select Kernel > Select Another Kernel > Existing Jupyter Server:\n")
print(f"http://127.0.0.1:8888/?token={token}\n")
print("After that the editor remembers it; the token no longer changes.")
