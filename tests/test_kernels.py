#!/usr/bin/env python3
"""Verify the v11 kernels inside the image: data-science Python + C++.

Run inside the image (CI does this before any publish):

    python /repo/tests/test_kernels.py

Checks, in order:
  1. Every premium data-science library imports and reports a version.
  2. Jupyter sees the python3, xsql (SQL) and xcpp23 (C++) kernelspecs.
  3. A real Python cell (pandas + plotly + seaborn) executes via
     jupyter_client and returns the expected output.
  4. A real C++23 cell (std + nlohmann/json + Eigen) executes via
     jupyter_client and returns the expected output.

Exits nonzero on the first failure, naming what failed.
"""
import importlib, queue, time
import sys

DS_LIBRARIES = [
    # module name -> why it is here
    "numpy", "pandas", "matplotlib", "seaborn", "plotly", "scipy",
    "sklearn", "statsmodels", "sympy", "networkx",
    "xgboost", "lightgbm",
    "polars", "pyarrow", "openpyxl", "xlrd",
    "sqlalchemy", "psycopg2", "duckdb", "pymysql", "debugpy",
    "bokeh", "altair", "ipywidgets", "tqdm", "joblib",
]

REQUIRED_KERNELS = {"python3", "xsql", "xcpp23", "xpostgres", "xsqlite"}


def check_imports():
    print("== data-science imports ==")
    for name in DS_LIBRARIES:
        module = importlib.import_module(name)
        version = getattr(module, "__version__", "?")
        print(f"  {name:14s} {version}")
    print(f"  all {len(DS_LIBRARIES)} libraries import OK")


def check_kernelspecs():
    from jupyter_client.kernelspec import KernelSpecManager

    specs = KernelSpecManager().get_all_specs()
    print("== kernelspecs ==")
    for name in sorted(specs):
        print(f"  {name:10s} {specs[name]['spec']['display_name']}")
    missing = REQUIRED_KERNELS - set(specs)
    if missing:
        raise SystemExit(f"FAIL: missing kernelspecs: {sorted(missing)}")
    print("  python3 + xsql + xcpp23 + xpostgres + xsqlite present")


CANCEL_NEXT = False
ANSWERS = []  # queued replies

def run_cell(kernel_name, code, expect, timeout=180, session=None, keep=False):
    """Execute one cell on a real kernel; assert `expect` in its output."""
    from jupyter_client import KernelManager

    if session:
        km, client = session
    else:
        km = KernelManager(kernel_name=kernel_name)
        km.start_kernel()
        client = km.client()
        client.start_channels()
    try:
        client.wait_for_ready(timeout=timeout)
        print(f"CELL_START {kernel_name}: {code[:100]!r} expect={expect[:60]!r}", flush=True)
        msg_id = client.execute(code, allow_stdin=True)
        deadline = time.time() + timeout
        output = []
        while True:
            if time.time() > deadline:
                raise SystemExit(f'FAIL: {kernel_name} cell timed out after {timeout}s: {code[:80]}')
            try:
                stdin_msg = client.get_stdin_msg(timeout=0)
                if stdin_msg["msg_type"] == "input_request":
                    prompt = stdin_msg["content"].get("prompt", ""); print(f"INPUT_REQUEST {prompt!r}", flush=True)
                    assert "\\n" not in prompt and "\\t" not in prompt, f"literal escape in prompt: {prompt!r}"
                    global CANCEL_NEXT
                    if CANCEL_NEXT:
                        CANCEL_NEXT = False
                        print("INPUT_REPLY '' (cancel)", flush=True); client.input("")
                    elif ANSWERS:
                        ans = ANSWERS.pop(0); print(f"INPUT_REPLY {ans!r}", flush=True); client.input(ans)
                    else:
                        ans = "50" if "age" in prompt else "5000" if "salary" in prompt else "mohamed nasser"
                        print(f"INPUT_REPLY {ans!r}", flush=True); client.input(ans)
            except queue.Empty:
                pass
            try:
                msg = client.get_iopub_msg(timeout=1)
            except queue.Empty:
                continue
            if msg["parent_header"].get("msg_id") != msg_id:
                continue
            msg_type, content = msg["msg_type"], msg["content"]
            if msg_type == "stream":
                output.append(content["text"])
            elif msg_type in ("execute_result", "display_data"):
                output.append(content["data"].get("text/plain", ""))
            elif msg_type == "error":
                tb = "\n".join(content.get("traceback", []))
                raise SystemExit(
                    f"FAIL: {kernel_name} cell errored: "
                    f"{content['ename']}: {content['evalue']}\n{tb}\n"
                    f"output so far: {''.join(output)}")
            elif msg_type == "status" and content["execution_state"] == "idle":
                break
        text = "".join(output)
        print(f"== {kernel_name} cell output ==\n{text.strip()}")
        if expect not in text:
            raise SystemExit(
                f"FAIL: {kernel_name} output lacks {expect!r}")
    finally:
        if not keep:
            client.stop_channels()
            km.shutdown_kernel(now=True)
    if keep:
        return km, client


