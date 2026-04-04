from aiogram.fsm.state import State, StatesGroup


class AppealFSM(StatesGroup):
    waiting_ban_pick = State()
    waiting_text = State()
