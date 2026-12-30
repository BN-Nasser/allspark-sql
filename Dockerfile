# DataLab 1.6.0: tiny final layer on the published 1.5.0 image.
# Only the C++ proxy changed, so `docker pull` downloads just this
# small layer instead of the whole multi-GB stack. The full
# from-scratch build recipe is kept in Dockerfile.full.
FROM bnnasser/datalab:1.5.0@sha256:235b89deec4d3d518552f4a392849744db0f819067fd7f90516c4dfd9d7b34bd

COPY --chown=jovyan:users vscode-user/xcpp-prelude-proxy.py /opt/conda/share/jupyter/datalab-proxy.py
