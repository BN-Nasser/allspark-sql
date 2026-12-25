#!/usr/bin/env bash
set -euo pipefail
for d in "$HOME/.config/Code/User" "$HOME/.config/Antigravity IDE/User"; do
  mkdir -p "$d/snippets"
  cat > "$d/snippets/datalab.code-snippets" <<'JSON'
{
  "DataLab C++ start": {
    "scope": "cpp",
    "prefix": "cppstart",
    "body": [
      "#include <iostream>",
      "using namespace std;",
      "",
      "$0"
    ],
    "description": "C++ notebook/file starter"
  }
}
JSON
  echo "snippet installed: $d/snippets/datalab.code-snippets"
done
echo "In a C++ cell or file type: cppstart  then Tab"
