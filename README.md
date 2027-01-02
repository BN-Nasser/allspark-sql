# DataLab — Python, C++23, SQL (MySQL/PostgreSQL/SQLite) and R in one Jupyter image

[![Docker Hub](https://img.shields.io/docker/pulls/bnnasser/datalab?style=for-the-badge&logo=docker)](https://hub.docker.com/r/bnnasser/datalab)
[![Image size](https://img.shields.io/docker/image-size/bnnasser/datalab/latest?style=for-the-badge&logo=docker)](https://hub.docker.com/r/bnnasser/datalab/tags)
[![C++23](https://img.shields.io/badge/C%2B%2B-23-00599C?style=for-the-badge&logo=cplusplus)](https://isocpp.org/)
[![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![MySQL](https://img.shields.io/badge/MySQL-8.0-blue?style=for-the-badge&logo=mysql)](https://www.mysql.com/)
[![Spark](https://img.shields.io/badge/Apache%20Spark-3.4.0-orange?style=for-the-badge&logo=apachespark)](https://spark.apache.org/)

One image, every kernel you need for data work and learning to code.
Pull it, open a notebook, pick a kernel — no local installs, no tokens to
paste into your editor, nothing running at boot.

```bash
docker pull bnnasser/datalab:latest
```

![DataLab overview](docs/images/overview.png)

## Download DataLab Portable (Windows and Ubuntu/Linux, offline)

No Docker, no install, no internet, no token. Download the zip, unzip
it, and double-click — everything is inside: JupyterLab with premium
extensions, Python / C++23 / SQLite / MySQL / PostgreSQL kernels,
DataLab Studio for projects, pgAdmin and MySQL Workbench, and a
workspace folder you choose yourself.

| Your system | Download | Size |
| --- | --- | --- |
| **Windows** | [DataLabPortable-1.3.0-win64.zip](https://github.com/BN-Nasser/datalab-portable-releases/releases/download/v1.3.0/DataLabPortable-1.3.0-win64.zip) | ~1.20 GB |
| **Ubuntu / Linux** | Linux Portable 1.3.0 — download link coming with this release | ~1.20 GB |
| **Ubuntu / Linux (Docker)** | `docker pull bnnasser/datalab:latest` ([Docker Hub](https://hub.docker.com/r/bnnasser/datalab)) | — |

All releases: <https://github.com/BN-Nasser/datalab-portable-releases/releases>

> The Windows exe is not code-signed yet, so the first run may show a
> blue SmartScreen window: click **More info**, then **Run anyway**.
> That is only the first time.

![DataLab Portable: JupyterLab kernels](https://raw.githubusercontent.com/BN-Nasser/datalab-image/main/docs/images/portable-jupyterlab-kernels.png)

![DataLab Studio: projects, files and Run](https://raw.githubusercontent.com/BN-Nasser/datalab-image/main/docs/images/portable-studio.png)

![Python data-science notebook with a plot](https://raw.githubusercontent.com/BN-Nasser/datalab-image/main/docs/images/portable-python-notebook.png)

![C++23 notebook cell with %go](https://raw.githubusercontent.com/BN-Nasser/datalab-image/main/docs/images/portable-cpp-notebook.png)

![Database Explorer](https://raw.githubusercontent.com/BN-Nasser/datalab-image/main/docs/images/portable-database-explorer.png)

![SQL (SQLite) notebook result grid](https://raw.githubusercontent.com/BN-Nasser/datalab-image/main/docs/images/portable-sql-notebook.png)

### Which one should you pick?

| | Portable (Windows / Linux) | Docker image (this repo) |
| --- | --- | --- |
| Needs Docker | No | Yes |
| Install | None, unzip and run | `docker pull` |
| Internet | Not needed, fully offline | Only for the first pull |
| Token / password | None | Jupyter token you set |
| Studio, pgAdmin, Workbench | Included | JupyterLab only |
| Best for | Learning and working anywhere | Servers and editor integration |

## Kernels

| Kernel | What you get |
| --- | --- |
| **Python 3** | Full data-science stack (below), `input()` works as expected |
| **C++23** (and C++20) | xeus-cpp on clang 23, `<print>`, ranges, concepts |
| **SQL (MySQL)** | Custom kernel: type SQL in a cell, get a result grid |
| **SQL (PostgreSQL)** | Same grid, `%tables` / `%databases` / `%password` magics |
| **SQL (SQLite)** | File database kernel, same magics, zero setup |
| **R** | IRkernel with the tidyverse basics |

### C++ that behaves like Python

`cin` in a notebook cell opens a real input box, exactly like Python's
`input()` — including chained input, prompts, and cancel-and-rerun:

```cpp
string name;
int age;
cout << "please enter your name:\n";
cin >> name;
cout << "please enter your age:\n";
cin >> age;
cout << name << " is " << age << endl;
```

![C++23 cin input boxes](docs/images/cpp23-cin.png)

A `%go` first cell saves your includes once per notebook and prepends them
to every later cell:

```cpp
%go
#include <iostream>
#include <string>
using namespace std;
```

Shipped C++ libraries, each exercised in a notebook cell by the test
suite before every publish: **Eigen, Boost, fmt, nlohmann/json, spdlog,
cxxopts, doctest, GoogleTest, Catch2**, plus **gdb** and **clang-format**.

### SQL without the boilerplate

Point the kernel at a folder of dumps and a plain cell loads them:

```sql
USE sakila;
```

![SQL kernel result grid](docs/images/sql-kernel.png)

The loader handles the hard parts of real dumps: multi-row INSERTs,
`DELIMITER` trigger blocks, DEFINER clauses, BOM/CRLF, `.sql`, `.sql.gz`
and `.sql.zip` files, with progress and precise error locations.

### Python data science

numpy, pandas, matplotlib, seaborn, plotly, scipy, scikit-learn,
statsmodels, sympy, networkx, XGBoost, LightGBM, polars, pyarrow,
openpyxl, SQLAlchemy, DuckDB, bokeh, altair, ipywidgets, tqdm, joblib,
debugpy — imported and run for real in the publish tests, not just
installed.

![Python data science](docs/images/python-kernel.png)

## JupyterLab extensions (1.8.0)

A premium, ready-to-use JupyterLab — no setup after `docker pull`:

| Extension | What you get |
| --- | --- |
| **Database Explorer** | Sidebar tree of databases, tables and columns (SQLite pre-configured, MySQL/PostgreSQL too); click a table to see its columns, run SQL in place |
| **Language Server (LSP)** | Autocomplete, hover docs and live diagnostics while typing — Python (pylsp), C++ (clangd) and SQL (sql-language-server) |
| **Variable Inspector** | Sidebar table of every variable, its type and value |
| **Code Formatter** | One-click format with black + isort |
| **Execute Time** | Shows how long each cell took under the cell |
| **Git** | Status, stage and commit from inside JupyterLab |
| **Spreadsheet Editor** | Edit CSV/TSV files as a table |
| **Table of Contents + Debugger** | Built into JupyterLab, enabled and verified |

## Editor integration (VS Code / Antigravity)

Scripts in [`vscode-user/`](vscode-user/) wire the container into your
editor at user level, so they work from any folder and survive reinstalls
through Settings Sync:

- **Ctrl+Alt+R** runs the current Python / C++23 / SQL file — or the
  current notebook cell — inside the container, starting it on demand.
- **Ctrl+Alt+F** formats Python (black), SQL (sqlfluff) and C++
  (clang-format), including inside notebook cells.
- DataLab kernels appear automatically in **Select Kernel**; no Jupyter
  URL or token needed.
- `datalab start` / `stop` / `restart` / `status` manage JupyterLab, and
  double-clicking an `.ipynb` opens it in the browser, logged in.
- Containers start on demand only — nothing auto-starts at boot.

## Quick start (Docker Compose)

Save the included [`docker-compose.yml`](docker-compose.yml), put real
passwords in a local `.env` file next to it (never commit it), drop dumps
in `./databases/`, then:

```bash
docker compose up -d
```

Open <http://127.0.0.1:8888> and pick a kernel. Jupyter binds to
localhost only; keep it that way unless you add real authentication and
TLS in front of it.

## Configuration

| Variable | Purpose |
| --- | --- |
| `JUPYTER_TOKEN` | Token for the JupyterLab web UI |
| `MYSQL_KERNEL_HOST` / `MYSQL_KERNEL_PORT` | MySQL server the SQL kernel connects to |
| `MYSQL_KERNEL_USER` / `MYSQL_KERNEL_PASSWORD` | SQL kernel credentials (runtime only, never baked in) |
| `MYSQL_KERNEL_DATABASE` | Default database for the SQL kernel |
| `SQL_DATA_DIR` | Folder scanned for dumps to auto-load |
| `PG_KERNEL_HOST` / `PG_KERNEL_PORT` / `PG_KERNEL_USER` / `PG_KERNEL_PASSWORD` / `PG_KERNEL_DATABASE` | PostgreSQL kernel connection (runtime only) |
| `SQLITE_KERNEL_DB` | SQLite database file (default `/home/jovyan/sqlite.db`) |

Secrets are injected at runtime from your local `.env`; the image and this
repository contain none.

## Quality gate

Every publish runs the full suite inside the built image first: every
kernel, every library above, the exact `cin` lifecycle (input, chained
input, cancel-and-rerun), `%go`, formatters, and a real sakila load
against MySQL 8. If anything fails, nothing is published.

## Tags

- `latest` — always the newest tested release
- `1.8.0`, `1.7.0`, `1.6.2`, … — semantic-versioned releases for rollback (older `v15`-style tags remain)

## License

MIT. Built on the Jupyter docker-stacks base with Apache Spark 3.4.0.

## Community

Questions, problems or ideas: [GitHub Discussions](https://github.com/BN-Nasser/datalab-image/discussions)
