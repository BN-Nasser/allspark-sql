"""As-user tests for the JupyterLab extensions added in DataLab 1.8.0.

Run inside the built image. Starts a real JupyterLab server and exercises
every extension through its real surface (HTTP APIs, LSP stdio protocol,
labextension registry), plus a real SQLite database for the DB explorer.
Set BROADER=1 for the second, wider pass.
"""
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request

BROADER = os.environ.get("BROADER") == "1"
FAILURES = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail else ""))
    if not ok:
        FAILURES.append(name)


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180, **kw)


# --- 1. Frontend extensions registered and compatible -----------------------
out = run(["jupyter", "labextension", "list"]).stdout + run(
    ["jupyter", "labextension", "list"]).stderr
print(out)
for ext in ["jupyterlab-db-explorer", "@jupyter-lsp/jupyterlab-lsp",
            "variable-inspector", "jupyterlab_code_formatter",
            "jupyterlab-execute-time", "@jupyterlab/git",
            "jupyterlab-spreadsheet-editor"]:
    line = next((l for l in out.splitlines() if ext.lower() in l.lower()), "")
    check(f"labextension {ext}", "enabled" in line and "OK" in line, line.strip())

out = run(["jupyter", "server", "extension", "list"]).stdout + run(
    ["jupyter", "server", "extension", "list"]).stderr
print(out)
for ext in ["jupyter_lsp", "jupyterlab_git", "jupyterlab_code_formatter",
            "jupyterlab_db_explorer"]:
    check(f"server extension {ext}", ext in out and "enabled" in out)

check("git binary", run(["git", "--version"]).returncode == 0,
      run(["git", "--version"]).stdout.strip())
check("clangd binary",
      run(["/opt/conda/envs/cling/bin/clangd", "--version"]).returncode == 0)
check("sql-language-server binary",
      run(["sh", "-c", "command -v sql-language-server"]).returncode == 0)
check("pylsp binary", run(["pylsp", "--version"]).returncode == 0)
print("node:", run(["node", "--version"]).stdout.strip())

# --- 2. Real SQLite database for the explorer -------------------------------
db_path = "/home/jovyan/sqlite.db"
con = sqlite3.connect(db_path)
con.execute("CREATE TABLE IF NOT EXISTS job_postings_fact "
            "(job_id INTEGER, job_title_short TEXT, job_location TEXT)")
con.execute("DELETE FROM job_postings_fact")
con.executemany("INSERT INTO job_postings_fact VALUES (?,?,?)",
                [(1, "Data Analyst", "Belgium"), (2, "Data Engineer", "Canada")])
con.commit(); con.close()

