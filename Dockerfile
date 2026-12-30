# DataLab 1.6.1: tiny final layer on the published 1.6.0 image.
# Only the C++ proxy changed, so `docker pull` downloads just this
# small layer instead of the whole multi-GB stack. The full
# from-scratch build recipe is kept in Dockerfile.full.
FROM bnnasser/datalab:1.6.0@sha256:39f2a5fb8ee703844e481e5257583c2ec41907513fae6eb327a7ae8a25d88e46

COPY --chown=jovyan:users vscode-user/xcpp-prelude-proxy.py /opt/conda/share/jupyter/datalab-proxy.py
