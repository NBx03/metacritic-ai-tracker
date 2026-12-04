# Metacritic AI Tracker

Сервис для автоматического отслеживания новинок игр на Metacritic, сбора оценок и отзывов критиков и игроков, поиска релевантного YouTube-летсплея с транскриптом и генерации структурированных AI-резюме (плюсы, минусы, вывод на русском языке) с семантическим поиском похожих игр.

## Архитектура и стек

- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, APScheduler 3 (`AsyncIOScheduler`).
- **База данных**: PostgreSQL 16 + `pgvector` (`1536` dims для `openai/text-embedding-3-small`) + `pg_trgm` (fallback-поиск похожих игр).
- **Сбор данных**:
  - Metacritic JSON API через `curl_cffi` (`AsyncSession`, TLS-имперсонация браузера + SOCKS5h прокси) с глобальным троттлингом и retry/backoff.
  - YouTube поиск: гибрид YouTube Data API v3 (при наличии ключа) с автоматическим fallback на `yt-dlp` и извлечением субтитров через `youtube-transcript-api` + `curl_cffi`.
  - AI-резюме: DeepSeek (`deepseek-chat`, JSON mode) как основной провайдер с автоматическим fallback на OpenRouter, плюс SHA-256 кэширование входных текстов.
  - Прокси-кэш обложек: локальное дисковое кэширование с дедупликацией загрузок и `Cache-Control`.
- **Frontend**: React 19, TypeScript, Vite 6, Tailwind CSS v4, Nginx (SPA + reverse proxy `/api/` + unbuffered SSE `/api/crawler/events`).

### Поток обработки

1. **Ежедневный цикл (UTC)**: краулер стартует с ленты `new_releases` (до 20 игр), затем переходит на постраничный `browse_new` (50 игр/страница), не сдвигая `current_page`, пока не обработаны все несобранные за сегодня игры на странице.
2. **Воркер-пул и защита от гонок**: `asyncio.Lock` + запись в `crawl_runs` + автосброс зависших `running`-запусков; `CrawlMonitor` публикует прогресс воркеров, счётчики и последние 50 логов в реальном времени через SSE.
3. **Кэширование и экономия токенов**: отзывы хешируются через SHA-256 (повторный вызов LLM пропускается при совпадении хеша), YouTube пропускается при статусе `ok`, а эмбеддинги пересчитываются только при изменении профиля игры.

## Запуск через Docker Compose

Сервис сконфигурирован под компактный Linux VPS с внешним reverse proxy на `80/443`: порты привязаны строго к `127.0.0.1`, заданы `restart: unless-stopped`, ротация логов (`json-file`, `10m x 3`) и лимиты памяти (`postgres: 384m`, `backend: 512m`, `frontend: 64m`).

1. Подготовьте файл окружения:

   ```bash
   cp .env.example .env
   # Заполните DEEPSEEK_API_KEY, OPENROUTER_API_KEY и при необходимости PROXY_URL
   ```

2. Соберите и запустите стек:

   ```bash
   docker compose up -d --build
   ```

3. Проверьте состояние сервисов:

   ```bash
   curl -s http://127.0.0.1:8080/api/health
   ```

   После запуска интерфейс доступен по адресу `http://127.0.0.1:${APP_PORT:-8080}` (для внешнего доступа проксируйте порт `127.0.0.1:8080` через хостовый Nginx/Caddy, отключив буферизацию для `/api/crawler/events`).

## Локальный запуск (для разработки)

Требования: Python 3.11+, `uv`, Node.js 20+, Docker (для PostgreSQL + `pgvector`).

1. Поднимите только PostgreSQL:

   ```bash
   cp .env.example .env
   docker compose up -d postgres
   ```

2. Установите зависимости бэкенда и примените миграции:

   ```bash
   uv sync
   uv run alembic upgrade head
   ```

3. Запустите FastAPI (1 воркер):

   ```bash
   uv run uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000 --workers 1
   ```

4. В отдельном терминале запустите фронтенд:

   ```bash
   cd frontend
   npm ci
   npm run dev
   ```

5. Проверки качества и тесты:

   ```bash
   uv run ruff check backend tests
   uv run pytest
   ```

## Переменные окружения (`.env.example`)

