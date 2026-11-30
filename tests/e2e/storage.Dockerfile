FROM python:3.12-slim
RUN pip install --no-cache-dir 'moto[server,s3]==5.1.17'
USER 65532:65532
ENTRYPOINT ["moto_server", "-H", "0.0.0.0", "-p", "9000"]
