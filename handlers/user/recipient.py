import html

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    Message,
    MessageOriginChannel,
    MessageOriginChat,
    MessageOriginHiddenUser,
    MessageOriginUser,
    ReplyKeyboardRemove,
)

from data.database import Database
from keyboard.user_kb import select_recipient_reply_kb
from emojis import tg_emoji

from .common import notify_if_banned, AskState, SendMsgState
from .start import render_home

router = Router()


@router.callback_query(F.data == "send_msg")
async def send_msg_start(call: CallbackQuery, state: FSMContext, db: Database):
    if await notify_if_banned(call, db):
        await call.answer()
        return
    await state.set_state(SendMsgState.waiting_recipient)
    await call.message.answer(
        f"{tg_emoji('mail', '💌')} <b>Отправка анонимного сообщения</b>\n\n"
        "Выберите получателя одним из способов:\n"
        "1. Нажмите кнопку <b>«Выбрать пользователя»</b> под строкой ввода.\n"
        "2. Или <b>перешлите</b> сюда любое сообщение от нужного человека.\n\n"
        "Для отмены нажмите «Отмена» или введите /cancel.",
        parse_mode="HTML",
        reply_markup=select_recipient_reply_kb(),
    )
    await call.answer()


@router.message(SendMsgState.waiting_recipient, F.users_shared)
async def recipient_via_users_shared(message: Message, state: FSMContext, db: Database):
    shared = message.users_shared
    if not shared or not shared.users:
        await message.answer("Не удалось получить пользователя. Попробуйте выбрать ещё раз.")
        return

    chosen = shared.users[0]
    recipient_id = chosen.user_id

    if recipient_id == message.from_user.id:
        await state.clear()
        await message.answer(
            "❌ Нельзя отправлять анонимные сообщения самому себе!",
            reply_markup=ReplyKeyboardRemove(),
        )
        await render_home(message, db, message.from_user.id)
        return

    name_parts = [p for p in (chosen.first_name, chosen.last_name) if p]
    recipient_name = " ".join(name_parts) if name_parts else None
    recipient_username = chosen.username

    await state.update_data(
        recipient_id=recipient_id,
        recipient_name=recipient_name,
        recipient_username=recipient_username,
    )
    await state.set_state(AskState.question)

    label = recipient_name or (f"@{recipient_username}" if recipient_username else f"ID {recipient_id}")
    await message.answer(
        f"✅ Получатель выбран: <b>{html.escape(label)}</b>\n\n"
        "Напишите ваше анонимное сообщение одним сообщением (текст, фото, видео, голос или стикер).\n"
        "Для отмены введите /cancel.",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(SendMsgState.waiting_recipient, F.forward_origin)
async def recipient_via_forward(message: Message, state: FSMContext, db: Database):
    origin = message.forward_origin

    if isinstance(origin, MessageOriginHiddenUser):
        await message.answer(
            "🔒 Профиль этого пользователя скрыт настройками приватности Telegram, поэтому его ID недоступен при пересылке.\n\n"
            "Пожалуйста, воспользуйтесь кнопкой <b>«Выбрать пользователя»</b> под строкой ввода.",
            parse_mode="HTML",
            reply_markup=select_recipient_reply_kb(),
        )
        return

    if isinstance(origin, (MessageOriginChat, MessageOriginChannel)):
        await message.answer(f'''{tg_emoji("cross", "❌")} Это сообщение переслано из канала или группы, а не от конкретного пользователя.
 Перешлите личное сообщение от человека или нажмите <b>«Выбрать пользователя»</b> под строкой ввода.''',
            parse_mode="HTML",
            reply_markup=select_recipient_reply_kb(),
        )
        return

    if not isinstance(origin, MessageOriginUser):
        await message.answer(
            f'''{tg_emoji("cross", "❌")} Не удалось определить автора сообщения. Воспользуйтесь кнопкой <b>«Выбрать пользователя»</b>.''',
            parse_mode="HTML",
            reply_markup=select_recipient_reply_kb(),
        )
        return

    sender = origin.sender_user
    if sender.is_bot:
        await message.answer(
            f'''{tg_emoji("cross", "❌")} Нельзя отправлять анонимные сообщения ботам. Выберите реального пользователя.''',
            reply_markup=select_recipient_reply_kb(),
        )
        return

    recipient_id = sender.id
    if recipient_id == message.from_user.id:
        await state.clear()
        await message.answer(
            f'''{tg_emoji("cross", "❌")} Нельзя отправлять анонимные сообщения самому себе!''',
            reply_markup=ReplyKeyboardRemove(),
        )
        await render_home(message, db, message.from_user.id)
        return

    await state.update_data(
        recipient_id=recipient_id,
        recipient_name=sender.full_name,
        recipient_username=sender.username,
    )
    await state.set_state(AskState.question)

    label = sender.full_name or (f"@{sender.username}" if sender.username else f"ID {recipient_id}")
    await message.answer(
        f"✅ Получатель выбран: <b>{html.escape(label)}</b>\n\n"
        "Напишите ваше анонимное сообщение одним сообщением (текст, фото, видео, голос или стикер).\n"
        "Для отмены введите /cancel.",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(SendMsgState.waiting_recipient, F.text == "Отмена", ~F.forward_origin)
async def send_msg_cancel(message: Message, state: FSMContext, db: Database):
    await state.clear()
    await message.answer("Отправка отменена.", reply_markup=ReplyKeyboardRemove())
    await render_home(message, db, message.from_user.id)


@router.message(SendMsgState.waiting_recipient, ~F.text.startswith("/"))
async def send_msg_invalid_input(message: Message):
    await message.answer(
        "Пожалуйста, нажмите кнопку <b>«Выбрать пользователя»</b> под строкой ввода "
        "или перешлите сообщение от получателя.\n"
        "Для отмены нажмите «Отмена».",
        parse_mode="HTML",
        reply_markup=select_recipient_reply_kb(),
    )