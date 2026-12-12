import logging

from aiogram import F, Router
from aiogram.types import CallbackQuery

from config import ADMIN_IDS, bot_config
from data.database import Database
from keyboard.user_kb import complaint_actions_kb, complaint_confirm_kb, question_kb
from Payment.common import format_user_label, log_event, short_preview

router = Router()
logger = logging.getLogger(__name__)


@router.callback_query(F.data.startswith("report:"))
async def report_question(call: CallbackQuery, db: Database):
    if not bool(bot_config.get("complaints_enabled", True)):
        await call.answer("Жалобы временно отключены.", show_alert=True)
        return
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    if q["is_deleted"]:
        await call.answer("Вопрос уже удалён.", show_alert=True)
        return
    await call.message.edit_reply_markup(reply_markup=complaint_confirm_kb(qid))
    await call.answer("Жалоба будет отправлена администрации. Подтвердите.", show_alert=True)


@router.callback_query(F.data.startswith("report_confirm:"))
async def report_confirm(call: CallbackQuery, db: Database):
    if not bool(bot_config.get("complaints_enabled", True)):
        await call.answer("Жалобы временно отключены.", show_alert=True)
        return
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    if q["is_deleted"]:
        await call.answer("Вопрос уже удалён.", show_alert=True)
        return

    cid = await db.add_complaint(
        reporter_id=call.from_user.id,
        target_id=q["sender_id"],
        message_id=qid,
        reason=None,
    )

    complaints_chat = bot_config.get("complaints_chat_id")
    targets = [complaints_chat] if complaints_chat else list(ADMIN_IDS)

    reporter = await db.get_user(call.from_user.id)
    target = await db.get_user(q["sender_id"])
    reporter_label = format_user_label(
        call.from_user.id,
        reporter["user_name"] if reporter else call.from_user.full_name,
        reporter["username"] if reporter else call.from_user.username,
    )
    target_label = format_user_label(
        q["sender_id"],
        target["user_name"] if target else None,
        target["username"] if target else None,
    )

    text = (
        f"🚩 <b>Новая жалоба #{cid}</b>\n\n"
        f"👤 <b>Жалуется:</b> {reporter_label}\n"
        f"🎯 <b>На кого:</b> {target_label}\n"
        f"💬 <b>Вопрос #{qid}</b> (тип: <code>{q['content_type']}</code>)\n"
    )
    preview = short_preview(q["text_content"])
    if preview:
        text += f"\n<blockquote>{preview}</blockquote>"

    kb = complaint_actions_kb(cid, q["sender_id"], call.from_user.id)

    sent_any = False
    for tgt in targets:
        try:
            await call.bot.send_message(tgt, text, parse_mode="HTML", reply_markup=kb)
            sent_any = True
        except Exception as e:
            logger.warning("Не удалось отправить жалобу #%s в %s: %s", cid, tgt, e)

    await log_event(
        call.bot,
        "new_complaint",
        f"🚩 <b>Жалоба #{cid}</b>\n"
        f"От: {reporter_label}\n"
        f"На: {target_label}\n"
        f"Вопрос #{qid}",
    )

    try:
        await call.message.edit_reply_markup(reply_markup=question_kb(qid))
    except Exception:
        pass

    if sent_any:
        await call.answer("Жалоба отправлена ✅", show_alert=True)
    else:
        await call.answer("Жалоба сохранена, но не удалось оповестить админов.", show_alert=True)