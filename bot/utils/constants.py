from decimal import Decimal

# === Статусы сделок ===
DEAL_PENDING_TIMEOUT_HOURS = 24
DEAL_DELIVERY_CONFIRM_TIMEOUT_HOURS = 48
DEAL_DEADLINE_BUFFER_HOURS = 48
DEAL_DEADLINE_REMINDER_HOURS = 6

# === Антифрод: уровни риска ===
RISK_LOW_MAX_DEALS = 4
RISK_MEDIUM_MAX_DEALS = 19
RISK_LOW_MAX_AMOUNT = Decimal("500")
RISK_LOW_MAX_DEALS_PER_DAY = 5

# === Антифрод: автотриггеры ===
DISPUTES_FOR_AUTO_PAUSE = 3
DISPUTES_WINDOW_DAYS = 7
AUTO_PAUSE_HOURS = 48
LOST_DISPUTES_FOR_FREEZE = 5
WITHDRAWAL_MANUAL_CHECK_AMOUNT = Decimal("10000")
MAX_DEALS_PER_HOUR = 20
CHECK_ACTIVATIONS_FLOOD_LIMIT = 10
CHECK_ACTIVATIONS_FLOOD_WINDOW_MINUTES = 5

# === Комиссии (дублируем из config для удобства, реальные значения из settings) ===
DEFAULT_COMMISSION_NORMAL = Decimal("0.08")
DEFAULT_COMMISSION_PRO = Decimal("0.04")
DEFAULT_COMMISSION_VERIFIED_PRO = Decimal("0.03")
DEFAULT_CHECK_COMMISSION = Decimal("0.04")

# === PRO подписка ===
PRO_DURATIONS = {
    "1m": 30,
    "3m": 90,
    "12m": 365,
}

# === Верификация ===
VERIFY_CODE_TTL_MINUTES = 5
MIN_ACCOUNT_AGE_FOR_CHECK_HOURS = 24

# === Статистика проектов ===
STATS_MIN_UPDATE_INTERVAL_HOURS = 72
STATS_WARN_OUTDATED_DAYS = 14
STATS_MARK_OUTDATED_DAYS = 30
STATS_HIDE_OUTDATED_DAYS = 60

# === Фото ===
PHOTO_CHECK_INTERVAL_DAYS = 7

# === Продвижение ===
MIN_BOOST_DAILY = Decimal("50")

# === Лимиты ===
MAX_PROJECTS_PER_USER = 20
MAX_SERVICES_PER_PROJECT = 30
MAX_TEAM_MEMBERS_PER_PROJECT = 10
CATALOG_PAGE_SIZE = 5
CATALOG_DETAIL_PAGE_SIZE = 1
MAX_EVIDENCE_LINKS = 5
CHECK_CODE_LENGTH = 8

# === Рейтинг ===
MIN_RATING = 1
MAX_RATING = 5

# === Классификатор нарушений ===
VIOLATION_TYPES = {
    "STAT_FAKE": "Подделка статистики",
    "DEAL_FRAUD": "Мошенничество в сделке",
    "VP_ABANDON": "Брошенный ВП",
    "FAKE_ACCOUNT": "Фиктивный аккаунт",
    "RATING_MANIPULATION": "Накрутка рейтинга",
    "ABUSE_DISPUTE": "Злоупотребление спорами",
    "IMPERSONATION": "Копирование чужого проекта",
    "SPAM_REQUESTS": "Спам заявками",
    "TOS_VIOLATION": "Нарушение правил",
}

# === Тексты ===
COIN = "ADcoin"
OUTDATED_STATS_BADGE = "⚠️ Данные устарели"
