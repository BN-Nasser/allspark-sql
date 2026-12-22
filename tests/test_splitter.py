"""Unit tests for the patched kernel's dump splitter (no MySQL needed).

Run: python3 test_splitter.py [path-to-sakila-db.zip]
Pass the path to the official sakila-db.zip as the first argument.
"""
import gzip
import io
import os
import sys
import tempfile
import time
import zipfile

_here = os.path.dirname(os.path.abspath(__file__))
for _candidate in ("/opt/conda/share/jupyter/mysql_kernel",
                   os.path.dirname(_here), _here):
    if os.path.exists(os.path.join(_candidate, "kernel.py")):
        sys.path.insert(0, _candidate)
        break
import kernel as k  # noqa: E402

FAILURES = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not condition:
        FAILURES.append(name)


def parse_stream(stream):
    scanner = k._Scanner()
    statements = list(k.iter_statements(
        iter(lambda: stream.read(1 << 16), ""), scanner))
    return statements, scanner


def main():
    # --- sakila ---------------------------------------------------------
    sakila = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "allspark-sql-loader-research", "sakila-db.zip")
    if os.path.exists(sakila):
        started = time.monotonic()
        with k.open_dump(sakila) as stream:
            statements, scanner = parse_stream(stream)
        elapsed = time.monotonic() - started
        largest = max(len(s) for s in statements)
        check("sakila statement count == 108", len(statements) == 108,
              f"got {len(statements)}")
        check("sakila DELIMITER blocks == 7", scanner.delimiter_blocks == 7,
              f"got {scanner.delimiter_blocks}")
        check("sakila largest statement > 1MB", largest > 1_000_000,
              f"largest={largest} chars")
        check("sakila parse < 2s", elapsed < 2.0, f"{elapsed:.2f}s")
        triggers = [s for s in statements
                    if s.upper().startswith("CREATE TRIGGER")]
        check("sakila 6 triggers intact", len(triggers) == 6,
              f"got {len(triggers)}")
        check("film trigger bodies keep internal semicolons",
              sum(1 for s in triggers if "BEGIN" in s.upper() and ";" in s) == 3)
        inserts = [s for s in statements if s.upper().startswith("INSERT")]
        check("sakila 17 multi-row INSERTs", len(inserts) == 17,
              f"got {len(inserts)}")
    else:
        print(f"SKIP sakila (not found at {sakila})")

    # --- edge cases -----------------------------------------------------
    def parse_text(text):
        return parse_stream(io.StringIO(text))[0]

    check("BOM stripped",
          parse_text("\ufeffSELECT 1; SELECT 2;") == ["SELECT 1", "SELECT 2"])
    check("CRLF handled",
          parse_text("SELECT 1;\r\nSELECT 2;\r\n") == ["SELECT 1", "SELECT 2"])
    check("missing trailing semicolon",
          parse_text("SELECT 1; SELECT 2") == ["SELECT 1", "SELECT 2"])
    check("empty statements skipped",
          parse_text(";;\n-- comment\n;\nSELECT 1;;") == ["SELECT 1"])
    check("bare -- comment line does not suppress DELIMITER",
          parse_text("--\nDELIMITER $$\nCREATE PROCEDURE p() BEGIN SELECT 1; "
                     "SELECT 2; END$$\nDELIMITER ;\nSELECT 3;")
          == ["CREATE PROCEDURE p() BEGIN SELECT 1; SELECT 2; END", "SELECT 3"])
    check("semicolon in string/comment/backtick",
          parse_text("INSERT INTO t VALUES ('a;b'); -- x;y\n"
                     "SELECT `a;b` FROM t;")
          == ["INSERT INTO t VALUES ('a;b')", "SELECT `a;b` FROM t"])
    check("conditional comment kept",
          parse_text("/*!40101 SET @OLD=@@SQL_MODE */; SELECT 1;")
          == ["/*!40101 SET @OLD=@@SQL_MODE */", "SELECT 1"])
    check("DEFINER stripped",
          k.strip_definer("CREATE DEFINER=`root`@`localhost` TRIGGER t "
                          "BEFORE INSERT ON x FOR EACH ROW SET @a=1")
          == "CREATE TRIGGER t BEFORE INSERT ON x FOR EACH ROW SET @a=1")
    check("split_statements cell compat",
          k.split_statements("USE sakila; SELECT COUNT(*) FROM payment;")
          == ["USE sakila", "SELECT COUNT(*) FROM payment"])
    check("database_name suffixes",
          k.database_name("sakila-db") == "sakila"
          and k.database_name("world.sql.gz") == "world"
          and k.database_name("dvdrental.sql.zip") == "dvdrental")

    with tempfile.TemporaryDirectory() as tmp:
        gz_path = os.path.join(tmp, "mini.sql.gz")
        with gzip.open(gz_path, "wt", encoding="utf-8") as handle:
            handle.write("CREATE TABLE t (i INT); INSERT INTO t VALUES (1),(2);")
        with k.open_dump(gz_path) as stream:
            statements, _ = parse_stream(stream)
        check("gz dump", len(statements) == 2, f"got {len(statements)}")

        zip_path = os.path.join(tmp, "nested.sql.zip")
        with zipfile.ZipFile(zip_path, "w") as archive:
            archive.writestr("sakila-db/sakila-db/sakila-data.sql",
                             "INSERT INTO t VALUES (1);")
            archive.writestr("sakila-db/sakila-db/sakila-schema.sql",
                             "CREATE TABLE t (i INT);")
        with k.open_dump(zip_path) as stream:
            statements, _ = parse_stream(stream)
        check("nested zip, schema before data",
              statements == ["CREATE TABLE t (i INT)",
                             "INSERT INTO t VALUES (1)"],
              f"got {statements}")

        # find_sources: nested folder + gz/zip discovery
        data = os.path.join(tmp, "data")
        os.makedirs(os.path.join(data, "sakila-db", "sakila-db"))
        for name in ("sakila-schema.sql", "sakila-data.sql"):
            open(os.path.join(data, "sakila-db", "sakila-db", name), "w").close()
        open(os.path.join(data, "world.sql.gz"), "w").close()
        open(os.path.join(data, "dvdrental.sql.zip"), "w").close()
        old = k.DATA_DIR
        k.DATA_DIR = data
        try:
            kernel = object.__new__(k.MySQLKernel)
            sources = kernel.find_sources()
        finally:
            k.DATA_DIR = old
        check("find_sources nested+gz+zip",
              set(sources) == {"sakila", "world", "dvdrental"}
              and len(sources["sakila"]) == 2
              and sources["sakila"][0].endswith("sakila-schema.sql"),
              f"got {sources}")

    # --- linearity sanity: 16k-row INSERT parses fast -------------------
    rows = ",\n".join(f"({i},'x;y')" for i in range(16000))
    big = f"INSERT INTO payment VALUES {rows};"
    started = time.monotonic()
    statements = parse_text(big)
    elapsed = time.monotonic() - started
    check("16k-row INSERT single statement, fast",
          len(statements) == 1 and elapsed < 2.0,
          f"{len(statements)} stmt, {elapsed:.2f}s, {len(big)} chars")


    # --- execute_dump with a fake connection ---------------------------
    class FakeCursor:
        description = None
        def __init__(self, conn): self.conn = conn
        def execute(self, sql):
            self.conn.executed.append(sql)
            self.description = [("x",)] if sql.upper().startswith("SELECT") else None
        def fetchall(self): self.conn.drained += 1; return []
        def nextset(self): return None
        def close(self): pass

    class FakeConn:
        def __init__(self):
            self.executed = []; self.commits = 0; self.drained = 0
            self.autocommit_values = []; self.selected = []
        def cursor(self): return FakeCursor(self)
        def autocommit(self, value): self.autocommit_values.append(value)
        def commit(self): self.commits += 1
        def rollback(self): pass
        def select_db(self, db): self.selected.append(db)
        def close(self): pass

    with tempfile.TemporaryDirectory() as tmp:
        dump = os.path.join(tmp, "mini.sql")
        with open(dump, "w") as handle:
            handle.write(
                "CREATE DEFINER=`root`@`localhost` TRIGGER t BEFORE INSERT "
                "ON x FOR EACH ROW SET @a=1;\n"
                "SELECT 1;\nLOCK TABLES t WRITE;\n"
                "INSERT INTO t VALUES (1);\nUNLOCK TABLES;\n")
        conn = FakeConn()
        progress = []
        count = k.execute_dump(conn, dump, "sakila", progress=progress.append)
        check("execute_dump count", count == 5, f"got {count}")
        check("execute_dump session settings",
              any("lock_wait_timeout = 30" in s for s in conn.executed)
              and any("FOREIGN_KEY_CHECKS = 0" in s for s in conn.executed)
              and any("FOREIGN_KEY_CHECKS = 1" in s for s in conn.executed))
        check("execute_dump DEFINER stripped in execution",
              any(s.startswith("CREATE TRIGGER") for s in conn.executed)
              and not any("DEFINER" in s for s in conn.executed))
        check("execute_dump drains results", conn.drained >= 1)
        check("execute_dump autocommit off then on",
              conn.autocommit_values == [False, True],
              f"got {conn.autocommit_values}")
        check("execute_dump progress called", progress == [1, 2, 3, 4, 5])

    print(f"\n{'ALL PASS' if not FAILURES else 'FAILURES: ' + ', '.join(FAILURES)}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
