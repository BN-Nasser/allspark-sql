#!/usr/bin/env bash
# Install the DataLab run shortcut (Ctrl+Alt+R) into VS Code and
# Antigravity user settings, and remove the per-folder devcontainer
# config from ~/mo2. Idempotent; backs up anything it touches.
set -euo pipefail
BASE="https://raw.githubusercontent.com/BN-Nasser/allspark-sql/main/vscode-user"
CB="?x=$(date +%s)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
curl -fsSL "$BASE/tasks.json$CB" -o "$TMP/tasks.json"
curl -fsSL "$BASE/keybindings.json$CB" -o "$TMP/keybindings.json"
curl -fsSL "$BASE/datalab-run$CB" -o "$TMP/datalab-run"
curl -fsSL "$BASE/datalab-format$CB" -o "$TMP/datalab-format"
mkdir -p "$HOME/.local/bin"
install -m 0755 "$TMP/datalab-run" "$HOME/.local/bin/datalab-run"
install -m 0755 "$TMP/datalab-format" "$HOME/.local/bin/datalab-format"
echo "installed: ~/.local/bin/datalab-run + datalab-format (Ctrl+Alt+F)"

install_for() {
  local dir="$1"
  mkdir -p "$dir"
  cp "$TMP/tasks.json" "$dir/tasks.json"
  python3 - "$dir/keybindings.json" "$TMP/keybindings.json" <<'PY'
import json, pathlib, sys
target, new = pathlib.Path(sys.argv[1]), json.loads(pathlib.Path(sys.argv[2]).read_text())
existing = []
if target.exists():
    target.with_suffix(".json.bak-datalab").write_text(target.read_text())
    try: existing = json.loads(target.read_text() or "[]")
    except json.JSONDecodeError: existing = []
keys = {k.get("key") for k in new}
merged = [k for k in existing if k.get("key") not in keys] + new
target.write_text(json.dumps(merged, indent=2))
PY
  echo "installed: $dir"
}
install_for "$HOME/.config/Code/User"
install_for "$HOME/.config/Antigravity IDE/User"

# Remove per-folder config from ~/mo2 (the global shortcut replaces it)
rm -rf "$HOME/mo2/.devcontainer" "$HOME/mo2/.vscode"
echo "removed: ~/mo2/.devcontainer and ~/mo2/.vscode (if present)"
curl -fsSL "$BASE/install-datalab-kernels.sh$CB" -o "$TMP/install-datalab-kernels.sh"
bash "$TMP/install-datalab-kernels.sh"
# Notebook-cell formatter extension (Ctrl+Alt+F inside a cell)
mkdir -p "$TMP/ext/extension"
for f in package.json extension.js; do curl -fsSL "$BASE/extension/$f$CB" -o "$TMP/ext/extension/$f"; done
curl -fsSL "$BASE/extension/extension.vsixmanifest$CB" -o "$TMP/ext/extension.vsixmanifest"
curl -fsSL "$BASE/extension/%5BContent_Types%5D.xml$CB" -o "$TMP/ext/[Content_Types].xml"
python3 - "$TMP" <<'PYEOF'
import zipfile, pathlib, sys
tmp = pathlib.Path(sys.argv[1])
with zipfile.ZipFile(tmp/"datalab-format.vsix", "w", zipfile.ZIP_DEFLATED) as z:
    for arc in ["[Content_Types].xml", "extension.vsixmanifest", "extension/package.json", "extension/extension.js"]:
        z.write(tmp/"ext"/arc, arc)
PYEOF
for cli in code antigravity; do
  if command -v "$cli" >/dev/null 2>&1; then
    "$cli" --install-extension "$TMP/datalab-format.vsix" --force >/dev/null 2>&1 && echo "extension installed via $cli" || echo "extension install via $cli failed; install $TMP/datalab-format.vsix manually"
  fi
done
echo "Done. Open any project, save your .py/.cpp/.sql/.ipynb file, press Ctrl+Alt+R."
echo "Tip: turn on Settings Sync in VS Code so tasks+keybindings follow your account."
