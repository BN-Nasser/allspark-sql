# datalab — Jupyter + Spark with a MySQL SQL kernel

[![Docker Pulls](https://img.shields.io/docker/pulls/bnnasser/datalab?style=for-the-badge&logo=docker)](https://hub.docker.com/r/bnnasser/datalab)
[![Image Size](https://img.shields.io/docker/image-size/bnnasser/datalab/latest?style=for-the-badge&logo=docker)](https://hub.docker.com/r/bnnasser/datalab/tags)
[![Spark](https://img.shields.io/badge/Apache%20Spark-3.4.0-orange?style=for-the-badge&logo=apachespark)](https://spark.apache.org/)
[![MySQL](https://img.shields.io/badge/MySQL-8.0-blue?style=for-the-badge&logo=mysql)](https://www.mysql.com/)

A ready-to-run Jupyter notebook image (Jupyter docker-stacks base + Apache
Spark 3.4.0) with a custom **SQL (MySQL)** kernel: pick the kernel, type
SQL in a cell, get a result grid. Point it at a folder of database dumps
and a plain `USE sakila;` cell loads the dump into MySQL for you —
reliably, including the official sakila dump with its ~1 MB multi-row
INSERTs and `DELIMITER` trigger blocks.

## Quick start

```bash
docker pull bnnasser/datalab:latest
```

Run it next to MySQL 8 with Docker Compose. Save this as
`docker-compose.yml`, set real passwords in a `.env` file next to it, put
your dumps in `./databases/`, then `docker compose up -d` and open
<http://127.0.0.1:8888>.

```yaml
services:
  mysql-db:
    image: mysql:8.0
    command: --log-bin-trust-function-creators=1
    environment:
      MYSQL_ROOT_PASSWORD: ${MYSQL_ROOT_PASSWORD:?set it in .env}
      MYSQL_DATABASE: course
      MYSQL_USER: app
      MYSQL_PASSWORD: ${MYSQL_PASSWORD:?set it in .env}
    volumes:
      - mysql-data:/var/lib/mysql
    healthcheck:
      test: ["CMD", "mysqladmin", "ping", "-h", "localhost"]
      interval: 5s
      timeout: 3s
      retries: 20

  jupyter:
    image: bnnasser/datalab:latest
    depends_on:
      mysql-db:
        condition: service_healthy
    ports:
      - "127.0.0.1:8888:8888"
    environment:
      JUPYTER_TOKEN: ${JUPYTER_TOKEN:?set it in .env}
      MYSQL_KERNEL_HOST: mysql-db
      MYSQL_KERNEL_PORT: "3306"
      MYSQL_KERNEL_USER: app
      MYSQL_KERNEL_PASSWORD: ${MYSQL_PASSWORD:?set it in .env}
      MYSQL_KERNEL_DATABASE: course
      SQL_DATA_DIR: /home/jovyan/databases
    volumes:
      - ./databases:/home/jovyan/databases:ro
      - ./notebooks:/home/jovyan/work

volumes:
  mysql-data:
```

`.env` (never commit or share this file):

```dotenv
MYSQL_ROOT_PASSWORD=choose-a-strong-root-password
MYSQL_PASSWORD=choose-a-strong-app-password
JUPYTER_TOKEN=choose-a-long-random-token
```

The `app` user starts with rights on the `course` database only. Loading a
dump creates a new database, so grant rights per database you load:

```bash
docker compose exec mysql-db mysql -uroot -p \
  -e "GRANT ALL PRIVILEGES ON sakila.* TO 'app'@'%';"
```

## Kernels included

One image, every notebook you need — pick the kernel when you create
the notebook:

| Kernel | What you get |
|---|---|
| **Python 3** | Premium data-science stack: NumPy, Pandas, Matplotlib, Seaborn, Plotly, SciPy, scikit-learn, statsmodels, SymPy, NetworkX, XGBoost, LightGBM, Polars, PyArrow, openpyxl/xlrd, SQLAlchemy, psycopg2, DuckDB, Bokeh, Altair, ipywidgets, tqdm, joblib — on top of Spark 3.4 (PySpark) |
| **C++17** (also C++14) | xeus-cpp interactive C++23 with Boost, Eigen, fmt, spdlog, nlohmann/json, xtensor/xsimd, cxxopts, doctest, GoogleTest and Catch2 headers ready to `#include` — curated for learning C++ and small projects, no heavyweight stacks |
| **SQL (MySQL)** | The custom kernel described below: SQL cells, result grids, dump loading with `USE <name>;` |
| **R** | IRkernel, inherited from the Jupyter docker-stacks base |

```python
import pandas as pd, plotly.express as px, seaborn as sns
df = pd.DataFrame({"x": [1, 2, 3], "y": [4, 5, 6]})
px.line(df, x="x", y="y").show()
```

First C++ cell (pick the **C++23** kernel):

```cpp
#include <iostream>
std::cout << "Hello, C++!" << std::endl;
```

When you are ready for libraries:

```cpp
#include <nlohmann/json.hpp>
#include <Eigen/Dense>
nlohmann::json j = {{"answer", 42}};
Eigen::Vector3d v(1, 2, 3);
std::cout << j["answer"] << " " << v.sum() << std::endl;
```

Every release is verified in CI before publishing: the data-science
libraries import, a Python cell and a real C++17 cell execute, and the
sakila dump loads into MySQL 8 with the expected row counts.

## Using the SQL kernel

Create a notebook with the **SQL (MySQL)** kernel. The connection opens
when the kernel starts, so the first cell can already query:

```sql
USE sakila;
SELECT COUNT(*) FROM payment;
```

- `USE <name>;` — switches database, loading a matching dump from
  `SQL_DATA_DIR` first if it has not been loaded yet.
- `%databases` — list the dumps the kernel can see.
- `%import file.csv [table]` / `%import file.sql` — import into the
  current database.
- `%password NEW_PASSWORD` — reconnect with a different password (prefer
  setting `MYSQL_KERNEL_PASSWORD` in the environment instead).
- Everything else is sent to MySQL as SQL, with tab completion for
  keywords, databases, tables and columns.

## Dump loading

Drop dumps into the folder mounted at `SQL_DATA_DIR`
(default `/home/jovyan`): `sakila-db/*.sql` loads as database `sakila`,
`world-db/world.sql` as `world`, `dvdrental.sql` as `dvdrental`. On kernel
start, not-yet-loaded dumps are loaded; after that, `USE <name>;` loads on
demand. The loader handles, the way MySQL Workbench does when executing a
`.sql` file:

- plain `.sql`, `.sql.gz` and `.sql.zip` (including nested downloaded zips)
- `DELIMITER` blocks — triggers, procedures and functions stay intact
- multi-row INSERTs of any size, streamed in O(n): sakila (108 statements,
  largest over 1 MB) loads in seconds, verified in CI on every release
  (`payment=16044`, `film=1000`, `actor=200`, 6 triggers, 6 routines)
- UTF-8 BOM, CRLF, missing trailing semicolon, `DEFINER` stripping,
  `DROP`/`CREATE SCHEMA`
- progress messages in the cell output, and lock-wait timeouts so a stuck
  lock reports an error instead of hanging forever

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `MYSQL_KERNEL_HOST` | `mysql-db` | MySQL host the kernel connects to |
| `MYSQL_KERNEL_PORT` | `3306` | MySQL port |
| `MYSQL_KERNEL_USER` | `app` | MySQL user |
| `MYSQL_KERNEL_PASSWORD` | *(none)* | MySQL password — **always set this explicitly** |
| `MYSQL_KERNEL_DATABASE` | `course` | Database selected at kernel start |
| `SQL_DATA_DIR` | `/home/jovyan` | Folder scanned for database dumps |
| `JUPYTER_TOKEN` | *(generated)* | Token for the Jupyter web UI |

## Tags

| Tag | Contents |
|---|---|
| `latest`, `v11` | Current release: C++23 kernel (xeus-cpp) + premium data-science Python stack + fixed O(n) DELIMITER-aware dump loader (SQL kernel 1.2.1) + code formatters (black, sqlfluff, clang-format) |
| `v10` | Previous release: C++17 kernel (xeus-cling) with formatters |
| `v9` | Previous release: same stack without the Python/SQL formatters |
| `v8` | SQL kernel takes its password from the environment (credential-free kernel spec) |
| `v7` | Fixed O(n) DELIMITER-aware dump loader (SQL kernel 1.2) |
| `v6` | Previous release; loader stalls on large dumps such as sakila |
| `v5` … `v1` | Older releases, kept for rollback |

## Updating

```bash
docker compose pull jupyter
docker compose up -d jupyter
```

Your notebooks (`./notebooks`), dumps (`./databases`) and the MySQL data
volume are untouched by image updates. Pin a version tag (for example
`bnnasser/datalab:v9`) if you want updates to be explicit.

## Security

- Always set `MYSQL_KERNEL_PASSWORD` and `JUPYTER_TOKEN` yourself; never commit a real `.env`.
- The Compose example binds Jupyter to `127.0.0.1` only. Jupyter gives
  code execution to anyone who can reach it — do not publish port 8888 to
  the internet without proper authentication and TLS in front of it.
- Grant the kernel user per-database rights rather than global
  `ALL PRIVILEGES ON *.*` outside throwaway environments.
- This image is public and contains no credentials; keep yours in
  environment variables / `.env` only.

## Source

Kernel source, tests and the release pipeline:
<https://github.com/BN-Nasser/allspark-sql>
