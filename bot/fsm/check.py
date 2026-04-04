from aiogram.fsm.state import State, StatesGroup


class CheckFSM(StatesGroup):
    waiting_amount = State()
    waiting_max_activations = State()
    waiting_description = State()
    waiting_expires_hours = State()
    confirm_create = State()
    waiting_activation_code = State()
