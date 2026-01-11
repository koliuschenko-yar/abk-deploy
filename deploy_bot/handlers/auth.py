"""handlers/auth.py — авторизация через БД (телефон + пароль bcrypt или invite /start payload)."""
import logging
from typing import Optional

from telegram.ext import CommandHandler, ConversationHandler, MessageHandler, filters

from services import db as db_service

AUTH_LOGIN, AUTH_PASSWORD = range(2)
logger = logging.getLogger(__name__)


def _normalize_phone(raw: str) -> str:
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 11 and digits.startswith("8"):
        digits = "7" + digits[1:]
    return digits


def _set_auth(context, client: dict):
    context.user_data["authorized"] = True
    context.user_data["client_id"] = client.get("id")
    context.user_data["client_phone"] = client.get("phone")
    context.user_data["client_name"] = client.get("name")


async def _finish_login(update, context, client: dict):
    _set_auth(context, client)
    await update.message.reply_text(f"Добро пожаловать, {client.get('name') or 'клиент'}!")
    from handlers.cabinet import cabinet
    await cabinet(update, context)
    return ConversationHandler.END


async def start(update, context):
    """Точка входа /start. Если есть payload — пытаемся залогинить по инвайту, иначе спрашиваем телефон."""
    payload = context.args[0] if context.args else None
    if payload:
        try:
            client = db_service.redeem_invite_token(payload, update.effective_user.id)
            if client:
                return await _finish_login(update, context, client)
        except Exception as exc:
            logger.exception("Invite auth failed: %s", exc)
            await update.message.reply_text("Ссылка недействительна или устарела.")
    await update.message.reply_text("Введите телефон (только цифры):")
    return AUTH_LOGIN


async def receive_login(update, context):
    phone = _normalize_phone(update.message.text or "")
    if not phone:
        await update.message.reply_text("Телефон не распознан. Введите ещё раз:")
        return AUTH_LOGIN
    context.user_data["login_phone"] = phone
    await update.message.reply_text("Введите пароль:")
    return AUTH_PASSWORD


async def receive_password(update, context):
    phone = context.user_data.get("login_phone")
    password = (update.message.text or "").strip()
    if not phone or not password:
        await update.message.reply_text("Нет телефона или пароля. Введите телефон заново:")
        return AUTH_LOGIN
    try:
        client = db_service.verify_client_credentials(phone, password)
        if not client:
            await update.message.reply_text("Неверный телефон или пароль. Попробуйте снова.\nВведите телефон:")
            return AUTH_LOGIN
        db_service.link_telegram(client["id"], update.effective_user.id)
        return await _finish_login(update, context, client)
    except Exception as exc:
        logger.exception("Auth error: %s", exc)
        await update.message.reply_text("Ошибка авторизации. Попробуйте снова. Введите телефон:")
        return AUTH_LOGIN


async def cancel_auth(update, context):
    await update.message.reply_text("Авторизация отменена.")
    return ConversationHandler.END


# allow_reentry: даём возможность прислать /start заново, даже если висят незавершённые шаги
auth_handler = ConversationHandler(
    entry_points=[CommandHandler("start", start)],
    states={
        AUTH_LOGIN: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_login)],
        AUTH_PASSWORD: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_password)],
    },
    fallbacks=[
        CommandHandler("cancel", cancel_auth),
        CommandHandler("start", start),  # перезапуск, если пользователь завис в состоянии
    ],
    allow_reentry=True,
)
