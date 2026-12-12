import html

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery

from config import ADMIN_IDS, bot_config
from data.database import Database
from keyboard.user_kb import (
    question_kb,
    recipient_restore_kb,
    sender_confirm_delete_kb,
    sender_delete_kb,
)
from Payment.common import fmt_price  # noqa: F401 (на будущее)
from emojis import tg_emoji

from .common import send_stored_question_to_recipient

router = Router()


async def can_use_delete(db: Database, user_id: int) -> tuple[bool, str]:
    mode = bot_config.get("delete_mode", "premium")
    if mode == "off":
        return False, "Удаление вопросов отключено администратором."
    if mode == "all":
        return True, ""
    if mode == "admin":
        if user_id in ADMIN_IDS:
            return True, ""
        return False, "Удаление вопросов доступно только администраторам."
    if await db.is_premium(user_id):
        return True, ""
    return False, "⭐ Удаление вопросов доступно только Premium-пользователям."


def should_show_delete_btn(user_id: int) -> bool:
    mode = bot_config.get("delete_mode", "premium")
    if mode == "off":
        return False
    if mode == "admin" and user_id not in ADMIN_IDS:
        return False
    return True


@router.callback_query(F.data.startswith("del_ask:"))
async def del_ask(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["sender_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    if q["is_deleted"]:
        await call.answer("Этот вопрос уже удалён.", show_alert=True)
        return
    allowed, reason = await can_use_delete(db, call.from_user.id)
    if not allowed:
        await call.answer(reason, show_alert=True)
        return
    try:
        await call.message.edit_reply_markup(reply_markup=sender_confirm_delete_kb(qid))
        await call.answer("Подтвердите удаление")
    except Exception:
        await call.answer("Не удалось обновить кнопки.", show_alert=True)


@router.callback_query(F.data.startswith("del_no:"))
async def del_cancel(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["sender_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    show_del = should_show_delete_btn(call.from_user.id)
    try:
        await call.message.edit_reply_markup(reply_markup=sender_delete_kb(qid) if show_del else None)
    except Exception:
        pass
    await call.answer("Удаление отменено")


@router.callback_query(F.data.startswith("del_yes:"))
async def del_confirm(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["sender_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    if q["is_deleted"]:
        await call.answer("Вопрос уже удалён.", show_alert=True)
        return
    allowed, reason = await can_use_delete(db, call.from_user.id)
    if not allowed:
        await call.answer(reason, show_alert=True)
        return

    for mid in (q["question_message_id"], q["notice_message_id"]):
        if not mid:
            continue
        try:
            await call.bot.delete_message(chat_id=q["recipient_id"], message_id=mid)
        except TelegramBadRequest as e:
            err = str(e).lower()
            if "message to delete not found" in err or "message_id_invalid" in err:
                continue
            await call.answer("Не удалось удалить: возможно, прошло более 48 часов.", show_alert=True)
            return
        except Exception:
            await call.answer("Ошибка при удалении сообщения у получателя.", show_alert=True)
            return

    await db.mark_deleted(qid)

    deleted_sender_text = "🗑 <b>Вопрос удалён у получателя.</b>"
    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=deleted_sender_text, parse_mode="HTML", reply_markup=None)
        else:
            await call.message.edit_text(deleted_sender_text, parse_mode="HTML", reply_markup=None)
    except Exception:
        pass

    restore_enabled = bool(bot_config.get("restore_enabled", True))
    can_restore = restore_enabled and q["content_type"] not in (None, "other")
    if can_restore:
        try:
            await call.bot.send_message(
                chat_id=q["recipient_id"],
                text="🗑 <b>Отправитель удалил свой вопрос.</b>",
                parse_mode="HTML",
                reply_markup=recipient_restore_kb(qid),
            )
        except Exception:
            pass

    await call.answer("Вопрос удалён у получателя")


@router.callback_query(F.data.startswith("restore:"))
async def restore_question(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    if not q["is_deleted"]:
        await call.answer("Этот вопрос уже восстановлен.", show_alert=True)
        return
    if not bot_config.get("restore_enabled", True):
        await call.answer("Восстановление вопросов отключено администратором.", show_alert=True)
        return
    if not await db.is_premium(call.from_user.id):
        await call.answer("⭐ Восстановление вопросов доступно только Premium-пользователям.", show_alert=True)
        return

    try:
        if q["content_type"] == "text":
            restored_text = f'''{tg_emoji('mail', '💌')} <b>Вам отправили новый вопрос!</b>\n\n{html.escape(q['text_content'] or '')}'''
            await call.message.edit_text(restored_text, parse_mode="HTML", reply_markup=question_kb(qid))
            await db.mark_restored(qid, call.message.message_id, None)
        else:
            new_q_mid, new_notice_mid = await send_stored_question_to_recipient(
                call.bot, q["recipient_id"], q["content_type"], q["text_content"], q["file_id"], qid=qid,
            )
            await db.mark_restored(qid, new_q_mid, new_notice_mid)
            try:
                await call.message.delete()
            except Exception:
                pass
    except Exception:
        await call.answer("Не удалось восстановить вопрос.", show_alert=True)
        return
    await call.answer("Вопрос восстановлен ✅")