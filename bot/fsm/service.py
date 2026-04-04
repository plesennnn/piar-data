from aiogram.fsm.state import State, StatesGroup


class AddServiceFSM(StatesGroup):
    choosing_project = State()
    waiting_title = State()
    waiting_description = State()
    waiting_price = State()
    waiting_payment_methods = State()
    waiting_deadline = State()
    waiting_vp_type = State()
    waiting_example_photo = State()
    confirm = State()


class EditServiceFSM(StatesGroup):
    choosing_field = State()
    waiting_value = State()
