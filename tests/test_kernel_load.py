"""Load official sakila with the patched kernel loader and verify it.

Run inside the allspark-sql image (pymysql available) against a MySQL 8
server:

    python test_kernel_load.py /path/to/sakila-db.zip

Connection from env: MYSQL_HOST (default 127.0.0.1), MYSQL_PORT (3306),
MYSQL_USER (app), MYSQL_PASSWORD (required, never printed).  The
MYSQL_KERNEL_* names are accepted as fallbacks.  The user needs rights
to drop/create the sakila database and its objects (the same rights the
kernel itself needs to load dumps).

Exits nonzero on any failure, or if the load takes over 30 seconds.
"""
import importlib.util
import os
import sys
import time

import pymysql


def load_kernel_module():
    """Import kernel.py without starting a kernel."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        "/opt/conda/share/jupyter/mysql_kernel/kernel.py",
        os.path.join(os.path.dirname(here), "kernel.py"),
        os.path.join(here, "kernel.py"),
    ]
    for path in candidates:
        if os.path.exists(path):
            spec = importlib.util.spec_from_file_location("mysql_kernel", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise SystemExit("kernel.py not found next to this test or in the image")


def env(*names, default=None):
    for name in names:
        if os.environ.get(name):
            return os.environ[name]
    return default


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    sakila = sys.argv[1]
    password = env("MYSQL_PASSWORD", "MYSQL_KERNEL_PASSWORD")
    if not password:
        print("FAIL: set MYSQL_PASSWORD in the environment (not printed here)")
        return 2
    kernel = load_kernel_module()
    conn = pymysql.connect(
        host=env("MYSQL_HOST", "MYSQL_KERNEL_HOST", default="127.0.0.1"),
        port=int(env("MYSQL_PORT", "MYSQL_KERNEL_PORT", default="3306")),
        user=env("MYSQL_USER", "MYSQL_KERNEL_USER", default="app"),
        password=password,
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=10,
        max_allowed_packet=64 * 1024 * 1024,
    )
    failures = []
    try:
        with conn.cursor() as cursor:
            cursor.execute("DROP DATABASE IF EXISTS sakila")
            cursor.execute("CREATE DATABASE sakila")

        started = time.monotonic()
        last = [0.0]

        def progress(done):
            now = time.monotonic()
            if now - last[0] >= 1.0:
                last[0] = now
                print(f"  ... {done} statements, {now - started:.1f}s")

        statements = kernel.execute_dump(conn, sakila, "sakila",
                                         progress=progress)
        elapsed = time.monotonic() - started
        print(f"loaded {statements} statements in {elapsed:.1f}s")
        if statements != 108:
            failures.append(f"statements={statements}, expected 108")
        if elapsed > 30:
            failures.append(f"load took {elapsed:.1f}s (> 30s budget)")

        expected = {
            "payment": 16044,
            "rental": 16044,
            "film": 1000,
            "actor": 200,
            "customer": 599,
            "film_text": 1000,
        }
        with conn.cursor() as cursor:
            cursor.execute("USE sakila")
            for table, want in expected.items():
                cursor.execute(f"SELECT COUNT(*) FROM `{table}`")
                got = cursor.fetchone()[0]
                status = "PASS" if got == want else "FAIL"
                print(f"{status} {table} = {got} (expected {want})")
                if got != want:
                    failures.append(f"{table}={got}, expected {want}")
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.TRIGGERS "
                "WHERE TRIGGER_SCHEMA = 'sakila'")
            triggers = cursor.fetchone()[0]
            print(f"{'PASS' if triggers == 6 else 'FAIL'} triggers = {triggers}")
            if triggers != 6:
                failures.append(f"triggers={triggers}, expected 6")
            cursor.execute(
                "SELECT COUNT(*) FROM information_schema.ROUTINES "
                "WHERE ROUTINE_SCHEMA = 'sakila'")
            routines = cursor.fetchone()[0]
            print(f"{'PASS' if routines == 6 else 'FAIL'} routines = {routines} "
                  "(3 procedures + 3 functions)")
            if routines != 6:
                failures.append(f"routines={routines}, expected 6")
    finally:
        conn.close()

    if failures:
        print("FAIL:", "; ".join(failures))
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
