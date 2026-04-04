from aiogram.fsm.state import State, StatesGroup


class AddProjectFSM(StatesGroup):
    waiting_type = State()
    waiting_username = State()
    waiting_title = State()
    waiting_description = State()
    waiting_subscribers = State()
    confirm = State()


class EditProjectFSM(StatesGroup):
    choosing_field = State()
    waiting_value = State()


class VerifyProjectFSM(StatesGroup):
    waiting_proof = State()
