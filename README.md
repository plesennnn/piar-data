# Piar Data

Telegram-бот для маркетплейса рекламы и взаимного пиара: каталог проектов, сделки, отзывы, кошелек, проверки и админский контур.

## Стек

- Python 3.11+
- aiogram 3
- SQLAlchemy 2 + asyncpg
- PostgreSQL
- Redis
- APScheduler
- Alembic
- Docker Compose

## Что умеет

- каталог проектов и услуг
- сделки и споры
- избранное и отзывы
- внутренний баланс и чеки
- проверка и верификация проектов
- админ-панель для модерации

## Быстрый старт через Docker

```bash
cp .env.example .env
docker compose up -d
docker compose exec bot alembic upgrade head
```

## Локальный запуск без Docker

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
alembic upgrade head
python -m bot.main
```

Для локального запуска нужны PostgreSQL и Redis.

## Переменные окружения

См. [.env.example](.env.example). Основные:

- `BOT_TOKEN`
- `DATABASE_URL`
- `REDIS_URL`
- `ADMIN_IDS`

## Структура проекта

```text
.
├── bot/
│   ├── handlers/
│   ├── services/
│   ├── db/
│   ├── keyboards/
│   └── middlewares/
├── alembic/
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

## Команды

Пользовательские:

- `/start`
- `/menu`
- `/catalog`
- `/myprojects`
- `/mydeals`
- `/wallet`
- `/favorites`
- `/profile`

Админские:

- `/admin_panel`
- `/admin_disputes`
- `/admin_reports`
- `/admin_user`
- `/admin_ban`
- `/admin_verify`

## Примечание

Внутренняя валюта проекта называется `ADcoin`. Комиссии и лимиты настраиваются через `.env`.
