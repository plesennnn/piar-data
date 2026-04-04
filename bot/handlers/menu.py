import logging

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery

from bot.config import settings
from bot.keyboards.inline import back_keyboard
from bot.keyboards.main_menu import main_menu_keyboard

logger = logging.getLogger(__name__)
router = Router(name="menu")


@router.message(Command("menu"))
async def cmd_menu(message: Message) -> None:
    if not message.from_user:
        return
    is_admin = message.from_user.id in settings.admin_id_list
    await message.answer(
        "📌 <b>Главное меню</b>\n\nВыберите раздел:",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(is_admin=is_admin),
    )


@router.callback_query(F.data == "back_menu")
async def back_to_menu(callback: CallbackQuery) -> None:
    if not callback.from_user or not callback.message:
        return
    is_admin = callback.from_user.id in settings.admin_id_list
    await callback.message.edit_text(
        "📌 <b>Главное меню</b>\n\nВыберите раздел:",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(is_admin=is_admin),
    )
    await callback.answer()


@router.callback_query(F.data == "menu_help")
async def menu_help(callback: CallbackQuery) -> None:
    if not callback.message:
        return
    text = (
        "❓ <b>Помощь</b>\n\n"
        "<b>Команды:</b>\n"
        "/start — начало работы\n"
        "/menu — главное меню\n"
        "/catalog — каталог услуг\n"
        "/myprojects — мои проекты\n"
        "/mydeals — мои сделки\n"
        "/vp — взаимный пиар\n"
        "/wallet — кошелёк\n"
        "/check — чеки\n"
        "/favorites — избранное\n"
        "/profile — профиль\n"
        "/settings — настройки\n"
        "/report — пожаловаться\n"
        "/list — реестр нарушений\n"
        "/chek — проверить человека по реестру\n"
        "/appeal — апелляция\n"
        "/review — оставить отзыв по сделке\n"
        "/help — эта справка\n\n"
        "<b>Продавцам:</b>\n"
        "/addproject — добавить проект\n"
        "/addservice — добавить услугу\n"
        "/verify — верификация проекта\n"
        "/boost — продвижение\n\n"
        f"📧 Поддержка: {settings.support_email}"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=back_keyboard())
    await callback.answer()


@router.callback_query(F.data == "noop")
async def noop_callback(callback: CallbackQuery) -> None:
    await callback.answer()
