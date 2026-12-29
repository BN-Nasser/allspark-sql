# allspark-sql v11: v6 base + fixed SQL kernel + premium data-science
# Python stack + a C++23 (xeus-cpp) Jupyter kernel.
# The SQL kernel spec carries no credentials, so MYSQL_KERNEL_*
# environment variables from Compose actually reach the kernel.
FROM bnnasser/datalab:v6

COPY --chown=jovyan:users kernel.py /opt/conda/share/jupyter/mysql_kernel/kernel.py
COPY --chown=jovyan:users vscode-user/xcpp-prelude-proxy.py /opt/conda/share/jupyter/datalab-proxy.py
COPY --chown=jovyan:users kernel.json /opt/conda/share/jupyter/kernels/xsql/kernel.json
RUN chmod 644 /opt/conda/share/jupyter/mysql_kernel/kernel.py /opt/conda/share/jupyter/kernels/xsql/kernel.json

# --- Data-science stack for the Python kernel ---------------------------
# The all-spark base already ships numpy/pandas/matplotlib/scipy/
# scikit-learn/seaborn; mamba treats already-satisfied specs as no-ops,
# so this layer only adds what is missing and completes the set.
# python and numpy are pinned to the lines Spark 3.4 was built against
# (py3.11, numpy<2) so the solve cannot silently upgrade the platform.
USER root
RUN mamba create -y -n cling --override-channels -c conda-forge \
      make cmake 'clangxx=23' clangdev libstdcxx-ng libgcc-ng clang-format \
      'xeus>=7.0.0,<8.0' xeus-zmq nlohmann_json nlohmann_json-abi \
      'cppinterop>=2.0' pugixml cpp-argparse 'llvm-openmp=23' \
      curl libcurl libcurl-static \
      boost eigen fmt spdlog \
      xtensor xsimd cxxopts doctest gtest catch2 gdb \
 && git clone --depth=1 https://github.com/compiler-research/xeus-cpp.git /tmp/xeus-cpp \
 && export PATH=/opt/conda/envs/cling/bin:$PATH \
 && cmake -S /tmp/xeus-cpp -B /tmp/xeus-cpp/build \
      -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_C_COMPILER=/opt/conda/envs/cling/bin/clang \
      -DCMAKE_CXX_COMPILER=/opt/conda/envs/cling/bin/clang++ \
      -DCMAKE_PREFIX_PATH=/opt/conda/envs/cling \
      -DCMAKE_INSTALL_PREFIX=/opt/conda/envs/cling \
      -DCMAKE_INSTALL_LIBDIR=lib \
 && cmake --build /tmp/xeus-cpp/build -j2 \
 && cmake --install /tmp/xeus-cpp/build \
 && rm -rf /tmp/xeus-cpp \
 && ls /opt/conda/envs/cling/share/jupyter/kernels \
 && /opt/conda/bin/jupyter kernelspec install --sys-prefix \
      /opt/conda/envs/cling/share/jupyter/kernels/xcpp20 \
 && /opt/conda/bin/jupyter kernelspec install --sys-prefix \
      /opt/conda/envs/cling/share/jupyter/kernels/xcpp23 \
 && ln -sfn /opt/conda/envs/cling/include/eigen3/Eigen /opt/conda/envs/cling/include/Eigen \
 && mamba clean --all -f -y \
 && fix-permissions /opt/conda

RUN mamba install -y -c conda-forge \
      'python=3.11' 'numpy<2' pandas matplotlib seaborn plotly scipy \
      scikit-learn statsmodels sympy networkx xgboost lightgbm \
      polars pyarrow openpyxl xlrd sqlalchemy psycopg2 duckdb \
      bokeh altair ipywidgets tqdm joblib pymysql debugpy \
      black sqlfluff \
 && mamba clean --all -f -y \
 && fix-permissions /opt/conda

# --- C++23 kernel (xeus-cpp) in its own conda env -----------------------
# Upstream recommends a fresh env for xeus-cling: its cling/ZeroMQ pins
# can conflict with a full Jupyter/Spark env, and a separate env cannot
# downgrade Python or Spark. The kernelspecs are then registered into
# the base prefix so JupyterLab lists C++20/C++23 next to Python/SQL/R.
# Curated for learning C++ and small projects: std fluency first,
# friendly essentials (fmt, nlohmann/json, Boost, Eigen/xtensor for
# later data work, gtest/catch2/doctest for testing habits).
# Header-heavy libraries are cheap; heavyweight stacks (OpenCV, Qt,
# Armadillo) are deliberately left out and can be added on demand.
RUN python3 - <<'PYEOF'
import glob, json, pathlib
inc = sorted(glob.glob("/opt/conda/envs/cling/lib/gcc/x86_64-conda-linux-gnu/*/include/c++"))[-1]
for spec in ["/opt/conda/share/jupyter/kernels/xcpp20/kernel.json",
             "/opt/conda/share/jupyter/kernels/xcpp23/kernel.json"]:
    path = pathlib.Path(spec)
    data = json.loads(path.read_text())
    data["argv"] += ["-nostdinc++", "-I" + inc, "-I" + inc + "/x86_64-conda-linux-gnu"]
    path.write_text(json.dumps(data, indent=2))
    print(spec, data["argv"])
proxy_dir = pathlib.Path("/opt/conda/share/jupyter/kernels/datalab-xcpp23")
proxy_dir.mkdir(parents=True, exist_ok=True)
(proxy_dir / "kernel.json").write_text(json.dumps({
    "argv": ["/opt/conda/bin/python", "/opt/conda/share/jupyter/datalab-proxy.py",
             "{connection_file}", "/tmp/cpp-prelude.cpp"],
    "display_name": "DataLab C++23", "language": "c++"}, indent=2))
PYEOF
USER jovyan
