import logging

from telegram.ext import ApplicationBuilder, Application

from config import BOT_TOKEN
from handlers.cabinet import cabinet_handler, cabinet_callback_handler
from handlers.auth import auth_handler

# Базовое логирование + подробный уровень для telegram/ext/httpx
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("telegram.ext").setLevel(logging.DEBUG)
logging.getLogger("httpx").setLevel(logging.INFO)
logger = logging.getLogger(__name__)


async def log_error(update, context):
    logger.exception("Error while handling update %s", update, exc_info=context.error)


def main() -> None:
    app: Application = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .build()
    )
    app.add_handler(auth_handler)
    app.add_handler(cabinet_handler)
    app.add_handler(cabinet_callback_handler)
    app.add_error_handler(log_error)

    logger.info("Бот запущен...")
    # drop_pending_updates — не обрабатываем старые зависшие /start
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
