FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .

COPY alembic.ini openapi.yaml ./
COPY alembic ./alembic
COPY scripts ./scripts

# Directorio dedicado a los logs cuando LOG_OUTPUT=file (Sprint 4). En Docker Compose y en
# Azure se monta un volumen aquí para que los archivos sobrevivan al contenedor.
ENV LOG_DIR=/var/log/pokearena
RUN mkdir -p /var/log/pokearena

EXPOSE 8000
# Sin estado en memoria: se pueden levantar N réplicas detrás del balanceador (RNF-REN-03).
CMD ["uvicorn", "pokearena.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
