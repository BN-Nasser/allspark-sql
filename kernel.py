"""A Jupyter kernel that speaks MySQL and nothing else.

It is registered under the name ``xsql`` with the display name "SQL (MySQL)".
The connection is opened when the kernel starts, so a brand new notebook is
already connected: select the kernel, type SQL, get rows.

On start the kernel also looks in ``SQL_DATA_DIR`` (default ``/home/jovyan``) for
database dumps and loads the ones it has not loaded before:

    SQL_DATA_DIR/sakila-db/*.sql      -> database "sakila"
    SQL_DATA_DIR/world-db/world.sql   -> database "world"
    SQL_DATA_DIR/dvdrental.sql        -> database "dvdrental"

``USE <name>`` loads a matching dump on the spot if it has not been loaded yet,
so dropping a new dump in the folder and running ``USE`` is enough.

Three lines are understood on top of SQL:

    %password NEW_PASSWORD      use another password and reconnect
    %import FILE [TABLE]        load a .csv or a .sql file into the current database
    %databases                  list the dumps the kernel can see

Everything else is sent to MySQL as one statement.

Dump loading (v1.2): files are streamed through an O(n), DELIMITER-aware
splitter (plain .sql, .sql.gz and .sql.zip), executed one statement at a
time on a dedicated connection with autocommit off, periodic commits,
lock-wait timeouts so a stuck lock reports instead of hanging, and
throttled progress messages in the notebook output.  The previous loader
rescanned its accumulated buffer on every line, which is quadratic on a
dump like sakila (one ~1 MB multi-row INSERT), skipped DELIMITER lines so
trigger/procedure bodies were shredded, and committed every statement.
"""
import csv
import glob
import gzip
import html
import io
import os
import re
import time
import zipfile

try:
    import pymysql
except ImportError:  # standalone import (tests) without the driver
    pymysql = None

try:
    from ipykernel.kernelapp import IPKernelApp
    from ipykernel.kernelbase import Kernel
except ImportError:  # standalone import (tests) without ipykernel
    IPKernelApp = None
    Kernel = object

HOST = os.environ.get("MYSQL_KERNEL_HOST", "mysql-db")
PORT = int(os.environ.get("MYSQL_KERNEL_PORT", "3306"))
USER = os.environ.get("MYSQL_KERNEL_USER", "app")
PASSWORD = os.environ.get("MYSQL_KERNEL_PASSWORD", "app_password")
DATABASE = os.environ.get("MYSQL_KERNEL_DATABASE", "course")
DATA_DIR = os.environ.get("SQL_DATA_DIR", "/home/jovyan")

META_DB = "_sql_meta"
KEYWORDS = sorted(set("""
ADD ALL ALTER AND AS ASC BETWEEN BY CASE CREATE CROSS DATABASE DEFAULT DELETE DESC
DESCRIBE DISTINCT DROP ELSE END EXISTS EXPLAIN FALSE FROM FULL GROUP HAVING IF IN
INDEX INNER INSERT INTO IS JOIN KEY LEFT LIKE LIMIT NOT NULL OFFSET ON OR ORDER
OUTER PRIMARY REFERENCES REPLACE RIGHT SELECT SET SHOW TABLE THEN TRUE UNION
UNIQUE UPDATE USE VALUES VIEW WHEN WHERE WITH
""".split()))
PASSWORD_HINT = "%password YOUR_PASSWORD"
USE_STATEMENT = re.compile(r"^use\s+[`'\"]?([A-Za-z0-9_$]+)[`'\"]?\s*;?$", re.IGNORECASE)
SQLITE_SUFFIXES = (".db", ".sqlite", ".sqlite3")
DUMP_SUFFIXES = (".sql", ".sql.gz", ".sql.zip")


def database_name(entry):
    """sakila-db -> sakila, world-db -> world, dvdrental.sql -> dvdrental."""
    name = entry
    lowered = name.lower()
    for suffix in (".sql.gz", ".sql.zip", ".sql"):
        if lowered.endswith(suffix):
            name = name[:-len(suffix)]
            break
    name = re.sub(r"[-_ .]?(db|database|dump)$", "", name, flags=re.IGNORECASE)
    name = re.sub(r"\W+", "_", name).strip("_").lower()
    return name or "imported"


def statement_complete(text):
    """True when the text ends with a ';' that is not inside a string or comment."""
    quote = None
    block = False
    ends_statement = False
    index = 0
    while index < len(text):
        char = text[index]
        if block:
            if text[index:index + 2] == "*/":
                block = False
                index += 2
                continue
        elif quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        elif text[index:index + 2] == "/*":
            block = True
            index += 2
            continue
        elif text[index:index + 2] == "--":
            newline = text.find("\n", index)
            if newline == -1:
                break
            index = newline + 1
            continue
        elif char in "'\"`":
            quote = char
        elif char == ";":
            ends_statement = True
        elif not char.isspace():
            ends_statement = False
        index += 1
    return ends_statement and quote is None and not block


# ---- dump splitting ----------------------------------------------------
# Incremental, O(n), DELIMITER-aware.  The scan position only moves
# forward, statement text is kept as a list of slices joined once, and
# nothing ever rescans the accumulated statement -- the old loader did
# "".join(buffer) + statement_complete() on every line, which copies and
# rescans O(n^2) bytes on sakila's ~1 MB payment INSERT.

