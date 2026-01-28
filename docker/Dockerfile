# === DOCKERFILE ДЛЯ YOUTUBE SHORTS AUTOMATION ===
# Мультистейдж білд для оптимізації розміру образу

# === СТАДІЯ 1: Базовий образ з залежностями ===
FROM python:3.11-slim as base

# Встановлюємо системні залежності
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    wget \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

# Створюємо користувача для безпеки
RUN useradd -m -u 1000 appuser

# Встановлюємо робочу директорію
WORKDIR /app

# Копіюємо requirements та встановлюємо залежності
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# === СТАДІЯ 2: Фінальний образ ===
FROM base as final

# Копіюємо код додатку
COPY app/ /app/app/
COPY .env.example /app/.env.example

# Створюємо директорії для даних
RUN mkdir -p /data/videos/originals \
    /data/videos/transformed \
    /data/transcripts \
    /data/tokens \
    /data/models \
    && chown -R appuser:appuser /data /app

# Перемикаємось на непривілейованого користувача
USER appuser

# Встановлюємо змінні середовища
ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    VIDEOS_DIR=/data/videos \
    TRANSCRIPTS_DIR=/data/transcripts \
    TOKENS_DIR=/data/tokens \
    MODELS_DIR=/data/models

# Відкриваємо порт для healthcheck (опціонально)
EXPOSE 8080

# Точка входу
ENTRYPOINT ["python", "-m", "app.main"]

# За замовчуванням - CLI
CMD ["--help"]
