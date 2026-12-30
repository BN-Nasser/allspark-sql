# DataLab 1.6.2: tiny final layer on the published 1.6.1 image.
# Only the C++ proxy changed, so `docker pull` downloads just this
# small layer instead of the whole multi-GB stack. The full
# from-scratch build recipe is kept in Dockerfile.full.
FROM bnnasser/datalab:1.6.1@sha256:0094a2a8a59e6a80f40dcfacbedd32815a81b9c1f3e7cb449614ad308ef32686

COPY --chown=jovyan:users vscode-user/xcpp-prelude-proxy.py /opt/conda/share/jupyter/datalab-proxy.py
