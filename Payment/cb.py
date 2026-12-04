import logging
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


def cryptobot_base_url(testnet: bool) -> str:
    return "https://testnet-pay.crypt.bot/api" if testnet else "https://pay.crypt.bot/api"


async def cryptobot_create_invoice(amount_rub: float, description: str, payload: str) -> tuple[dict | None, str | None]:
    token = payment_config.get_cryptobot_token()
    if not token:
        return None, "CryptoBot API токен не настроен."
    cb_cfg = payment_config.get("cryptobot", {})
    url = f"{cryptobot_base_url(bool(cb_cfg.get('testnet', False)))}/createInvoice"
    headers = {"Crypto-Pay-API-Token": token}
    body = {
        "currency_type": "fiat",
        "fiat": "RUB",
        "amount": str(fmt_price(amount_rub)),
        "description": description[:1024],
        "payload": payload,
        "expires_in": 3600,
    }
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.post(url, headers=headers, json=body) as resp:
                data = await resp.json()
        if data.get("ok") and data.get("result"):
            return data["result"], None
        err = data.get("error", {}).get("name") if isinstance(data.get("error"), dict) else str(data)
        return None, f"Ошибка CryptoBot: {err}"
    except Exception as e:
        logger.warning("CryptoBot createInvoice error: %s", e)
        return None, "Не удалось связаться с сервером CryptoBot."


async def cryptobot_get_invoice(invoice_id: int) -> tuple[dict | None, str | None]:
    token = payment_config.get_cryptobot_token()
    if not token:
        return None, "CryptoBot API токен не настроен."
    cb_cfg = payment_config.get("cryptobot", {})
    url = f"{cryptobot_base_url(bool(cb_cfg.get('testnet', False)))}/getInvoices"
    headers = {"Crypto-Pay-API-Token": token}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.get(url, headers=headers, params={"invoice_ids": str(invoice_id)}) as resp:
                data = await resp.json()
        if data.get("ok"):
            items = data.get("result", {}).get("items", [])
            if items:
                return items[0], None
            return None, "Счёт не найден в CryptoBot."
        err = data.get("error", {}).get("name") if isinstance(data.get("error"), dict) else str(data)
        return None, f"Ошибка CryptoBot: {err}"
    except Exception as e:
        logger.warning("CryptoBot getInvoices error: %s", e)
        return None, "Не удалось проверить статус оплаты в CryptoBot."


@router.callback_query(F.data.startswith("pay_crypto:"))
async def pay_cryptobot_create(call: CallbackQuery, db: Database):
    pos_id = call.data.split(":", 1)[1]
    pos = payment_config.get_position(pos_id)
    if not pos or not payment_config.get("cryptobot", {}).get("enabled", False):
        await call.answer("Оплата через CryptoBot недоступна.", show_alert=True)
        return

    desc = f"Premium на {pos['days']} дн. (ID {call.from_user.id})"
    invoice, err = await cryptobot_create_invoice(
        amount_rub=float(pos["price"]),
        description=desc,
        payload=f"u:{call.from_user.id}:p:{pos_id}",
    )
    if err or not invoice:
        await call.answer(err or "Не удалось создать счёт.", show_alert=True)
        return

    invoice_id = int(invoice["invoice_id"])
    pay_url = invoice.get("bot_invoice_url") or invoice.get("pay_url")
    oid = await db.create_order(
        user_id=call.from_user.id,
        days=int(pos["days"]),
        price=float(pos["price"]),
        method="cryptobot",
        status="pending",
        invoice_id=invoice_id,
        pay_url=pay_url,
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💎 Оплатить в CryptoBot", url=pay_url)],
        [InlineKeyboardButton(text="🔄 Проверить оплату", callback_data=f"crypto_check:{oid}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data=f"crypto_cancel:{oid}")],
    ])
    await call.message.edit_text(
        f"💎 <b>Счёт #{oid} создан</b>\n\n"
        f"Тариф: <b>{pos['days']} дн.</b>\n"
        f"Сумма: <b>{fmt_price(pos['price'])} ₽</b>\n\n"
        "1. Нажмите «Оплатить в CryptoBot» и завершите оплату.\n"
        "2. После оплаты нажмите «Проверить оплату».",
        parse_mode="HTML",
        reply_markup=kb,
    )
    await call.answer()


@router.callback_query(F.data.startswith("crypto_check:"))
async def pay_cryptobot_check(call: CallbackQuery, db: Database):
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
    if order["status"] != "pending":
        await call.answer("Этот счёт больше не активен.", show_alert=True)
        return

    invoice, err = await cryptobot_get_invoice(int(order["invoice_id"]))
    if err or not invoice:
        await call.answer(err or "Ошибка проверки.", show_alert=True)
        return

    inv_status = invoice.get("status")
    if inv_status == "paid":
        if await db.mark_order_paid(oid):
            await db.grant_premium(call.from_user.id, int(order["days"]))
            await process_referral_payouts(call.bot, db, oid, call.from_user.id, float(order["price"]))
            await log_event(
                call.bot,
                "payment_cryptobot",
                f"💎 <b>Новый платёж CryptoBot #{oid}</b>\n"
                f"Покупатель: {format_user_label(call.from_user.id, call.from_user.full_name, call.from_user.username)}\n"
                f"Тариф: <b>{order['days']} дн.</b>\n"
                f"Сумма: <b>{fmt_price(order['price'])} ₽</b>\n"
                f"Invoice ID: <code>{order['invoice_id']}</code>",
            )
        await call.message.edit_text(
            f"🎉 <b>Оплата через CryptoBot подтверждена!</b>\n\n"
            f"Premium активирован на <b>{order['days']} дн.</b> ⭐",
            parse_mode="HTML",
            reply_markup=payment_home_kb(),
        )
        await call.answer("Оплата подтверждена!")
    elif inv_status == "expired":
        await db.mark_order_status(oid, "expired")
        await call.message.edit_text(
            "⌛ Срок действия счёта истёк. Попробуйте оформить заказ заново.",
            reply_markup=payment_home_kb(),
        )
        await call.answer("Счёт истёк", show_alert=True)
    else:
        await call.answer("⏳ Оплата ещё не поступила. Оплатите счёт и повторите проверку.", show_alert=True)


@router.callback_query(F.data.startswith("crypto_cancel:"))
async def pay_cryptobot_cancel(call: CallbackQuery, db: Database):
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
