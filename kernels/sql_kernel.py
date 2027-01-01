"""DataLab SQL kernel for PostgreSQL and SQLite (one file, two kernels).

Dialect comes from DATALAB_SQL_DIALECT (postgres|sqlite), set by the
kernelspec. PostgreSQL uses psycopg2 (already in the image); SQLite uses
the standard library. No extra packages, so this ships as a tiny layer.

Environment:
  PG_KERNEL_HOST/PORT/USER/PASSWORD/DATABASE  (defaults pg-db/5432/postgres//postgres)
  SQLITE_KERNEL_DB                            (default /home/jovyan/sqlite.db)

Magics: %password NEW, %tables, %databases (PostgreSQL).
Everything else is SQL; multiple statements per cell are supported and
each result set is shown as an HTML grid plus plain text.
"""
import html
import os
import re
import sqlite3

try:
    from ipykernel.kernelapp import IPKernelApp
    from ipykernel.kernelbase import Kernel
except ImportError:  # standalone import (tests) without ipykernel
    IPKernelApp = None
    Kernel = object

DIALECT = os.environ.get("DATALAB_SQL_DIALECT", "sqlite").lower()
MAX_ROWS = 1000


def split_statements(text):
    """Split SQL on ';' outside strings/comments. Returns non-empty parts."""
    parts, buf, i, quote = [], [], 0, None
    while i < len(text):
        ch, nxt = text[i], text[i + 1:i + 2]
        if quote:
            buf.append(ch)
            if ch == quote:
                if nxt == quote:  # escaped '' inside a string
                    buf.append(nxt); i += 2; continue
                quote = None
            i += 1; continue
        if ch in "'\"`":
            quote = ch; buf.append(ch); i += 1; continue
        if ch == "-" and nxt == "-":
            end = text.find("\n", i)
            i = len(text) if end == -1 else end
            continue
        if ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            i = len(text) if end == -1 else end + 2
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                parts.append(stmt)
            buf = []; i += 1; continue
        buf.append(ch); i += 1
    stmt = "".join(buf).strip()
    if stmt:
        parts.append(stmt)
    return parts


def tables_query(dialect):
    if dialect == "postgres":
        return ("SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_schema NOT IN ('pg_catalog','information_schema') "
                "ORDER BY 1, 2")
    return ("SELECT name AS table_name FROM sqlite_master "
            "WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name")


def render_grid(columns, rows):
    """(plain, html) for a result set, capped at MAX_ROWS shown."""
    shown = rows[:MAX_ROWS]
    plain_lines = [" | ".join(columns)]
    plain_lines += [" | ".join("" if v is None else str(v) for v in row) for row in shown]
    plain = "\n".join(plain_lines)
    if len(rows) > MAX_ROWS:
        plain += f"\n... ({len(rows)} rows, first {MAX_ROWS} shown)"
    head = "".join(f"<th>{html.escape(c)}</th>" for c in columns)
    body = "".join(
        "<tr>" + "".join(
            f"<td>{'' if v is None else html.escape(str(v))}</td>" for v in row) + "</tr>"
        for row in shown)
    grid = (f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
            f"<p>{len(rows)} row(s)</p>")
    return plain, grid


class SqlKernel(Kernel):
    implementation = "datalab-sql"
    implementation_version = "1.7.0"
    language = "sql"
    language_info = {"name": "sql", "mimetype": "text/x-sql", "file_extension": ".sql"}
    banner = "DataLab SQL kernel"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.dialect = DIALECT
        self.password = os.environ.get("PG_KERNEL_PASSWORD", "")
        self.conn = None

    # -- connection -----------------------------------------------------
    def connect(self):
        if self.conn is not None:
            return self.conn
        if self.dialect == "postgres":
            import psycopg2
            self.conn = psycopg2.connect(
                host=os.environ.get("PG_KERNEL_HOST", "pg-db"),
                port=int(os.environ.get("PG_KERNEL_PORT", "5432")),
                user=os.environ.get("PG_KERNEL_USER", "postgres"),
                password=self.password,
                dbname=os.environ.get("PG_KERNEL_DATABASE", "postgres"),
                connect_timeout=10)
            self.conn.autocommit = True
        else:
            path = os.environ.get("SQLITE_KERNEL_DB", "/home/jovyan/sqlite.db")
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            self.conn = sqlite3.connect(path)
            self.conn.isolation_level = None  # autocommit, like a CLI session
        return self.conn

    def reconnect(self):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None
        return self.connect()

    # -- execution ------------------------------------------------------
    def run_sql(self, code):
        """Execute a cell; return list of (plain, html_or_None) outputs."""
        outputs = []
        for stmt in split_statements(code):
            magic = re.match(r"%(\w+)\s*(.*)$", stmt, re.S)
            if magic:
                outputs.append((self.run_magic(magic.group(1).lower(),
                                               magic.group(2).strip()), None))
                continue
            cur = self.connect().cursor()
            try:
                cur.execute(stmt)
                if cur.description:
                    columns = [d[0] for d in cur.description]
                    rows = cur.fetchall()
                    outputs.append(render_grid(columns, rows))
                else:
                    n = cur.rowcount
                    outputs.append((f"OK ({n} row(s) affected)" if n >= 0 else "OK", None))
            finally:
                cur.close()
        return outputs or [("OK", None)]

    def run_magic(self, name, arg):
        if name == "password":
            if not arg:
                return "usage: %password NEW_PASSWORD"
            self.password = arg
            self.reconnect()
            return "password updated, reconnected"
        if name == "tables":
            plain, _ = self.run_sql(tables_query(self.dialect))[0]
            return plain
        if name == "databases":
            if self.dialect != "postgres":
                return f"SQLite database file: {os.environ.get('SQLITE_KERNEL_DB', '/home/jovyan/sqlite.db')}"
            plain, _ = self.run_sql(
                "SELECT datname AS database FROM pg_database WHERE datistemplate = false ORDER BY 1")[0]
            return plain
        return f"unknown magic %{name} (try %password, %tables, %databases)"

    def do_execute(self, code, silent, store_history=True,
                   user_expressions=None, allow_stdin=False):
        try:
            outputs = self.run_sql(code)
        except Exception as exc:  # report, keep the kernel alive
            if self.dialect == "postgres" and self.conn is not None:
                try:
                    self.conn.rollback()
                except Exception:
                    self.conn = None
            msg = f"{type(exc).__name__}: {exc}"
            if not silent:
                self.send_response(self.iopub_socket, "error", {
                    "ename": type(exc).__name__, "evalue": str(exc),
                    "traceback": [msg]})
            return {"status": "error", "execution_count": self.execution_count,
                    "ename": type(exc).__name__, "evalue": str(exc),
                    "traceback": [msg]}
        if not silent:
            for plain, grid in outputs:
                data = {"text/plain": plain}
                if grid:
                    data["text/html"] = grid
                self.send_response(self.iopub_socket, "display_data",
                                   {"data": data, "metadata": {}})
        return {"status": "ok", "execution_count": self.execution_count,
                "payload": [], "user_expressions": {}}

    def do_shutdown(self, restart):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:
                pass
            self.conn = None
        return {"status": "ok", "restart": restart}


if __name__ == "__main__" and IPKernelApp is not None:
    IPKernelApp.launch_instance(kernel_class=SqlKernel)