_DEFINER_RE = re.compile(
    r"\bDEFINER\s*=\s*(?:`[^`]*`|'[^']*'|\"[^\"]*\"|[\w.$-]+)"
    r"\s*@\s*(?:`[^`]*`|'[^']*'|\"[^\"]*\"|[\w.$%-]+)\s*",
    re.IGNORECASE)
_DELIMITER_DIRECTIVE_RE = re.compile(
    r"[ \t]*DELIMITER[ \t]+(\S+)[ \t]*\r?$", re.IGNORECASE)


def strip_definer(sql):
    """Remove DEFINER=... so dumps made as root@localhost load as app."""
    if "DEFINER" not in sql.upper():
        return sql
    return _DEFINER_RE.sub("", sql)


class _Scanner:
    """Feed text chunks, get complete statements.  See module docstring."""

    def __init__(self):
        self.delimiter = ";"
        self.delimiter_blocks = 0
        self._parts = []
        self._has_code = False
        self._at_line_start = True
        self._buf = ""
        self._compile()

    def _compile(self):
        self._token_re = re.compile(
            r"(?P<quote>['\"`])"
            r"|(?P<linecomment>--[ \t\r\n]|#)"
            r"|(?P<blockcomment>/\*)"
            r"|(?P<delim>" + re.escape(self.delimiter) + r")"
            r"|(?P<newline>\n)")

    def _emit(self, out):
        stmt = "".join(self._parts).strip()
        self._parts = []
        self._has_code = False
        if stmt:
            out.append(stmt)

    def _append(self, text, code=True):
        if text:
            self._parts.append(text)
            if code and text.strip():
                self._has_code = True

    def feed(self, chunk, final=False):
        text = self._buf + chunk
        self._buf = ""
        out = []
        pos = 0
        n = len(text)

        while pos < n:
            # DELIMITER directive: only at line start, empty statement.
            # Bare "--" comment lines are consumed as comments below, so
            # they cannot suppress directive recognition (sakila trap).
            if self._at_line_start and not self._has_code:
                nl = text.find("\n", pos)
                if nl == -1 and not final:
                    if n - pos < 4096:
                        break
                else:
                    line = text[pos:nl if nl != -1 else n]
                    match = _DELIMITER_DIRECTIVE_RE.match(line)
                    if match:
                        self.delimiter = match.group(1)
                        if self.delimiter != ";":
                            self.delimiter_blocks += 1
                        self._compile()
                        self._parts = []
                        pos = (nl + 1) if nl != -1 else n
                        self._at_line_start = True
                        continue

            match = self._token_re.search(text, pos)
            if match is None:
                keep = 0 if final else max(len(self.delimiter), 2)
                end = n if final else max(pos, n - keep)
                self._append(text[pos:end])
                if end > pos:
                    self._at_line_start = text[end - 1] == "\n"
                pos = end
                break

            start, end = match.start(), match.end()
            if start > pos:
                segment = text[pos:start]
                self._append(segment)
                self._at_line_start = segment.endswith("\n")

            kind = match.lastgroup
            if kind == "newline":
                self._append("\n", code=False)
                self._at_line_start = True
                pos = end
            elif kind == "delim":
                if end == n and not final:
                    pos = start
                    break
                self._emit(out)
                self._at_line_start = False
                pos = end
            elif kind == "quote":
                consumed = self._consume_quoted(text, start, final)
                if consumed is None:
                    pos = start
                    break
                pos = consumed
                self._at_line_start = False
            elif kind == "linecomment":
                if text[end - 1] == "\n":
                    pos = end  # bare "--" line, already consumed
                    self._at_line_start = True
                    continue
                nl = text.find("\n", end)
                if nl == -1 and not final:
                    pos = start
                    break
                pos = nl if nl != -1 else n
            elif kind == "blockcomment":
                consumed = self._consume_block_comment(text, start, final)
                if consumed is None:
                    pos = start
                    break
                pos = consumed
                self._at_line_start = False

        self._buf = text[pos:]
        if final:
            if self._buf:
                self._append(self._buf)
                self._buf = ""
            self._emit(out)  # trailing statement without delimiter
        return out

    def _consume_quoted(self, text, start, final):
        quote = text[start]
        index = start + 1
        n = len(text)
        while index < n:
            char = text[index]
            if char == "\\" and quote != "`":
                index += 2
                continue
            if char == quote:
                if index + 1 < n and text[index + 1] == quote:
                    index += 2
                    continue
                if index + 1 == n and not final:
                    return None
                self._append(text[start:index + 1])
                return index + 1
            index += 1
        if not final:
            return None
        self._append(text[start:n])
        return n

    def _consume_block_comment(self, text, start, final):
        # Conditional comments /*!40101 ... */ are code: keep verbatim.
        end = text.find("*/", start + 2)
        if end == -1:
            if not final:
                return None
            end = len(text) - 2
        if text.startswith("/*!", start):
            self._append(text[start:end + 2])
        return end + 2


def iter_statements(stream, scanner=None):
    """Yield statements from a text stream, incrementally."""
    scanner = scanner if scanner is not None else _Scanner()
    first = True
    for chunk in stream:
        if first:
            chunk = chunk.lstrip("\ufeff")
            first = False
        if "\r\n" in chunk:
            chunk = chunk.replace("\r\n", "\n")
        yield from scanner.feed(chunk)
    yield from scanner.feed("", final=True)


