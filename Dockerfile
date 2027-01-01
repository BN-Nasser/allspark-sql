# DataLab 1.8.0: small top layer on the published 1.7.0 image.
# Adds premium JupyterLab extensions only; inner layers are untouched, so
# `docker pull` downloads just this layer. Node.js, clangd, black and
# SQLAlchemy already ship in the base image and are reused, not duplicated.
# The full from-scratch build recipe is kept in Dockerfile.full.
FROM bnnasser/datalab:1.7.0@sha256:74f494c50a71118009592ca8590d363a10e1aa05cdedcca08f050cf3b2db9771

USER root
# jupyterlab-git needs a git binary; the base image has none.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*

USER jovyan
RUN pip install --no-cache-dir \
      "jupyterlab-db-explorer==0.6.0" \
      "jupyterlab-lsp==5.3.0" \
      "python-lsp-server==1.15.0" \
      "variable-inspector==1.4.4" \
      "jupyterlab-code-formatter==3.1.0" \
      "isort" \
      "jupyterlab-execute-time==3.4.0" \
      "jupyterlab-git==0.55.0" \
      "jupyterlab-git-core==0.55.0" \
      "jupyterlab-spreadsheet-editor==0.7.2" \
 && pip install --no-cache-dir --force-reinstall --no-deps "jupyterlab-git-core==0.55.0" \
 && npm install -g "sql-language-server@1.7.1" \
 && npm install --prefix /opt/conda/lib/node_modules/sql-language-server --no-save "vscode-languageserver-protocol@3.17.5" \
 && rm -rf /opt/conda/lib/node_modules/sql-language-server/node_modules/jest* \
      /opt/conda/lib/node_modules/sql-language-server/node_modules/@google-cloud \
      /opt/conda/lib/node_modules/sql-language-server/node_modules/@types \
      /opt/conda/lib/node_modules/sql-language-server/node_modules/node-ssh-forward \
 && npm cache clean --force

# Register clangd (already in the cling env) and the SQL language server
# with jupyter-lsp; pylsp is autodetected.
COPY --chown=jovyan:users config/lsp-servers.json /opt/conda/etc/jupyter/jupyter_server_config.d/lsp-servers.json

# Pre-configure the database explorer sidebar with the SQLite kernel's
# database file, so tables/columns are one click away.
ENV DB_CONN_SQLITE_TYPE=6 \
    DB_CONN_SQLITE_NAME=/home/jovyan/sqlite.db
