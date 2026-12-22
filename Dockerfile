# allspark-sql: v6 base with the fixed SQL kernel (dump loading) and a
# kernel spec that carries no credentials, so MYSQL_KERNEL_* environment
# variables from Compose actually reach the kernel.
FROM bnnasser/allspark-sql:v6

COPY --chown=jovyan:users kernel.py /opt/conda/share/jupyter/mysql_kernel/kernel.py
COPY --chown=jovyan:users kernel.json /opt/conda/share/jupyter/kernels/xsql/kernel.json
RUN chmod 644 /opt/conda/share/jupyter/mysql_kernel/kernel.py /opt/conda/share/jupyter/kernels/xsql/kernel.json
