from decimal import Decimal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    bot_token: str
    database_url: str
    redis_url: str = "redis://localhost:6379/0"

    admin_ids: str = ""
    owner_contacts: str = "@plesennn_tg, @absolute_christian"
    support_email: str = "@plesennnn_tg/@absolute_christian"
    rules_url: str = "https://telegra.ph/Pravila-bota-Piar-Data-03-04"

    coin_name: str = "DATAcoin"
    star_to_coin_rate: int = 5  # 1 звезда = 5 коинов
    min_withdrawal: Decimal = Decimal("100")

    commission_normal: Decimal = Decimal("0.08")
    commission_pro: Decimal = Decimal("0.04")
    commission_verified_pro: Decimal = Decimal("0.03")
    check_commission: Decimal = Decimal("0.04")

    pro_price_1m: Decimal = Decimal("500")
    pro_price_3m: Decimal = Decimal("1350")
    pro_price_12m: Decimal = Decimal("4800")

    verify_project_price: Decimal = Decimal("300")
    min_boost_daily: Decimal = Decimal("50")
    insurance_reserve_percent: Decimal = Decimal("0.02")

    @property
    def admin_id_list(self) -> list[int]:
        if not self.admin_ids:
            return []
        return [int(x.strip()) for x in self.admin_ids.split(",") if x.strip()]


settings = Settings()  # type: ignore[call-arg]
