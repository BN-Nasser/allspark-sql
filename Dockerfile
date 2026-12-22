# allspark-sql v7: v6 with the fixed SQL kernel (dump loading).
# Everything else is inherited unchanged from v6.
FROM bnnasser/allspark-sql:v6

COPY --chown=jovyan:users kernel.py /opt/conda/share/jupyter/mysql_kernel/kernel.py
RUN chmod 644 /opt/conda/share/jupyter/mysql_kernel/kernel.py
