FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --uid 10001 todo \
    && mkdir /data \
    && chown todo /data

COPY alembic.ini .
COPY migrations migrations
COPY app app
COPY start.sh .
ENV HOST=0.0.0.0
USER todo
EXPOSE 8000

CMD ["sh", "start.sh"]
