"""handlers/cabinet.py — личный кабинет на данных БД (Supabase)."""
import logging
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import CallbackQueryHandler, CommandHandler

from keyboards.cabinet import get_cabinet_keyboard
from services import db as db_service

logger = logging.getLogger(__name__)


def _is_auth(context) -> bool:
    return bool(context.user_data.get("authorized"))


def _client_phone(context) -> str:
    return context.user_data.get("client_phone") or ""


def _client_name(context) -> str:
    return context.user_data.get("client_name") or "клиент"


async def cabinet(update, context):
    if not _is_auth(context):
        await update.message.reply_text("Сначала авторизуйтесь командой /start")
        return
    try:
        debt = db_service.sum_debt_by_phone(_client_phone(context))
    except Exception as exc:
        logger.exception("Debt fetch error: %s", exc)
        debt = 0
    reply_markup = get_cabinet_keyboard(db_service.format_amount(debt))
    if hasattr(update, "callback_query") and update.callback_query:
        await update.callback_query.message.edit_text("Личный кабинет:", reply_markup=reply_markup)
    else:
        await update.message.reply_text("Личный кабинет:", reply_markup=reply_markup)


def _fmt_active(phone: str, rows):
    lines = []
    for r in rows:
        hide_amount = bool(r.get("hide_amount_for_recipient")) and r.get("recipient_phone") == phone
        amt = db_service.amount_for_row(r, hide_amount)
        paid = r.get("paid_status_name") or "—"
        loc = r.get("last_station_text") or "—"
        eta = r.get("last_eta_delivery") or "—"
        lines.append(f"{r.get('waybill_number','—')} — {paid} — {amt} — {loc} — ETA: {eta}")
    return "\n".join(lines) if lines else "Нет активных накладных."


def _fmt_history(phone: str, rows):
    lines = []
    for r in rows:
        hide_amount = bool(r.get("hide_amount_for_recipient")) and r.get("recipient_phone") == phone
        amt = db_service.amount_for_row(r, hide_amount)
        date = r.get("order_date") or "—"
        paid = r.get("paid_status_name") or "—"
        lines.append(f"{date} — {r.get('waybill_number','—')} — {paid} — {amt}")
    return "\n".join(lines) if lines else "Нет накладных."


async def cabinet_callback(update, context):
    query = update.callback_query
    await query.answer()
    if not _is_auth(context):
        await query.edit_message_text("Сначала авторизуйтесь командой /start")
        return

    data = query.data
    phone = _client_phone(context)

    if data == "pay":
        await query.edit_message_text("Скоро появится возможность оплаты!")
        return

    if data == "debt":
        try:
            debt = db_service.sum_debt_by_phone(phone)
        except Exception as exc:
            logger.exception("Debt fetch error: %s", exc)
            debt = 0
        reply_markup = get_cabinet_keyboard(db_service.format_amount(debt))
        await query.edit_message_reply_markup(reply_markup=reply_markup)
        return

    if data == "waybills":
        keyboard = [
            [
                InlineKeyboardButton("История", callback_data="waybills_history"),
                InlineKeyboardButton("Активные", callback_data="waybills_active"),
            ],
            [InlineKeyboardButton("Назад", callback_data="cabinet_back")],
        ]
        await query.edit_message_text("Выберите тип накладных:", reply_markup=InlineKeyboardMarkup(keyboard))
        return

    if data == "waybills_history":
        try:
            rows = db_service.list_history_orders(phone)
            text = _fmt_history(phone, rows)
        except Exception as exc:
            logger.exception("History fetch error: %s", exc)
            text = "Ошибка при получении истории."
        keyboard = [[InlineKeyboardButton("Назад", callback_data="waybills")]]
        await query.edit_message_text(f"История накладных:\n{text}", reply_markup=InlineKeyboardMarkup(keyboard))
        return

    if data == "waybills_active":
        try:
            rows = db_service.list_active_orders(phone)
            text = _fmt_active(phone, rows)
        except Exception as exc:
            logger.exception("Active fetch error: %s", exc)
            text = "Ошибка при получении активных накладных."
        keyboard = [[InlineKeyboardButton("Назад", callback_data="waybills")]]
        await query.edit_message_text(f"Активные накладные:\n{text}", reply_markup=InlineKeyboardMarkup(keyboard))
        return

    if data == "cabinet_back":
        try:
            debt = db_service.sum_debt_by_phone(phone)
        except Exception:
            debt = 0
        reply_markup = get_cabinet_keyboard(db_service.format_amount(debt))
        await query.edit_message_text("Личный кабинет:", reply_markup=reply_markup)


cabinet_handler = CommandHandler("cabinet", cabinet)
cabinet_callback_handler = CallbackQueryHandler(cabinet_callback)