def split_statements(script):
    """Split SQL text into single statements (cell code and small files).

    Same O(n) DELIMITER-aware splitter as the dump loader, so a cell can
    contain a trigger/procedure definition too.
    """
    scanner = _Scanner()
    return scanner.feed(script.lstrip("\ufeff").replace("\r\n", "\n"),
                        final=True)


class _ChainReader(io.RawIOBase):
    """Concatenate binary streams (zip members), resetting the delimiter
    between members so one file cannot glue itself to the next."""

    def __init__(self, streams):
        self._streams = list(streams)
        self._pending = b""

    def readable(self):
        return True

    def readinto(self, buffer):
        while not self._pending:
            if not self._streams:
                return 0
            chunk = self._streams[0].read(len(buffer))
            if chunk:
                self._pending = chunk
            else:
                self._streams.pop(0)
                if self._streams:
                    self._pending = b"\nDELIMITER ;\n"
        count = min(len(buffer), len(self._pending))
        buffer[:count] = self._pending[:count]
        self._pending = self._pending[count:]
        return count


def file_rank(path):
    """Schema before data, whatever the file names sort like."""
    name = os.path.basename(path).lower()
    if re.search(r"schema|structure|create|ddl|tables?", name):
        return 0
    if re.search(r"data|insert|rows|values|load", name):
        return 2
    return 1


def ordered(files):
    """Numbered files keep their numbers; otherwise schema comes before data."""
    names = [os.path.basename(path) for path in files]
    if names and all(re.match(r"^\d", name) for name in names):
        return sorted(files, key=lambda path: os.path.basename(path))
    return sorted(files, key=lambda path: (file_rank(path), os.path.basename(path)))


CLIENT_ONLY = ("SOURCE", "DELIMITER", "\\.")
PROMPT_JUNK = ("MYSQL>", "->", "+--", "|", "QUERY OK", "ROWS MATCHED", "AFFECTED")


def is_client_noise(line):
    """Lines a mysql client understands and a server does not."""
    upper = line.upper()
    if upper.startswith(CLIENT_ONLY) or line.startswith("\\."):
        return True
    return upper.startswith(PROMPT_JUNK)


def column_type(values):
    values = [value for value in values if value != ""]
    if not values:
        return "TEXT"
    try:
        [int(value) for value in values]
        return "BIGINT"
    except ValueError:
        pass
    try:
        [float(value) for value in values]
        return "DOUBLE"
    except ValueError:
        pass
    return "VARCHAR(255)" if max(len(value) for value in values) <= 255 else "TEXT"


def open_dump(path):
    """Text stream for a .sql / .sql.gz / .sql.zip dump.

    Zip members are searched at any depth (downloaded dumps often unpack
    one level deeper, e.g. sakila-db/sakila-db/*.sql) and read schema
    before data.  utf-8-sig strips a BOM; errors='replace' keeps one bad
    byte from killing the load.
    """
    lowered = path.lower()
    if lowered.endswith(".gz"):
        raw = gzip.open(path, "rb")
        return io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace",
                                newline="")
    if lowered.endswith(".zip"):
        archive = zipfile.ZipFile(path)
        members = [name for name in archive.namelist()
                   if name.lower().endswith(".sql")]
        if not members:
            raise ValueError(f"no .sql file inside {path}")
        members = ordered(members)
        raw = io.BufferedReader(
            _ChainReader([archive.open(name) for name in members]))
        return io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace",
                                newline="")
    raw = open(path, "rb")
    return io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace",
                            newline="")


# Session settings for the loading connection.  lock_wait_timeout bounds
# metadata-lock waits (default: one year -- the silent-stall classic);
# innodb_lock_wait_timeout bounds row-lock waits.  FOREIGN_KEY_CHECKS /
# UNIQUE_CHECKS off is what mysqldump itself emits.  All session-scoped,
# restored afterwards.  A dump's own SET SQL_MODE is left alone.
_LOAD_SETTINGS = (
    "SET SESSION lock_wait_timeout = 30",
    "SET SESSION innodb_lock_wait_timeout = 30",
    "SET SESSION FOREIGN_KEY_CHECKS = 0",
    "SET SESSION UNIQUE_CHECKS = 0",
)
_RESTORE_SETTINGS = (
    "SET SESSION FOREIGN_KEY_CHECKS = 1",
    "SET SESSION UNIQUE_CHECKS = 1",
)


def _drain(cursor):
    """Read every result set; an unread one blocks the next execute."""
    if getattr(cursor, "description", None):
        cursor.fetchall()
    nextset = getattr(cursor, "nextset", None)
    if nextset is not None:
        while nextset():
            if getattr(cursor, "description", None):
                cursor.fetchall()


def _exec(cursor, statement):
    cursor.execute(statement)
    _drain(cursor)


