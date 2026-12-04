import html
import logging
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from config import ADMIN_IDS, bot_config, payment_config
from data.database import Database

router = Router()
logger = logging.getLogger(__name__)


def fmt_price(value: float | int) -> str:
    val = float(value)
    if val.is_integer():
        return str(int(val))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def format_user_label(user_id: int, full_name: str | None = None, username: str | None = None) -> str:
    name = html.escape(full_name or "Пользователь")
    uname = f" (@{html.escape(username)})" if username else ""
    return f"{name}{uname} [<code>{user_id}</code>]"


def short_preview(text: str | None, limit: int = 400) -> str:
    if not text:
        return ""
    clean = text.strip()
    if len(clean) > limit:
        clean = clean[:limit] + "..."
    return html.escape(clean)


def payment_home_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")
    ]])


async def log_event(bot, event_key: str, text: str):
    """Отправляет лог события в настроенный чат или в ЛС администраторам, если логирование включено."""
    log_cfg = bot_config.get("logging", {})
    if not log_cfg.get("enabled", False):
        return
    if not log_cfg.get("events", {}).get(event_key, True):
        return

    chat_id = log_cfg.get("chat_id")
    targets = [chat_id] if chat_id else list(ADMIN_IDS)

    for target in targets:
        try:
            await bot.send_message(target, text, parse_mode="HTML", disable_web_page_preview=True)
        except Exception as e:
            logger.warning("Не удалось отправить лог (%s) в %s: %s", event_key, target, e)


async def process_referral_payouts(bot, db: Database, order_id: int, buyer_id: int, price: float):
    enabled = bool(bot_config.get("referral_enabled", True))
    levels = bot_config.get("referral_levels", {})
    payouts = await db.apply_referral_rewards(order_id, buyer_id, price, enabled, levels)
    for p in payouts:
        try:
            await bot.send_message(
                p["referrer_id"],
                f"💸 <b>Реферальное начисление!</b>\n\n"
                f"Реферал {p['level']}-го уровня приобрёл Premium.\n"
                f"Вам начислено <b>+{fmt_price(p['amount'])} ₽</b> ({fmt_price(p['percent'])}%) на баланс!",
                parse_mode="HTML",
            )
        except Exception:
            pass


def has_any_payment_method() -> bool:
    manual_on = bool(payment_config.get("manual", {}).get("enabled", False))
    crypto_on = (
        bool(payment_config.get("cryptobot", {}).get("enabled", False))
        and bool(payment_config.get_cryptobot_token())
    )
    yk_shop, yk_secret = payment_config.get_yookassa_creds()
    yk_on = bool(payment_config.get("yookassa", {}).get("enabled", False)) and bool(yk_shop and yk_secret)
    return manual_on or crypto_on or yk_on


@router.callback_query(F.data == "buy_premium")
async def buy_premium_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    positions = payment_config.get_positions()

    if not positions:
        await call.answer("Тарифы временно не настроены.", show_alert=True)
        return
    if not has_any_payment_method():
        await call.answer("Способы оплаты временно отключены администратором.", show_alert=True)
        return

    rows = []
    for pos in positions:
        rows.append([
            InlineKeyboardButton(
                text=f"⭐ {pos['days']} дн. — {fmt_price(pos['price'])} ₽",
                callback_data=f"buy_pos:{pos['id']}",
            )
        ])
    rows.append([InlineKeyboardButton(text="🏠 В главное меню", callback_data="home")])

    text = (
        "⭐ <b>Покупка Premium</b>\n\n"
        "<b>Преимущества Premium:</b>\n"
        "• Возможность узнавать автора вопроса (🕵 Кто это?)\n"
        "• Восстановление удалённых отправителем вопросов (♻️)\n"
        "• Удаление отправленных вопросов (при соответствующей настройке)\n\n"
        "Выберите подходящий тариф:"
    )
    try:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    except Exception:
        await call.message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("buy_pos:"))
async def buy_choose_method(call: CallbackQuery, db: Database, state: FSMContext):
    await state.clear()
    pos_id = call.data.split(":", 1)[1]
    pos = payment_config.get_position(pos_id)
    if not pos:
        await call.answer("Этот тариф больше недоступен.", show_alert=True)
        return

    user = await db.get_user(call.from_user.id)
    balance = float(user["balance"]) if user else 0.0
    manual_on = bool(payment_config.get("manual", {}).get("enabled", False))
    crypto_on = (
        bool(payment_config.get("cryptobot", {}).get("enabled", False))
        and bool(payment_config.get_cryptobot_token())
    )
    yk_shop, yk_secret = payment_config.get_yookassa_creds()
    yk_on = bool(payment_config.get("yookassa", {}).get("enabled", False)) and bool(yk_shop and yk_secret)

    rows = []
    if manual_on:
        rows.append([InlineKeyboardButton(text="💳 Перевод на карту (ручная проверка)", callback_data=f"pay_manual:{pos_id}")])
    if crypto_on:
        rows.append([InlineKeyboardButton(text="💎 Оплатить через CryptoBot", callback_data=f"pay_crypto:{pos_id}")])
    if yk_on:
        rows.append([InlineKeyboardButton(text="🏦 Оплатить через ЮKassa", callback_data=f"pay_yookassa:{pos_id}")])
    if balance >= float(pos["price"]):
        rows.append([InlineKeyboardButton(
            text=f"💰 Оплатить с баланса ({fmt_price(balance)} ₽)",
            callback_data=f"pay_balance:{pos_id}",
        )])
    rows.append([InlineKeyboardButton(text="◀️ К тарифам", callback_data="buy_premium")])

    if len(rows) == 1:
        await call.answer("Нет доступных способов оплаты.", show_alert=True)
        return

    text = (
        f"⭐ <b>Оформление Premium</b>\n\n"
        f"Тариф: <b>{pos['days']} дн.</b>\n"
        f"Стоимость: <b>{fmt_price(pos['price'])} ₽</b>\n\n"
        "Выберите способ оплаты:"
    )
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("pay_balance:"))
async def pay_with_balance(call: CallbackQuery, db: Database):
    pos_id = call.data.split(":", 1)[1]
    pos = payment_config.get_position(pos_id)
    if not pos:
        await call.answer("Тариф не найден.", show_alert=True)
        return

    price = float(pos["price"])
    days = int(pos["days"])
    if not await db.spend_balance(call.from_user.id, price):
        await call.answer("Недостаточно средств на балансе.", show_alert=True)
        return

    oid = await db.create_order(
        user_id=call.from_user.id,
        days=days,
        price=price,
        method="balance",
        status="paid",
    )
    await db.grant_premium(call.from_user.id, days)
    await call.message.edit_text(
        f"🎉 <b>Оплата с баланса прошла успешно!</b>\n\n"
        f"Заказ #{oid}: Premium активирован на <b>{days} дн.</b> ⭐",
        parse_mode="HTML",
        reply_markup=payment_home_kb(),
    )
    await call.answer("Premium активирован!")
