from aiogram.fsm.state import State, StatesGroup


class WalletFSM(StatesGroup):
    waiting_topup_amount = State()
    waiting_withdraw_amount = State()
