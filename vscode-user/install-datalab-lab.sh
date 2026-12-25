#!/usr/bin/env bash
set -euo pipefail
BASE="https://raw.githubusercontent.com/BN-Nasser/allspark-sql/main/vscode-user"
CB="?x=$(date +%s)"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
curl -fsSL "$BASE/datalab-lab$CB" -o "$HOME/.local/bin/datalab-lab"
chmod +x "$HOME/.local/bin/datalab-lab"
curl -fsSL "$BASE/datalab$CB" -o "$HOME/.local/bin/datalab"
chmod +x "$HOME/.local/bin/datalab"
cat > "$HOME/.local/share/applications/datalab-lab.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=DataLab JupyterLab
Comment=Start DataLab container on demand and open JupyterLab logged in
Exec=$HOME/.local/bin/datalab-lab
Icon=jupyter
Terminal=false
NoDisplay=true
Categories=Development;Science;
DESKTOP
echo "Done. Run: datalab start  |  datalab stop  (or find 'DataLab JupyterLab' in your apps)"
