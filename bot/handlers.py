"""aiogram adapters around retention.botflow."""
import asyncio

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from asgiref.sync import sync_to_async
from django.db import close_old_connections

from retention import botflow

AUTO_DELAY_SECONDS = 2
DEMO_DELAY_SECONDS = 1

router = Router()
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _with_fresh_connection(function, *args):
    close_old_connections()
    return function(*args)


async def _call(function, *args):
    return await sync_to_async(_with_fresh_connection)(function, *args)


async def _send(message, reply):
    markup = InlineKeyboardMarkup.model_validate(reply.keyboard) if reply.keyboard else None
    await message.answer(reply.text, reply_markup=markup)
    if reply.nudge_id:
        await _call(botflow.mark_sent, reply.nudge_id)


async def _answer(message, function, *args):
    reply = await _call(function, *args)
    await _send(message, reply)
    return reply


async def _send_auto_message(message, telegram_id):
    kind = await _call(botflow.auto_kind, telegram_id)
    if kind is None:
        return
    # The text is prepared during the pause, so a slow LLM does not add to it.
    _, reply = await asyncio.gather(
        asyncio.sleep(AUTO_DELAY_SECONDS), _call(botflow.persona_message, telegram_id, kind)
    )
    if reply:
        await _send(message, reply)


@router.message(CommandStart())
async def on_start(message: Message):
    await _answer(message, botflow.start)


@router.message(Command("progress"))
async def on_progress(message: Message):
    await _answer(message, botflow.progress, message.from_user.id)


@router.message(Command("demo"))
async def on_demo(message: Message):
    telegram_id = message.from_user.id
    if refusal := await _call(botflow.demo_refusal, telegram_id):
        await _send(message, refusal)
        return
    for kind in botflow.DEMO_KINDS:
        reply = await _call(botflow.persona_message, telegram_id, kind)
        if reply:
            await _send(message, reply)
            await asyncio.sleep(DEMO_DELAY_SECONDS)


@router.callback_query(F.data.startswith("p:"))
async def on_persona(callback: CallbackQuery):
    await callback.answer()
    pk = callback.data[2:]
    if pk.isdigit():
        telegram_id = callback.from_user.id
        reply = await _answer(callback.message, botflow.choose, telegram_id, int(pk))
        if reply.bound:
            await _send_auto_message(callback.message, telegram_id)


@router.callback_query(F.data.startswith("n:"))
async def on_nudge_button(callback: CallbackQuery):
    await callback.answer()
    await _answer(callback.message, botflow.press, callback.from_user.id, callback.data)
