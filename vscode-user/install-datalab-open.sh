#!/usr/bin/env bash
set -euo pipefail
BASE="https://raw.githubusercontent.com/BN-Nasser/allspark-sql/main/vscode-user"
CB="?x=$(date +%s)"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications"
curl -fsSL "$BASE/datalab-open$CB" -o "$HOME/.local/bin/datalab-open"
chmod +x "$HOME/.local/bin/datalab-open"
curl -fsSL "$BASE/setup-datalab-notebook-open.py$CB" -o /tmp/setup-datalab-open.py
python3 /tmp/setup-datalab-open.py
cat > "$HOME/.local/share/applications/datalab-notebook.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=DataLab Notebook
Comment=Open notebook in DataLab JupyterLab container
Exec=$HOME/.local/bin/datalab-open %f
Icon=jupyter
Terminal=false
NoDisplay=true
MimeType=application/x-ipynb+json;
Categories=Development;Science;
DESKTOP
xdg-mime default datalab-notebook.desktop application/x-ipynb+json || true
docker compose -f "$HOME/mo2/sql/mysql.yml" up -d jupyter
echo "Done. Double-click any .ipynb: it opens in DataLab JupyterLab."
