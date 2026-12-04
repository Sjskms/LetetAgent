import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN, DB_PATH
from data.database import Database
from handlers import admin, user
from Payment import router as payment_router


async def main():
    logging.basicConfig(level=logging.INFO)

    db = Database(DB_PATH)
    await db.init()

    bot = Bot(
        token=BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(storage=MemoryStorage())

    # Передаём БД в хендлеры через workflow data.
    dp["db"] = db

    dp.include_router(admin.router)
    dp.include_router(payment_router)
    dp.include_router(user.router)

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
