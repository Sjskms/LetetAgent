import html
from typing import Any

from emojis import tg_emoji
from config import bot_config, payment_config
from Payment.common import fmt_price, format_user_label
from keyboard.admin_kb import DELETE_MODE_LABELS, LOG_EVENT_LABELS


def settings_text(settings: dict[str, Any]) -> str:
    visit_str = "Включено ✅" if settings.get("notify_link_visit", True) else "Выключено ❌"
    del_str = DELETE_MODE_LABELS.get(settings.get("delete_mode", "premium"), "Только Premium ⭐")
    restore_str = "Включено ✅" if settings.get("restore_enabled", True) else "Выключено ❌"
    complaints_str = "Включено ✅" if settings.get("complaints_enabled", True) else "Выключено ❌"
    chat = settings.get("complaints_chat_id")
    chat_str = f"<code>{chat}</code>" if chat else "Не задан (в ЛС админам)"
    reveal_price = fmt_price(settings.get("reveal_price", 10.0))
    reveal_quota = settings.get("reveal_free_quota", 3)
    rating_notify = "Включено ✅" if settings.get("rating_notify_enabled", True) else "Выключено ❌"
    rating_period = settings.get("rating_notify_period", "day")
    # ↓ новые
    rating_btn = "Включена ✅" if settings.get("rating_enabled", True) else "Выключена ❌"
    referral_btn = "Включена ✅" if settings.get("referral_button_enabled", True) else "Выключена ❌"

    return (
        "⚙️ <b>Настройки функций бота</b>\n\n"
        f"• Уведомление о переходе по ссылке: <b>{visit_str}</b>\n"
        f"• Удаление отправленных вопросов: <b>{del_str}</b>\n"
        f"• Восстановление удалённых вопросов (Premium): <b>{restore_str}</b>\n\n"
        f"• Жалобы: <b>{complaints_str}</b>\n"
        f"• Канал жалоб: {chat_str}\n"
        f"• Цена открытия автора: <b>{reveal_price} ₽</b>\n"
        f"• Стартовые кредиты: <b>{reveal_quota}</b>\n\n"
        f"• Уведомления о рейтинге: <b>{rating_notify}</b>\n"
        f"• Период уведомления рейтинга: <b>{rating_period}</b>\n\n"
        f"• Кнопка «🏆 Рейтинг»: <b>{rating_btn}</b>\n"
        f"• Кнопка «👥 Реферальная система»: <b>{referral_btn}</b>\n\n"
        "<i>Все настройки сохраняются в data/bot_config.json</i>"
    )


def logging_menu_text(cfg: dict[str, Any]) -> str:
    log_cfg = cfg.get("logging", {})
    enabled = bool(log_cfg.get("enabled", False))
    chat_id = log_cfg.get("chat_id")
    events = log_cfg.get("events", {})

    dest = f"<code>{chat_id}</code>" if chat_id else "ЛС всех админов (по умолчанию)"
    ev_lines = []
    for key, label in LOG_EVENT_LABELS.items():
        state_str = "Вкл ✅" if events.get(key, True) else "Выкл ❌"
        ev_lines.append(f"• {label}: <b>{state_str}</b>")

    return (
        "📜 <b>Логирование событий</b>\n\n"
        f"Логирование: <b>{'Включено ✅' if enabled else 'Выключено ❌'}</b>\n"
        f"Куда отправлять: {dest}\n\n"
        "<b>События:</b>\n"
        + "\n".join(ev_lines)
        + "\n\n<i>Нажмите на событие, чтобы включить или выключить его:</i>"
    )


def payment_menu_text() -> str:
    cfg = payment_config.all()
    manual = cfg.get("manual", {})
    crypto = cfg.get("cryptobot", {})
    yookassa = cfg.get("yookassa", {})
    stars = cfg.get("stars", {})
    positions = payment_config.get_positions()

    m_state = "Вкл ✅" if manual.get("enabled", False) else "Выкл ❌"
    c_state = "Вкл ✅" if crypto.get("enabled", False) else "Выкл ❌"
    yk_state = "Вкл ✅" if yookassa.get("enabled", False) else "Выкл ❌"
    stars_state = "Вкл ✅" if stars.get("enabled", False) else "Выкл ❌"
    stars_rate = stars.get("stars_per_rub", 1.0)

    has_token = "Задан ✅" if payment_config.get_cryptobot_token() else "Не задан ❌"
    net = "Testnet" if crypto.get("testnet", False) else "Mainnet"
    yk_shop, yk_secret = payment_config.get_yookassa_creds()
    yk_creds = "Заданы ✅" if (yk_shop and yk_secret) else "Не заданы ❌"

    pos_lines = "\n".join(
        f"  • {p['days']} дн. — {fmt_price(p['price'])} ₽" for p in positions
    ) or "  <i>Нет позиций</i>"

    return (
        "💳 <b>Настройки оплаты и позиций</b>\n\n"
        f"<b>1. Ручная оплата (карта):</b> {m_state}\n"
        f"• Карта: <code>{html.escape(str(manual.get('card_number', '')))}</code>\n"
        f"• Банк: {html.escape(str(manual.get('bank_name', '')))}\n"
        f"• Получатель: {html.escape(str(manual.get('recipient_name', '')))}\n\n"
        f"<b>2. CryptoBot:</b> {c_state}\n"
        f"• Токен: {has_token} | Сеть: {net}\n\n"
        f"<b>3. ЮKassa:</b> {yk_state}\n"
        f"• Shop ID / Secret Key: {yk_creds}\n\n"
        f"<b>4. Telegram Stars:</b> {stars_state}\n"
        f"• Курс: 1 ₽ = {fmt_price(stars_rate)} ⭐\n\n"
        f"<b>Позиции Premium ({len(positions)}):</b>\n{pos_lines}\n\n"
        "<i>Настройки хранятся в data/payment.json</i>"
    )


def referral_menu_text(cfg: dict[str, Any]) -> str:
    sys_on = bool(cfg.get("referral_enabled", True))
    levels = cfg.get("referral_levels", {})
    lines = [
        "👥 <b>Настройки 3-уровневой реферальной системы</b>\n",
        f"Система: <b>{'Включена ✅' if sys_on else 'Выключена ❌'}</b>\n",
    ]
    for lvl in ("1", "2", "3"):
        info = levels.get(lvl, {})
        on = "Вкл ✅" if info.get("enabled", False) else "Выкл ❌"
        pct = fmt_price(info.get("percent", 0))
        lines.append(f"• {lvl} уровень: <b>{on}</b> — <b>{pct}%</b> от покупки Premium")
    lines.append("\n<i>Вознаграждение начисляется на баланс пригласившего при покупке Premium.</i>")
    return "\n".join(lines)


def balance_user_text(row) -> str:
    return (
        "💵 <b>Управление балансом пользователя</b>\n\n"
        f"Пользователь: {format_user_label(row['user_id'], row['user_name'], row['username'])}\n"
        f"Текущий баланс: <b>{fmt_price(row['balance'])} ₽</b>\n"
        f"Кредиты открытия: <b>{row['reveal_credits']}</b>\n"
        f"Статус: {'⛔ Забанен' if row['is_banned'] else '✅ Активен'}\n"
        f"Рейтинг: {'🙈 скрыт' if row['hide_from_rating'] else 'виден'}, "
        f"имя {'🕶 скрыто' if row['hide_exact'] else 'видно'}\n\n"
        "Выберите действие:"
    )