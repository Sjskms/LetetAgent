import logging
import uuid
import aiohttp
from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from config import payment_config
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

YOOKASSA_API_URL = "https://api.yookassa.ru/v3/payments"


async def yookassa_create_payment(
    amount_rub: float,
    description: str,
    return_url: str,
    metadata: dict,
) -> tuple[dict | None, str | None]:
    shop_id, secret_key = payment_config.get_yookassa_creds()
    if not shop_id or not secret_key:
        return None, "ЮKassa (Shop ID / Secret Key) не настроена."

    auth = aiohttp.BasicAuth(shop_id, secret_key)
    headers = {
        "Idempotence-Key": str(uuid.uuid4()),
        "Content-Type": "application/json",
    }
    body = {
        "amount": {
            "value": f"{float(amount_rub):.2f}",
            "currency": "RUB",
        },
        "capture": True,
        "confirmation": {
            "type": "redirect",
            "return_url": return_url,
        },
        "description": description[:128],
        "metadata": {str(k): str(v) for k, v in metadata.items()},
    }

    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(YOOKASSA_API_URL, auth=auth, headers=headers, json=body) as resp:
                data = await resp.json()
                if resp.status in (200, 201) and data.get("id"):
                    return data, None
                err = data.get("description") or data.get("code") or str(data)
                return None, f"Ошибка ЮKassa: {err}"
    except Exception as e:
        logger.warning("YooKassa create payment error: %s", e)
        return None, "Не удалось связаться с сервером ЮKassa."


async def yookassa_get_payment(payment_id: str) -> tuple[dict | None, str | None]:
    shop_id, secret_key = payment_config.get_yookassa_creds()
    if not shop_id or not secret_key:
        return None, "ЮKassa не настроена."

    auth = aiohttp.BasicAuth(shop_id, secret_key)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.get(f"{YOOKASSA_API_URL}/{payment_id}", auth=auth) as resp:
                data = await resp.json()
                if resp.status == 200 and data.get("id"):
                    return data, None
                err = data.get("description") or data.get("code") or str(data)
                return None, f"Ошибка ЮKassa: {err}"
    except Exception as e:
        logger.warning("YooKassa get payment error: %s", e)
        return None, "Не удалось проверить статус платежа в ЮKassa."


@router.callback_query(F.data.startswith("pay_yookassa:"))
async def pay_yookassa_create(call: CallbackQuery, db: Database):
    pos_id = call.data.split(":", 1)[1]
    pos = payment_config.get_position(pos_id)
    if not pos or not payment_config.get("yookassa", {}).get("enabled", False):
        await call.answer("Оплата через ЮKassa недоступна.", show_alert=True)
        return

    me = await call.bot.get_me()
    return_url = f"https://t.me/{me.username}"
    desc = f"Premium на {pos['days']} дн. (ID {call.from_user.id})"

    payment, err = await yookassa_create_payment(
        amount_rub=float(pos["price"]),
        description=desc,
        return_url=return_url,
        metadata={"user_id": call.from_user.id, "pos_id": pos_id, "days": pos["days"]},
    )
    if err or not payment:
        await call.answer(err or "Не удалось создать платёж ЮKassa.", show_alert=True)
        return

    payment_id = str(payment["id"])
    pay_url = (payment.get("confirmation") or {}).get("confirmation_url")
    if not pay_url:
        await call.answer("ЮKassa не вернула ссылку на оплату.", show_alert=True)
        return

    oid = await db.create_order(
        user_id=call.from_user.id,
        days=int(pos["days"]),
        price=float(pos["price"]),
        method="yookassa",
        status="pending",
        external_id=payment_id,
        pay_url=pay_url,
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏦 Оплатить через ЮKassa", url=pay_url)],
        [InlineKeyboardButton(text="🔄 Проверить оплату", callback_data=f"yk_check:{oid}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"yk_cancel:{oid}")],
    ])
    await call.message.edit_text(
        f"🏦 <b>Платёж #{oid} (ЮKassa) создан</b>\n\n"
        f"Тариф: <b>{pos['days']} дн.</b>\n"
        f"Сумма: <b>{fmt_price(pos['price'])} ₽</b>\n\n"
        "1. Нажмите «Оплатить через ЮKassa» и завершите оплату.\n"
        "2. После возврата в бот нажмите «Проверить оплату».",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await call.answer()


@router.callback_query(F.data.startswith("yk_check:"))
async def pay_yookassa_check(call: CallbackQuery, db: Database):
    try:
        oid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный заказ.", show_alert=True)
        return

    order = await db.get_order(oid)
    if not order or order["user_id"] != call.from_user.id:
        await call.answer("Заказ не найден.", show_alert=True)
        return
    if order["status"] == "paid":
        await call.message.edit_text("🎉 Этот заказ уже оплачен, Premium активирован!", reply_markup=payment_home_kb())
        await call.answer()
        return
    if order["status"] != "pending" or not order["external_id"]:
        await call.answer("Этот платёж больше не активен.", show_alert=True)
        return

    payment, err = await yookassa_get_payment(str(order["external_id"]))
    if err or not payment:
        await call.answer(err or "Ошибка проверки.", show_alert=True)
        return

    yk_status = payment.get("status")
    if yk_status == "succeeded":
        if await db.mark_order_paid(oid):
            await db.grant_premium(call.from_user.id, int(order["days"]))
            await process_referral_payouts(call.bot, db, oid, call.from_user.id, float(order["price"]))
            await log_event(
                call.bot,
                "payment_yookassa",
                f"🏦 <b>Новый платёж ЮKassa #{oid}</b>\n"
                f"Покупатель: {format_user_label(call.from_user.id, call.from_user.full_name, call.from_user.username)}\n"
                f"Тариф: <b>{order['days']} дн.</b>\n"
                f"Сумма: <b>{fmt_price(order['price'])} ₽</b>\n"
                f"Payment ID: <code>{order['external_id']}</code>",
            )
        await call.message.edit_text(
            f"🎉 <b>Оплата через ЮKassa подтверждена!</b>\n\n"
            f"Premium активирован на <b>{order['days']} дн.</b> ⭐",
            parse_mode="HTML",
            reply_markup=payment_home_kb(),
        )
        await call.answer("Оплата подтверждена!")
    elif yk_status == "canceled":
        await db.mark_order_status(oid, "cancelled")
        await call.message.edit_text(
            "❌ Платёж в ЮKassa отменён или истёк. Вы можете оформить новый заказ.",
            reply_markup=payment_home_kb(),
        )
        await call.answer("Платёж отменён", show_alert=True)
    else:
        await call.answer("⏳ Оплата ещё не подтверждена ЮKassa. Завершите платёж и повторите проверку.", show_alert=True)


@router.callback_query(F.data.startswith("yk_cancel:"))
async def pay_yookassa_cancel(call: CallbackQuery, db: Database):
    try:
        oid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer()
        return
    order = await db.get_order(oid)
    if order and order["user_id"] == call.from_user.id and order["status"] == "pending":
        await db.mark_order_status(oid, "cancelled")
    await call.message.edit_text("Оплата отменена.", reply_markup=payment_home_kb())
    await call.answer()
