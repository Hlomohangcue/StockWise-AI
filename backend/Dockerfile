FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN groupadd --system --gid 10001 stockwise \
    && useradd --system --uid 10001 --gid stockwise --home-dir /app --no-create-home stockwise \
    && mkdir -p /data \
    && chown stockwise:stockwise /data

COPY backend/requirements.txt /app/backend/requirements.txt
RUN python -m pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend/__init__.py /app/backend/__init__.py
COPY backend/app/ /app/backend/app/
COPY backend/migrations/ /app/backend/migrations/
COPY alembic.ini /app/alembic.ini

USER stockwise

CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips=127.0.0.1"]
