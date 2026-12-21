"""Run the bot in polling mode: python -m bot.main"""
import asyncio
import logging
import os

import django


async def run(token):
    from aiogram import Bot, Dispatcher
    from aiogram.types import BotCommand

    from bot.handlers import router
    from bot.network import make_session

    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    bot = Bot(token, session=make_session())
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Выбрать персонажа"),
            BotCommand(command="progress", description="Мой прогресс"),
            BotCommand(command="demo", description="Все виды сообщений"),
        ]
    )
    await dispatcher.start_polling(bot)


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    from django.conf import settings

    logging.basicConfig(level=logging.INFO)
    if not settings.TELEGRAM_BOT_TOKEN:
        logging.warning("TELEGRAM_BOT_TOKEN is empty, the bot is not started")
        return
    asyncio.run(run(settings.TELEGRAM_BOT_TOKEN))


if __name__ == "__main__":
    main()
