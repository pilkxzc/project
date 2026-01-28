# 🎬 YouTube Shorts Automation System

Повністю автономна система автоматизації публікації відео на YouTube Shorts.

**Мова інтерфейсу:** УКРАЇНСЬКА
**Мова контенту:** ENGLISH (US audience)

## 📋 Зміст

- [Можливості](#-можливості)
- [Архітектура](#-архітектура)
- [Швидкий старт](#-швидкий-старт)
- [CLI команди](#-cli-команди)
- [Конфігурація](#-конфігурація)
- [Проксі](#-проксі)
- [Мульти-акаунти](#-мульти-акаунти)

## 🚀 Можливості

### Пайплайн обробки
1. **Пошук** — Автоматичний пошук трендових TikTok відео
2. **Завантаження** — Завантаження через проксі
3. **Трансформація** — Fair-use модифікації (zoom, mirror, color, watermark)
4. **Транскрипція** — Локальна транскрипція через Whisper
5. **AI метадані** — Генерація заголовків/описів через Ollama
6. **Завантаження** — Мульти-акаунт публікація на YouTube

### Ключові особливості
- ✅ Повністю локальне виконання (без OpenAI)
- ✅ Мульти-акаунт підтримка
- ✅ Повна проксі інтеграція
- ✅ Docker deployment
- ✅ CLI/TUI інтерфейс українською
- ✅ Автоматичний планувальник

## 📐 Архітектура

```
┌─────────────────────────────────────────────────────────────┐
│                     SCHEDULER (APScheduler)                 │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                      PIPELINE MANAGER                       │
└─────────────────────────────────────────────────────────────┘
       │          │          │          │          │
       ▼          ▼          ▼          ▼          ▼
┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐
│  TikTok  │ │ Download │ │Transform │ │ Whisper  │ │  Ollama  │
│  Fetch   │ │          │ │ (FFmpeg) │ │          │ │ Metadata │
└──────────┘ └──────────┘ └──────────┘ └──────────┘ └──────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                      PROXY MANAGER                          │
│           (HTTP/SOCKS5, rotation, health check)             │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    YOUTUBE UPLOADER                         │
│              (multi-account, OAuth2, queues)                │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                DATABASE (PostgreSQL/SQLite)                 │
└─────────────────────────────────────────────────────────────┘
```

## 🏁 Швидкий старт

### Вимоги
- Docker & Docker Compose
- 4GB+ RAM
- 20GB+ вільного місця

### Запуск

```bash
# 1. Клонуємо репозиторій
cd project

# 2. Копіюємо конфігурацію
cp .env.example .env

# 3. Запускаємо
docker compose up -d

# 4. Чекаємо завантаження моделі Ollama (~5 хв)
docker logs shorts-ollama-pull -f

# 5. Перевіряємо статус
docker exec -it shorts-automation python -m app.main статус
```

## 📟 CLI команди

Всі команди виконуються через Docker:

```bash
docker exec -it shorts-automation python -m app.main <команда>
```

### Основні команди

```bash
# Показати допомогу
shorts --help

# Запустити систему
shorts запуск

# Показати статус
shorts статус

# Запустити пайплайн вручну
shorts пайплайн

# Запустити окремий етап
shorts пайплайн --етап download --ліміт 5
```

### Керування акаунтами

```bash
# Список акаунтів
shorts акаунти список

# Додати акаунт
shorts акаунти додати "MyChannel" --ліміт 10

# Авторизувати акаунт
shorts акаунти авторизувати 1 --credentials ./client_secrets.json

# Призначити проксі
shorts акаунти проксі 1 2

# Встановити водяний знак
shorts акаунти водяний-знак 1 ./watermark.png --позиція bottom_right
```

### Керування проксі

```bash
# Список проксі
shorts проксі список

# Додати проксі
shorts проксі додати "http://user:pass@host:port"

# Додати зі списку
shorts проксі додати-список ./proxies.txt

# Перевірити всі
shorts проксі перевірити

# Статистика
shorts проксі статистика
```

### Статистика

```bash
# Загальна статистика
shorts статистика загальна

# Список відео
shorts статистика відео --ліміт 20

# Історія завантажень
shorts статистика завантаження

# Помилки
shorts статистика помилки
```

## ⚙️ Конфігурація

### Файл `.env`

```env
# База даних
DATABASE_URL=postgresql+asyncpg://user:pass@db:5432/shorts_db

# Ollama
OLLAMA_HOST=http://ollama:11434
OLLAMA_MODEL=llama3

# Whisper
WHISPER_MODEL=base
WHISPER_DEVICE=cpu

# Планувальник
SCHEDULER_TIMEZONE=America/New_York
FETCH_INTERVAL_MINUTES=30
UPLOAD_INTERVAL_MINUTES=15

# TikTok
TIKTOK_HASHTAGS=viral,trending,fyp
TIKTOK_MIN_VIEWS=100000
TIKTOK_MAX_DURATION=60

# YouTube
YOUTUBE_REGION=US
YOUTUBE_LANGUAGE=en
YOUTUBE_PRIVACY_STATUS=public

# Проксі
PROXY_ROTATION_STRATEGY=round_robin
PROXY_MAX_FAILURES=3
```

## 🌐 Проксі

### Підтримувані формати
- `http://host:port`
- `http://user:pass@host:port`
- `socks5://host:port`
- `socks5://user:pass@host:port`

### Стратегії ротації
- **static** — Фіксований проксі на акаунт
- **round_robin** — По черзі
- **random** — Випадковий вибір

### Особливості
- Автоматичні health checks
- Авто-відключення збійних проксі
- Hot-swap без перезапуску
- Підтримка residential/mobile проксі

## 👤 Мульти-акаунти

### Структура акаунта
- OAuth2 токени
- Денний ліміт завантажень
- Персональний водяний знак
- Призначений проксі
- Індивідуальний розклад

### OAuth2 авторизація

1. Створіть проект в Google Cloud Console
2. Увімкніть YouTube Data API v3
3. Створіть OAuth2 credentials (Desktop App)
4. Скачайте `client_secrets.json`
5. Виконайте авторизацію:

```bash
shorts акаунти авторизувати <account_id> --credentials ./client_secrets.json
```

## 🎬 Трансформації відео

Для забезпечення fair-use застосовуються:

- **Геометрія:** zoom, crop, rotation, mirror
- **Колір:** brightness, contrast, saturation
- **Аудіо:** loudness normalization, pitch shift, compression
- **Брендинг:** per-account watermarks

Кожне відео отримує унікальну комбінацію трансформацій.

## 🤖 AI Metadata (Ollama)

### Приклад промпту

```
You are a YouTube Shorts content optimization expert...

VIDEO TRANSCRIPT:
{transcript}

Output JSON:
{"title": "...", "description": "...", "tags": [...]}
```

### Правила генерації
- Тільки АНГЛІЙСЬКА мова
- US аудиторія
- Без emoji
- Без згадок TikTok
- Вірусний, емоційний стиль

## 📊 Моніторинг

### Логи
```bash
# Логи головного сервісу
docker logs shorts-automation -f

# Логи бази даних
docker logs shorts-db -f

# Логи Ollama
docker logs shorts-ollama -f
```

### Статуси відео
- `discovered` — Знайдено
- `downloaded` — Завантажено
- `transformed` — Трансформовано
- `transcribed` — Транскрибовано
- `ready` — Готово до публікації
- `uploaded` — Опубліковано
- `failed` — Помилка

## 🔧 Troubleshooting

### Ollama не відповідає
```bash
docker restart shorts-ollama
docker exec -it shorts-ollama ollama list
```

### Помилка авторизації YouTube
```bash
# Видаліть старий токен та авторизуйтесь знову
rm data/tokens/youtube_*.pickle
shorts акаунти авторизувати <id> --credentials ./secrets.json
```

### Проксі не працюють
```bash
shorts проксі перевірити
shorts проксі статистика
```

## 📄 Ліцензія

MIT License

---

**⚠️ Disclaimer:** Використовуйте відповідально та дотримуйтесь Terms of Service платформ.
