"""aiogram adapters around retention.botflow."""
from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from asgiref.sync import sync_to_async
from django.db import close_old_connections

from retention import botflow

router = Router()
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _with_fresh_connection(function, *args):
    close_old_connections()
    return function(*args)


async def _answer(message, function, *args):
    reply = await sync_to_async(_with_fresh_connection)(function, *args)
    markup = InlineKeyboardMarkup.model_validate(reply.keyboard) if reply.keyboard else None
    await message.answer(reply.text, reply_markup=markup)


@router.message(CommandStart())
async def on_start(message: Message):
    await _answer(message, botflow.start)


@router.message(Command("progress"))
async def on_progress(message: Message):
    await _answer(message, botflow.progress, message.from_user.id)


@router.callback_query(F.data.startswith("p:"))
async def on_persona(callback: CallbackQuery):
    await callback.answer()
    pk = callback.data[2:]
    if pk.isdigit():
        await _answer(callback.message, botflow.choose, callback.from_user.id, int(pk))


@router.callback_query(F.data.startswith("n:"))
async def on_nudge_button(callback: CallbackQuery):
    await callback.answer()
    await _answer(callback.message, botflow.press, callback.from_user.id, callback.data)
