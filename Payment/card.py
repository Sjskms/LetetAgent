import html
import logging
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import ADMIN_IDS, payment_config
from data.database import Database
from Payment.common import (
    fmt_price,
    format_user_label,
    log_event,
    payment_home_kb,
    process_referral_payouts,
)

router = Router()
logger = logging.getLogger(__name__)


class CardPaymentState(StatesGroup):
    waiting_receipt = State()


@router.callback_query(F.data.startswith("pay_manual:"))
async def pay_manual_details(call: CallbackQuery):
    pos_id = call.data.split(":", 1)[1]
    pos = payment_config.get_position(pos_id)
    manual = payment_config.get("manual", {})
    if not pos or not manual.get("enabled", False):
        await call.answer("Ручная оплата недоступна.", show_alert=True)
        return

    card = html.escape(str(manual.get("card_number", "")))
    bank = html.escape(str(manual.get("bank_name", "")))
    name = html.escape(str(manual.get("recipient_name", "")))
    comment = html.escape(str(manual.get("comment", "")))

    text = (
        f"💳 <b>Оплата переводом на карту</b>\n\n"
        f"Тариф: <b>{pos['days']} дн.</b>\n"
        f"Сумма к оплате: <b>{fmt_price(pos['price'])} ₽</b>\n\n"
        f"🏦 Банк: <b>{bank}</b>\n"
        f"💳 Карта: <code>{card}</code>\n"
        f"👤 Получатель: <b>{name}</b>\n\n"
        f"<i>{comment}</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Я оплатил(а)", callback_data=f"pay_manual_send:{pos_id}")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data=f"buy_pos:{pos_id}")],
    ])
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("pay_manual_send:"))
async def pay_manual_wait_receipt(call: CallbackQuery, state: FSMContext):
    pos_id = call.data.split(":", 1)[1]
    pos = payment_config.get_position(pos_id)
    if not pos or not payment_config.get("manual", {}).get("enabled", False):
        await call.answer("Способ оплаты недоступен.", show_alert=True)
        return

    await state.set_state(CardPaymentState.waiting_receipt)
    await state.update_data(pos_id=pos_id)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📨 Отправить без скриншота", callback_data="pay_manual_skip")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="buy_premium")],
    ])
    await call.message.edit_text(
        "🧾 <b>Подтверждение перевода</b>\n\n"
        "Отправьте в этот чат скриншот (фото/документ) чека или текстовое сообщение с данными перевода.\n"
        "Либо нажмите «Отправить без скриншота».",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await call.answer()


async def send_manual_order_to_admins(
    bot,
    db: Database,
    buyer_id: int,
    buyer_name: str,
    buyer_username: str | None,
    pos: dict,
    receipt_file_id: str | None = None,
    receipt_type: str | None = None,
    comment: str | None = None,
) -> int:
    oid = await db.create_order(
        user_id=buyer_id,
        days=int(pos["days"]),
        price=float(pos["price"]),
        method="manual",
        status="pending",
        receipt_file_id=receipt_file_id,
        receipt_type=receipt_type,
        comment=comment,
    )

    uname = f"@{html.escape(buyer_username)}" if buyer_username else "без username"
    caption = (
        f"💳 <b>Новая заявка на оплату #{oid}</b>\n\n"
        f"👤 Покупатель: {html.escape(buyer_name or 'Пользователь')} ({uname})\n"
        f"🆔 ID: <code>{buyer_id}</code>\n"
        f"⭐ Тариф: <b>{pos['days']} дн.</b>\n"
        f"💰 Сумма: <b>{fmt_price(pos['price'])} ₽</b>"
    )
    if comment:
        caption += f"\n💬 Комментарий: <i>{html.escape(comment)}</i>"

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"adm_pay_ok:{oid}"),
        InlineKeyboardButton(text="❌ Отклонить", callback_data=f"adm_pay_no:{oid}"),
    ]])

    for adm_id in ADMIN_IDS:
        try:
            if receipt_type == "photo" and receipt_file_id:
                await bot.send_photo(adm_id, receipt_file_id, caption=caption, parse_mode="HTML", reply_markup=kb)
            elif receipt_type == "document" and receipt_file_id:
                await bot.send_document(adm_id, receipt_file_id, caption=caption, parse_mode="HTML", reply_markup=kb)
            else:
                await bot.send_message(adm_id, caption, parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            logger.warning("Не удалось отправить заявку #%s админу %s: %s", oid, adm_id, e)

    return oid


@router.callback_query(CardPaymentState.waiting_receipt, F.data == "pay_manual_skip")
async def pay_manual_skip(call: CallbackQuery, state: FSMContext, db: Database):
    data = await state.get_data()
    pos = payment_config.get_position(data.get("pos_id", ""))
    await state.clear()
    if not pos:
        await call.message.edit_text("❌ Тариф больше не актуален.", reply_markup=payment_home_kb())
        await call.answer()
        return

    oid = await send_manual_order_to_admins(
        call.bot,
        db,
        call.from_user.id,
        call.from_user.full_name,
        call.from_user.username,
        pos,
    )
    await call.message.edit_text(
        f"⏳ <b>Заявка #{oid} отправлена администратору!</b>\n\n"
        "Ожидайте подтверждения перевода. Как только оплата будет проверена, бот пришлёт уведомление.",
        parse_mode="HTML",
        reply_markup=payment_home_kb(),
    )
    await call.answer("Заявка отправлена")


@router.message(CardPaymentState.waiting_receipt, ~F.text.startswith("/"))
async def pay_manual_receipt_received(message: Message, state: FSMContext, db: Database):
    data = await state.get_data()
    pos = payment_config.get_position(data.get("pos_id", ""))
    if not pos:
        await state.clear()
        await message.answer("❌ Тариф больше не актуален.", reply_markup=payment_home_kb())
        return

    receipt_file_id = None
    receipt_type = None
    comment = None

    if message.photo:
        receipt_type = "photo"
        receipt_file_id = message.photo[-1].file_id
        comment = message.caption
    elif message.document:
        receipt_type = "document"
        receipt_file_id = message.document.file_id
        comment = message.caption
    elif message.text:
        comment = message.text
    else:
        await message.answer("Пожалуйста, отправьте фото, документ или текстовый комментарий (либо нажмите «Отправить без скриншота»).")
        return

    await state.clear()
    oid = await send_manual_order_to_admins(
        message.bot,
        db,
        message.from_user.id,
        message.from_user.full_name,
        message.from_user.username,
        pos,
        receipt_file_id=receipt_file_id,
        receipt_type=receipt_type,
        comment=comment,
    )
    await message.answer(
        f"⏳ <b>Заявка #{oid} отправлена администратору!</b>\n\n"
        "Ожидайте подтверждения перевода. Как только оплата будет проверена, бот пришлёт уведомление.",
        parse_mode="HTML",
        reply_markup=payment_home_kb(),
    )


# --- Подтверждение / отклонение ручной оплаты администратором ---

@router.callback_query(F.data.startswith("adm_pay_ok:"))
async def adm_confirm_manual_payment(call: CallbackQuery, db: Database):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Нет доступа", show_alert=True)
        return
    try:
        oid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный ID заказа.", show_alert=True)
        return

    order = await db.get_order(oid)
    if not order:
        await call.answer("Заказ не найден.", show_alert=True)
        return

    if not await db.mark_order_paid(oid, handled_by=call.from_user.id):
        await call.answer("Эта заявка уже обработана другим администратором.", show_alert=True)
        return

    try:
        await db.grant_premium(int(order["user_id"]), int(order["days"]))
    except ValueError as e:
        await call.answer(f"Ошибка выдачи Premium: {e}", show_alert=True)
        return

    await process_referral_payouts(call.bot, db, oid, int(order["user_id"]), float(order["price"]))

    buyer = await db.get_user(int(order["user_id"]))
    buyer_label = format_user_label(
        int(order["user_id"]),
        buyer["user_name"] if buyer else None,
        buyer["username"] if buyer else None,
    )
    await log_event(
        call.bot,
        "payment_manual",
        f"💳 <b>Новый платёж по карте #{oid}</b>\n"
        f"Покупатель: {buyer_label}\n"
        f"Тариф: <b>{order['days']} дн.</b>\n"
        f"Сумма: <b>{fmt_price(order['price'])} ₽</b>\n"
        f"Подтвердил: {format_user_label(call.from_user.id, call.from_user.full_name, call.from_user.username)}",
    )

    adm_tag = f"@{call.from_user.username}" if call.from_user.username else str(call.from_user.id)
    suffix = f"\n\n✅ <b>Подтверждено</b> ({html.escape(adm_tag)})"
    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=(call.message.caption or "") + suffix, parse_mode="HTML", reply_markup=None)
        else:
            await call.message.edit_text((call.message.text or "") + suffix, parse_mode="HTML", reply_markup=None)
    except Exception:
        pass

    try:
        await call.bot.send_message(
            int(order["user_id"]),
            f"🎉 <b>Оплата по заявке #{oid} подтверждена!</b>\n\n"
            f"Вам активирован Premium на <b>{order['days']} дн.</b> ⭐",
            parse_mode="HTML",
        )
    except Exception:
        pass

    await call.answer("Оплата подтверждена, Premium выдан!")


