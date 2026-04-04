from aiogram.fsm.state import State, StatesGroup


class OnboardingFSM(StatesGroup):
    waiting_tos_accept = State()
