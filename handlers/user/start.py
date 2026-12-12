import html

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, ReplyKeyboardRemove

from config import bot_config
from data.database import Database
from keyboard.user_kb import main_kb
from Payment.common import format_user_label, log_event
from emojis import tg_emoji

from .common import notify_if_banned, user_link, AskState, send_stored_question_to_recipient, question_kb  # noqa: F401

router = Router()


async def render_home(message: Message, db: Database, user_id: int, edit: bool = False):
    created, _ = await db.get_or_create_user(
        user_id,
        message.from_user.full_name if message.from_user.id == user_id else "Пользователь",
        message.from_user.username if message.from_user.id == user_id else None,
        free_reveal_credits=int(bot_config.get("reveal_free_quota", 3)),
    )
    if created and message.from_user.id == user_id:
        await log_event(
            message.bot,
            "new_user",
            f"👤 <b>Новый пользователь</b>\n"
            f"Пользователь: {format_user_label(user_id, message.from_user.full_name, message.from_user.username)}",
        )
    link = await user_link(message.bot, db, user_id)
    text = (f'''Добро пожаловать в бота анонимных вопросов! {tg_emoji("mail", "✉️")}
 
<code>{html.escape(link)} \n{tg_emoji("up", "👆")} Задай мне анонимный вопрос</code>
 
Размести эту ссылку  в описании профиля {tg_emoji("tg", "🌐")}/{tg_emoji("tt", "🌐")}/{tg_emoji("inst", "🌐")}, чтобы тебе могли написать.''')
    if edit:
        try:
            await message.edit_text(text, reply_markup=main_kb(link, user_id), parse_mode="HTML")
            return
        except Exception:
            pass
    await message.answer(text, reply_markup=main_kb(link, user_id), parse_mode="HTML")


async def deliver_pending_messages(bot, db: Database, recipient_id: int):
    pending = await db.get_pending_messages(recipient_id)
    if not pending:
        return
    for item in pending:
        try:
            q_mid, notice_mid = await send_stored_question_to_recipient(
                bot, recipient_id,
                item["content_type"] or "text",
                item["text_content"], item["file_id"],
                qid=None,
            )
            qid = await db.add_delivered_question(
                sender_id=item["sender_id"],
                recipient_id=recipient_id,
                sender_message_id=item["sender_message_id"] or 0,
                question_message_id=q_mid,
                notice_message_id=notice_mid,
                content_type=item["content_type"],
                text_content=item["text_content"],
                file_id=item["file_id"],
            )
            await bot.edit_message_reply_markup(
                chat_id=recipient_id, message_id=q_mid, reply_markup=question_kb(qid),
            )
            await db.delete_pending_message(item["id"])
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(
                "Ошибка доставки отложенного сообщения #%s для %s: %s", item["id"], recipient_id, e,
            )


@router.callback_query(F.data == "home")
async def cb_home(call, db: Database, state: FSMContext):
    await state.clear()
    await render_home(call.message, db, call.from_user.id, edit=True)
    await call.answer()


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext, db: Database):
    await state.clear()
    await message.answer("Действие отменено.", reply_markup=ReplyKeyboardRemove())
    await render_home(message, db, message.from_user.id)


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, db: Database):
    if await notify_if_banned(message, db):
        return
    await state.clear()
    parts = (message.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""
    token = payload[2:] if payload.startswith("q_") else (payload or None)

    created, _ = await db.get_or_create_user(
        message.from_user.id,
        message.from_user.full_name,
        message.from_user.username,
        token,
        free_reveal_credits=int(bot_config.get("reveal_free_quota", 3)),
    )
    if created:
        ref_line = ""
        if token:
            ref_user = await db.get_user_by_token(token)
            if ref_user and ref_user["user_id"] != message.from_user.id:
                ref_line = f"\nПригласил: {format_user_label(ref_user['user_id'], ref_user['user_name'], ref_user['username'])}"
        await log_event(
            message.bot,
            "new_user",
            f"{tg_emoji('user', '👤')} <b>Новый пользователь</b>\n"
            f"Пользователь: {format_user_label(message.from_user.id, message.from_user.full_name, message.from_user.username)}"
            f"{ref_line}",
        )

    await deliver_pending_messages(message.bot, db, message.from_user.id)

    if token:
        target = await db.get_user_by_token(token)
        if not target:
            await message.answer(f'''{tg_emoji("cross", "❌")} Эта ссылка недействительна или больше не активна.''')
            await render_home(message, db, message.from_user.id)
            return
        if target["user_id"] == message.from_user.id:
            await message.answer(f'''{tg_emoji("cross", "❌")} Нельзя задавать анонимные вопросы самому себе!''')
            await render_home(message, db, message.from_user.id)
            return

        if bot_config.get("notify_link_visit", True):
            try:
                await message.bot.send_message(target["user_id"], f'''{tg_emoji("eyes", "👀")} Кто-то перешёл по твоей ссылке!''')
            except Exception:
                pass

        me = await message.bot.get_me()
        await state.update_data(
            recipient_id=target["user_id"],
            recipient_link=f"https://t.me/{me.username}?start={target['link_token']}",
        )
        await state.set_state(AskState.question)
        text = (f'''{tg_emoji("mail", "✉️")} <b>Задайте свой вопрос</b>
        ━━━━━━━━━━━━━━━━━━
        Отправьте его одним сообщением <i>(текст, фото, видео, голос или стикер)</i>.\n\n''')
        await message.answer(text, parse_mode="HTML")
        return

    await render_home(message, db, message.from_user.id)