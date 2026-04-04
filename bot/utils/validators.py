import hashlib
import re
from decimal import Decimal, InvalidOperation

TG_LINK_PATTERN = re.compile(
    r"^https?://t\.me/[a-zA-Z0-9_]{5,}(/\d+){0,2}$"
)
TG_USERNAME_PATTERN = re.compile(r"^@?[a-zA-Z0-9_]{5,32}$")


def validate_tg_link(url: str) -> bool:
    return bool(TG_LINK_PATTERN.match(url.strip()))


def validate_tg_username(username: str) -> bool:
    return bool(TG_USERNAME_PATTERN.match(username.strip()))


def normalize_username(username: str) -> str:
    username = username.strip()
    if username.startswith("@"):
        username = username[1:]
    return username.lower()


def external_target_id_from_username(username: str) -> int:
    normalized = normalize_username(username)
    digest = hashlib.sha256(f"ext:{normalized}".encode("utf-8")).digest()
    value = int.from_bytes(digest[:8], byteorder="big", signed=False) & ((1 << 63) - 1)
    if value == 0:
        value = 1
    return -value


def validate_positive_decimal(value: str) -> Decimal | None:
    try:
        d = Decimal(value.strip().replace(",", "."))
        if d > 0:
            return d
    except (InvalidOperation, ValueError):
        pass
    return None


def validate_non_negative_decimal(value: str) -> Decimal | None:
    try:
        d = Decimal(value.strip().replace(",", "."))
        if d >= 0:
            return d
    except (InvalidOperation, ValueError):
        pass
    return None


def validate_positive_int(value: str) -> int | None:
    try:
        n = int(value.strip())
        if n > 0:
            return n
    except (ValueError, TypeError):
        pass
    return None


def validate_rating(value: int) -> bool:
    return 1 <= value <= 5


def validate_evidence_links(links: list[str], max_count: int = 5) -> tuple[bool, list[str]]:
    if len(links) > max_count:
        return False, []
    valid = []
    for link in links:
        link = link.strip()
        if validate_tg_link(link):
            valid.append(link)
        else:
            return False, []
    return True, valid


def validate_check_code(code: str) -> bool:
    return bool(re.match(r"^[A-Za-z0-9]{8}$", code.strip()))


def sanitize_text(text: str, max_length: int = 1000) -> str:
    text = text.strip()
    if len(text) > max_length:
        text = text[:max_length]
    return text
