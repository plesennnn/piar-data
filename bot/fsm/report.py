from aiogram.fsm.state import State, StatesGroup


class ReportFSM(StatesGroup):
    waiting_target = State()
    waiting_violation = State()
    waiting_evidence = State()
