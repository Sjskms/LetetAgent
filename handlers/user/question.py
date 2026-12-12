import html
import logging
from urllib.parse import quote

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    CopyTextButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from data.database import Database
from keyboard.user_kb import question_kb, sender_delete_kb
from Payment.common import format_user_label, log_event, short_preview
from emojis import tg_emoji

from .common import (
    AskState,
    build_labeled_caption,
    extract_question_payload,
    notify_if_banned,
    send_sender_confirmation,
    supports_caption,
    user_link,
)
from .delete import should_show_delete_btn
from .rating_notify import maybe_notify_rating
from .start import render_home

router = Router()
logger = logging.getLogger(__name__)


@router.message(AskState.question, ~F.text.startswith("/"))
async def receive_question(message: Message, state: FSMContext, db: Database):
    if await notify_if_banned(message, db):
        return
    data = await state.get_data()
    recipient_id = data.get("recipient_id")
    if not recipient_id:
        await state.clear()
        await message.answer("Ошибка: адресат не найден.")
        await render_home(message, db, message.from_user.id)
        return

    if await db.is_blocked(message.from_user.id, recipient_id):
        await message.answer(
            "❌ Получатель не принимает сообщения от вас.",
            reply_markup=None,
        )
        await render_home(message, db, message.from_user.id)
        await state.clear()
        return

    rec_plain = f'''{tg_emoji('mail', '💌')} Вам отправили новый вопрос!'''
    rec_html = f'''{tg_emoji('mail', '💌')} <b>Вам отправили новый вопрос!</b>'''
    snd_plain = f'''{tg_emoji('mail', '💌')} Вы отправили вопрос!'''
    snd_html = f'''{tg_emoji('mail', '💌')} <b>Вы отправили вопрос!</b>'''

    content_type, text_content, file_id = extract_question_payload(message)
    target = await db.get_user(recipient_id)

    if not target:
        pid = await db.add_pending_message(
            sender_id=message.from_user.id,
            recipient_id=recipient_id,
            sender_message_id=message.message_id,
            content_type=content_type,
            text_content=text_content,
            file_id=file_id,
        )
        confirm_msg_id = await send_sender_confirmation(
            message,
            "⏳ <b>Сообщение сохранено и ждёт получателя!</b>",
            "⏳ Сообщение сохранено и ждёт получателя!",
            del_markup=None,
        )
        await db.update_pending_sender_message_id(pid, confirm_msg_id)

        preview = short_preview(text_content)
        msg_body = f"\nТекст: <blockquote>{preview}</blockquote>" if preview else ""
        await log_event(
            message.bot,
            "new_message",
            f"⏳ <b>Отложенное сообщение #{pid}</b>\n"
            f"От: {format_user_label(message.from_user.id, message.from_user.full_name, message.from_user.username)}\n"
            f"Кому (ещё не в боте): {format_user_label(recipient_id, data.get('recipient_name'), data.get('recipient_username'))}\n"
            f"Тип: <code>{content_type}</code>"
            f"{msg_body}",
        )

        try:
            await message.delete()
        except Exception:
            pass

        invite_link = await user_link(message.bot, db, message.from_user.id)
        share_text = "Тебе пришло анонимное сообщение! Запусти бота, чтобы прочитать его 💌"
        share_url = f"https://t.me/share/url?url={quote(invite_link)}&text={quote(share_text)}"
        invite_kb_local = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔗 Скопировать приглашение", copy_text=CopyTextButton(text=invite_link))],
            [InlineKeyboardButton(text="📤 Отправить другу", url=share_url)],
            [InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")],
        ])
        await message.answer(
            "🔔 Этот пользователь ещё не запускал бота.\n\n"
            "Мы сохранили ваше сообщение и <b>автоматически доставим</b> его, как только он впервые нажмёт /start.\n\n"
            f"Пригласите друга по ссылке:\n<code>{html.escape(invite_link)}</code>",
            parse_mode="HTML",
            reply_markup=invite_kb_local,
        )
        await state.clear()
        return

    notice_id = None
    try:
        if message.text:
            sent = await message.bot.send_message(
                recipient_id,
                f"{rec_html}\n\n{html.escape(message.text)}",
                parse_mode="HTML",
            )
        elif supports_caption(message):
            caption = build_labeled_caption(rec_plain, rec_html, message.caption)
            if caption is not None:
                sent = await message.bot.copy_message(
                    chat_id=recipient_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    caption=caption,
                    parse_mode="HTML",
                )
            else:
                notice = await message.bot.send_message(recipient_id, rec_html, parse_mode="HTML")
                notice_id = notice.message_id
                sent = await message.bot.copy_message(
                    chat_id=recipient_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    reply_to_message_id=notice_id,
                )
        else:
            notice = await message.bot.send_message(recipient_id, rec_html, parse_mode="HTML")
            notice_id = notice.message_id
            sent = await message.bot.copy_message(
                chat_id=recipient_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
                reply_to_message_id=notice_id,
            )

        qid = await db.add_delivered_question(
            sender_id=message.from_user.id,
            recipient_id=recipient_id,
            sender_message_id=message.message_id,
            question_message_id=sent.message_id,
            notice_message_id=notice_id,
            content_type=content_type,
            text_content=text_content,
            file_id=file_id,
        )
        await message.bot.edit_message_reply_markup(
            chat_id=recipient_id,
            message_id=sent.message_id,
            reply_markup=question_kb(qid),
        )
    except Exception:
        await message.answer("Не удалось отправить вопрос. Возможно, пользователь заблокировал бота.")
        await state.clear()
        return

    rec_label = format_user_label(recipient_id, target["user_name"], target["username"])
    preview = short_preview(text_content)
    msg_body = f"\nТекст: <blockquote>{preview}</blockquote>" if preview else ""
    await log_event(
        message.bot,
        "new_message",
        f"💌 <b>Новое сообщение #{qid}</b>\n"
        f"От: {format_user_label(message.from_user.id, message.from_user.full_name, message.from_user.username)}\n"
        f"Кому: {rec_label}\n"
        f"Тип: <code>{content_type}</code>"
        f"{msg_body}",
    )

    try:
        await maybe_notify_rating(message, db, message.from_user.id, "sent")
    except Exception:
        pass
    try:
        await maybe_notify_rating(message, db, recipient_id, "received")
    except Exception:
        pass

    del_markup = sender_delete_kb(qid) if should_show_delete_btn(message.from_user.id) else None
    confirm_msg_id = await send_sender_confirmation(message, snd_html, snd_plain, del_markup=del_markup)
    await db.update_sender_message_id(qid, confirm_msg_id)

    try:
        await message.delete()
    except Exception:
        pass

    await render_home(message, db, message.from_user.id)
    await state.clear()