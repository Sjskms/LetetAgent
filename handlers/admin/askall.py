import asyncio
import html
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from data.database import Database
from handlers.user import extract_question_payload
from keyboard.user_kb import question_kb
from handlers.user import extract_question_payload

from . import is_admin
from .states import AdminState

router = Router()
logger = logging.getLogger(__name__)


@router.message(AdminState.askall, ~F.text.startswith("/"))
async def do_askall(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return

    admin_id = message.from_user.id
    users = [uid for uid in await db.all_user_ids() if uid != admin_id]
    ok = bad = 0
    status = await message.answer(f"💌 Отправляю анонимный вопрос {len(users)} пользователям...")
    content_type, text_content, file_id = extract_question_payload(message)

    for uid in users:
        try:
            if message.text:
                sent = await message.bot.send_message(
                    chat_id=uid,
                    text=f"💌 <b>Вам отправили новый вопрос!</b>\n\n{html.escape(message.text)}",
                    parse_mode="HTML",
                )
            else:
                caption_html = "💌 <b>Вам отправили новый вопрос!</b>"
                if message.caption:
                    caption_html += f"\n\n{html.escape(message.caption)}"
                sent = await message.bot.copy_message(
                    chat_id=uid,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    caption=caption_html,
                    parse_mode="HTML",
                )

            qid = await db.add_delivered_question(
                sender_id=admin_id,
                recipient_id=uid,
                sender_message_id=message.message_id,
                question_message_id=sent.message_id,
                content_type=content_type,
                text_content=text_content,
                file_id=file_id,
            )
            await message.bot.edit_message_reply_markup(
                chat_id=uid,
                message_id=sent.message_id,
                reply_markup=question_kb(qid),
            )
            ok += 1
            await asyncio.sleep(0.04)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            bad += 1
        except TelegramForbiddenError:
            bad += 1
        except Exception as e:
            logger.warning("Ошибка отправки массового вопроса юзеру %s: %s", uid, e)
            bad += 1

    await status.edit_text(
        f"💌 Анонимный вопрос разослан!\n\nДоставлено: {ok}\nОшибок/заблокировали: {bad}"
    )
    await state.clear()


# --- Premium вручную ---

@router.message(AdminState.premium_uid, ~F.text.startswith("/"))
async def premium_uid(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        uid = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("Нужен числовой ID. Попробуйте ещё раз или /cancel:")
        return

    await state.update_data(premium_uid=uid)
    await state.set_state(AdminState.premium_days)
    await message.answer("На сколько дней выдать Premium? Введите положительное число.")


@router.message(AdminState.premium_days, ~F.text.startswith("/"))
async def premium_days(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return
    try:
        days = int(message.text.strip())
        if days <= 0:
            raise ValueError()
    except (ValueError, AttributeError):
        await message.answer("Введите целое положительное число дней.")
        return

    data = await state.get_data()
    try:
        await db.grant_premium(data["premium_uid"], days)
        await message.answer(f"Premium успешно выдан пользователю {data['premium_uid']} на {days} дней.")
    except ValueError as e:
        await message.answer(f"Ошибка: {e}")

    await state.clear()


@router.message(AdminState.revoke_uid, ~F.text.startswith("/"))
async def revoke_premium(message: Message, state: FSMContext, db: Database):
    if not is_admin(message.from_user.id):
        return
    try:
        uid = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("Нужен числовой ID.")
        return

    await db.revoke_premium(uid)
    await message.answer(f"Premium для пользователя {uid} снят.")
    await state.clear()