@router.callback_query(F.data.startswith("adm_pay_no:"))
async def adm_reject_manual_payment(call: CallbackQuery, db: Database):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Нет доступа", show_alert=True)
        return
    try:
        oid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный ID заказа.", show_alert=True)
        return

    order = await db.get_order(oid)
    if not order:
        await call.answer("Заказ не найден.", show_alert=True)
        return

    if not await db.mark_order_status(oid, "rejected", handled_by=call.from_user.id):
        await call.answer("Эта заявка уже обработана.", show_alert=True)
        return

    adm_tag = f"@{call.from_user.username}" if call.from_user.username else str(call.from_user.id)
    suffix = f"\n\n❌ <b>Отклонено</b> ({html.escape(adm_tag)})"
    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=(call.message.caption or "") + suffix, parse_mode="HTML", reply_markup=None)
        else:
            await call.message.edit_text((call.message.text or "") + suffix, parse_mode="HTML", reply_markup=None)
    except Exception:
        pass

    try:
        await call.bot.send_message(
            int(order["user_id"]),
            f"❌ <b>Заявка #{oid} на оплату отклонена администратором.</b>\n"
            "Если это ошибка, проверьте реквизиты и создайте заявку заново.",
            parse_mode="HTML",
        )
    except Exception:
        pass

    await call.answer("Заявка отклонена")
