from __future__ import annotations

import json
import re
import secrets
import string
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from redis.asyncio import Redis

from bot.config import settings
from bot.utils.constants import VERIFY_CODE_TTL_MINUTES


@dataclass(slots=True)
class VerificationChallenge:
    user_id: int
    project_id: int
    project_username: str
    project_type: str
    code: str
    phrase: str
    expires_at: datetime


@dataclass(slots=True)
class VerificationResult:
    ok: bool
    message: str
    challenge: VerificationChallenge | None = None


class VerificationService:
    _redis: Redis | None = None
    _tg_link_re = re.compile(r"(?:https?://)?t\.me/([A-Za-z0-9_]{5,32})/\d+", re.IGNORECASE)
    _short_link_re = re.compile(r"(?<!\S)([A-Za-z0-9_]{5,32})/\d+(?!\S)")

    @classmethod
    def _redis_client(cls) -> Redis:
        if cls._redis is None:
            cls._redis = Redis.from_url(settings.redis_url, decode_responses=True)
        return cls._redis

    @staticmethod
    def _key(user_id: int, project_id: int) -> str:
        return f"verify:challenge:{user_id}:{project_id}"

    @staticmethod
    def _normalize_username(username: str | None) -> str:
        if not username:
            return ""
        return username.lstrip("@").strip().lower()

    @staticmethod
    def _gen_code(length: int = 6) -> str:
        alphabet = string.ascii_uppercase + string.digits
        return "".join(secrets.choice(alphabet) for _ in range(length))

    def _extract_project_username_from_proof(self, text: str | None) -> str:
        body = (text or "").strip()
        if not body:
            return ""
        match = self._tg_link_re.search(body)
        if match:
            return self._normalize_username(match.group(1))
        match = self._short_link_re.search(body)
        if match:
            return self._normalize_username(match.group(1))
        return ""

    async def start_challenge(
        self,
        user_id: int,
        project_id: int,
        project_username: str,
        project_type: str,
    ) -> VerificationChallenge:
        code = self._gen_code()
        phrase = f"VERIFY-{code}"
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=VERIFY_CODE_TTL_MINUTES)
        challenge = VerificationChallenge(
            user_id=user_id,
            project_id=project_id,
            project_username=self._normalize_username(project_username),
            project_type=project_type,
            code=code,
            phrase=phrase,
            expires_at=expires_at,
        )
        payload = {
            "user_id": challenge.user_id,
            "project_id": challenge.project_id,
            "project_username": challenge.project_username,
            "project_type": challenge.project_type,
            "code": challenge.code,
            "phrase": challenge.phrase,
            "expires_at": challenge.expires_at.isoformat(),
        }
        ttl = VERIFY_CODE_TTL_MINUTES * 60
        redis = self._redis_client()
        await redis.set(self._key(user_id, project_id), json.dumps(payload), ex=ttl)
        return challenge

    async def get_challenge(self, user_id: int, project_id: int) -> VerificationChallenge | None:
        redis = self._redis_client()
        raw = await redis.get(self._key(user_id, project_id))
        if not raw:
            return None
        try:
            payload = json.loads(raw)
            expires_at = datetime.fromisoformat(payload["expires_at"])
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            return VerificationChallenge(
                user_id=int(payload["user_id"]),
                project_id=int(payload["project_id"]),
                project_username=self._normalize_username(payload["project_username"]),
                project_type=str(payload["project_type"]),
                code=str(payload["code"]),
                phrase=str(payload["phrase"]),
                expires_at=expires_at,
            )
        except (KeyError, ValueError, TypeError, json.JSONDecodeError):
            return None

    async def clear_challenge(self, user_id: int, project_id: int) -> None:
        redis = self._redis_client()
        await redis.delete(self._key(user_id, project_id))

    async def validate_forwarded_proof(
        self,
        user_id: int,
        project_id: int,
        forwarded_chat_username: str | None,
        text: str | None,
    ) -> VerificationResult:
        challenge = await self.get_challenge(user_id=user_id, project_id=project_id)
        if not challenge:
            return VerificationResult(
                ok=False,
                message="Код верификации истёк. Запустите /verify снова.",
            )
        if challenge.project_type == "bot":
            return VerificationResult(
                ok=False,
                message=(
                    "Для верификации бота используйте кнопку проверки. "
                    "Добавьте код в bio/description бота через BotFather."
                ),
                challenge=challenge,
            )
        now = datetime.now(timezone.utc)
        if challenge.expires_at <= now:
            await self.clear_challenge(user_id=user_id, project_id=project_id)
            return VerificationResult(
                ok=False,
                message="Код верификации истёк. Запустите /verify снова.",
            )

        normalized_forward = self._normalize_username(forwarded_chat_username)
        username_from_link = self._extract_project_username_from_proof(text)
        proof_username = normalized_forward or username_from_link
        if proof_username != challenge.project_username:
            return VerificationResult(
                ok=False,
                message=(
                    "Доказательство не совпадает с проектом. Перешлите сообщение "
                    "из проекта или отправьте ссылку на пост/сообщение вида "
                    "https://t.me/username/123."
                ),
                challenge=challenge,
            )

        body = (text or "").upper()
        if challenge.phrase.upper() not in body:
            if username_from_link == challenge.project_username:
                return VerificationResult(ok=True, message="ok", challenge=challenge)
            return VerificationResult(
                ok=False,
                message="В пересланном сообщении нет кода верификации.",
                challenge=challenge,
            )

        return VerificationResult(ok=True, message="ok", challenge=challenge)

    async def validate_bot_admin(
        self,
        bot: Bot,
        user_id: int,
        project_id: int,
        project_username: str,
    ) -> VerificationResult:
        challenge = await self.get_challenge(user_id=user_id, project_id=project_id)
        if not challenge:
            return VerificationResult(
                ok=False,
                message="Код верификации истёк. Запустите /verify снова.",
            )

        username = self._normalize_username(project_username)
        if not username:
            return VerificationResult(
                ok=False,
                message="У проекта нет username, автоматическая проверка недоступна.",
                challenge=challenge,
            )

        if challenge.project_type == "bot":
            try:
                chat = await bot.get_chat(chat_id=f"@{username}")
            except TelegramBadRequest:
                return VerificationResult(
                    ok=False,
                    message="Не удалось получить данные бота. Проверьте username проекта.",
                    challenge=challenge,
                )
            body = (
                f"{getattr(chat, 'bio', '')}\n{getattr(chat, 'description', '')}"
            ).upper()
            if challenge.phrase.upper() in body:
                return VerificationResult(ok=True, message="ok", challenge=challenge)
            return VerificationResult(
                ok=False,
                message=(
                    "Код не найден в bio/description бота. "
                    f"Добавьте {challenge.phrase} через BotFather и повторите."
                ),
                challenge=challenge,
            )
        try:
            me = await bot.get_me()
            member = await bot.get_chat_member(chat_id=f"@{username}", user_id=me.id)
        except TelegramBadRequest:
            return VerificationResult(
                ok=False,
                message="Не удалось проверить права бота. Проверьте, что бот добавлен в проект.",
                challenge=challenge,
            )

        status = str(getattr(member, "status", "")).lower()
        if status in {"administrator", "creator"}:
            return VerificationResult(ok=True, message="ok", challenge=challenge)
        return VerificationResult(
            ok=False,
            message="Бот не является администратором проекта.",
            challenge=challenge,
        )
