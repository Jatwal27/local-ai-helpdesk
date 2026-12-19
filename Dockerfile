FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py database.py models.py ai_service.py mcp_server.py email_service.py ./
COPY kb ./kb
COPY static ./static

# Run as non-root and persist SQLite database on /data volume.
RUN useradd --create-home --shell /bin/sh appuser \
    && mkdir -p /data \
    && ln -s /data/tickets.db /app/tickets.db \
    && chown -R appuser:appuser /app /data

USER appuser

VOLUME ["/data"]
EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