def execute_dump(conn, path, database, progress=None):
    """Stream one dump file into MySQL over a dedicated connection.

    One statement per execute (no multi-statement strings: undrained
    result sets wedge the driver and error attribution is lost),
    autocommit off with periodic commits, every result drained.
    ``progress(executed)`` is called after each statement; the caller
    throttles it.  Returns the number of statements executed.
    """
    executed = 0
    current = database
    conn.autocommit(False)
    cursor = conn.cursor()
    try:
        for setting in _LOAD_SETTINGS:
            _exec(cursor, setting)
        try:
            conn.select_db(database)
        except Exception:  # noqa: BLE001 - the file may create it itself
            current = None
        since_commit = 0
        last_commit = time.monotonic()
        tables_locked = False
        with open_dump(path) as stream:
            chunks = iter(lambda: stream.read(1 << 16), "")
            for raw in iter_statements(chunks):
                statement = raw.strip()
                if not statement:
                    continue
                first_line = statement.split("\n", 1)[0].strip()
                if is_client_noise(first_line):
                    continue
                if re.match(r"create\b", statement, re.IGNORECASE):
                    statement = strip_definer(statement)
                if current is None:
                    try:
                        conn.select_db(database)
                        current = database
                    except Exception:  # noqa: BLE001 - file recreates it
                        pass
                try:
                    _exec(cursor, statement)
                except Exception as exc:
                    # Creating a database we already made, or dropping
                    # one that is not there yet, is not a failure.
                    code = exc.args[0] if getattr(exc, "args", None) else None
                    if code not in (1007, 1008) or not re.match(
                            r"^\s*(?:create|drop)\s+database\b", statement,
                            re.IGNORECASE):
                        try:
                            conn.rollback()
                        except Exception:  # noqa: BLE001
                            pass
                        preview = " ".join(statement.split())[:200]
                        raise RuntimeError(
                            f"statement #{executed + 1} failed: {exc}\n"
                            f"  statement starts: {preview}") from exc
                executed += 1
                since_commit += 1
                if re.match(r"lock\s+tables\b", statement, re.IGNORECASE):
                    tables_locked = True
                elif re.match(r"unlock\s+tables\b", statement, re.IGNORECASE):
                    tables_locked = False
                use = re.match(r"^\s*use\s+[`'\"]?([\w$]+)", statement,
                               re.IGNORECASE)
                dropped = re.match(
                    r"^\s*drop\s+database\s+(?:if\s+exists\s+)?[`'\"]?([\w$]+)",
                    statement, re.IGNORECASE)
                created = re.match(
                    r"^\s*create\s+database\s+(?:if\s+not\s+exists\s+)?"
                    r"[`'\"]?([\w$]+)", statement, re.IGNORECASE)
                if use:
                    current = use.group(1).lower()
                elif dropped and current and dropped.group(1).lower() == current:
                    current = None
                elif created and current is None:
                    current = created.group(1).lower()
                    try:
                        conn.select_db(current)
                    except Exception:  # noqa: BLE001 - next statement says why
                        current = None
                now = time.monotonic()
                # COMMIT releases LOCK TABLES, so never commit mid-lock.
                if not tables_locked and (
                        since_commit >= 1000 or now - last_commit >= 5.0):
                    conn.commit()
                    since_commit = 0
                    last_commit = now
                if progress is not None:
                    progress(executed)
        conn.commit()
    finally:
        for setting in _RESTORE_SETTINGS:
            try:
                _exec(cursor, setting)
            except Exception:  # noqa: BLE001
                pass
        try:
            conn.commit()
        except Exception:  # noqa: BLE001
            pass
        cursor.close()
        try:
            conn.autocommit(True)
        except Exception:  # noqa: BLE001
            pass
    return executed



