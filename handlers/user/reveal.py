import html

from aiogram import F, Router
from aiogram.types import CallbackQuery

from config import bot_config, payment_config
from data.database import Database
from keyboard.user_kb import (
    question_kb,
    reveal_buy_kb,
    reveal_buy_method_kb,
    reveal_pay_kb,
    revealed_kb,
)
from Payment.common import fmt_price, has_any_payment_method

from .common import AUTHOR_MARKER, strip_author_block

router = Router()


@router.callback_query(F.data.startswith("who:") | F.data.startswith("reveal:"))
async def reveal_author(call: CallbackQuery, db: Database):
    raw = call.data.split(":", 1)
    if len(raw) < 2 or not raw[1].isdigit():
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    qid = int(raw[1])

    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id or q["is_deleted"]:
        await call.answer("Вопрос не найден.", show_alert=True)
        return

    sender = await db.get_user(q["sender_id"])
    if not sender:
        await call.answer("Автор не найден.", show_alert=True)
        return

    is_premium = await db.is_premium(call.from_user.id)
    credits = await db.get_reveal_credits(call.from_user.id)
    price = float(bot_config.get("reveal_price", 10.0))

    paid_via = None
    if is_premium:
        paid_via = "premium"
    elif credits > 0:
        if await db.consume_reveal_credit(call.from_user.id):
            paid_via = "credit"
    elif price > 0:
        user_row = await db.get_user(call.from_user.id)
        balance = float(user_row["balance"]) if user_row else 0.0
        if balance >= price:
            if await db.spend_balance(call.from_user.id, price):
                paid_via = "balance"
    else:
        paid_via = "free"

    if not paid_via:
        await call.message.edit_reply_markup(reply_markup=reveal_pay_kb(qid, fmt_price(price)))
        await call.answer(
            f"Недостаточно средств. Открытие автора стоит {fmt_price(price)} ₽ "
            f"(или 1 кредит / Premium).",
            show_alert=True,
        )
        return

    used_credit = paid_via == "credit"
    cost = 0.0 if used_credit or paid_via in ("premium", "free") else price
    await db.log_reveal(call.from_user.id, qid, cost, used_credit)
    await db.mark_message_revealed(qid, call.from_user.id)

    name = html.escape(sender["user_name"] or "Без имени")
    username = sender["username"]
    username_text = f" (@{html.escape(username)})" if username else ""
    author_url = f"https://t.me/{username}" if username else f"tg://user?id={sender['user_id']}"

    if call.message.text is None and call.message.caption is None:
        raw_user = f"@{username}" if username else (sender["user_name"] or str(sender["user_id"]))
        await call.answer(f"Автор вопроса: {raw_user}", show_alert=True)
        return

    raw_text = call.message.html_text if call.message.text is not None else call.message.html_caption
    raw_clean = strip_author_block(raw_text or "")

    suffix = ""
    if paid_via == "credit":
        left = await db.get_reveal_credits(call.from_user.id)
        suffix = f" <i>(кредит, осталось: {left})</i>"
    elif paid_via == "balance":
        suffix = f" <i>(списано {fmt_price(price)} ₽)</i>"

    text = f"{raw_clean}{AUTHOR_MARKER} {name}{username_text}{suffix}"

    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=text, parse_mode="HTML", reply_markup=revealed_kb(qid, author_url))
        else:
            await call.message.edit_text(text, parse_mode="HTML", reply_markup=revealed_kb(qid, author_url))
        await call.answer()
    except Exception:
        await call.answer("Не удалось обновить сообщение.", show_alert=True)


@router.callback_query(F.data.startswith("hide:"))
async def hide_who(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    raw = call.message.html_text if call.message.text is not None else call.message.html_caption
    raw = raw or ""
    text = strip_author_block(raw)
    try:
        if call.message.caption is not None:
            await call.message.edit_caption(caption=text, parse_mode="HTML", reply_markup=question_kb(qid))
        else:
            await call.message.edit_text(text, parse_mode="HTML", reply_markup=question_kb(qid))
        await call.answer("Информация скрыта")
    except Exception:
        await call.answer("Не удалось обновить сообщение.", show_alert=True)


@router.callback_query(F.data.startswith("back_to_q:"))
async def back_to_question(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer()
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    try:
        await call.message.edit_reply_markup(reply_markup=question_kb(qid))
        await call.answer()
    except Exception:
        await call.answer()


@router.callback_query(F.data.startswith("reveal_buy:"))
async def reveal_buy(call: CallbackQuery, db: Database):
    try:
        qid = int(call.data.split(":", 1)[1])
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    positions = payment_config.get_positions()
    if not positions:
        await call.answer("Тарифы временно не настроены.", show_alert=True)
        return
    if not has_any_payment_method():
        await call.answer("Способы оплаты временно отключены.", show_alert=True)
        return
    await call.message.edit_reply_markup(reply_markup=reveal_buy_kb(qid, positions))
    await call.answer()


@router.callback_query(F.data.startswith("reveal_buy_pos:"))
async def reveal_buy_pos(call: CallbackQuery, db: Database):
    try:
        _, qid_s, pos_id = call.data.split(":", 2)
        qid = int(qid_s)
    except (IndexError, ValueError):
        await call.answer("Некорректный запрос.", show_alert=True)
        return
    q = await db.get_message(qid)
    if not q or q["recipient_id"] != call.from_user.id:
        await call.answer("Вопрос не найден.", show_alert=True)
        return
    pos = payment_config.get_position(pos_id)
    if not pos:
        await call.answer("Этот тариф больше недоступен.", show_alert=True)
        return

    methods: list[tuple[str, str]] = []
    crypto_on = (
        bool(payment_config.get("cryptobot", {}).get("enabled", False))
        and bool(payment_config.get_cryptobot_token())
    )
    yk_shop, yk_secret = payment_config.get_yookassa_creds()
    yk_on = bool(payment_config.get("yookassa", {}).get("enabled", False)) and bool(yk_shop and yk_secret)
    stars_on = bool(payment_config.get("stars", {}).get("enabled", False))

    if crypto_on:
        methods.append(("💎 CryptoBot", f"pay_crypto:{pos_id}"))
    if yk_on:
        methods.append(("🏦 ЮKassa", f"pay_yookassa:{pos_id}"))
    if stars_on:
        methods.append(("⭐ Telegram Stars", f"pay_stars:{pos_id}"))

    if not methods:
        await call.answer("Нет доступных способов оплаты, не затирающих вопрос. Включите CryptoBot/ЮKassa/Stars.", show_alert=True)
        return

    text = (
        f"⭐ <b>Оформление Premium</b>\n\n"
        f"Тариф: <b>{pos['days']} дн.</b>\n"
        f"Стоимость: <b>{fmt_price(pos['price'])} ₽</b>\n\n"
        "Выберите способ оплаты (оплата придёт отдельным сообщением, вопрос не пострадает):"
    )
    await call.message.answer(text, parse_mode="HTML", reply_markup=reveal_buy_method_kb(qid, pos_id, methods))
    await call.answer()