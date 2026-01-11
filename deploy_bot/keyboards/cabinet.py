# keyboards/cabinet.py — генерация клавиатуры личного кабинета
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

def get_cabinet_keyboard(debt):
    keyboard = [
        [InlineKeyboardButton(f'❗Задолженность: {debt}₸', callback_data='debt')],
        [
            InlineKeyboardButton('✅ Оплатить', callback_data='pay'),
            InlineKeyboardButton('📒 Накладные', callback_data='waybills')
        ]
    ]
    return InlineKeyboardMarkup(keyboard)
