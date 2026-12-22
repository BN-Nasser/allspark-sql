# allspark-sql

JupyterLab with a SQL notebook that is already connected to MySQL. Open the notebook and run a query. There is no setup cell, no connection dialog and no kernel restart.

![The SQL notebook on a fresh container](https://raw.githubusercontent.com/BN-Nasser/allspark-sql/main/docs/img/lab-start.png)

## What is inside

| Component | Version |
| --- | --- |
| JupyterLab | 4.7.0 |
| Notebook | 7.7.0 |
| jupyter_server | 2.21.3 |
| ipykernel | 7.4.0 |
| grpcio | 1.86.1 |
| PyMySQL | 2.2.8 |
| Python, PySpark, R | from the all-spark base image |

Kernels: `python3`, `ir` (R), and `xsql`, shown in Jupyter as **SQL (MySQL)**.

The `xsql` kernel is the part this image adds. It opens the MySQL connection when the kernel starts, so a brand new notebook is connected before the first cell. It reads the connection from `MYSQL_KERNEL_HOST`, `MYSQL_KERNEL_PORT`, `MYSQL_KERNEL_USER`, `MYSQL_KERNEL_PASSWORD` and `MYSQL_KERNEL_DATABASE`, and it defaults to the database service in the compose file below.

## Quick start

```yaml
services:
  jupyter:
    image: bnnasser/allspark-sql:latest
    ports:
      - "8888:8888"
    environment:
      SQL_DATA_DIR: /home/jovyan/data
    volumes:
      - ./data:/home/jovyan/data
    depends_on:
      mysql-db:
        condition: service_healthy

  mysql-db:
    image: mysql:8.0
    environment:
      MYSQL_ROOT_PASSWORD: root_password
      MYSQL_DATABASE: course
      MYSQL_USER: app
      MYSQL_PASSWORD: app_password
    healthcheck:
      test: ["CMD", "mysqladmin", "ping", "-h", "127.0.0.1", "-uroot", "-proot_password"]
      interval: 5s
      timeout: 5s
      retries: 30
    volumes:
      - mysql-data:/var/lib/mysql
      - ./mysql-init:/docker-entrypoint-initdb.d:ro

volumes:
  mysql-data:
```

```bash
docker compose up -d
```

Open http://localhost:8888, open `SQL.ipynb`, run the first cell. The same compose file is in the image at `/home/jovyan/work/docker-compose.yml`.

## Loading your own dumps

Point `SQL_DATA_DIR` at a folder of `.sql` files. Every dump is found on the first cell and loaded on demand, and `USE <name>` loads one on the spot:

```
data/sakila-db/*.sql   -> sakila
data/world-db/*.sql    -> world
data/dvdrental.sql     -> dvdrental
data/sql/00.INIT.sql   -> sql      (a name MySQL reserves, quoted for you)
```

The loader handles what real dumps contain: `mysqldump` output with or without `CREATE DATABASE`, `--routines` and `--triggers` with `DEFINER=root`, `DELIMITER` blocks, `/*! ... */` comments, phpMyAdmin and MariaDB exports, `.sql.gz` and `.sql.zip`, a byte order mark, Windows line endings, a missing final semicolon, a dump that unpacks into a folder of the same name, and a half loaded database that needs rebuilding. Files named `01.create` and `02.data` keep their order; otherwise the schema runs before the data.

Loading is idempotent. A database that was loaded once is remembered in `_sql_meta.loaded` and is not loaded again.

## Autocomplete

Completion works while you type, not only on Tab.

![Database names after USE](https://raw.githubusercontent.com/BN-Nasser/allspark-sql/main/docs/img/lab-databases.png)

![Columns after SELECT](https://raw.githubusercontent.com/BN-Nasser/allspark-sql/main/docs/img/lab-columns.png)

- database names after `USE`, from one character
- tables after `FROM`, `JOIN`, `UPDATE`, `INTO`
- columns after `SELECT`, `WHERE`, `ORDER BY`, `GROUP BY`
- `database.` then its tables
- keywords and functions

## Ports and environment

| Variable | Default | What it does |
| --- | --- | --- |
| `SQL_DATA_DIR` | `/home/jovyan` | folder searched for dumps |
| `MYSQL_KERNEL_HOST` | `mysql-db` | MySQL host |
| `MYSQL_KERNEL_PORT` | `3306` | MySQL port |
| `MYSQL_KERNEL_USER` | `app` | MySQL user |
| `MYSQL_KERNEL_PASSWORD` | `app_password` | MySQL password |
| `MYSQL_KERNEL_DATABASE` | `course` | database the session starts in |

Port 8888 serves JupyterLab.

## Troubleshooting

**Every query fails with an access error.** The password in the image is a default. Run this once in any cell with your real password, then run the query again:

```
%password YOUR_PASSWORD
```

**`USE` says the database does not exist.** The name comes from the dump, not from the folder: `data/sakila-db` is `sakila`, `data/mysqldump-nocreatedb` is `mysqldump_nocreatedb`. `%databases` lists every name the kernel can see.

**A dump is not picked up.** It must end in `.sql`, `.sql.gz` or `.sql.zip`, and it must be under `SQL_DATA_DIR`. `%databases` shows what was found and whether it is loaded.

**A big dump looks slow the first time.** It is loaded once, in batches, with progress printed as it goes. Later sessions skip it.

**`sql` as a database name.** It is a reserved word. The kernel quotes names for you, so `USE sql;` works.

Source, compose file and the loader code: https://github.com/bn-nasser2/allspark-sql
