#!/usr/bin/env bash
# Install host kernelspecs so VS Code / Antigravity list the DataLab
# container kernels in Select Kernel automatically (no URL, no token).
set -euo pipefail
BASE="https://raw.githubusercontent.com/BN-Nasser/datalab-image/main/vscode-user"
CB="?x=$(date +%s)"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/datalab" "$HOME/.config/datalab"
curl -fsSL "$BASE/xcpp-prelude-proxy.py$CB" -o "$HOME/.local/share/datalab/xcpp-prelude-proxy.py"
if [ ! -f "$HOME/.config/datalab/cpp-prelude.cpp" ]; then
  : > "$HOME/.config/datalab/cpp-prelude.cpp"
fi
mkdir -p "$HOME/.local/share/datalab/browser-kernel"
cat > "$HOME/.local/share/datalab/browser-kernel/kernel.json" <<JSON
{
  "argv": ["/opt/conda/bin/python", "$HOME/.local/share/datalab/xcpp-prelude-proxy.py", "{connection_file}", "$HOME/.config/datalab/cpp-prelude.cpp"],
  "display_name": "C++23",
  "language": "c++"
}
JSON
curl -fsSL "$BASE/datalab-kernel$CB" -o "$HOME/.local/bin/datalab-kernel"
chmod +x "$HOME/.local/bin/datalab-kernel"
install_spec() {
  local name="$1" display="$2" lang="$3"
  local dir="$HOME/.local/share/jupyter/kernels/$name"
  mkdir -p "$dir"
  cat > "$dir/kernel.json" <<JSON
{
  "argv": ["$HOME/.local/bin/datalab-kernel", "${name#datalab-}", "{connection_file}"],
  "display_name": "$display",
  "language": "$lang"
}
JSON
  echo "kernel: $display"
}
install_spec datalab-python3 "DataLab Python 3" python
install_spec datalab-xcpp23 "DataLab C++23" c++
install_spec datalab-xsql "DataLab SQL (MySQL)" sql
install_spec datalab-xpostgres "DataLab SQL (PostgreSQL)" sql
install_spec datalab-xsqlite "DataLab SQL (SQLite)" sql
install_spec datalab-ir "DataLab R" r
echo "Done. Reload the editor window, open a notebook, Select Kernel:"
echo "the DataLab kernels appear automatically. No URL, no token."
