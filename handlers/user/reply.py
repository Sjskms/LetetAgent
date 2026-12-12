import html

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from data.database import Database
from keyboard.user_kb import again_kb
from Payment.common import format_user_label, log_event, short_preview
from emojis import tg_emoji

from .common import (
    ReplyState,
    build_labeled_caption,
    extract_question_payload,
    notify_if_banned,
    supports_caption,
    user_link,
)
from .rating_notify import maybe_notify_rating

router = Router()


@router.callback_query(F.data.startswith("reply:"))
async def reply_start(call: CallbackQuery, state: FSMContext, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id or q["is_deleted"]:
        await call.answer("Вопрос не найден или был удалён.", show_alert=True)
        return
    await state.update_data(qid=qid, sender_id=q["sender_id"], sender_message_id=q["sender_message_id"])
    await state.set_state(ReplyState.answer)
    await call.message.answer("Напишите ответ одним сообщением. Для отмены используйте /cancel.")
    await call.answer()


@router.message(ReplyState.answer, ~F.text.startswith("/"))
async def send_reply(message: Message, state: FSMContext, db: Database):
    if await notify_if_banned(message, db):
        return
    data = await state.get_data()
    qid = data.get("qid")
    sender_id = data.get("sender_id")
    sender_message_id = data.get("sender_message_id")
    if not sender_id:
        await state.clear()
        await message.answer("Не удалось определить автора вопроса.")
        return

    link = await user_link(message.bot, db, message.from_user.id)
    ans_plain = f'''{tg_emoji('mail', '💌')} Вам ответили на вопрос!'''
    ans_html = f'''{tg_emoji('mail', '💌')} <b>Вам ответили на вопрос!</b>'''
    reply_type, reply_text, _ = extract_question_payload(message)

    async def try_send_with_or_without_reply(send_fn):
        try:
            if sender_message_id:
                return await send_fn(reply_to=sender_message_id)
            return await send_fn(reply_to=None)
        except TelegramBadRequest:
            return await send_fn(reply_to=None)

    try:
        if message.text:
            async def _send_text(reply_to):
                kwargs = {
                    "chat_id": sender_id,
                    "text": f"{ans_html}\n\n{html.escape(message.text)}",
                    "parse_mode": "HTML",
                    "reply_markup": again_kb(link),
                }
                if reply_to:
                    kwargs["reply_to_message_id"] = reply_to
                return await message.bot.send_message(**kwargs)
            await try_send_with_or_without_reply(_send_text)
        elif supports_caption(message):
            caption = build_labeled_caption(ans_plain, ans_html, message.caption)
            if caption is not None:
                async def _copy_cap(reply_to):
                    kwargs = {
                        "chat_id": sender_id,
                        "from_chat_id": message.chat.id,
                        "message_id": message.message_id,
                        "caption": caption,
                        "parse_mode": "HTML",
                        "reply_markup": again_kb(link),
                    }
                    if reply_to:
                        kwargs["reply_to_message_id"] = reply_to
                    return await message.bot.copy_message(**kwargs)
                await try_send_with_or_without_reply(_copy_cap)
            else:
                async def _send_split(reply_to):
                    nk = {"chat_id": sender_id, "text": ans_html, "parse_mode": "HTML"}
                    if reply_to:
                        nk["reply_to_message_id"] = reply_to
                    notice = await message.bot.send_message(**nk)
                    return await message.bot.copy_message(
                        chat_id=sender_id,
                        from_chat_id=message.chat.id,
                        message_id=message.message_id,
                        reply_to_message_id=notice.message_id,
                        reply_markup=again_kb(link),
                    )
                await try_send_with_or_without_reply(_send_split)
        else:
            async def _send_other(reply_to):
                nk = {"chat_id": sender_id, "text": ans_html, "parse_mode": "HTML"}
                if reply_to:
                    nk["reply_to_message_id"] = reply_to
                notice = await message.bot.send_message(**nk)
                return await message.bot.copy_message(
                    chat_id=sender_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    reply_to_message_id=notice.message_id,
                    reply_markup=again_kb(link),
                )
            await try_send_with_or_without_reply(_send_other)

        await message.answer("Ответ отправлен ✅")
        await db.log_reply_event(message.from_user.id)

        try:
            await maybe_notify_rating(message, db, message.from_user.id, "replies")
        except Exception:
            pass

        author_user = await db.get_user(sender_id)
        author_label = format_user_label(
            sender_id,
            author_user["user_name"] if author_user else None,
            author_user["username"] if author_user else None,
        )
        preview = short_preview(reply_text)
        ans_body = f"\nТекст: <blockquote>{preview}</blockquote>" if preview else ""
        q_part = f" на вопрос #{qid}" if qid else ""
        await log_event(
            message.bot,
            "new_reply",
            f"💬 <b>Новый ответ{q_part}</b>\n"
            f"Ответил: {format_user_label(message.from_user.id, message.from_user.full_name, message.from_user.username)}\n"
            f"Автору вопроса: {author_label}\n"
            f"Тип: <code>{reply_type}</code>"
            f"{ans_body}",
        )
    except Exception:
        await message.answer("Не удалось отправить ответ. Возможно, автор заблокировал бота.")
    await state.clear()