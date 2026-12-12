import html

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import payment_config
from Payment.common import fmt_price
from keyboard.admin_kb import (
    payment_menu_kb,
    manual_edit_kb,
    crypto_edit_kb,
    yookassa_edit_kb,
    positions_kb,
    stars_edit_kb,
)

from . import is_admin
from .states import AdminState
from .texts import payment_menu_text

router = Router()


@router.message(AdminState.edit_stars_rate, ~F.text.startswith("/"))
async def save_stars_rate(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        rate = float((message.text or "").strip().replace(",", "."))
        if rate <= 0:
            raise ValueError()
    except ValueError:
        await message.answer("Введите положительное число (например: 1.0 или 0.5):")
        return
    await payment_config.update_stars(stars_per_rub=rate)
    await state.clear()
    await message.answer(
        f"✅ Курс Stars обновлён: <b>1 ₽ = {fmt_price(rate)} ⭐</b>",
        parse_mode="HTML",
        reply_markup=payment_menu_kb(),
    )


@router.callback_query(F.data.startswith("admpay:"))
async def adm_payment_actions(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        await call.answer("Нет доступа", show_alert=True)
        return

    await state.clear()
    parts = call.data.split(":")
    action = parts[1]

    if action == "edit_stars_rate":
        await state.set_state(AdminState.edit_stars_rate)
        await call.message.answer("Введите курс: сколько звёзд за 1 рубль (например: 1.0 или 0.5, или /cancel):")
        await call.answer()
        return
    if action == "stars_menu":
        stars = payment_config.get("stars", {})
        rate = stars.get("stars_per_rub", 1.0)
        txt = (
            "⭐ <b>Настройки Telegram Stars</b>\n\n"
            f"Статус: <b>{'Включено ✅' if stars.get('enabled', False) else 'Выключено ❌'}</b>\n"
            f"Курс: <b>1 ₽ = {fmt_price(rate)} ⭐</b>\n\n"
            "<i>Курс влияет на количество звёзд, которое спишется с пользователя.</i>"
        )
        await call.message.edit_text(txt, reply_markup=stars_edit_kb(), parse_mode="HTML")
        await call.answer()
        return

    if action == "toggle_stars":
        cur = bool(payment_config.get("stars", {}).get("enabled", False))
        await payment_config.update_stars(enabled=not cur)
        await call.message.edit_text(payment_menu_text(), reply_markup=payment_menu_kb(), parse_mode="HTML")
        await call.answer("Сохранено")
        return

    if action == "toggle_manual":
        cur = bool(payment_config.get("manual", {}).get("enabled", False))
        await payment_config.update_manual(enabled=not cur)
        await call.message.edit_text(payment_menu_text(), reply_markup=payment_menu_kb(), parse_mode="HTML")
        await call.answer("Сохранено")
        return

    if action == "toggle_crypto":
        cur = bool(payment_config.get("cryptobot", {}).get("enabled", False))
        await payment_config.update_cryptobot(enabled=not cur)
        await call.message.edit_text(payment_menu_text(), reply_markup=payment_menu_kb(), parse_mode="HTML")
        await call.answer("Сохранено")
        return

    if action == "toggle_yookassa":
        cur = bool(payment_config.get("yookassa", {}).get("enabled", False))
        await payment_config.update_yookassa(enabled=not cur)
        await call.message.edit_text(payment_menu_text(), reply_markup=payment_menu_kb(), parse_mode="HTML")
        await call.answer("Сохранено")
        return

    if action == "toggle_testnet":
        cur = bool(payment_config.get("cryptobot", {}).get("testnet", False))
        await payment_config.update_cryptobot(testnet=not cur)
        await call.message.edit_reply_markup(reply_markup=crypto_edit_kb())
        await call.answer("Сеть переключена")
        return

    if action == "manual_menu":
        manual = payment_config.get("manual", {})
        txt = (
            "✏️ <b>Реквизиты ручной оплаты</b>\n\n"
            f"💳 Карта: <code>{html.escape(str(manual.get('card_number', '')))}</code>\n"
            f"🏦 Банк: <b>{html.escape(str(manual.get('bank_name', '')))}</b>\n"
            f"👤 Имя: <b>{html.escape(str(manual.get('recipient_name', '')))}</b>\n"
            f"💬 Комментарий: <i>{html.escape(str(manual.get('comment', '')))}</i>"
        )
        await call.message.edit_text(txt, reply_markup=manual_edit_kb(), parse_mode="HTML")
        await call.answer()
        return

    if action == "crypto_menu":
        token = payment_config.get_cryptobot_token()
        masked = f"{token[:6]}...{token[-4:]}" if len(token) > 12 else ("Задан" if token else "Не задан")
        txt = (
            "💎 <b>Настройки CryptoBot</b>\n\n"
            f"🔑 API Токен: <code>{html.escape(masked)}</code>\n"
            "Получить токен можно в @CryptoBot → Crypto Pay → Create App."
        )
        await call.message.edit_text(txt, reply_markup=crypto_edit_kb(), parse_mode="HTML")
        await call.answer()
        return

    if action == "yookassa_menu":
        shop_id, secret_key = payment_config.get_yookassa_creds()
        masked_sec = (
            f"{secret_key[:6]}...{secret_key[-4:]}"
            if len(secret_key) > 12
            else ("Задан" if secret_key else "Не задан")
        )
        txt = (
            "🏦 <b>Настройки ЮKassa</b>\n\n"
            f"🏪 Shop ID: <code>{html.escape(shop_id or 'Не задан')}</code>\n"
            f"🔑 Secret Key: <code>{html.escape(masked_sec)}</code>\n"
            "<i>Данные можно задать здесь или в .env (YOOKASSA_SHOP_ID, YOOKASSA_SECRET_KEY).</i>"
        )
        await call.message.edit_text(txt, reply_markup=yookassa_edit_kb(), parse_mode="HTML")
        await call.answer()
        return

    if action == "positions":
        await call.message.edit_text(
            "📦 <b>Управление позициями (тарифами)</b>\n\nНажмите на позицию, чтобы удалить её, или добавьте новую:",
            reply_markup=positions_kb(),
            parse_mode="HTML",
        )
        await call.answer()
        return

    if action == "del_pos" and len(parts) > 2:
        await payment_config.remove_position(parts[2])
        await call.message.edit_reply_markup(reply_markup=positions_kb())
        await call.answer("Позиция удалена")
        return

    if action == "reset_pos":
        await payment_config.reset_positions()
        await call.message.edit_reply_markup(reply_markup=positions_kb())
        await call.answer("Позиции сброшены по умолчанию")
        return

    if action == "edit_card":
        await state.set_state(AdminState.edit_card)
        await call.message.answer("Введите новый номер карты (или /cancel):")
    elif action == "edit_bank":
        await state.set_state(AdminState.edit_bank)
        await call.message.answer("Введите название банка (или /cancel):")
    elif action == "edit_name":
        await state.set_state(AdminState.edit_name)
        await call.message.answer("Введите имя получателя (или /cancel):")
    elif action == "edit_comment":
        await state.set_state(AdminState.edit_comment)
        await call.message.answer("Введите новый комментарий/инструкцию к оплате (или /cancel):")
    elif action == "edit_crypto_token":
        await state.set_state(AdminState.edit_crypto_token)
        await call.message.answer("Отправьте API-токен CryptoBot (или /cancel):")
    elif action == "edit_yk_shop":
        await state.set_state(AdminState.edit_yk_shop)
        await call.message.answer("Отправьте Shop ID магазина ЮKassa (или /cancel):")
    elif action == "edit_yk_secret":
        await state.set_state(AdminState.edit_yk_secret)
        await call.message.answer("Отправьте Secret Key (секретный ключ API) ЮKassa (или /cancel):")
    elif action == "add_pos":
        await state.set_state(AdminState.add_pos_days)
        await call.message.answer("Введите количество дней Premium для новой позиции (целое число > 0, или /cancel):")

    await call.answer()


# --- Сохранение реквизитов ---

@router.message(AdminState.edit_card, ~F.text.startswith("/"))
async def save_card(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_manual(card_number=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Номер карты обновлён.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_bank, ~F.text.startswith("/"))
async def save_bank(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_manual(bank_name=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Банк обновлён.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_name, ~F.text.startswith("/"))
async def save_name(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_manual(recipient_name=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Имя получателя обновлено.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_comment, ~F.text.startswith("/"))
async def save_comment(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_manual(comment=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Комментарий обновлён.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_crypto_token, ~F.text.startswith("/"))
async def save_crypto_token(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_cryptobot(api_token=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ API токен CryptoBot сохранён в data/payment.json.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_yk_shop, ~F.text.startswith("/"))
async def save_yk_shop(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_yookassa(shop_id=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Shop ID ЮKassa сохранён в data/payment.json.", reply_markup=payment_menu_kb())


@router.message(AdminState.edit_yk_secret, ~F.text.startswith("/"))
async def save_yk_secret(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await payment_config.update_yookassa(secret_key=(message.text or "").strip())
    await state.clear()
    await message.answer("✅ Secret Key ЮKassa сохранён в data/payment.json.", reply_markup=payment_menu_kb())


# --- Позиции Premium ---

@router.message(AdminState.add_pos_days, ~F.text.startswith("/"))
async def add_pos_days(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        days = int((message.text or "").strip())
        if days <= 0:
            raise ValueError()
    except ValueError:
        await message.answer("Введите целое положительное число дней:")
        return
    await state.update_data(new_pos_days=days)
    await state.set_state(AdminState.add_pos_price)
    await message.answer("Введите цену в ₽ (например: 299 или 99.5):")


@router.message(AdminState.add_pos_price, ~F.text.startswith("/"))
async def add_pos_price(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    try:
        price = float((message.text or "").strip().replace(",", "."))
        if price <= 0:
            raise ValueError()
    except ValueError:
        await message.answer("Введите положительную цену в ₽:")
        return
    data = await state.get_data()
    days = int(data["new_pos_days"])
    await payment_config.add_position(days, price)
    await state.clear()
    await message.answer(
        f"✅ Добавлена позиция: <b>{days} дн. — {fmt_price(price)} ₽</b>",
        parse_mode="HTML",
        reply_markup=positions_kb(),
    )