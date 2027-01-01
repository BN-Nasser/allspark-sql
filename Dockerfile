# DataLab 1.7.0: tiny final layer on the published 1.6.2 image.
# Adds PostgreSQL + SQLite SQL kernels (pure Python: psycopg2 already in
# the image, sqlite3 from the standard library). No packages installed,
# so `docker pull` downloads just this small layer. The full from-scratch
# build recipe is kept in Dockerfile.full.
FROM bnnasser/datalab:1.6.2@sha256:8e7291d5dae853df02b2b406882fbf18a35bfce13697cc3871225d4b12a93697

COPY --chown=jovyan:users kernels/sql_kernel.py /opt/conda/share/jupyter/sql_kernel/sql_kernel.py
COPY --chown=jovyan:users kernels/xpostgres/kernel.json /opt/conda/share/jupyter/kernels/xpostgres/kernel.json
COPY --chown=jovyan:users kernels/xsqlite/kernel.json /opt/conda/share/jupyter/kernels/xsqlite/kernel.json