# --- 3. Start JupyterLab and exercise HTTP surfaces -------------------------
env = dict(os.environ)
proc = subprocess.Popen(
    ["jupyter", "lab", "--no-browser", "--port=8899", "--ip=127.0.0.1",
     "--ServerApp.token=ci-token", "--ServerApp.root_dir=/tmp"],
    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
BASE = "http://127.0.0.1:8899"
HDR = {"Authorization": "token ci-token", "Content-Type": "application/json"}


def req(path, data=None, method=None):
    r = urllib.request.Request(BASE + path, headers=HDR, method=method,
                               data=json.dumps(data).encode() if data is not None else None)
    with urllib.request.urlopen(r, timeout=30) as resp:
        body = resp.read().decode()
        return resp.status, body


try:
    for _ in range(60):
        try:
            req("/api/status"); break
        except Exception:
            time.sleep(2)
    else:
        raise RuntimeError("JupyterLab did not start")

    status, page = req("/lab")
    check("JupyterLab page loads", status == 200)
    for ext in ["jupyterlab-db-explorer", "jupyterlab-lsp", "variable-inspector",
                "code_formatter", "execute-time", "spreadsheet", "@jupyterlab/git"]:
        check(f"page config has {ext}", ext.lower() in page.lower())

    # TOC + debugger are built in: kernelspecs must advertise the debugger.
    _, specs = req("/api/kernelspecs")
    specs = json.loads(specs)["kernelspecs"]
    check("python kernel debugger metadata",
          bool(specs["python3"]["spec"].get("metadata", {}).get("debugger")))
    for k in ["python3", "xsql", "xpostgres", "xsqlite"]:
        check(f"kernelspec {k}", k in specs)

    # DB explorer: connection list, tables, columns, query.
    DBX = "/jupyterlab-sql-explorer"
    try:
        _, body = req(DBX + "/conns")
    except Exception as e:
        print("conns prefix fallback:", e)
        DBX = "/jupyterlab-db-explorer"
        _, body = req(DBX + "/conns")
    print("conns:", body[:500])
    check("db explorer lists SQLite connection", "SQLITE" in body.upper())
    _, body = req(DBX + "/dbtables?dbid=SQLITE")
    print("dbtables:", body[:500])
    check("db explorer lists job_postings_fact", "job_postings_fact" in body)
    _, body = req(DBX + "/columns?dbid=SQLITE&tbl=job_postings_fact")
    print("columns:", body[:500])
    check("db explorer lists columns",
          "job_title_short" in body and "job_location" in body)
    if BROADER:
        _, body = req(DBX + "/query",
                      {"dbid": "SQLITE",
                       "sql": "SELECT job_title_short FROM job_postings_fact ORDER BY job_id"},
                      method="POST")
        for _ in range(20):
            if "RETRY" not in body:
                break
            time.sleep(1)
            task = json.loads(body).get("data", "")
            try:
                _, body = req(DBX + f"/query?task={task}")
            except Exception:
                _, body = req(DBX + "/query",
                              {"dbid": "SQLITE", "task": task}, method="POST")
        print("query:", body[:500])
        check("db explorer runs query", "Data Analyst" in body)

    # LSP servers registered with the server extension.
    _, body = req("/lsp/status")
    print("lsp servers:", body[:800])
    for srv in ["pylsp", "clangd", "sql-language-server"]:
        check(f"lsp server registered {srv}", srv in body)

    # Code formatter (black + isort).
    _, body = req("/jupyterlab_code_formatter/formatters")
    print("formatters:", body[:300])
    check("formatter lists black", "black" in body)
    _, body = req("/jupyterlab_code_formatter/format",
                  {"code": ["import os\nx=1\n"], "formatter": "black", "notebook": True, "options": {}}, method="POST")
    print("formatted:", body[:300])
    check("formatter formats python", "x = 1" in body)
    if BROADER:
        _, body = req("/jupyterlab_code_formatter/format",
                      {"code": ["import sys\nimport os\nprint(os,sys)\n"], "formatter": "isort", "notebook": True, "options": {}}, method="POST")
        print("isort:", body[:300])
        check("formatter isort sorts imports", body.find("import os") < body.find("import sys"))

    # Git extension against a real repo.
    run(["git", "init", "-q", "/tmp/ci-repo"])
    run(["git", "-C", "/tmp/ci-repo", "config", "user.email", "ci@example.com"])
    run(["git", "-C", "/tmp/ci-repo", "config", "user.name", "CI"])
    with open("/tmp/ci-repo/a.txt", "w") as f:
        f.write("hello\n")
    _, body = req("/git/ci-repo/status", {}, method="POST")
    print("git status:", body[:400])
    check("git extension sees untracked file", "a.txt" in body)
    if BROADER:
        req("/git/ci-repo/add", {"add_all": True}, method="POST")
        _, body = req("/git/ci-repo/commit",
                      {"message": "ci commit"}, method="POST")
        print("git commit:", body[:300])
        log = run(["git", "-C", "/tmp/ci-repo", "log", "--oneline"]).stdout
        check("git extension committed", "ci commit" in log, log.strip())

    # Spreadsheet editor surface: csv round-trip through contents API.
    req("/api/contents/ci.csv", {"type": "file", "format": "text",
                                 "content": "a,b\n1,2\n"}, method="PUT")
    _, body = req("/api/contents/ci.csv")
    check("csv file for spreadsheet editor", "a,b" in body)
finally:
    proc.terminate()
    try:
        out, _ = proc.communicate(timeout=20)
        print("\n".join(out.splitlines()[-25:]))
    except Exception:
        proc.kill()

# --- 4. LSP protocol: completion / hover / diagnostics per language ---------
class LSP:
    def __init__(self, argv):
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.id = 0
        self.notes = []
        self.lock = threading.Lock()
        self.responses = {}
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        while True:
            headers = {}
            while True:
                line = self.p.stdout.readline()
                if not line:
                    return
                line = line.strip()
                if not line:
                    break
                k, _, v = line.partition(b":")
                headers[k.strip().lower()] = v.strip()
            body = self.p.stdout.read(int(headers[b"content-length"]))
            msg = json.loads(body)
            with self.lock:
                if "id" in msg:
                    self.responses[msg["id"]] = msg
                else:
                    self.notes.append(msg)

    def send(self, method, params, request=False):
        self.id += 1
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if request:
            msg["id"] = self.id
        data = json.dumps(msg).encode()
        self.p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        self.p.stdin.flush()
        if not request:
            return None
        for _ in range(150):
            with self.lock:
                if self.id in self.responses:
                    return self.responses.pop(self.id)
            time.sleep(0.2)
        return None

    def diagnostics(self):
        with self.lock:
            return [n for n in self.notes
                    if n.get("method") == "textDocument/publishDiagnostics"]


def lsp_test(name, argv, uri, lang, code, complete_pos, hover_pos=None):
    srv = LSP(argv)
    try:
        init = srv.send("initialize", {"processId": None, "rootUri": "file:///tmp",
                                       "capabilities": {}}, request=True)
        check(f"{name} initialize", bool(init and init.get("result")))
        srv.send("initialized", {})
        srv.send("textDocument/didOpen", {"textDocument": {
            "uri": uri, "languageId": lang, "version": 1, "text": code}})
        time.sleep(3)
        comp = srv.send("textDocument/completion", {
            "textDocument": {"uri": uri}, "position": complete_pos}, request=True)
        items = []
        if comp and comp.get("result"):
            r = comp["result"]
            items = r.get("items", r) if isinstance(r, dict) else r
        check(f"{name} completion", len(items) > 0, f"{len(items)} items")
        if BROADER and hover_pos:
            hov = srv.send("textDocument/hover", {
                "textDocument": {"uri": uri}, "position": hover_pos}, request=True)
            check(f"{name} hover", bool(hov and hov.get("result")))
        if BROADER:
            diags = srv.diagnostics()
            print(name, "diagnostics notes:", len(diags))
    finally:
        srv.p.terminate()
        try:
            err = srv.p.stderr.read().decode()[:500]
            if err.strip():
                print(name, "stderr:", err)
        except Exception:
            pass


lsp_test("pylsp", ["pylsp"], "file:///tmp/ci.py", "python",
         "import os\nos.pa", {"line": 1, "character": 5},
         hover_pos={"line": 0, "character": 8})
lsp_test("clangd", ["/opt/conda/envs/cling/bin/clangd",
                    "--query-driver=/opt/conda/envs/cling/bin/clang++"],
         "file:///tmp/ci.cpp", "cpp",
         "#include <vector>\nint main() { std::vec",
         {"line": 1, "character": 23},
         hover_pos={"line": 1, "character": 17})
lsp_test("sql-language-server", ["sql-language-server", "up", "--method", "stdio"],
         "file:///tmp/ci.sql", "sql",
         "SEL", {"line": 0, "character": 3})

print("\nFAILURES:", FAILURES if FAILURES else "none")
sys.exit(1 if FAILURES else 0)
