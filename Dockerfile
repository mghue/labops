FROM python:3.12-slim
WORKDIR /app
RUN groupadd --gid 10001 labops && useradd --uid 10001 --gid 10001 --no-create-home labops && mkdir /state && chown 10001:10001 /state
COPY --chown=10001:10001 labops /app/labops
COPY --chown=10001:10001 data /app/data
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LABOPS_DB=/state/labops.sqlite3 LABOPS_BASE_URL=http://host.docker.internal:11434
USER 10001:10001
EXPOSE 8766
CMD ["python", "-m", "labops.server", "--host", "0.0.0.0"]
