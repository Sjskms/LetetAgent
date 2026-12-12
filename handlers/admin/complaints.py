from aiogram import F, Router
from aiogram.types import CallbackQuery

from config import bot_config
from data.database import Database
from Payment.common import format_user_label, short_preview
from keyboard.admin_kb import complaints_list_kb, complaint_view_kb

from . import is_admin

router = Router()


@router.callback_query(F.data.startswith("adm:complaints:"))
async def admin_complaints_page(call: CallbackQuery, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    try:
        offset = int(call.data.split(":", 2)[2])
    except (IndexError, ValueError):
        offset = 0
    total = await db.count_pending_complaints()
    items = await db.list_pending_complaints(limit=5, offset=offset)
    await call.message.edit_text(
        f"🚩 <b>Жалобы</b>\n\nОжидают рассмотрения: <b>{total}</b>",
        reply_markup=complaints_list_kb(items, offset=offset, total=total),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data.startswith("cmp_view:"))
async def complaint_view(call: CallbackQuery, db: Database):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return
    try:
        cid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    c = await db.get_complaint(cid)
    if not c:
        await call.answer("Жалоба не найдена.", show_alert=True)
        return

    reporter = await db.get_user(c["reporter_id"])
    target = await db.get_user(c["target_id"])
    reporter_label = format_user_label(
        c["reporter_id"],
        reporter["user_name"] if reporter else None,
        reporter["username"] if reporter else None,
    )
    target_label = format_user_label(
        c["target_id"],
        target["user_name"] if target else None,
        target["username"] if target else None,
    )

    q = await db.get_message(c["message_id"]) if c["message_id"] else None
    text = (
        f"🚩 <b>Жалоба #{cid}</b>\n\n"
        f"👤 Жалуется: {reporter_label}\n"
        f"🎯 На кого: {target_label}\n"
        f"📌 Статус: <b>{c['status']}</b>\n"
        f"🕒 Создана: {c['created_at']}\n"
    )
    if q:
        text += f"💬 Вопрос #{c['message_id']}\n"
        preview = q["text_content"] or ""
        if preview:
            text += f"\n<blockquote>{short_preview(preview)}</blockquote>"

    await call.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=complaint_view_kb(cid, c["target_id"], c["reporter_id"], c["status"]),
    )
    await call.answer()


def _is_admin_or_complaints_chat(call: CallbackQuery) -> bool:
    if is_admin(call.from_user.id):
        return True
    chat_id = bot_config.get("complaints_chat_id")
    return bool(chat_id and call.message and call.message.chat.id == chat_id)


async def _finalize_complaint_message(call: CallbackQuery, cid: int, suffix: str):
    try:
        if call.message.caption is not None:
            await call.message.edit_caption(
                caption=(call.message.caption or "") + suffix,
                parse_mode="HTML",
                reply_markup=None,
            )
        else:
            await call.message.edit_text(
                (call.message.text or "") + suffix,
                parse_mode="HTML",
                reply_markup=None,
            )
    except Exception:
        pass


async def _get_pending_complaint(call: CallbackQuery, db: Database):
    """Возвращает (cid, complaint) или None, отправляя alert при ошибке."""
    try:
        cid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return None
    c = await db.get_complaint(cid)
    if not c:
        await call.answer("Жалоба не найдена.", show_alert=True)
        return None
    if c["status"] != "pending":
        await call.answer("Жалоба уже обработана.", show_alert=True)
        return None
    return cid, c


@router.callback_query(F.data.startswith("cmp_block:"))
async def complaint_block(call: CallbackQuery, db: Database):
    if not _is_admin_or_complaints_chat(call):
        await call.answer("Нет доступа", show_alert=True)
        return
    got = await _get_pending_complaint(call, db)
    if not got:
        return
    cid, c = got

    await db.block_user(c["reporter_id"], c["target_id"])
    await db.resolve_complaint(cid, "resolved", handled_by=call.from_user.id)
    await _finalize_complaint_message(
        call, cid,
        f"\n\n🚫 <b>Заблокировано:</b> {c['target_id']} → {c['reporter_id']}",
    )
    await call.answer("Пользователь заблокирован для жалобщика")


@router.callback_query(F.data.startswith("cmp_ban:"))
async def complaint_ban(call: CallbackQuery, db: Database):
    if not _is_admin_or_complaints_chat(call):
        await call.answer("Нет доступа", show_alert=True)
        return
    got = await _get_pending_complaint(call, db)
    if not got:
        return
    cid, c = got

    await db.ban_user(c["target_id"])
    await db.resolve_complaint(cid, "resolved", handled_by=call.from_user.id)
    await _finalize_complaint_message(call, cid, f"\n\n⛔ <b>Забанен:</b> {c['target_id']}")
    await call.answer("Пользователь забанен")


@router.callback_query(F.data.startswith("cmp_reject:"))
async def complaint_reject(call: CallbackQuery, db: Database):
    if not _is_admin_or_complaints_chat(call):
        await call.answer("Нет доступа", show_alert=True)
        return
    got = await _get_pending_complaint(call, db)
    if not got:
        return
    cid, _c = got

    await db.resolve_complaint(cid, "rejected", handled_by=call.from_user.id)
    await _finalize_complaint_message(call, cid, "\n\n❌ <b>Отклонено</b>")
    await call.answer("Жалоба отклонена")