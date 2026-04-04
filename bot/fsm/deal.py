from aiogram.fsm.state import State, StatesGroup


class DealFSM(StatesGroup):
    waiting_delivery_links = State()
