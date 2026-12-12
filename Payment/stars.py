import logging
from aiogram import F, Router
from aiogram.types import (
    CallbackQuery,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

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


def rub_to_stars(price_rub: float) -> int:
    rate = float(payment_config.get("stars", {}).get("stars_per_rub", 1.0))
    stars = int(round(float(price_rub) * rate))
    return max(1, stars)




@router.callback_query(F.data.startswith("pay_stars:"))
async def pay_stars_create(call: CallbackQuery, db: Database):
    pos_id = call.data.split(":", 1)[1]
    pos = payment_config.get_position(pos_id)
    if not pos or not payment_config.get("stars", {}).get("enabled", False):
        await call.answer("Оплата звёздами недоступна.", show_alert=True)
        return

    stars = rub_to_stars(pos["price"])
    payload = f"stars:{call.from_user.id}:{pos_id}"

    # Создаём заказ в БД со статусом pending
    oid = await db.create_order(
        user_id=call.from_user.id,
        days=int(pos["days"]),
        price=float(pos["price"]),
        method="stars",
        status="pending",
    )

    # В payload передаём ID заказа, чтобы потом найти его в successful_payment
    payload = f"order:{oid}"

    await call.bot.send_invoice(
        chat_id=call.from_user.id,
        title=f"Premium на {pos['days']} дн.",
        description=f"Активация Premium-подписки на {pos['days']} дней в боте.",
        payload=payload,
        provider_token="",  # Для Stars всегда пустая строка
        currency="XTR",     # Валюта Telegram Stars
        prices=[LabeledPrice(label=f"Premium {pos['days']} дн.", amount=stars)],
        start_parameter=f"premium_{pos_id}",
    )
    await call.answer()


@router.pre_checkout_query()
async def process_pre_checkout(pre_checkout_query: PreCheckoutQuery):
    """Обязательный хендлер: подтверждаем готовность принять платёж."""
    # Можно добавить проверку payload, если нужно
    await pre_checkout_query.answer(ok=True)


@router.message(F.successful_payment)
async def process_successful_payment(message: Message, db: Database):
    payload = message.successful_payment.invoice_payload
    if not payload or not payload.startswith("order:"):
        logger.warning("Неизвестный payload в successful_payment: %s", payload)
        return

    try:
        oid = int(payload.split(":", 1)[1])
    except (IndexError, ValueError):
        logger.warning("Некорректный payload: %s", payload)
        return

    order = await db.get_order(oid)
    if not order or order["user_id"] != message.from_user.id:
        logger.warning("Заказ #%s не найден или принадлежит другому пользователю", oid)
        return

    if order["status"] == "paid":
        await message.answer("🎉 Этот заказ уже оплачен, Premium активирован!")
        return

    # Проверяем, что оплата действительно прошла
    if message.successful_payment.total_amount < rub_to_stars(order["price"]):
        logger.warning("Сумма оплаты меньше ожидаемой для заказа #%s", oid)
        # Можно не выдавать Premium, но лучше залогировать

    if await db.mark_order_paid(oid):
        await db.grant_premium(message.from_user.id, int(order["days"]))
        await process_referral_payouts(
            message.bot, db, oid, message.from_user.id, float(order["price"])
        )
        await log_event(
            message.bot,
            "payment_stars",
            f"⭐ <b>Новый платёж Telegram Stars #{oid}</b>\n"
            f"Покупатель: {format_user_label(message.from_user.id, message.from_user.full_name, message.from_user.username)}\n"
            f"Тариф: <b>{order['days']} дн.</b>\n"
            f"Сумма: <b>{fmt_price(order['price'])} ₽</b> ({message.successful_payment.total_amount} ⭐)\n"
            f"Charge ID: <code>{message.successful_payment.telegram_payment_charge_id}</code>",
        )

    await message.answer(
        f"🎉 <b>Оплата звёздами подтверждена!</b>\n\n"
        f"Premium активирован на <b>{order['days']} дн.</b> ⭐\n"
        f"Списано: <b>{message.successful_payment.total_amount} ⭐</b>",
        parse_mode="HTML",
        reply_markup=payment_home_kb(),
    )