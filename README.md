# AD Marketplace Bot

Telegram-бот — маркетплейс рекламы и взаимного пиара для владельцев каналов, ботов и чатов.

## Стек

- Python 3.11+
- aiogram 3.26
- SQLAlchemy 2.0 (async) + asyncpg
- PostgreSQL 16
- Redis 7 (FSM хранилище)
- APScheduler (фоновые задачи)
- Alembic (миграции)
- Docker / Docker Compose

## Быстрый старт

```bash
# 1. Клонировать и настроить
cp .env.example .env
# Заполнить BOT_TOKEN и ADMIN_IDS в .env

# 2. Запустить через Docker Compose
docker compose up -d

# 3. Применить миграции
docker compose exec bot alembic upgrade head
```

## Запуск без Docker

```bash
# Установить зависимости
pip install -r requirements.txt

# Поднять PostgreSQL и Redis локально, настроить .env

# Применить миграции
alembic upgrade head

# Запустить бота
python -m bot.main
```

## Структура проекта

```
tg-marketplace/
├── bot/
│   ├── main.py              # точка входа
│   ├── config.py             # pydantic-settings
│   ├── db/
│   │   ├── base.py           # engine, session, Base
│   │   ├── models/           # SQLAlchemy модели
│   │   └── repositories/     # репозитории (паттерн Repository)
│   ├── handlers/             # aiogram роутеры
│   │   └── admin/            # админ-панель
│   ├── fsm/                  # FSM состояния
│   ├── keyboards/            # inline-клавиатуры
│   ├── services/             # бизнес-логика
│   ├── middlewares/          # db session, ban check, tos check
│   └── utils/                # константы, валидаторы, форматирование
├── alembic/                  # миграции БД
├── docker-compose.yml
├── Dockerfile
└── requirements.txt
```

## Команды бота

**Пользователь:** `/start` `/menu` `/catalog` `/myprojects` `/mydeals` `/wallet` `/check` `/favorites` `/profile` `/report` `/list` `/appeal` `/settings` `/help`

**Продавец:** `/addproject` `/editproject` `/addservice` `/team` `/verify` `/boost` `/analytics`

**Администратор:** `/admin_panel` `/admin_disputes` `/admin_reports` `/admin_appeals` `/admin_user` `/admin_ban` `/admin_unban` `/admin_warn` `/admin_deal` `/admin_resolve` `/admin_verify` `/admin_setrate` `/admin_topup` `/admin_stats`

## Переменные окружения

См. [.env.example](.env.example) — все настройки с описаниями.

## Внутренняя валюта

Все операции в ADcoin. Комиссии: 8% обычная, 4% PRO, 3% верифицированный+PRO. Чеки — 4% при создании.