| Переменная | По умолчанию | Описание |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+asyncpg://postgres:postgres@localhost:5433/metacritic_tracker` | Строка подключения SQLAlchemy (в `docker-compose.yml` переопределяется на сервис `postgres:5432`) |
| `POSTGRES_USER` | `postgres` | Пользователь PostgreSQL |
| `POSTGRES_PASSWORD` | `postgres` | Пароль PostgreSQL |
| `POSTGRES_DB` | `metacritic_tracker` | Имя базы данных |
| `POSTGRES_PORT` | `5433` | Локальный порт PostgreSQL на `127.0.0.1` |
| `APP_PORT` | `8080` | Локальный порт Nginx-фронтенда на `127.0.0.1` |
| `DEEPSEEK_API_KEY` | — | API-ключ основного LLM-провайдера (DeepSeek) |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | Базовый URL API DeepSeek |
| `DEEPSEEK_MODEL` | `deepseek-chat` | Модель DeepSeek для генерации резюме |
| `OPENROUTER_API_KEY` | — | API-ключ OpenRouter (fallback для резюме + эмбеддинги) |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | Базовый URL OpenRouter API |
| `OPENROUTER_FALLBACK_MODEL` | `deepseek/deepseek-chat` | Резервная модель для резюме при сбое DeepSeek |
| `OPENROUTER_EMBEDDING_MODEL` | `openai/text-embedding-3-small` | Модель эмбеддингов (1536 измерений) |
| `PROXY_URL` | — | Общий SOCKS5/HTTP прокси (`socks5://` или `socks5h://`, автоматически нормализуется под клиент) |
| `METACRITIC_PROXY` | — | Опциональный override прокси для Metacritic |
| `YOUTUBE_PROXY` | — | Опциональный override прокси для YouTube |
| `OPENROUTER_PROXY` | — | Опциональный override прокси для OpenRouter |
| `YOUTUBE_API_KEY` | — | Опциональный ключ YouTube Data API v3 (при отсутствии или квоте используется `yt-dlp`) |
| `YOUTUBE_COOKIES_FILE` | — | Путь к cookies-файлу для `yt-dlp` (опционально) |
| `BATCH_SIZE` | `20` | Максимум игр за один прогон краулера (и потолок `limit` в `POST /api/crawler/run`) |
| `CRAWLER_WORKERS` | `2` | Число параллельных асинхронных воркеров обработки игр |
| `CRAWL_MAX_BROWSE_PAGES` | `10` | Максимум страниц `browse_new` за один прогон при поиске новых игр |
| `CRAWL_STALE_RUN_MINUTES` | `25` | Порог автосброса зависших запусков `running` в `failed` |
| `REQUEST_PAUSE_SECONDS` | `1.1` | Базовая пауза между внешними запросами к Metacritic / YouTube |
| `REQUEST_JITTER_SECONDS` | `0.2` | Случайный разброс паузы (`±` секунд) |
| `RATE_LIMIT_COOLDOWN_SECONDS` | `300` | Максимальный потолок ожидания при `429 Retry-After` |
| `MANUAL_COOLDOWN_SECONDS` | `90` | Кулдаун (сек.) между ручными запусками краулера |
| `SCHEDULER_ENABLED` | `true` | Включить/отключить фоновый планировщик APScheduler |
| `SCHEDULER_INTERVAL_MINUTES` | `60` | Интервал автозапуска краулера в минутах |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | Разрешённые CORS-источники (JSON-список или строка через запятую) |
| `COVERS_CACHE_DIR` | `covers_cache` | Директория кэша обложек (в Docker смонтирована в `/app/covers_cache`) |

## Основные API-эндпоинты

- `GET /health`, `GET /api/health` — liveness и проверка подключения к PostgreSQL.
- `GET /api/games` — каталог игр с поиском (`q`), фильтром по платформе (`platform`), сортировкой (`sort_by=metascore|userscore|release_date`, `sort_order=desc|asc`, `NULLS LAST`) и пагинацией (`page >= 1`, `page_size <= 100`).
- `GET /api/platforms` — список платформ с количеством игр.
- `GET /api/games/{slug}` — карточка игры, оценки по платформам, три AI-резюме и 5 похожих игр (`pgvector` или fallback `pg_trgm`).
- `GET /api/games/{slug}/cover` — кэширующий прокси обложки игры с защитой от произвольных URL и заголовком `Cache-Control: public, max-age=604800`.
- `GET /api/crawler/status` — снимок монитора, 10 последних запусков, состояние кулдауна и время следующего запуска.
- `POST /api/crawler/run?limit=...` — ручной фоновый запуск краулера (`202 Accepted`, `limit` ограничен `BATCH_SIZE`; `409` при активном прогоне, `429` с `Retry-After` во время кулдауна).
- `GET /api/crawler/events` — поток Server-Sent Events (`snapshot`, `run_started`, `worker_updated`, `counters_updated`, `log`, `run_finished`, heartbeat `: ping` каждые 15 с).

## Trade-offs / Production Next Steps

- **APScheduler + `asyncio` вместо Celery/Redis**: для периодического I/O-bound сбора небольшими батчами на одном VPS не нужен отдельный брокер сообщений и воркер-процессы; минусы — при горизонтальном масштабировании на несколько инстансов потребуется вынести планировщик/блокировку в распределённый координатор (например, Redis или `pg_advisory_lock`) или перейти на Celery/ARQ.
- **JSON API + `curl_cffi` вместо Playwright**: прямые запросы к внутреннему JSON API экономят сотни мегабайт RAM и CPU на безголовом браузере и работают на порядок быстрее; риск — при изменении схемы или ужесточении антибота может потребоваться обновление парсера/заголовков или точечный fallback.
- **Кэш AI-резюме по SHA-256**: повторный прогон не тратит LLM-токены, если нормализованный текст отзывов/транскрипта не изменился; при смене промпта или модели понадобится версионирование ключа хеша (например, добавление префикса версии промпта).
- **Локальный дисковый кэш обложек (`COVERS_CACHE_DIR`)**: проксирование через локальный volume устраняет ошибки загрузки картинок с Metacritic на клиенте и работает без внешнего S3; при запуске нескольких реплик бэкенда стоит заменить на S3/MinIO или общий CDN.
- **Один воркер Uvicorn (`--workers 1`)**: состояние `CrawlMonitor`, SSE-подписчики, `asyncio.Lock` и `APScheduler` хранятся в памяти одного процесса, что идеально для 2 CPU / 4 GB VPS; увеличение `--workers > 1` без выноса pub/sub и блокировок в Redis приведёт к рассинхронизации SSE и дублированию крона.