def check_formatters():
    """black (Python), sqlfluff (SQL/MySQL), clang-format (C++) really format."""
    import subprocess, tempfile, pathlib
    print("== formatters ==")
    with tempfile.TemporaryDirectory() as td:
        td = pathlib.Path(td)
        py = td / "t.py"; py.write_text("x=1\nprint( x )\n")
        subprocess.run(["/opt/conda/bin/black", str(py)], check=True, capture_output=True)
        assert "x = 1" in py.read_text(), py.read_text()
        sql = td / "t.sql"; sql.write_text("select  a,b from film where x=1;\n")
        subprocess.run(["/opt/conda/bin/sqlfluff", "fix", "--dialect", "mysql",
                        "--force", str(sql)], check=True, capture_output=True)
        assert "SELECT" in sql.read_text().upper(), sql.read_text()
        cpp = td / "t.cpp"; cpp.write_text("int main(){int x=1;return x;}\n")
        subprocess.run(["/opt/conda/envs/cling/bin/clang-format", "-i",
                        "-style=Google", str(cpp)], check=True, capture_output=True)
        assert "int main() {" in cpp.read_text(), cpp.read_text()
    print("  black + sqlfluff + clang-format OK")


def main():
    check_imports()
    check_formatters()
    check_kernelspecs()
    run_cell(
        "python3",
        "import numpy as np, pandas as pd, polars as pl, duckdb\n"
        "import matplotlib; matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt, seaborn as sns, plotly.express as px\n"
        "import networkx as nx, sympy as sp\n"
        "from sklearn.linear_model import LinearRegression\n"
        "from xgboost import XGBRegressor\n"
        "from lightgbm import LGBMRegressor\n"
        "df = pd.DataFrame({'x': [1, 2, 3, 4], 'y': [2, 4, 6, 8]})\n"
        "assert int(df['y'].sum()) == 20, df['y'].sum()\n"
        "assert pl.DataFrame(df).height == 4, pl.DataFrame(df).height\n"
        "assert duckdb.sql('SELECT sum(y) FROM df').fetchall()[0][0] == 20, duckdb.sql('SELECT sum(y) FROM df').fetchall()\n"
        "X = df[['x']].values; y = df['y'].values\n"
        "for model in (LinearRegression(), XGBRegressor(n_estimators=5), LGBMRegressor(n_estimators=5, verbose=-1)):\n"
        "    model.fit(X, y); pred = float(model.predict([[5]])[0]); assert 0 < pred < 20, (type(model).__name__, pred)\n"
        "fig, ax = plt.subplots(); sns.scatterplot(data=df, x='x', y='y', ax=ax); plt.close(fig)\n"
        "assert px.scatter(df, x='x', y='y') is not None\n"
        "assert nx.Graph([(1, 2), (2, 3)]).number_of_edges() == 2\n"
        "assert sp.expand((sp.Symbol('x') + 1) ** 2) is not None\n"
        "print('PY_OK', int(np.arange(5).sum()))",
        expect="PY_OK 10",
    )
    # Staged C++ cells: isolate which header/library breaks cling.
    stages = [
        ("iostream", '#include <iostream>\nstd::cout << "CPP_STAGE iostream" << std::endl;', "CPP_STAGE iostream"),
        ("json", '#include <nlohmann/json.hpp>\n#include <iostream>\nnlohmann::json j = {{"answer", 42}};\nstd::cout << "CPP_STAGE json " << j["answer"].get<int>() << std::endl;', "CPP_STAGE json 42"),
        ("fmt", '#define FMT_HEADER_ONLY\n#include <fmt/format.h>\n#include <iostream>\nstd::cout << fmt::format("CPP_STAGE fmt {}", 7) << std::endl;', "CPP_STAGE fmt 7"),
        ("boost", '#include <boost/lexical_cast.hpp>\n#include <iostream>\nstd::cout << "CPP_STAGE boost " << boost::lexical_cast<int>("7") << std::endl;', "CPP_STAGE boost 7"),
        ("cpp23", '#include <print>\n#include <ranges>\n#include <vector>\nstd::vector<int> xs{1, 2, 3};\nint total = 0;\nfor (int x : xs | std::views::transform([](int v) { return v * v; })) total += x;\nstd::println("CPP23_OK {}", total);', "CPP23_OK 14"),
        ("full", '#include <iostream>\n#include <nlohmann/json.hpp>\n#define FMT_HEADER_ONLY\n#include <fmt/format.h>\n#include <boost/lexical_cast.hpp>\n#include <numeric>\n#include <vector>\nnlohmann::json j = {{"answer", 42}};\nstd::vector<int> xs{1, 2, 3, 4};\nstd::cout << fmt::format("CPP_OK {} {} {}", j["answer"].get<int>(), std::accumulate(xs.begin(), xs.end(), 0), boost::lexical_cast<int>("7")) << std::endl;', "CPP_OK 42 10 7"),
    ]
    for name, code, expect in stages:
        print(f"== xcpp23 stage: {name} ==", flush=True)
        run_cell("xcpp23", code, expect=expect)
    print("== xcpp23 stage: cin ==", flush=True)
    session = run_cell("datalab-xcpp23",
             '%go\n#include <iostream>\n#include <string>\nusing namespace std;',
             expect="[go] saved", keep=True)
    # Mohamed's exact earlier cell: name/age already defined in session.
    run_cell("datalab-xcpp23",
             'int age = 26;\nstring name ="mohamer nasser";\ncout << name << age << endl;',
             expect="mohamer nasser26", session=session, keep=True)
    global CANCEL_NEXT
    CANCEL_NEXT = True
    run_cell("datalab-xcpp23",
             'string name ;\nint age ;\ncout<< "please enter your name : \\n";\ncin>> name;',
             expect="[cin] cancelled", session=session, keep=True)
    run_cell("datalab-xcpp23",
             'string name ;\nint age ;\nfloat salary;\n'
             'cout<< "please enter your name : \\n";\ncin>> name  ;\n'
             'cout<<"please enter your age :\\n";\ncin>> age ;\n'
             'cout<<"please enter your salary : \\n";\ncin >> salary ;\n'
             'cout<< "your name is :" << name << endl ;\n'
             'cout << "your age is :"<< age << endl ;\n'
             'cout << "your sallary is :" << salary << endl ;',
             expect="your name is :mohamed nasser\nyour age is :50\nyour sallary is :5000", session=session, keep=True)
    # Same cell re-run twice more: no redefinition, cin prompts clean.
    for _ in range(2):
        run_cell("datalab-xcpp23",
                 'string name ;\nint age ;\nfloat salary;\n'
                 'cout<< "please enter your name : \\n";\ncin>> name  ;\n'
                 'cout<<"please enter your age :\\n";\ncin>> age ;\n'
                 'cout<<"please enter your salary : \\n";\ncin >> salary ;\n'
                 'cout<< "your name is :" << name << endl ;\n'
                 'cout << "your age is :"<< age << endl ;\n'
                 'cout << "your sallary is :" << salary << endl ;',
                 expect="your name is :mohamed nasser\nyour age is :50\nyour sallary is :5000", session=session, keep=True)
    run_cell("datalab-xcpp23",
             'int x; int y; cout << "please enter your age :\\n"; cin >> x >> y; cout << "CHAIN " << x + y << endl;',
             expect="CHAIN 100", session=session, keep=True)
    # Exhaustive cin matrix (same session: prior definitions exist).
    def cin_case(answers, code, expect):
        ANSWERS.extend(answers)
        run_cell("datalab-xcpp23", code, expect=expect, session=session, keep=True)
    cin_case(["7", "2.5", "3.25", "Z", "true"],
             'int i; float f; double d; char c; bool b;'
             'cout << "i:\\t"; cin >> i; cout << "f:"; cin >> f;'
             'cout << "d:"; cin >> d; cout << "c:"; cin >> c; cout << "b:"; cin >> b;'
             'cout << "TYPES " << i << " " << f << " " << d << " " << c << " " << b << endl;',
             "TYPES 7 2.5 3.25 Z 1")
    cin_case(["0"], 'bool b; cin >> b; cout << "BOOL0 " << b << endl;', "BOOL0 0")
    # Single-line declarations after the first must be tracked too:
    # TYPES declared b mid-line, so every cell below re-declares a name
    # the session already has and must auto-scope instead of erroring.
    cin_case(["8", "true"], 'int i; bool b; cin >> i >> b; cout << "SINGLE " << i << b << endl;', "SINGLE 81")
    cin_case(["3", "4"], 'int p, q; cin >> p >> q; cout << "MULTI " << p + q << endl;', "MULTI 7")
    cin_case(["5", "6"], 'int p, q; cin >> p >> q; cout << "MULTI " << p + q << endl;', "MULTI 11")
    for _ in range(2):
        run_cell("datalab-xcpp23",
                 'int z = 1; int w = 2; cout << "PAIR " << z + w << endl;',
                 expect="PAIR 3", session=session, keep=True)
    cin_case(["محمد ناصر"], 'string s; cout << "name:"; cin >> s; cout << "AR " << s << endl;', "AR محمد ناصر")
    cin_case(["hello wide world"], 'string s; cout << "line:"; getline(cin, s); cout << "GL " << s << endl;', "GL hello wide world")
    cin_case(["qualified name"], 'std::string s; cin >> s; cout << "QUAL " << s << endl;', "QUAL qualified name")
    cin_case(["42"], 'int v = 0; if (true) { cin >> v; } cout << "IF " << v << endl;', "IF 42")
    cin_case(["1", "2", "3"],
             'int sum = 0; int v; for (int k = 0; k < 3; k++) { cin >> v; sum += v; }'
             'cout << "LOOP " << sum << endl;', "LOOP 6")
    cin_case(["-5"], 'int v; cin >> v; cout << "NEG " << v << endl;', "NEG -5")
    CANCEL_NEXT = True
    run_cell("datalab-xcpp23", 'string s; cin >> s; cout << "NEVER" << endl;',
             expect="[cin] cancelled", session=session, keep=True)
    # %go interactions: add/show/del/stop, then cin still works.
    run_cell("datalab-xcpp23", "%go add\n#include <vector>", expect="[go] saved", session=session, keep=True)
    run_cell("datalab-xcpp23", "%go show", expect="running in every cell", session=session, keep=True)
    for _ in range(2):
        run_cell("datalab-xcpp23", "std::vector<int> gv{1,2}; cout << \"GO_VEC \" << gv.size() << endl;",
                 expect="GO_VEC 2", session=session, keep=True)
    cin_case(["9"], 'int v; cin >> v; cout << "GO_CIN " << v << endl;', "GO_CIN 9")
    run_cell("datalab-xcpp23", "%go stop", expect="[go] stopped", session=session)
    print("== xcpp23 stage: eigen ==", flush=True)
    eigen_session = run_cell("datalab-xcpp23",
             '#include <Eigen/Dense>\n#include <iostream>\n'
             'Eigen::Matrix2d m; m << 1, 2, 3, 4;\n'
             'std::cout << "EIGEN_OK " << m.determinant() << std::endl;',
             expect="EIGEN_OK -2", timeout=600, keep=True)
    # Re-running the Eigen cell must auto-scope the qualified declaration.
    run_cell("datalab-xcpp23",
             '#include <Eigen/Dense>\n#include <iostream>\n'
             'Eigen::Matrix2d m; m << 1, 2, 3, 4;\n'
             'std::cout << "EIGEN_OK " << m.determinant() << std::endl;',
             expect="EIGEN_OK -2", timeout=600, session=eigen_session)

    # Full C++ library coverage: every shipped header exercised in a cell.
    cpp_libs = [
        ("spdlog", '#define FMT_CONSTEVAL\n#define SPDLOG_HEADER_ONLY\n#include <spdlog/spdlog.h>\n#include <iostream>\nspdlog::set_pattern("%v"); spdlog::info("CPP_STAGE spdlog {}", 7);', "CPP_STAGE spdlog 7"),
        ("cxxopts", '#include <cxxopts.hpp>\n#include <iostream>\ncxxopts::Options o("t"); o.add_options()("n", "num", cxxopts::value<int>()->default_value("7")); const char* argv[] = {"t"}; auto r = o.parse(1, argv); std::cout << "CPP_STAGE cxxopts " << r["n"].as<int>() << std::endl;', "CPP_STAGE cxxopts 7"),
        ("doctest", '#define DOCTEST_CONFIG_IMPLEMENT\n#include <doctest/doctest.h>\n#include <iostream>\nstd::cout << "CPP_STAGE doctest " << DOCTEST_VERSION_MAJOR << std::endl;', "CPP_STAGE doctest 2"),
        ("gtest", '#include <gtest/gtest.h>\n#include <iostream>\nstd::cout << "CPP_STAGE gtest ok" << std::endl;', "CPP_STAGE gtest ok"),
        ("catch2", '#include <catch2/catch_test_macros.hpp>\n#include <iostream>\nstd::cout << "CPP_STAGE catch2 ok" << std::endl;', "CPP_STAGE catch2 ok"),
        ("stl", '#include <algorithm>\n#include <map>\n#include <string>\n#include <vector>\n#include <iostream>\nstd::map<std::string,int> m{{"a",1},{"b",2}}; std::vector<int> v{3,1,2}; std::sort(v.begin(), v.end()); std::cout << "CPP_STAGE stl " << m["b"] << v[0] << std::endl;', "CPP_STAGE stl 21"),
    ]
    for name, code, expect in cpp_libs:
        print(f"== xcpp23 stage: {name} ==", flush=True)
        run_cell("xcpp23", code, expect=expect, timeout=600)
    print("== xcpp20 stage ==", flush=True)
    run_cell("xcpp20", '#include <iostream>\n#include <concepts>\ntemplate<std::integral T> T twice(T v){return v*2;}\nstd::cout << "CPP20_OK " << twice(21) << std::endl;', expect="CPP20_OK 42", timeout=600)
    print("== R kernel ==", flush=True)
    run_cell("ir", 'cat("R_OK", sum(1:4), "\n")', expect="R_OK 10", timeout=300)
    print("== Python extra libraries ==", flush=True)
    run_cell("python3",
             "import scipy, statsmodels, sqlalchemy, openpyxl, xlrd, tqdm, joblib, bokeh, altair, ipywidgets, pyarrow, psycopg2, debugpy\n"
             "from scipy import stats\n"
             "assert abs(float(stats.norm.cdf(0)) - 0.5) < 1e-9\n"
             "print('PY_EXTRA_OK')",
             expect="PY_EXTRA_OK", timeout=300)

    print("== SQLite kernel ==", flush=True)
    lite = run_cell("xsqlite",
             "DROP TABLE IF EXISTS t; CREATE TABLE t(id INTEGER, name TEXT);"
             "INSERT INTO t VALUES (1, 'mohamed'), (2, 'nasser');",
             expect="OK (2 row(s) affected)", timeout=120, keep=True)
    run_cell("xsqlite", "SELECT id, name FROM t ORDER BY id;",
             expect="1 | mohamed", timeout=120, session=lite, keep=True)
    run_cell("xsqlite", "UPDATE t SET name='mo' WHERE id=1; DELETE FROM t WHERE id=2;",
             expect="OK (1 row(s) affected)", timeout=120, session=lite, keep=True)
    run_cell("xsqlite", "SELECT name FROM t;", expect="mo", timeout=120, session=lite, keep=True)
    try:
        run_cell("xsqlite", "SELECT * FROM no_such_table;", expect="never",
                 timeout=120, session=lite, keep=True)
        raise SystemExit("FAIL: bad SQL did not error")
    except SystemExit as exc:
        assert "no_such_table" in str(exc), exc
    run_cell("xsqlite", "SELECT 'after-error' AS s;", expect="after-error",
             timeout=120, session=lite, keep=True)
    run_cell("xsqlite", "%databases", expect="sqlite", timeout=120, session=lite, keep=True)
    run_cell("xsqlite", "%tables", expect="t", timeout=120, session=lite)
    # Persistence: a fresh kernel on the same file sees the data.
    run_cell("xsqlite", "SELECT name FROM t;", expect="mo", timeout=120)
    print("== PostgreSQL kernel logic (mocked connection) ==", flush=True)
    import importlib.util, os
    spec = importlib.util.spec_from_file_location(
        "sql_kernel", "/opt/conda/share/jupyter/sql_kernel/sql_kernel.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    assert mod.split_statements("SELECT 'a;b'; SELECT 2") == ["SELECT 'a;b'", "SELECT 2"]
    assert "information_schema" in mod.tables_query("postgres")
    class FakeCursor:
        description = [("n",)]
        rowcount = -1
        def execute(self, stmt): self.stmt = stmt
        def fetchall(self): return [(42,)]
        def close(self): pass
    class FakeConn:
        autocommit = False
        def cursor(self): return FakeCursor()
        def close(self): pass
    kern = mod.SqlKernel.__new__(mod.SqlKernel)
    kern.dialect = "postgres"; kern.password = ""; kern.conn = FakeConn()
    plain, grid = kern.run_sql("SELECT 42 AS n;")[0]
    assert "42" in plain and "<table>" in grid, plain
    if os.environ.get("PG_KERNEL_HOST"):
        pg = run_cell("xpostgres",
                 "DROP TABLE IF EXISTS t; CREATE TABLE t(id int, name text);"
                 "INSERT INTO t VALUES (1,'mohamed'),(2,'nasser');",
                 expect="OK (2 row(s) affected)", timeout=120, keep=True)
        run_cell("xpostgres", "SELECT id, name FROM t ORDER BY id;",
                 expect="1 | mohamed", timeout=120, session=pg, keep=True)
        run_cell("xpostgres", "UPDATE t SET name='mo' WHERE id=1; DELETE FROM t WHERE id=2;",
                 expect="OK (1 row(s) affected)", timeout=120, session=pg, keep=True)
        try:
            run_cell("xpostgres", "SELECT * FROM no_such_table;", expect="never",
                     timeout=120, session=pg, keep=True)
            raise SystemExit("FAIL: bad PG SQL did not error")
        except SystemExit as exc:
            assert "no_such_table" in str(exc), exc
        run_cell("xpostgres", "SELECT 'after-error' AS s;", expect="after-error",
                 timeout=120, session=pg, keep=True)
        run_cell("xpostgres", "%tables", expect="t", timeout=120, session=pg, keep=True)
        run_cell("xpostgres", "%databases", expect="postgres", timeout=120, session=pg)
    print("  sqlite real + postgres logic OK")
    print("ALL KERNEL TESTS PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
