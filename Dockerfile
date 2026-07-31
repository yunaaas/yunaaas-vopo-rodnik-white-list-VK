# ВК-бот «Родник» — образ совпадает с локальным окружением (Python 3.11)
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Сначала зависимости (кэшируется отдельным слоем)
COPY requirements-docker.txt .
RUN pip install --no-cache-dir -r requirements-docker.txt

# Затем код
COPY . .

# База хранится в томе /data (см. docker-compose)
ENV DB_PATH=/data/events.db

CMD ["python", "run_bot.py"]