class MySQLKernel(Kernel):
    implementation = "mysql-kernel"
    implementation_version = "1.2"
    language = "sql"
    language_version = "8.0"
    language_info = {
        "name": "sql",
        "mimetype": "text/x-sql",
        "file_extension": ".sql",
        "codemirror_mode": "sql",
    }
    banner = f"MySQL kernel. Connected to {DATABASE} on {HOST}:{PORT} as {USER}."

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.password = PASSWORD
        self.conn = None
        self.pending = []
        self.cache = {}
        self._executing = False
        self.connect()
        self.scan_data_dir()

    # ---- talking to the front end -------------------------------------
    def ok(self):
        return {"status": "ok", "execution_count": self.execution_count,
                "payload": [], "user_expressions": {}}

    def failed(self, message, ename="SQLError"):
        self.send_response(self.iopub_socket, "error",
                           {"ename": ename, "evalue": message, "traceback": [message]})
        return {"status": "error", "execution_count": self.execution_count,
                "ename": ename, "evalue": message, "traceback": [message]}

    def say(self, text):
        if not text.endswith("\n"):
            text += "\n"
        self.send_response(self.iopub_socket, "stream", {"name": "stdout", "text": text})

    def show(self, data):
        self.send_response(self.iopub_socket, "execute_result",
                           {"execution_count": self.execution_count, "data": data,
                            "metadata": {}})

    def flush_pending(self):
        if self.pending:
            self.say("".join(self.pending))
            self.pending = []

    # ---- the connection -----------------------------------------------
    def connect(self):
        try:
            self.conn = pymysql.connect(host=HOST, port=PORT, user=USER,
                                        password=self.password, database=DATABASE,
                                        charset="utf8mb4", autocommit=True,
                                        connect_timeout=10)
            return None
        except Exception as exc:  # noqa: BLE001 - shown to the user as it is
            self.conn = None
            return exc

    def connection_problem(self, exc):
        return (f"MySQL: cannot connect to {HOST}:{PORT} as {USER} on {DATABASE}: {exc}\n"
                f"If the password is different, run this line with the right one and "
                f"run your query again:\n{PASSWORD_HINT}")

    def ensure_connection(self):
        if self.conn is not None:
            try:
                self.conn.ping(reconnect=True)
                return True
            except Exception:  # noqa: BLE001 - reconnect below
                self.conn = None
        exc = self.connect()
        if exc is None:
            return True
        self.say(self.connection_problem(exc))
        return False

    # ---- finding dumps -------------------------------------------------
    def find_sources(self):
        """Every database the data folder offers, as name -> list of dump files.

        Plain .sql, .sql.gz and .sql.zip, at the top level, in a folder,
        or one level deeper inside a folder (sakila-db/sakila-db/*.sql).
        """
        found = {}
        if not os.path.isdir(DATA_DIR):
            return found
        for entry in sorted(os.listdir(DATA_DIR)):
            path = os.path.join(DATA_DIR, entry)
            if os.path.isdir(path):
                scripts = []
                for pattern in ("*.sql", "*.sql.gz", "*.sql.zip",
                                "*/*.sql", "*/*.sql.gz", "*/*.sql.zip"):
                    scripts.extend(glob.glob(os.path.join(path, pattern)))
                if scripts:
                    found.setdefault(database_name(entry), ordered(scripts))
            elif entry.lower().endswith(DUMP_SUFFIXES):
                found.setdefault(database_name(entry), [path])
        return found

    def skipped_sqlite(self):
        if not os.path.isdir(DATA_DIR):
            return []
        return sorted(entry for entry in os.listdir(DATA_DIR)
                      if entry.lower().endswith(SQLITE_SUFFIXES))

    def recorded(self, name):
        """True when a load of this database finished and was written down."""
        try:
            with self.conn.cursor() as cursor:
                cursor.execute(f"SELECT COUNT(*) FROM `{META_DB}`.`loaded` "
                               "WHERE db_name = %s", (name,))
                return cursor.fetchone()[0] > 0
        except Exception:  # noqa: BLE001 - no bookkeeping yet
            return False

    def state(self, name):
        """loaded (finished once), partial (exists but not finished) or missing."""
        if not self.ensure_connection():
            return "missing"
        with self.conn.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM information_schema.SCHEMATA "
                           "WHERE SCHEMA_NAME = %s", (name,))
            if not cursor.fetchone()[0]:
                return "missing"
            cursor.execute("SELECT COUNT(*) FROM information_schema.TABLES "
                           "WHERE TABLE_SCHEMA = %s AND TABLE_NAME NOT LIKE '\\_%%'", (name,))
            tables = cursor.fetchone()[0]
        return "loaded" if tables and self.recorded(name) else "partial"

    # ---- loading dumps -------------------------------------------------
    def load_connection(self):
        """A dedicated connection for loading, separate from queries.

        Loading on the query connection (or while it holds an open
        transaction) is how metadata locks stall a load silently.
        max_allowed_packet is raised so multi-megabyte INSERTs fit.
        """
        return pymysql.connect(host=HOST, port=PORT, user=USER,
                               password=self.password, charset="utf8mb4",
                               autocommit=False, connect_timeout=10,
                               max_allowed_packet=64 * 1024 * 1024)

    def run_script(self, path, database, progress=None):
        """Stream one dump file on its own connection.  See execute_dump."""
        conn = self.load_connection()
        try:
            return execute_dump(conn, path, database, progress=progress)
        finally:
            conn.close()

    def mark_loaded(self, name, source, statements):
        with self.conn.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{META_DB}`")
            cursor.execute(
                f"CREATE TABLE IF NOT EXISTS `{META_DB}`.`loaded` ("
                "db_name VARCHAR(64) PRIMARY KEY, source VARCHAR(512), "
                "statements INT, loaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
            cursor.execute(
                f"INSERT INTO `{META_DB}`.`loaded` (db_name, source, statements) "
                "VALUES (%s, %s, %s) ON DUPLICATE KEY UPDATE source = VALUES(source), "
                "statements = VALUES(statements), loaded_at = CURRENT_TIMESTAMP",
                (name, source, statements))

    def load_database(self, name, files):
        """Create the database and load its dump. Raises RuntimeError naming the file."""
        if not self.ensure_connection():
            raise RuntimeError("not connected")
        # Nothing on the query connection may hold metadata locks while
        # the loader drops/creates tables on its own connection.
        try:
            self.conn.commit()
            self.conn.rollback()
        except Exception:  # noqa: BLE001 - autocommit connection anyway
            pass
        with self.conn.cursor() as cursor:
            cursor.execute(f"DROP DATABASE IF EXISTS `{name}`")
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{name}`")
        started = time.monotonic()
        statements = 0
        for path in files:
            relative = os.path.relpath(path, DATA_DIR)
            base = statements
            last_say = [0.0]

            def progress(done, relative=relative, base=base, last_say=last_say):
                if not self._executing:
                    return
                now = time.monotonic()
                if now - last_say[0] >= 0.5:
                    last_say[0] = now
                    self.say(f"{name}: loading {relative} ... "
                             f"{base + done} statements, "
                             f"{now - started:.1f}s")

            try:
                statements += self.run_script(path, name, progress=progress)
            except Exception as exc:  # noqa: BLE001 - report the file, keep going
                raise RuntimeError(f"{relative}: {exc}") from exc
        self.mark_loaded(name, ", ".join(os.path.relpath(path, DATA_DIR) for path in files),
                         statements)
        # Land the query session on the database that was just loaded.
        try:
            self.conn.select_db(name)
        except Exception:  # noqa: BLE001 - USE will say why if it fails
            pass
        self.cache = {}
        return (f"{name}: loaded {statements} statements from "
                f"{', '.join(os.path.relpath(path, DATA_DIR) for path in files)} "
                f"in {time.monotonic() - started:.1f}s")

    def scan_data_dir(self):
        """Load every dump that is not in the database yet, one line each."""
        if not os.path.isdir(DATA_DIR):
            self.pending.append(f"{DATA_DIR} is not there, no dumps to load\n")
            return
        for entry in self.skipped_sqlite():
            self.pending.append(f"{entry}: sqlite file, left alone\n")
        for name, files in self.find_sources().items():
            if self.state(name) == "loaded":
                continue
            try:
                self.pending.append(self.load_database(name, files) + "\n")
            except Exception as exc:  # noqa: BLE001 - one bad dump must not stop the rest
                self.pending.append(f"{name}: could not load it: {exc}\n")

    # ---- completion ----------------------------------------------------
    def schema(self):
        """Tables and columns of the database this session is on, cached per database."""
        if self.conn is None:
            return [], {}
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT DATABASE()")
                database = cursor.fetchone()[0]
        except Exception:  # noqa: BLE001 - no suggestions then
            return [], {}
        if not database:
            return [], {}
        if self.cache.get("database") == database:
            return self.cache["tables"], self.cache["columns"]
        tables, columns = [], {}
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT TABLE_NAME FROM information_schema.TABLES "
                               "WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME", (database,))
                tables = [row[0] for row in cursor.fetchall()]
                cursor.execute("SELECT TABLE_NAME, COLUMN_NAME FROM information_schema.COLUMNS "
                               "WHERE TABLE_SCHEMA = %s "
                               "ORDER BY TABLE_NAME, ORDINAL_POSITION", (database,))
                for table, column in cursor.fetchall():
                    columns.setdefault(table, []).append(column)
        except Exception:  # noqa: BLE001 - no suggestions then
            pass
        self.cache = {"database": database, "tables": tables, "columns": columns}
        return tables, columns

    def database_names(self):
        """Every database on the server, so USE can offer them."""
        if self.conn is None:
            return []
        cached = getattr(self, "_databases", None)
        if cached and time.time() - cached[0] < 20:
            return cached[1]
        names = []
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT SCHEMA_NAME FROM information_schema.SCHEMATA "
                               "WHERE SCHEMA_NAME NOT IN "
                               "('information_schema','mysql','performance_schema','sys',%s) "
                               "ORDER BY SCHEMA_NAME", (META_DB,))
                names = [row[0] for row in cursor.fetchall()]
        except Exception:  # noqa: BLE001 - no suggestions then
            pass
        self._databases = (time.time(), names)
        return names

    def tables_in(self, database):
        """Tables of any database, for db.table suggestions."""
        if self.conn is None:
            return []
        cache = getattr(self, "_tables_by_db", {})
        if database in cache:
            return cache[database]
        names = []
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT TABLE_NAME FROM information_schema.TABLES "
                               "WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME", (database,))
                names = [row[0] for row in cursor.fetchall()]
        except Exception:  # noqa: BLE001 - no suggestions then
            pass
        cache[database] = names
        self._tables_by_db = cache
        return names

    def do_complete(self, code, cursor_pos):
        text = code[:cursor_pos]
        tables, columns = self.schema()
        databases = self.database_names()

        # a database is already typed: sakila.act -> tables of sakila
        dotted = re.search(r"([\w$]+)\.([\w$]*)$", text)
        if dotted:
            prefix = dotted.group(2)
            start = cursor_pos - len(prefix)
            candidates = self.tables_in(dotted.group(1))
            matches, seen = [], set()
            for word in candidates:
                if word.lower().startswith(prefix.lower()) and word.lower() not in seen:
                    seen.add(word.lower())
                    matches.append(word)
            return {"status": "ok", "matches": matches[:50], "cursor_start": start,
                    "cursor_end": cursor_pos, "metadata": {}}

        prefix = re.search(r"[\w$]*$", text).group(0)
        start = cursor_pos - len(prefix)
        before = text[:start].lower()
        if re.match(r"^\s*use\s+$", before):
            # USE <database>
            candidates = databases
        elif re.search(r"\b(from|join|into|update|table|describe|desc)\s+[\w$]*$", before):
            candidates = list(tables)
            if not [name for name in candidates if name.lower().startswith(prefix.lower())]:
                # nothing by that name here: offer the other databases as db.table
                for database in databases:
                    candidates += [f"{database}.{name}" for name in self.tables_in(database)]
                if not tables:
                    candidates += databases
        elif re.search(r"\b(select|where|and|or|on|having|set|by)\b", before):
            named = [table for table in tables
                     if re.search(r"\b%s\b" % re.escape(table.lower()), code.lower())]
            candidates = [column for table in named for column in columns.get(table, [])]
            if not candidates:
                candidates = [column for values in columns.values() for column in values]
        else:
            candidates = KEYWORDS + list(tables)
        matches, seen = [], set()
        for word in candidates:
            if word.lower().startswith(prefix.lower()) and word.lower() not in seen:
                seen.add(word.lower())
                matches.append(word)
        return {"status": "ok", "matches": matches[:50], "cursor_start": start,
                "cursor_end": cursor_pos, "metadata": {}}

    # ---- running things -----------------------------------------------
    def switch_database(self, name):
        """Load the dump if this database was never loaded, then switch to it."""
        if self.state(name) != "loaded":
            files = self.find_sources().get(name.lower())
            if files:
                try:
                    self.say(self.load_database(name, files))
                except Exception as exc:  # noqa: BLE001 - name the dump
                    self.say(f"{name}: could not load it: {exc}")
                    raise
        self.run_sql(f"USE `{name}`")

    def run_statements(self, statements):
        """A cell with several statements: run them in order, show the last result."""
        if not self.ensure_connection():
            return self.failed("not connected", "ConnectionError")
        last_table = None
        for statement in statements:
            use = USE_STATEMENT.match(statement)
            try:
                if use:
                    self.switch_database(use.group(1))
                else:
                    with self.conn.cursor() as cursor:
                        cursor.execute(statement)
                        if cursor.description:
                            last_table = self.table([column[0] for column in cursor.description],
                                                    cursor.fetchall())
                        else:
                            self.say(f"Query OK, {cursor.rowcount} row(s) affected")
            except Exception as exc:  # noqa: BLE001 - the message is the output
                message = str(exc)
                if "Access denied" in message or "authentication" in message.lower():
                    message = message + "\n" + PASSWORD_HINT
                return self.failed(message)
        if last_table:
            self.show(last_table)
        else:
            self.say(f"{len(statements)} statements OK")
        return self.ok()

    def table(self, columns, rows):
        cells = [["NULL" if value is None else str(value) for value in row] for row in rows]
        widths = [len(column) for column in columns]
        for row in cells:
            for index, value in enumerate(row):
                widths[index] = max(widths[index], len(value))
        header = " | ".join(column.ljust(widths[index]) for index, column in enumerate(columns))
        rule = "-+-".join("-" * width for width in widths)
        body = "\n".join(" | ".join(value.ljust(widths[index]) for index, value in enumerate(row))
                         for row in cells)
        count = len(rows)
        summary = "Empty set" if count == 0 else f"{count} row{'s' if count != 1 else ''} in set"
        plain = "\n".join([summary, header, rule, body]) if count else summary
        html_rows = "".join(
            "<tr>" + "".join(f"<td>{html.escape(value)}</td>" for value in row) + "</tr>"
            for row in cells)
        html_table = ("<table><thead><tr>"
                      + "".join(f"<th>{html.escape(column)}</th>" for column in columns)
                      + f"</tr></thead><tbody>{html_rows}</tbody></table><p>{summary}</p>")
        return {"text/plain": plain, "text/html": html_table}

    def show_fallback(self, statement):
        """information_schema behind a SHOW, for a server or driver that will not render it."""
        text = statement.strip().rstrip(";").strip()
        lowered = re.sub(r"\s+", " ", text.lower())
        if lowered == "show databases":
            return "SELECT SCHEMA_NAME AS `Database` FROM information_schema.SCHEMATA"
        if lowered.startswith("show tables"):
            match = re.search(r"\b(?:from|in)\s+[`']?(\w+)[`']?", text, re.IGNORECASE)
            database = f"'{match.group(1)}'" if match else "DATABASE()"
            return ("SELECT TABLE_NAME AS `Tables` FROM information_schema.TABLES "
                    f"WHERE TABLE_SCHEMA = {database} ORDER BY TABLE_NAME")
        match = re.match(r"show\s+(?:full\s+)?columns\s+(?:from|in)\s+[`']?(\w+)[`']?", text,
                         re.IGNORECASE)
        if match:
            return ("SELECT COLUMN_NAME AS `Field`, COLUMN_TYPE AS `Type`, "
                    "IS_NULLABLE AS `Null`, COLUMN_KEY AS `Key`, COLUMN_DEFAULT AS `Default`, "
                    "EXTRA FROM information_schema.COLUMNS "
                    f"WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = '{match.group(1)}' "
                    "ORDER BY ORDINAL_POSITION")
        match = re.match(r"show\s+(?:index|indexes|keys)\s+(?:from|in)\s+[`']?(\w+)[`']?", text,
                         re.IGNORECASE)
        if match:
            return ("SELECT * FROM information_schema.STATISTICS "
                    f"WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = '{match.group(1)}'")
        return None

    def run_sql(self, statement):
        with self.conn.cursor() as cursor:
            cursor.execute(statement)
            if cursor.description:
                columns = [column[0] for column in cursor.description]
                self.show(self.table(columns, cursor.fetchall()))
            else:
                self.say(f"Query OK, {cursor.rowcount} row(s) affected")

    def current_database(self):
        try:
            with self.conn.cursor() as cursor:
                cursor.execute("SELECT DATABASE()")
                return cursor.fetchone()[0] or DATABASE
        except Exception:  # noqa: BLE001
            return DATABASE

    def import_file(self, arguments):
        parts = arguments.split()
        if not parts:
            self.say("Usage: %import data/file.csv [table_name]   or   %import data/file.sql")
            return
        path = parts[0] if os.path.isabs(parts[0]) else os.path.join(os.getcwd(), parts[0])
        if not os.path.exists(path):
            self.say(f"No such file: {path}\nDrag the file into the folder first.")
            return
        if path.lower().endswith(DUMP_SUFFIXES):
            # Same streaming loader as dump loading: DELIMITER blocks,
            # gz/zip, DEFINER stripping, progress, lock timeouts.
            database = self.current_database()
            started = time.monotonic()
            last_say = [0.0]

            def progress(done):
                now = time.monotonic()
                if now - last_say[0] >= 0.5:
                    last_say[0] = now
                    self.say(f"importing {os.path.basename(path)} ... "
                             f"{done} statements, {now - started:.1f}s")

            count = self.run_script(path, database, progress=progress)
            self.say(f"Ran {count} SQL statements from {os.path.basename(path)} "
                     f"in {time.monotonic() - started:.1f}s")
            with self.conn.cursor() as cursor:
                cursor.execute("SHOW TABLES")
                tables = [row[0] for row in cursor.fetchall()]
            self.say(f"Tables in {database}: {', '.join(tables) or '(none)'}")
            self.cache = {}
            return
        if not path.lower().endswith(".csv"):
            self.say("Only .sql and .csv files are supported.")
            return
        table = parts[1] if len(parts) > 1 else database_name(os.path.basename(path))
        with open(path, newline="", encoding="utf-8-sig") as handle:
            rows = [row for row in csv.reader(handle) if row]
        header, data = rows[0], rows[1:]
        columns = [(re.sub(r"\W+", "_", name.strip()).strip("_").lower() or f"col{index + 1}")
                   for index, name in enumerate(header)]
        types = [column_type(column) for column in zip(*data)] if data else ["TEXT"] * len(columns)
        definitions = ", ".join(f"`{column}` {kind}" for column, kind in zip(columns, types))
        with self.conn.cursor() as cursor:
            cursor.execute(f"DROP TABLE IF EXISTS `{table}`")
            cursor.execute(f"CREATE TABLE `{table}` ({definitions})")
            marks = ", ".join(["%s"] * len(columns))
            padded = [list(row) + [None] * (len(columns) - len(row)) for row in data]
            cursor.executemany(f"INSERT INTO `{table}` VALUES ({marks})", padded)
        self.say(f"Loaded {len(data)} rows into `{table}` ({', '.join(columns)})")

    def do_execute(self, code, silent, store_history=True, user_expressions=None,
                   allow_stdin=False, *, cell_meta=None, cell_id=None):
        self._executing = True
        try:
            return self._do_execute(code, silent, store_history,
                                    user_expressions, allow_stdin,
                                    cell_meta=cell_meta, cell_id=cell_id)
        finally:
            self._executing = False

    def _do_execute(self, code, silent, store_history=True, user_expressions=None,
                    allow_stdin=False, *, cell_meta=None, cell_id=None):
        self.flush_pending()
        text = code.strip()
        if not text:
            return self.ok()

        lowered = text.lower()
        if lowered.startswith("%password"):
            value = text.split(None, 1)[1].strip().strip("'\"") if len(text.split(None, 1)) > 1 else ""
            if not value:
                self.say(f"Usage: {PASSWORD_HINT}")
                return self.ok()
            self.password = value
            self.conn = None
            if self.ensure_connection():
                self.say("Password set, connected.")
            return self.ok()

        if lowered.startswith("%databases"):
            sources = self.find_sources()
            if not sources:
                self.say(f"Nothing to load in {DATA_DIR}")
            connected = self.ensure_connection()
            for name, files in sources.items():
                where = ", ".join(os.path.relpath(path, DATA_DIR) for path in files)
                self.say(f"{name}: {where}" + (f" ({self.state(name)})" if connected else ""))
            return self.ok()

        if lowered.startswith("%import"):
            if not self.ensure_connection():
                return self.failed("not connected", "ConnectionError")
            try:
                self.import_file(text[len("%import"):].strip())
            except Exception as exc:  # noqa: BLE001 - the message is the output
                return self.failed(str(exc))
            return self.ok()

        statements = split_statements(text)
        if not statements:
            return self.ok()
        if len(statements) > 1:
            return self.run_statements(statements)

        use = USE_STATEMENT.match(text)
        if use:
            name = use.group(1)
            if self.state(name) != "loaded":
                files = self.find_sources().get(name.lower())
                if files:
                    try:
                        self.say(self.load_database(name, files))
                    except Exception as exc:  # noqa: BLE001 - name the dump
                        self.say(f"{name}: could not load it: {exc}")
                        return self.failed(str(exc))
            if not self.ensure_connection():
                return self.failed("not connected", "ConnectionError")
            try:
                # quoted, so a name MySQL reserves (sql, order, ...) still works
                self.run_sql(f"USE `{name}`")
            except Exception as exc:  # noqa: BLE001 - the message is the output
                return self.failed(str(exc))
            return self.ok()

        if not self.ensure_connection():
            return self.failed("not connected", "ConnectionError")
        statement = text.strip()
        while statement.endswith(";"):
            statement = statement[:-1].rstrip()
        try:
            self.run_sql(statement)
        except Exception as exc:  # noqa: BLE001 - the message is the output
            fallback = self.show_fallback(statement) if statement.lower().startswith("show") else None
            if fallback:
                try:
                    self.run_sql(fallback)
                    return self.ok()
                except Exception:  # noqa: BLE001 - report the original error then
                    pass
            message = str(exc)
            if "Access denied" in message or "authentication" in message.lower():
                message = message + "\n" + PASSWORD_HINT
            return self.failed(message)
        return self.ok()


if __name__ == "__main__":
    if IPKernelApp is None:
        raise SystemExit("ipykernel is not available in this environment")
    IPKernelApp.launch_instance(kernel_class=MySQLKernel)
